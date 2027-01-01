"""Logs and error answers must not contain memories, questions, passwords or keys."""

import io
import json
import logging
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.logging import OWN_LOGGERS, JsonFormatter
from tests.conftest import connect, sign_in


class Captured:
    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def text(self) -> str:
        return self.stream.getvalue()

    @property
    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.text.splitlines()]

    @property
    def requests(self) -> list[dict]:
        return [line for line in self.lines if line["logger"] == "app.requests"]


@pytest.fixture
def logs(app: FastAPI) -> Iterator[Captured]:
    """Everything the service would log at its most talkative setting."""
    captured = Captured()
    handler = logging.StreamHandler(captured.stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    before = {name: logging.getLogger(name).level for name in OWN_LOGGERS}
    root.addHandler(handler)
    for name in OWN_LOGGERS:
        logging.getLogger(name).setLevel("DEBUG")
    yield captured
    root.removeHandler(handler)
    for name, level in before.items():
        logging.getLogger(name).setLevel(level)


async def test_request_lines_say_who_did_what(
    agent_client: AsyncClient, client: AsyncClient, visitor: AsyncClient, agent_key: str, logs
) -> None:
    answer = await agent_client.get("/api/v1/policies/conversation")
    await client.get(f"/api/v1/subjects/{uuid.uuid4()}/memories")
    await visitor.get("/api/v1/policies")
    await visitor.get("/health")
    agent, admin, refused, health = logs.requests
    assert set(agent) == {
        "time", "level", "logger", "message", "request_id", "method", "path", "status",
        "duration_ms", "actor", "key_prefix",
    }  # fmt: skip
    assert agent["request_id"] == answer.headers["x-request-id"]
    assert (agent["method"], agent["status"]) == ("GET", 200)
    assert agent["path"] == "/api/v1/policies/{category}"
    assert (agent["actor"], agent["key_prefix"]) == ("agent:test-agent", agent_key[:14])
    assert agent["duration_ms"] > 0
    assert admin["actor"].startswith("admin:") and admin["key_prefix"] is None
    assert admin["path"] == "/api/v1/subjects/{subject_id}/memories"
    assert (refused["status"], refused["actor"]) == (401, None)
    assert health["path"] == "/health"


async def test_nothing_private_is_logged_or_repeated(
    app: FastAPI, client: AsyncClient, agent_key: str, settings: Settings, logs: Captured
) -> None:
    mark = f"zebra{uuid.uuid4().hex}"
    agent = {"X-API-Key": agent_key}
    person = {"subject_ref": mark}
    answers = []

    async def send(method: str, path: str, **options) -> None:
        answers.append(await client.request(method, path, **options))

    event = {**person, "category": "case_facts", "content": f"My secret is {mark}."}
    await client.post("/api/v1/events", json={**event, "subject_name": mark}, headers=agent)
    await client.post("/api/v1/recall", json={**person, "query": mark}, headers=agent)
    chat = {**person, "session_id": mark, "message": f"I live in Pune. {mark}"}
    await client.post("/api/v1/agent/chat", json=chat)
    await client.get("/api/v1/subjects", params={"search": mark})
    await client.get("/api/v1/erasure", params=person)
    await client.post("/api/v1/erasure", json={**person, "requested_by": "desk"}, headers=agent)

    # Requests that are wrong in every way a caller could get them wrong.
    await send("POST", "/api/v1/events", json={**event, "content": mark * 100})
    await send("POST", "/api/v1/events", json={**event, "category": mark})
    await send("POST", "/api/v1/events", json={**event, mark: mark})
    await send("POST", "/api/v1/events", json={**event, "importance": mark})
    await send("POST", "/api/v1/events", json={**event, "metadata": {mark: "x" * 9000}})
    await send("POST", "/api/v1/events", content=f'{{"content": "{mark}')
    await send("POST", "/api/v1/recall", json={"query": mark, "weights": {mark: 1}, **person})
    await send("POST", "/api/v1/erasure", json={**person, "requested_by": "d", "reason": mark})
    await send("GET", f"/api/v1/policies/{mark}")
    await send("GET", f"/api/v1/subjects/{mark}/memories")
    await send("GET", f"/{mark}")
    await send("GET", f"/console/{mark}")
    await send("POST", "/api/v1/admin/session", json={"username": mark, "password": mark})
    await send("POST", "/api/v1/admin/session", json={"username": "a", "password": mark * 50})
    await send("POST", "/api/v1/admin/api-keys/test", json={"api_key": mark})
    await send("GET", "/api/v1/policies", headers={"X-API-Key": mark})
    await sign_in(client, settings)

    assert {answer.status_code for answer in answers} <= {200, 401, 404, 422}
    for answer in answers:
        assert mark not in answer.text, answer.request.url.path
    assert len(logs.requests) > 20
    secrets = {
        "the person's text": mark,
        "the API key": agent_key,
        "the sample key": settings.sample_agent_api_key.get_secret_value(),
        "the admin password": settings.admin_password.get_secret_value(),
        "the session secret": settings.session_secret.get_secret_value(),
        "the database password": settings.postgres_password.get_secret_value(),
    }
    for what, secret in secrets.items():
        assert secret not in logs.text, what


async def test_an_unexpected_error_is_logged_without_its_message(
    app: FastAPI, client: AsyncClient, logs: Captured, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_, **__):
        try:
            raise ValueError("inner private text")
        except ValueError as error:
            raise RuntimeError("outer private text") from error

    monkeypatch.setattr(app.state.policy_service, "list", fail)
    monkeypatch.setattr(app.state.erasure_service, "_erase_once", fail)
    transport = ASGITransport(app, raise_app_exceptions=False)
    async with AsyncClient(
        transport=transport, base_url="http://test", cookies=client.cookies
    ) as browser:
        listed = await browser.get("/api/v1/policies")
        erased = await browser.post(
            "/api/v1/erasure", json={"subject_ref": "nobody", "requested_by": "desk"}
        )
    assert (listed.status_code, erased.status_code) == (500, 500)
    assert "private text" not in listed.text + erased.text + logs.text
    [line] = [line for line in logs.lines if line["logger"] == "app.services.erasure"]
    assert [error["type"] for error in line["exception"]] == ["RuntimeError", "ValueError"]
    assert "test_logs.py" in line["exception"][0]["where"][-1]
    assert line["request_id"]


async def test_private_answers_are_not_cached(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/subjects")).headers["cache-control"] == "no-store"


async def test_oversized_requests_are_refused(app: FastAPI) -> None:
    async def endless():
        yield b"x"

    async with connect(app) as visitor:
        big = await visitor.post("/api/v1/events", content=b"x" * 100_001)
        unsized = await visitor.post("/api/v1/events", content=endless())
    assert (big.status_code, unsized.status_code) == (413, 411)
