"""Start the service.

Usage: python -m scripts.serve

It listens on HOST and PORT. Hosting platforms set PORT themselves. Two settings are meant for
platforms that run only one container:
- SINGLE_SERVICE=true also creates the database tables and runs the maintenance jobs on schedule.
- LOAD_SAMPLE_DATA=true loads the 20 sample people, once. They are not added again later, so a
  person who was erased stays erased.
"""

import asyncio
import json
import logging
import sys
import time

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, error_name
from app.db.session import create_engine
from app.main import create_app
from app.models import AuditLog
from app.schemas.jobs import JobName
from scripts.generate_synthetic_data import DEFAULT_OUTPUT
from scripts.run_jobs import repeat
from scripts.seed import seed
from scripts.temporary_database import ROOT

# Recall needs the iterative index scan that came with this version.
OLDEST_PGVECTOR = (0, 8)
# A new database can take a while to accept connections.
DATABASE_WAIT_SECONDS = 60
SEEDED = "data.seeded"
logger = logging.getLogger("scripts.serve")


def prepare_database(settings: Settings) -> None:
    deadline = time.monotonic() + DATABASE_WAIT_SECONDS
    while True:
        try:
            command.upgrade(Config(ROOT / "alembic.ini"), "head")
            break
        except (OSError, DBAPIError) as error:
            unreachable = isinstance(error, OSError) or error.connection_invalidated
            if not unreachable or time.monotonic() > deadline:
                raise
            logger.warning("Waiting for the database: %s", error_name(error))
            time.sleep(2)
    version = asyncio.run(pgvector_version(settings))
    if tuple(int(part) for part in version.split(".")[:2]) < OLDEST_PGVECTOR:
        sys.exit(f"This database has pgvector {version}. The service needs 0.8 or newer.")


async def pgvector_version(settings: Settings) -> str:
    engine = create_engine(settings.sqlalchemy_url())
    try:
        async with engine.connect() as connection:
            return await connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
    finally:
        await engine.dispose()


async def load_samples_once(app: FastAPI) -> None:
    sessions = app.state.sessions
    async with sessions() as session:
        if await session.scalar(select(AuditLog.id).where(AuditLog.action == SEEDED).limit(1)):
            return
    dataset = json.loads(DEFAULT_OUTPUT.read_text(encoding="utf-8"))
    people, events = await seed(dataset, sessions, app.state.writer)
    async with sessions.begin() as session:
        session.add(
            AuditLog(
                action=SEEDED,
                trigger_type="automatic",
                actor="system:start-up",
                details={"people_added": people, "events_added": events},
            )
        )
    logger.info("Sample data loaded", extra={"fields": {"people": people, "events": events}})


async def work_in_background(app: FastAPI, settings: Settings) -> None:
    """What a second container would do otherwise. It starts once the service is answering."""
    if settings.load_sample_data:
        try:
            await load_samples_once(app)
        except Exception:
            # The service is useful without the samples, and the next start tries again.
            logger.exception("The sample data could not be loaded")
    if settings.single_service:
        await repeat(app.state.job_runner, list(JobName), settings.job_interval_hours)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.single_service:
        prepare_database(settings)
    app = create_app(settings, background=lambda app: work_in_background(app, settings))
    # Uvicorn's own handling of proxy headers is off, because app/api/proxy.py does it.
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
