import uuid
from collections.abc import AsyncIterator

import pytest
from agent_memory import AsyncMemoryClient, RateLimitError
from fastapi import FastAPI
from httpx import ASGITransport

from app.core.config import Settings
from app.core.errors import RateLimitedError
from app.core.keys import new_key
from app.core.rate_limit import MAX_CALLERS, RateLimiter
from app.main import create_app
from sample_agent.__main__ import DEMO_SESSIONS
from tests.conftest import connect, sign_in


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def refused(limiter: RateLimiter, caller: str) -> int | None:
    try:
        limiter.take(caller)
    except RateLimitedError as error:
        return error.retry_after
    return None


def test_a_burst_is_allowed_then_refused_until_time_passes() -> None:
    clock = Clock()
    limiter = RateLimiter(6, clock)
    assert [refused(limiter, "a") for _ in range(6)] == [None] * 6
    assert refused(limiter, "a") == 10
    # Somebody else is not affected.
    assert refused(limiter, "b") is None
    clock.now = 9.5
    assert refused(limiter, "a") == 1
    clock.now = 10
    assert refused(limiter, "a") is None
    clock.now = 10_000
    assert [refused(limiter, "a") for _ in range(7)] == [None] * 6 + [10]


def test_idle_callers_are_forgotten() -> None:
    clock = Clock()
    limiter = RateLimiter(60, clock)
    for number in range(MAX_CALLERS):
        limiter.take(str(number))
    clock.now = 100
    limiter.take("new")
    assert len(limiter._buckets) == 1


@pytest.fixture
async def strict_app(settings: Settings) -> AsyncIterator[FastAPI]:
    limits = {"rate_limit_writes": 3, "rate_limit_recalls": 4, "rate_limit_auth": 2}
    app = create_app(settings.model_copy(update=limits))
    async with app.router.lifespan_context(app):
        yield app


async def test_bursts_get_429_with_retry_after(
    strict_app: FastAPI, settings: Settings, subject_ref: str
) -> None:
    keys = [
        (await strict_app.state.agent_keys.create(f"burst-{n}", None, "test")).secret
        for n in range(2)
    ]
    event = {"subject_ref": subject_ref, "category": "case_facts", "content": "A fact."}
    query = {"subject_ref": subject_ref, "query": "fact"}

    async with connect(strict_app, headers={"X-API-Key": keys[0]}) as agent:
        writes = [await agent.post("/api/v1/events", json=event) for _ in range(4)]
        assert [answer.status_code for answer in writes] == [201, 201, 201, 429]
        assert 1 <= int(writes[-1].headers["retry-after"]) <= 20
        assert "Too many requests" in writes[-1].json()["detail"]
        # Recalls have their own allowance, and plain reading has no limit.
        recalls = [await agent.post("/api/v1/recall", json=query) for _ in range(5)]
        assert [answer.status_code for answer in recalls] == [200] * 4 + [429]
        reads = [await agent.get("/api/v1/policies") for _ in range(10)]
        assert {answer.status_code for answer in reads} == {200}
    async with connect(strict_app, headers={"X-API-Key": keys[1]}) as other:
        assert (await other.post("/api/v1/events", json=event)).status_code == 201

    sdk = AsyncMemoryClient("http://test", api_key=keys[0], transport=ASGITransport(strict_app))
    async with sdk:
        with pytest.raises(RateLimitError) as error:
            await sdk.remember(subject_ref, "One too many", category="case_facts")
    assert error.value.retry_after >= 1


async def test_guessing_passwords_and_keys_is_slowed_down(
    strict_app: FastAPI, settings: Settings, agent_key: str
) -> None:
    wrong = {"username": "admin", "password": "wrong"}
    async with connect(strict_app) as visitor:
        answers = [await visitor.post("/api/v1/admin/session", json=wrong) for _ in range(3)]
        assert [answer.status_code for answer in answers] == [401, 401, 429]
        assert int(answers[-1].headers["retry-after"]) >= 1
        # Even the right password has to wait, or guessing would not be slowed down.
        assert (await sign_in(visitor, settings)).status_code == 429

        guesses = [
            await visitor.get("/api/v1/policies", headers={"X-API-Key": new_key()})
            for _ in range(3)
        ]
        assert [answer.status_code for answer in guesses] == [401, 401, 429]
        # A working key from the same address is not held up by somebody else's guesses.
        working = await visitor.get("/api/v1/policies", headers={"X-API-Key": agent_key})
        assert working.status_code == 200


async def test_normal_use_stays_within_the_default_limits(settings: Settings) -> None:
    """The whole demo four times in a row, and opening every screen ten times."""
    defaults = {
        name: Settings.model_fields[name].default
        for name in ("rate_limit_writes", "rate_limit_recalls", "rate_limit_auth")
    }
    app = create_app(settings.model_copy(update=defaults))
    screens = ["subjects", "policies", "erasure", "audit-logs", "recall/default-weights"]
    screens += ["system", "admin/api-keys", "admin/session"]
    async with app.router.lifespan_context(app), connect(app) as browser:
        await sign_in(browser, settings)
        for _ in range(4):
            customer = f"limits-{uuid.uuid4()}"
            for message in [line for session in DEMO_SESSIONS for line in session]:
                body = {"subject_ref": customer, "session_id": "s", "message": message}
                assert (await browser.post("/api/v1/agent/chat", json=body)).status_code == 200
        for path in screens * 10:
            assert (await browser.get(f"/api/v1/{path}")).status_code == 200
