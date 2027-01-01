"""The SDK against the real service: over a real connection, and directly for the async client."""

import inspect
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import uvicorn
from agent_memory import (
    AsyncMemoryClient,
    AuthenticationError,
    InvalidRequestError,
    MemoryApiError,
    MemoryClient,
    NotFoundError,
    PermissionDeniedError,
    ScoreWeights,
    ServiceUnavailableError,
)
from fastapi import FastAPI

from app.core.config import Settings
from app.main import create_app


@pytest.fixture(scope="module")
def address(settings: Settings) -> Iterator[str]:
    """The service listening on a free port, as in production."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(create_app(settings), log_config=None))
        thread = threading.Thread(target=server.run, args=([listener],), daemon=True)
        thread.start()
        deadline = time.monotonic() + 60
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "the service did not start"
            time.sleep(0.05)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        server.should_exit = True
        thread.join(timeout=15)


@pytest.fixture
async def memory(app: FastAPI, agent_key: str) -> AsyncIterator[AsyncMemoryClient]:
    async with AsyncMemoryClient(
        "http://test", api_key=agent_key, transport=httpx.ASGITransport(app)
    ) as memory:
        yield memory


def test_sync_client_covers_the_whole_life_of_a_memory(
    address: str, agent_key: str, subject_ref: str
) -> None:
    with MemoryClient(address, api_key=agent_key) as memory:
        assert memory.health().status == "ok"

        old = memory.remember(
            subject_ref,
            "I prefer English.",
            category="preferences",
            fact_key="language",
            importance=0.7,
            session_id="one",
            metadata={"channel": "chat"},
            occurred_at=datetime.now(UTC) - timedelta(days=3),
        )
        new = memory.remember(
            subject_ref, "I prefer Hindi.", category="preferences", fact_key="language"
        )
        assert new.superseded_event_ids == [old.event_id]

        weights = ScoreWeights(meaning=0.4, recency=0.4, importance=0.1, strength=0.1)
        answer = memory.recall(subject_ref, "Which language?", weights=weights, limit=5)
        assert answer.weights == weights
        first, second = answer.results
        assert (first.content, first.superseded) == ("I prefer Hindi.", False)
        assert (second.superseded, second.metadata) == (True, {"channel": "chat"})
        parts = first.scores
        combined = (
            0.4 * parts.meaning + 0.4 * parts.recency + 0.1 * parts.importance
            + 0.1 * parts.strength
        )  # fmt: skip
        assert parts.combined_score == pytest.approx(combined, abs=0.002)
        current = memory.recall(subject_ref, "Which language?", include_superseded=False)
        assert len(current.results) == 1
        assert sum(memory.default_weights().model_dump().values()) == pytest.approx(1)

        erasure = memory.erase_subject(
            subject_ref, requested_by="privacy desk", reason="consent_withdrawn"
        )
        assert erasure.certificate.events_deleted == 2
        assert erasure.certificate.verify()
        assert memory.get_erasure(erasure.id) == erasure
        assert memory.list_erasures(subject_ref=subject_ref).items == [erasure]
        with pytest.raises(NotFoundError):
            memory.recall(subject_ref, "Which language?")


async def test_async_client_manages_policies(memory: AsyncMemoryClient) -> None:
    before = await memory.get_policy("conversation")
    assert before in await memory.list_policies()
    try:
        changed = await memory.update_policy(
            "conversation", half_life_days=21, replace_outdated=True
        )
        assert (changed.half_life_days, changed.replace_outdated) == (21, True)
        assert changed.ttl_days == before.ttl_days
    finally:
        await memory.update_policy(
            "conversation",
            half_life_days=before.half_life_days,
            replace_outdated=before.replace_outdated,
        )


async def test_async_client_remembers_and_erases(
    memory: AsyncMemoryClient, subject_ref: str
) -> None:
    assert (await memory.health()).database == "ok"
    await memory.remember(subject_ref, "Hello there", category="conversation")
    assert (await memory.recall(subject_ref, "Hello", categories=["conversation"])).results
    erasure = await memory.erase_subject(subject_ref, requested_by="privacy desk")
    assert (await memory.get_erasure(str(erasure.id))).certificate.verify()
    assert (await memory.list_erasures(subject_ref=subject_ref, limit=1)).total == 1


async def test_errors_have_their_own_types(memory: AsyncMemoryClient, subject_ref: str) -> None:
    with pytest.raises(InvalidRequestError) as error:
        await memory.remember(subject_ref, "Hello", category="unknown")
    assert error.value.status_code == 422
    assert "Unknown category" in error.value.detail
    with pytest.raises(NotFoundError):
        # A name with a slash must not reach another endpoint.
        await memory.get_policy("../health")
    with pytest.raises(InvalidRequestError):
        await memory.recall(
            subject_ref, "Hi", weights=ScoreWeights(meaning=1, recency=1, importance=0)
        )


async def test_a_changed_certificate_fails_verification(
    memory: AsyncMemoryClient, subject_ref: str
) -> None:
    await memory.remember(subject_ref, "Hello", category="conversation")
    certificate = (await memory.erase_subject(subject_ref, requested_by="desk")).certificate
    assert not certificate.model_copy(update={"events_deleted": 9}).verify()


def test_an_unreachable_service_is_reported_clearly() -> None:
    with socket.create_server(("127.0.0.1", 0)) as unused:
        port = unused.getsockname()[1]
    with MemoryClient(f"http://127.0.0.1:{port}", timeout=5) as memory:
        with pytest.raises(ServiceUnavailableError, match="did not answer"):
            memory.health()


def test_unusual_answers_become_sdk_errors() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            down = {"status": "unavailable", "database": "unavailable", "schema_version": None}
            return httpx.Response(
                503, json={**down, "pgvector_version": None, "embedding_model": "m"}
            )
        if request.url.path.endswith("default-weights"):
            return httpx.Response(200, text="<html>not the service</html>")
        return httpx.Response(500, text="broken")

    with MemoryClient("http://test", transport=httpx.MockTransport(answer)) as memory:
        assert memory.health().status == "unavailable"
        with pytest.raises(MemoryApiError, match="expected format"):
            memory.default_weights()
        with pytest.raises(MemoryApiError) as error:
            memory.list_policies()
        assert error.value.status_code == 500


def test_both_clients_have_the_same_methods() -> None:
    def methods(client: type) -> dict[str, inspect.Signature]:
        return {
            name: inspect.signature(member)
            for name, member in vars(client).items()
            if inspect.isfunction(member) and not name.startswith("_")
        }

    sync, asynchronous = methods(MemoryClient), methods(AsyncMemoryClient)
    assert sync.pop("close") and asynchronous.pop("aclose")
    assert sync == asynchronous


async def test_key_problems_have_their_own_errors(
    app: FastAPI, agent_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def connect(key: str | None = None) -> AsyncMemoryClient:
        return AsyncMemoryClient("http://test", api_key=key, transport=httpx.ASGITransport(app))

    monkeypatch.delenv("MEMORY_API_KEY", raising=False)
    async with connect() as memory:
        # Checking the service needs no key.
        assert (await memory.health()).status == "ok"
        with pytest.raises(AuthenticationError, match="X-API-Key"):
            await memory.list_policies()
    monkeypatch.setenv("MEMORY_API_KEY", agent_key)
    async with connect() as memory:
        assert await memory.list_policies()

    keys = app.state.agent_keys
    created = await keys.create("revoked-bot", None, "test")
    await keys.revoke(created.record.id, "test")
    async with connect(created.secret) as memory:
        with pytest.raises(PermissionDeniedError, match="revoked"):
            await memory.list_policies()
