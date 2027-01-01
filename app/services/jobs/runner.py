import logging
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import JobAlreadyRunningError
from app.core.logging import error_name
from app.db.session import create_session_factory
from app.models import AuditLog, JobRun
from app.schemas.jobs import JobName, JobReport
from app.services.embedder import Embedder
from app.services.jobs import consolidation, decay, expiry
from app.services.summarizer import Summarizer

# Any fixed number works, as long as nothing else in this database uses it.
JOB_LOCK_KEY = 7_203_115
logger = logging.getLogger(__name__)


class JobRunner:
    """Runs the maintenance jobs, one at a time across every process using this database."""

    def __init__(self, engine: AsyncEngine, embedder: Embedder, summarizer: Summarizer) -> None:
        self._engine = engine
        self._sessions = create_session_factory(engine)
        self._embedder = embedder
        self._summarizer = summarizer

    async def run(
        self,
        job: JobName,
        *,
        actor: str,
        trigger_type: Literal["manual", "automatic"],
        now: datetime | None = None,
    ) -> JobReport:
        now = now or datetime.now(UTC)
        started = time.perf_counter()
        steps = {
            JobName.EXPIRY: self._expire,
            JobName.DECAY: self._decay,
            JobName.CONSOLIDATION: self._consolidate,
        }
        async with self._exclusive():
            run_id = await self._record_start(job, actor, trigger_type)
            try:
                counts = await steps[job](now, actor, trigger_type)
                duration_ms = _since(started)
                await self._record_success(run_id, job, actor, trigger_type, counts, duration_ms)
            except Exception as error:
                await self._record_failure(run_id, error, _since(started))
                raise
        logger.info(
            "job finished",
            extra={"fields": {"job": job.value, "duration_ms": duration_ms, **counts}},
        )
        return JobReport(job=job, ran_at=now, duration_ms=duration_ms, counts=counts)

    async def history(self, limit: int) -> Sequence[JobRun]:
        async with self._sessions() as session:
            return [
                *await session.scalars(
                    select(JobRun).order_by(JobRun.started_at.desc(), JobRun.id).limit(limit)
                )
            ]

    async def _record_start(self, job: JobName, actor: str, trigger_type: str) -> uuid.UUID:
        run = JobRun(
            id=uuid.uuid4(),
            job_name=job.value,
            actor=actor,
            trigger_type=trigger_type,
            started_at=datetime.now(UTC),
        )
        async with self._sessions.begin() as session:
            # Only one job runs at a time, so an older unfinished run was cut off, for example by a
            # restart of the service.
            await session.execute(
                update(JobRun)
                .where(JobRun.status == "running")
                .values(status="failed", finished_at=run.started_at, error="Interrupted")
            )
            session.add(run)
        return run.id

    async def _record_success(
        self,
        run_id: uuid.UUID,
        job: JobName,
        actor: str,
        trigger_type: str,
        counts: dict[str, int],
        duration_ms: float,
    ) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(JobRun)
                .where(JobRun.id == run_id)
                .values(
                    status="completed",
                    finished_at=datetime.now(UTC),
                    duration_ms=duration_ms,
                    counts=counts,
                )
            )
            session.add(
                AuditLog(
                    action=f"job.{job}", trigger_type=trigger_type, actor=actor, details=counts
                )
            )

    async def _record_failure(
        self, run_id: uuid.UUID, error: Exception, duration_ms: float
    ) -> None:
        try:
            async with self._sessions.begin() as session:
                await session.execute(
                    update(JobRun)
                    .where(JobRun.id == run_id)
                    .values(
                        status="failed",
                        finished_at=datetime.now(UTC),
                        duration_ms=duration_ms,
                        error=error_name(error),
                    )
                )
        except Exception:
            # The database may be why the job failed. The caller still gets that first error.
            logger.exception("The failed job could not be recorded")

    @asynccontextmanager
    async def _exclusive(self) -> AsyncIterator[None]:
        async with self._engine.connect() as connection:
            # Autocommit avoids holding a transaction open for the whole job.
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            key = {"key": JOB_LOCK_KEY}
            if not await connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), key):
                raise JobAlreadyRunningError
            try:
                yield
            finally:
                await connection.execute(text("SELECT pg_advisory_unlock(:key)"), key)

    async def _decay(self, now: datetime, actor: str, trigger_type: str) -> dict[str, int]:
        async with self._sessions.begin() as session:
            return await decay.decay(session, now)

    async def _expire(self, now: datetime, actor: str, trigger_type: str) -> dict[str, int]:
        async with self._sessions() as session:
            subject_ids = await expiry.subjects_with_expired_events(session, now)
            kept = await expiry.count_kept_expired(session, now)
        events_deleted = summaries_deleted = 0
        for subject_id in subject_ids:
            async with self._sessions.begin() as session:
                events, summaries = await expiry.expire_subject(
                    session, subject_id, now, actor=actor, trigger_type=trigger_type
                )
            events_deleted += events
            summaries_deleted += summaries
        return {
            "events_deleted": events_deleted,
            "summaries_deleted": summaries_deleted,
            "expired_but_kept": kept,
        }

    async def _consolidate(self, now: datetime, actor: str, trigger_type: str) -> dict[str, int]:
        async with self._sessions() as session:
            clusters = await consolidation.find_clusters(session, now)
        counts = {"summaries_created": 0, "events_summarised": 0, "skipped_because_changed": 0}
        for cluster in clusters:
            # Summarising can be slow with a local model, so no transaction is open here.
            summary, method = await self._summarizer.summarize([e.content for e in cluster.events])
            [vector] = await self._embedder.embed([summary])
            async with self._sessions.begin() as session:
                saved = await consolidation.save_summary(
                    session,
                    cluster,
                    text=summary,
                    summarizer=method,
                    vector=vector,
                    model_name=self._embedder.model_name,
                    now=now,
                    actor=actor,
                    trigger_type=trigger_type,
                )
            if saved:
                counts["summaries_created"] += 1
                counts["events_summarised"] += len(cluster.events)
            else:
                counts["skipped_because_changed"] += 1
        return counts


def _since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)
