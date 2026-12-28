"""Tests run against a real PostgreSQL server, in a throwaway database dropped at the end."""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import SessionFactory, create_engine, create_session_factory
from app.main import create_app
from scripts.temporary_database import temporary_database


@pytest.fixture(scope="session")
async def settings() -> AsyncIterator[Settings]:
    async with temporary_database(get_settings(), "memory_test") as settings:
        yield settings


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
