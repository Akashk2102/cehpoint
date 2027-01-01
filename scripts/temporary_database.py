"""A migrated, empty database that is dropped afterwards. Used by the tests and the evaluation."""

import asyncio
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

from app.core.config import Settings

ROOT = Path(__file__).parent.parent


@asynccontextmanager
async def temporary_database(base: Settings, prefix: str) -> AsyncIterator[Settings]:
    """Yield settings that point at the new database. Existing data is never touched."""
    # A unique name lets several runs share one server.
    database = f"{prefix}_{uuid.uuid4().hex[:12]}"
    server = await asyncpg.connect(
        host=base.postgres_host,
        port=base.postgres_port,
        user=base.postgres_user,
        password=base.postgres_password.get_secret_value(),
        database="postgres",
        ssl=base.postgres_ssl,
    )
    try:
        await server.execute(f"CREATE DATABASE {database}")
        try:
            await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-m", "alembic", "-x", f"database={database}", "upgrade", "head"],
                cwd=ROOT,
                check=True,
            )
            yield base.model_copy(update={"postgres_db": database})
        finally:
            await server.execute(f"DROP DATABASE {database} WITH (FORCE)")
    finally:
        await server.close()
