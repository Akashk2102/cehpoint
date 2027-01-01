"""A snapshot of every part of the service, for the console's health page."""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import SessionFactory
from app.embedding_model import EMBEDDING_DIM, MODEL_NAME
from app.models import Event, JobRun, MemorySummary, Subject
from app.schemas.jobs import JobRunInfo
from app.schemas.system import (
    DatabaseStatus,
    EmbeddingStatus,
    KeyCounts,
    RateLimitInfo,
    SchedulerStatus,
    StoredCounts,
    SystemStatus,
)
from app.services.agent_keys import AgentKeyService
from app.services.embedder import Embedder

MIGRATIONS = Path(__file__).parents[2] / "migrations"
RECENT_JOBS = 15
# A run may start a little late, because the jobs before it take time.
SCHEDULE_TOLERANCE = timedelta(minutes=10)
logger = logging.getLogger(__name__)


class SystemService:
    def __init__(
        self,
        sessions: SessionFactory,
        embedder: Embedder,
        agent_keys: AgentKeyService,
        settings: Settings,
        version: str,
    ) -> None:
        self._sessions = sessions
        self._embedder = embedder
        self._agent_keys = agent_keys
        self._settings = settings
        self._version = version
        self._expected_schema = ScriptDirectory(str(MIGRATIONS)).get_current_head()

    async def status(self) -> SystemStatus:
        now = datetime.now(UTC)
        scheduler = stored = api_keys = None
        recent_jobs: list[JobRunInfo] = []
        try:
            async with self._sessions() as session:
                database = await self._database(session)
                scheduler = await self._scheduler(session, now)
                stored = StoredCounts(
                    people=await _count(session, Subject),
                    events=await _count(session, Event),
                    summaries=await _count(session, MemorySummary),
                )
                recent_jobs = await self._recent_jobs(session)
            api_keys = KeyCounts(**await self._agent_keys.count_by_state())
        except (SQLAlchemyError, OSError):
            logger.exception("The health page could not read the database")
            database = self._describe_database("unavailable", None, None)
        return SystemStatus(
            version=self._version,
            checked_at=now,
            database=database,
            embedding=await self._embedding(),
            rate_limits=RateLimitInfo(
                writes_per_minute=self._settings.rate_limit_writes,
                recalls_per_minute=self._settings.rate_limit_recalls,
                sign_ins_per_minute=self._settings.rate_limit_auth,
            ),
            scheduler=scheduler,
            stored=stored,
            api_keys=api_keys,
            recent_jobs=recent_jobs,
        )

    async def _database(self, session: AsyncSession) -> DatabaseStatus:
        return self._describe_database(
            "ok",
            await session.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ),
            await session.scalar(text("SELECT version_num FROM alembic_version")),
        )

    def _describe_database(
        self, status: str, pgvector: str | None, schema: str | None
    ) -> DatabaseStatus:
        return DatabaseStatus(
            status=status,
            pgvector_version=pgvector,
            schema_version=schema,
            expected_schema_version=self._expected_schema,
            schema_up_to_date=schema == self._expected_schema,
        )

    async def _scheduler(self, session: AsyncSession, now: datetime) -> SchedulerStatus:
        last = await session.scalar(
            select(func.max(JobRun.started_at)).where(JobRun.trigger_type == "automatic")
        )
        interval = timedelta(hours=self._settings.job_interval_hours)
        if last is None:
            state = "not_seen"
        else:
            state = "on_time" if now - last <= interval + SCHEDULE_TOLERANCE else "late"
        return SchedulerStatus(
            interval_hours=self._settings.job_interval_hours, last_run_at=last, state=state
        )

    @staticmethod
    async def _recent_jobs(session: AsyncSession) -> list[JobRunInfo]:
        runs = await session.scalars(
            select(JobRun).order_by(JobRun.started_at.desc(), JobRun.id).limit(RECENT_JOBS)
        )
        return [JobRunInfo.model_validate(run) for run in runs]

    async def _embedding(self) -> EmbeddingStatus:
        try:
            [vector] = await self._embedder.embed(["ready"])
            ready = len(vector) == EMBEDDING_DIM
        except Exception:
            # Whatever went wrong, the page should say so rather than fail.
            logger.exception("The embedding model did not answer")
            ready = False
        return EmbeddingStatus(model=MODEL_NAME, dimensions=EMBEDDING_DIM, ready=ready)


async def _count(session: AsyncSession, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))
