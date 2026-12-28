"""Tests run against a real PostgreSQL server, in a throwaway database dropped at the end."""

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import SessionFactory, create_engine, create_session_factory
from app.main import create_app

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
async def settings() -> AsyncIterator[Settings]:
    base = get_settings()
    # A unique name lets several test runs share one server.
    database = f"memory_test_{uuid.uuid4().hex[:12]}"
    server = await asyncpg.connect(
        host=base.postgres_host,
        port=base.postgres_port,
        user=base.postgres_user,
        password=base.postgres_password.get_secret_value(),
        database="postgres",
    )
    try:
        await server.execute(f"CREATE DATABASE {database}")
        try:
            await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-m", "alembic", "-x", f"database={database}", "upgrade", "head"],
                cwd=ROOT,
                env=os.environ,
                check=True,
            )
            yield base.model_copy(update={"postgres_db": database})
        finally:
            await server.execute(f"DROP DATABASE {database} WITH (FORCE)")
    finally:
        await server.close()


@pytest.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(settings.database_url())
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


@pytest.fixture
async def session(sessions: SessionFactory) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


@pytest.fixture(scope="session")
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture(scope="session")
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        yield client


@pytest.fixture
def subject_ref() -> str:
    """A new person for each test, so tests cannot affect each other."""
    return f"test-{uuid.uuid4()}"


Remember = Callable[..., Awaitable[Response]]


@pytest.fixture
def remember(client: AsyncClient, subject_ref: str) -> Remember:
    async def send(content: str, **fields: Any) -> Response:
        body = {"subject_ref": subject_ref, "category": "case_facts", "content": content, **fields}
        return await client.post("/api/v1/events", json=body)

    return send
