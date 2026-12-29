import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import JobAlreadyRunningError
from app.db.session import create_session_factory
from app.models import AuditLog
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
            counts = await steps[job](now, actor, trigger_type)
            async with self._sessions.begin() as session:
                session.add(
                    AuditLog(
                        action=f"job.{job}",
                        trigger_type=trigger_type,
                        actor=actor,
                        details=counts,
                    )
                )
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.info(
            "job finished",
            extra={"fields": {"job": job.value, "duration_ms": duration_ms, **counts}},
        )
        return JobReport(job=job, ran_at=now, duration_ms=duration_ms, counts=counts)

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
