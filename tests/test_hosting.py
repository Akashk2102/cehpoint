"""Running on a hosting platform: behind an HTTPS proxy, in one container, with DATABASE_URL."""

import asyncio
import json
import os
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from agent_memory import AsyncMemoryClient
from fastapi import FastAPI, Request
from sqlalchemy import delete, func, select

from app.core.config import Settings
from app.main import create_app
from app.models import JobRun, Subject
from scripts import serve
from scripts.generate_synthetic_data import generate
from scripts.temporary_database import ROOT
from tests.conftest import connect, sign_in

HOST = "memory.example.com"
FROM_PROXY = {"host": HOST, "x-forwarded-proto": "https", "x-forwarded-for": "203.0.113.7"}


@pytest.fixture(scope="module")
async def hosted(settings: Settings) -> AsyncIterator[FastAPI]:
    """The service as a platform starts it: one DATABASE_URL, and one proxy in front."""
    password = settings.postgres_password.get_secret_value()
    address = (
        f"{settings.postgres_user}:{password}@{settings.postgres_host}:{settings.postgres_port}"
    )
    values = {name: getattr(settings, name) for name in Settings.model_fields}
    for name in values.keys() - {"database_url"}:
        if name.startswith("postgres_"):
            values.pop(name)
    values |= {
        "database_url": f"postgres://{address}/{settings.postgres_db}",
        "trusted_proxies": 1,
        "sample_agent_api_key": "",
    }
    app = create_app(Settings(_env_file=None, **values))
    async with app.router.lifespan_context(app):
        yield app


async def test_the_whole_journey_behind_an_https_proxy(
    hosted: FastAPI, settings: Settings, subject_ref: str
) -> None:
    async with connect(hosted, headers={**FROM_PROXY, "origin": f"https://{HOST}"}) as browser:
        signed_in = await sign_in(browser, settings)
        assert signed_in.status_code == 200
        cookie = signed_in.headers["set-cookie"]
        assert "; secure" in cookie.lower() and "httponly" in cookie.lower()
        assert "max-age" in signed_in.headers["strict-transport-security"]
        # The test connection is plain HTTP, so the secure cookie has to be passed on by hand.
        browser.headers["cookie"] = cookie.split(";")[0]
        assert (await browser.get("/console/")).status_code == 200
        redirect = await browser.get("/console")
        assert redirect.headers["location"] == f"https://{HOST}/console/"
        body = {"agent_name": "hosted-bot"}
        key = (await browser.post("/api/v1/admin/api-keys", json=body)).json()["api_key"]
        chat = {"subject_ref": subject_ref, "session_id": "1", "message": "I live in Pune."}
        assert (await browser.post("/api/v1/agent/chat", json=chat)).status_code == 200

        foreign = {"origin": "https://evil.example"}
        refused = await browser.post("/api/v1/jobs/decay", headers=foreign)
        assert refused.status_code == 403

    sdk = AsyncMemoryClient(f"https://{HOST}", api_key=key, transport=httpx.ASGITransport(hosted))
    async with sdk:
        await sdk.remember(subject_ref, "I prefer Hindi.", category="preferences")
        assert len((await sdk.recall(subject_ref, "language")).results) == 2
        erasure = await sdk.erase_subject(subject_ref, requested_by="privacy desk")
        assert erasure.certificate.events_deleted == 2
        assert erasure.certificate.verify()


async def see(settings: Settings, trusted: int, headers: dict[str, str]) -> tuple[str, str, str]:
    """The scheme, address and host the service believes a visitor has."""

    async def answer(request: Request) -> tuple[str, str, str]:
        return request.url.scheme, request.client.host, request.headers["host"]

    app = create_app(settings.model_copy(update={"trusted_proxies": trusted}))
    app.add_api_route("/seen", answer)
    async with connect(app) as visitor:
        return tuple((await visitor.get("/seen", headers=headers)).json())


async def test_proxy_headers_are_ignored_unless_trusted(settings: Settings) -> None:
    assert await see(settings, 0, {**FROM_PROXY, "host": "test"}) == ("http", "127.0.0.1", "test")


async def test_a_visitor_cannot_choose_their_own_address(settings: Settings) -> None:
    made_up = {"x-forwarded-for": "198.51.100.1, 203.0.113.7", "x-forwarded-proto": "https"}
    assert (await see(settings, 1, made_up))[:2] == ("https", "203.0.113.7")
    chain = {"x-forwarded-for": "198.51.100.1, 203.0.113.7, 10.0.0.1"}
    assert (await see(settings, 2, chain))[1] == "203.0.113.7"
    assert (await see(settings, 1, {"x-forwarded-for": "not an address"}))[1] == "127.0.0.1"


async def test_the_public_name_is_used_when_the_proxy_changes_the_host(settings: Settings) -> None:
    headers = {"host": "10.0.0.5:8000", "x-forwarded-host": HOST}
    assert (await see(settings, 1, headers))[2] == HOST
    assert (await see(settings, 0, headers))[2] == "10.0.0.5:8000"


async def test_samples_are_loaded_once_and_then_the_jobs_run(
    settings: Settings, session, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    person = {**generate()["subjects"][0], "subject_ref": "hosted-sample"}
    dataset = tmp_path / "samples.json"
    dataset.write_text(json.dumps({"subjects": [person]}), encoding="utf-8")
    monkeypatch.setattr(serve, "DEFAULT_OUTPUT", dataset)
    hosted = settings.model_copy(update={"single_service": True, "load_sample_data": True})
    find = select(func.count()).select_from(Subject).where(Subject.external_ref == "hosted-sample")
    jobs = select(func.count()).select_from(JobRun).where(JobRun.trigger_type == "automatic")

    async def start_and_stop() -> None:
        before = await session.scalar(jobs)
        app = create_app(hosted, background=lambda app: serve.work_in_background(app, hosted))
        async with app.router.lifespan_context(app):
            async with asyncio.timeout(30):
                while await session.scalar(jobs) < before + 3:
                    await session.rollback()
                    await asyncio.sleep(0.05)
        await session.rollback()

    await start_and_stop()
    assert await session.scalar(find) == 1
    # Once erased, a sample person must not come back when the platform restarts the service.
    await session.execute(delete(Subject).where(Subject.external_ref == "hosted-sample"))
    await session.commit()
    await start_and_stop()
    assert await session.scalar(find) == 0


async def test_an_old_pgvector_is_refused(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def old(_: Settings) -> str:
        return "0.7.4"

    monkeypatch.setattr(serve.command, "upgrade", lambda *_: None)
    monkeypatch.setattr(serve, "pgvector_version", old)
    with pytest.raises(SystemExit, match="needs 0.8 or newer"):
        await asyncio.to_thread(serve.prepare_database, settings)


async def test_the_server_waits_for_the_database(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = []

    def upgrade(*_) -> None:
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionRefusedError

    monkeypatch.setattr(serve.command, "upgrade", upgrade)
    monkeypatch.setattr(serve.time, "sleep", lambda _: None)
    await asyncio.to_thread(serve.prepare_database, settings)
    assert len(attempts) == 3


# --- The commands, started as real processes the way the containers start them ---


@asynccontextmanager
async def process(settings: Settings, *command: str, **extra: str) -> AsyncIterator[None]:
    environment = os.environ | {
        "DATABASE_URL": "",
        "POSTGRES_HOST": settings.postgres_host,
        "POSTGRES_PORT": str(settings.postgres_port),
        "POSTGRES_USER": settings.postgres_user,
        "POSTGRES_PASSWORD": settings.postgres_password.get_secret_value(),
        "POSTGRES_DB": settings.postgres_db,
        **extra,
    }
    running = await asyncio.create_subprocess_exec(
        sys.executable, "-m", *command, cwd=ROOT, env=environment
    )
    try:
        yield
        assert running.returncode is None, "The command stopped by itself"
    finally:
        if running.returncode is None:
            running.kill()
        await running.wait()


async def test_the_scheduler_command_runs_every_job_and_stays_up(
    settings: Settings, session
) -> None:
    done = select(func.count()).where(JobRun.actor == "scheduler", JobRun.status == "completed")
    before = await session.scalar(done)
    async with process(settings, "scripts.run_jobs", "all", "--scheduled"):
        async with asyncio.timeout(60):
            while await session.scalar(done) < before + 3:
                await session.rollback()
                await asyncio.sleep(0.2)
        await asyncio.sleep(0.5)


async def test_the_serve_command_listens_on_port(settings: Settings) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    async with process(
        settings, "scripts.serve", HOST="127.0.0.1", PORT=port, SINGLE_SERVICE="true"
    ):
        async with asyncio.timeout(60), httpx.AsyncClient() as visitor:
            while True:
                try:
                    answer = await visitor.get(f"http://127.0.0.1:{port}/health")
                    break
                except httpx.TransportError:
                    await asyncio.sleep(0.2)
    assert answer.json()["status"] == "ok"
