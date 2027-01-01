"""Who may do what: agent API keys, signing in, and the console's own files."""

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.console import PUBLIC, STATIC
from app.core import keys
from app.core.admin_session import COOKIE, AdminSessions
from app.core.config import Settings
from app.models import AgentApiKey, AuditLog
from tests.conftest import connect, sign_in

SOMEONE = "00000000-0000-0000-0000-000000000000"
SHARED = [
    ("POST", "/api/v1/events"),
    ("POST", "/api/v1/recall"),
    ("GET", "/api/v1/recall/default-weights"),
    ("POST", "/api/v1/erasure"),
    ("GET", "/api/v1/erasure"),
    ("GET", f"/api/v1/erasure/{SOMEONE}"),
    ("POST", "/api/v1/agent/chat"),
    ("GET", "/api/v1/policies"),
    ("GET", "/api/v1/policies/conversation"),
    ("PATCH", "/api/v1/policies/conversation"),
]
ADMIN_ONLY = [
    ("GET", "/api/v1/subjects"),
    ("GET", f"/api/v1/subjects/{SOMEONE}/memories"),
    ("GET", "/api/v1/audit-logs"),
    ("POST", "/api/v1/jobs/decay"),
    ("GET", "/api/v1/jobs/runs"),
    ("GET", "/api/v1/system"),
    ("GET", "/api/v1/admin/session"),
    ("GET", "/api/v1/admin/api-keys"),
    ("POST", "/api/v1/admin/api-keys"),
    ("POST", "/api/v1/admin/api-keys/test"),
    ("POST", f"/api/v1/admin/api-keys/{SOMEONE}/revoke"),
]


async def create_key(client: AsyncClient, **fields) -> dict:
    body = {"agent_name": f"bot-{uuid.uuid4().hex[:8]}", **fields}
    response = await client.post("/api/v1/admin/api-keys", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def use_key(app: FastAPI, key: str, *, as_bearer: bool = False) -> tuple[int, str]:
    headers = {"Authorization": f"Bearer {key}"} if as_bearer else {"X-API-Key": key}
    async with connect(app, headers=headers) as agent:
        response = await agent.get("/api/v1/policies")
    return response.status_code, response.text


# --- Which endpoints need what ---


@pytest.mark.parametrize(("method", "path"), SHARED + ADMIN_ONLY)
async def test_every_endpoint_refuses_a_visitor(visitor: AsyncClient, method, path) -> None:
    response = await visitor.request(method, path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_no_endpoint_was_forgotten_above(app: FastAPI) -> None:
    """A new endpoint must be added to one of the lists, and so be tested."""
    listed = {
        (method, path.replace(SOMEONE, "{}").replace("/conversation", "/{}").replace("decay", "{}"))
        for method, path in SHARED + ADMIN_ONLY
    }
    public = {("GET", "/health"), ("POST", "/api/v1/admin/session")}
    public.add(("DELETE", "/api/v1/admin/session"))
    actual = {
        (
            method.upper(),
            "/".join("{}" if part.startswith("{") else part for part in path.split("/")),
        )
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    assert actual == listed | public


@pytest.mark.parametrize(("method", "path"), ADMIN_ONLY)
async def test_agents_cannot_use_admin_endpoints(agent_client: AsyncClient, method, path) -> None:
    assert (await agent_client.request(method, path)).status_code == 403


@pytest.mark.parametrize(("method", "path"), SHARED)
async def test_agents_can_use_the_memory_endpoints(agent_client, method, path) -> None:
    # Without a body the request is incomplete, but it got past the key check.
    assert (await agent_client.request(method, path)).status_code in {200, 404, 422}


# --- API keys ---


async def test_a_key_is_shown_once_and_stored_only_as_a_hash(
    app: FastAPI, client: AsyncClient, session: AsyncSession
) -> None:
    created = await create_key(client, expires_in_days=30)
    secret = created["api_key"]
    assert keys.is_well_formed(secret) and secret.startswith(created["key_prefix"])
    assert await use_key(app, secret) == (200, (await client.get("/api/v1/policies")).text)
    assert (await use_key(app, secret, as_bearer=True))[0] == 200

    assert secret not in (await client.get("/api/v1/admin/api-keys")).text
    stored = await session.get(AgentApiKey, uuid.UUID(created["id"]))
    assert stored.key_hash == keys.hash_key(secret, stored.key_salt)
    assert stored.last_used_at is not None
    assert stored.expires_at - stored.created_at == timedelta(days=30)
    secret_part = secret.rsplit("_", 1)[1]
    for table in ("agent_api_keys", "audit_logs"):
        rows = await session.scalar(text(f"SELECT string_agg(t::text, ' ') FROM {table} t"))
        assert created["key_prefix"] in rows
        assert secret_part not in rows


@pytest.mark.parametrize("key", ["x", "amk_", "Bearer", keys.new_key(), "é".encode()])
async def test_an_unknown_key_is_401(app: FastAPI, key) -> None:
    async with connect(app, headers={"X-API-Key": key}) as agent:
        response = await agent.get("/api/v1/policies")
    assert response.status_code == 401


async def test_the_right_prefix_with_a_wrong_secret_is_401(app: FastAPI, agent_key: str) -> None:
    wrong = agent_key[:-1] + ("0" if agent_key[-1] != "0" else "1")
    assert (await use_key(app, wrong))[0] == 401


async def test_a_revoked_key_is_403_and_stays_revoked(app: FastAPI, client: AsyncClient) -> None:
    created = await create_key(client)
    path = f"/api/v1/admin/api-keys/{created['id']}/revoke"
    assert (await use_key(app, created["api_key"]))[0] == 200
    first = (await client.post(path)).json()
    assert first["state"] == "revoked"
    status, message = await use_key(app, created["api_key"])
    assert status == 403
    assert "revoked" in message
    assert (await client.post(path)).json() == first


async def test_an_expired_key_is_403(
    app: FastAPI, client: AsyncClient, session: AsyncSession
) -> None:
    created = await create_key(client, expires_in_days=1)
    await session.execute(
        update(AgentApiKey)
        .where(AgentApiKey.id == uuid.UUID(created["id"]))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await session.commit()
    status, message = await use_key(app, created["api_key"])
    assert status == 403
    assert "expired" in message


async def test_keys_can_be_tested(client: AsyncClient) -> None:
    async def test(key: str) -> dict:
        response = await client.post("/api/v1/admin/api-keys/test", json={"api_key": key})
        assert key not in response.text
        return response.json()

    created = await create_key(client)
    assert (await test(created["api_key"]))["works"] is True
    await client.post(f"/api/v1/admin/api-keys/{created['id']}/revoke")
    revoked = await test(created["api_key"])
    assert (revoked["works"], revoked["key"]["state"]) == (False, "revoked")
    assert await test("something else") == {
        "works": False,
        "message": "No stored key matches this one.",
        "key": None,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"agent_name": ""},
        {"agent_name": "line\nbreak"},
        {"agent_name": "x" * 61},
        {"agent_name": "bot", "expires_in_days": 0},
    ],
)
async def test_bad_keys_are_refused(client: AsyncClient, body: dict) -> None:
    assert (await client.post("/api/v1/admin/api-keys", json=body)).status_code == 422


async def test_revoking_an_unknown_key_is_404(client: AsyncClient) -> None:
    assert (await client.post(f"/api/v1/admin/api-keys/{SOMEONE}/revoke")).status_code == 404


async def test_the_sample_key_is_registered_once_and_not_revived(
    app: FastAPI, session: AsyncSession
) -> None:
    service, secret = app.state.agent_keys, keys.new_key()
    await service.register_sample_key(secret, "sample")
    await service.revoke(keys.prefix_of(secret), "test")
    await service.register_sample_key(secret, "sample")
    found = await session.scalars(
        select(AgentApiKey).where(AgentApiKey.key_prefix == keys.prefix_of(secret))
    )
    assert [key.status for key in found] == ["revoked"]


async def test_a_revoked_sample_agent_explains_itself(
    app: FastAPI, client: AsyncClient, session: AsyncSession, settings: Settings
) -> None:
    prefix = keys.prefix_of(settings.sample_agent_api_key.get_secret_value())
    await app.state.agent_keys.revoke(prefix, "test")
    try:
        body = {"subject_ref": "a", "session_id": "b", "message": "I live in Pune."}
        response = await client.post("/api/v1/agent/chat", json=body)
    finally:
        await session.execute(
            update(AgentApiKey)
            .where(AgentApiKey.key_prefix == prefix)
            .values(status="active", revoked_at=None)
        )
        await session.commit()
    # Not 401, which would make the console think that the administrator was signed out.
    assert response.status_code == 502
    assert "revoked" in response.json()["detail"]


async def test_the_audit_log_names_the_agent(
    agent_client: AsyncClient, agent_key: str, session: AsyncSession, subject_ref: str
) -> None:
    saved = await agent_client.post(
        "/api/v1/events",
        json={"subject_ref": subject_ref, "category": "case_facts", "content": "A fact."},
    )
    query = {"subject_ref": subject_ref, "query": "private question"}
    assert (await agent_client.post("/api/v1/recall", json=query)).status_code == 200
    erase = {"subject_ref": subject_ref, "requested_by": "privacy desk"}
    erased = (await agent_client.post("/api/v1/erasure", json=erase)).json()

    actor = f"agent:test-agent ({keys.prefix_of(agent_key)})"
    subject_id = uuid.UUID(saved.json()["subject_id"])
    entries = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.subject_id == subject_id).order_by(AuditLog.id)
        )
    )
    assert [entry.action for entry in entries] == ["event.created", "memory.recalled"]
    assert entries[1].details == {"memories_returned": 1}
    erasure = await session.scalar(
        select(AuditLog).where(AuditLog.details["erasure_request_id"].astext == erased["id"])
    )
    assert {entry.actor for entry in [*entries, erasure]} == {actor}


# --- Signing in ---


async def test_signing_in_and_out(app: FastAPI, settings: Settings) -> None:
    async with connect(app) as browser:
        response = await sign_in(browser, settings)
        assert response.json()["username"] == settings.admin_username
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie
        assert "secure" not in cookie
        assert (await browser.get("/api/v1/subjects")).status_code == 200
        assert (await browser.delete("/api/v1/admin/session")).status_code == 204
        assert (await browser.get("/api/v1/subjects")).status_code == 401


async def test_the_cookie_is_secure_over_https(app: FastAPI, settings: Settings) -> None:
    async with connect(app) as browser:
        browser.base_url = "https://test"
        assert "secure" in (await sign_in(browser, settings)).headers["set-cookie"].lower()


async def test_wrong_credentials_give_one_answer(visitor: AsyncClient, settings: Settings) -> None:
    right_name = settings.admin_username
    right_password = settings.admin_password.get_secret_value()
    answers = set()
    for name, password in ((right_name, "wrong"), ("wrong", right_password), ("é", "ü")):
        body = {"username": name, "password": password}
        response = await visitor.post("/api/v1/admin/session", json=body)
        answers.add((response.status_code, response.text))
        assert "set-cookie" not in response.headers
    assert [status for status, _ in answers] == [401]


async def test_changed_expired_and_foreign_cookies_are_refused(
    app: FastAPI, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions = AdminSessions(settings)
    good = sessions.issue()
    encoded, signature = good.split(".")
    other_secret = settings.model_copy(update={"session_secret": settings.fingerprint_key})
    new_password = settings.model_copy(update={"admin_password": settings.postgres_password})
    bad = [
        "",
        "x",
        ".",
        encoded,
        f"{encoded}x.{signature}",
        f"{encoded}.{signature[:-1]}x",
        AdminSessions(other_secret).issue(),
        AdminSessions(new_password).issue(),
    ]
    for cookie in bad:
        assert sessions.read(cookie) is None, cookie
    assert sessions.read(good).username == settings.admin_username

    async with connect(app, cookies={COOKIE: bad[4]}) as browser:
        assert (await browser.get("/api/v1/subjects")).status_code == 401
    later = time.time() + sessions.max_age + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert sessions.read(good) is None


async def test_requests_from_other_websites_are_refused(client: AsyncClient) -> None:
    for origin in ("http://evil.example", "http://test:3000", "null"):
        response = await client.post("/api/v1/jobs/decay", headers={"Origin": origin})
        assert response.status_code == 403, origin
    same = await client.post("/api/v1/jobs/decay", headers={"Origin": "http://test"})
    assert same.status_code == 200


# --- The console's files ---


async def test_console_files_need_a_session(client: AsyncClient, visitor: AsyncClient) -> None:
    for file in STATIC.rglob("*.*"):
        name = file.relative_to(STATIC).as_posix()
        assert (await client.get(f"/console/{name}")).status_code == 200, name
        expected = 200 if name in PUBLIC else 401
        assert (await visitor.get(f"/console/{name}")).status_code == expected, name


async def test_a_visitor_sees_the_sign_in_form(visitor: AsyncClient) -> None:
    response = await visitor.get("/", follow_redirects=True)
    assert response.status_code == 401
    assert response.url.path == "/console/"
    assert 'id="sign-in"' in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]
