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

LIMITS = ("rate_limit_writes", "rate_limit_recalls", "rate_limit_auth")


@pytest.fixture(scope="session")
async def settings() -> AsyncIterator[Settings]:
    async with temporary_database(get_settings(), "memory_test") as settings:
        # The tests send more requests per minute than any agent would. test_rate_limits.py has its
        # own limits.
        high = {name: 1_000_000 for name in LIMITS}
        yield settings.model_copy(update=high)


@pytest.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(settings.sqlalchemy_url())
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


def connect(app: FastAPI, **options: Any) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app), base_url="http://test", **options)


async def sign_in(client: AsyncClient, settings: Settings) -> Response:
    credentials = {
        "username": settings.admin_username,
        "password": settings.admin_password.get_secret_value(),
    }
    return await client.post("/api/v1/admin/session", json=credentials)


@pytest.fixture(scope="session")
async def client(app: FastAPI, settings: Settings) -> AsyncIterator[AsyncClient]:
    """Signed in as the administrator, like the Admin Console."""
    async with connect(app) as client:
        assert (await sign_in(client, settings)).status_code == 200
        yield client


@pytest.fixture
async def visitor(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Somebody with neither a session nor a key."""
    async with connect(app) as client:
        yield client


@pytest.fixture(scope="session")
async def agent_key(app: FastAPI) -> str:
    return (await app.state.agent_keys.create("test-agent", None, "test")).secret


@pytest.fixture
async def agent_client(app: FastAPI, agent_key: str) -> AsyncIterator[AsyncClient]:
    """An agent with its own API key."""
    async with connect(app, headers={"X-API-Key": agent_key}) as client:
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
