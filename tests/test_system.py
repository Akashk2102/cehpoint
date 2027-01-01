"""Job history and the health page."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import create_engine, create_session_factory
from app.main import create_app
from app.models import JobRun
from app.schemas.jobs import JobName
from tests.conftest import connect


async def latest(client: AsyncClient) -> dict:
    return (await client.get("/api/v1/jobs/runs", params={"limit": 1})).json()[0]


async def test_a_finished_job_is_kept_with_its_counts(client: AsyncClient) -> None:
    report = (await client.post("/api/v1/jobs/expiry")).json()
    run = await latest(client)
    assert (run["job_name"], run["status"], run["error"]) == ("expiry", "completed", None)
    assert (run["counts"], run["duration_ms"]) == (report["counts"], report["duration_ms"])
    assert run["trigger_type"] == "manual" and run["actor"].startswith("admin:")
    assert run["started_at"] <= run["finished_at"]


async def test_a_failed_job_is_kept_without_the_error_text(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_) -> None:
        raise RuntimeError("private text")

    runner = app.state.job_runner
    monkeypatch.setattr(runner, "_decay", fail)
    with pytest.raises(RuntimeError):
        await runner.run(JobName.DECAY, actor="scheduler", trigger_type="automatic")
    run = await latest(client)
    assert (run["status"], run["error"], run["counts"]) == ("failed", "RuntimeError", {})
    assert run["finished_at"] and run["duration_ms"] is not None
    monkeypatch.undo()
    # The lock was released, so the next run works.
    assert (await client.post("/api/v1/jobs/decay")).status_code == 200


async def test_a_run_that_was_cut_off_is_closed_by_the_next(
    client: AsyncClient, session: AsyncSession
) -> None:
    cut_off = JobRun(id=uuid.uuid4(), job_name="decay", trigger_type="automatic", actor="scheduler")
    session.add(cut_off)
    await session.commit()
    await client.post("/api/v1/jobs/decay")
    await session.refresh(cut_off)
    assert (cut_off.status, cut_off.error) == ("failed", "Interrupted")
    assert cut_off.finished_at is not None


async def test_a_refused_job_leaves_no_run(app: FastAPI, client: AsyncClient) -> None:
    await client.post("/api/v1/jobs/decay")
    before = await latest(client)
    async with app.state.job_runner._exclusive():
        assert (await client.post("/api/v1/jobs/decay")).status_code == 409
    assert await latest(client) == before


async def test_health_page_shows_every_part(client: AsyncClient, remember) -> None:
    await remember("A fact.")
    await client.post("/api/v1/jobs/decay")
    state = (await client.get("/api/v1/system")).json()
    assert state["database"] == {
        "status": "ok",
        "pgvector_version": state["database"]["pgvector_version"],
        "schema_version": "0003",
        "expected_schema_version": "0003",
        "schema_up_to_date": True,
    }
    assert state["database"]["pgvector_version"]
    assert state["embedding"]["ready"] is True
    assert state["stored"]["people"] >= 1 and state["stored"]["events"] >= 1
    assert state["api_keys"]["active"] >= 1
    assert state["recent_jobs"][0]["job_name"] == "decay"


async def test_active_key_count_follows_the_keys(client: AsyncClient) -> None:
    async def active() -> int:
        return (await client.get("/api/v1/system")).json()["api_keys"]["active"]

    before = await active()
    created = await client.post("/api/v1/admin/api-keys", json={"agent_name": "counted"})
    assert await active() == before + 1
    await client.post(f"/api/v1/admin/api-keys/{created.json()['id']}/revoke")
    assert await active() == before


@pytest.mark.parametrize(
    ("hours_ago", "expected"), [(None, "not_seen"), (1, "on_time"), (30, "late")]
)
async def test_scheduler_state(
    client: AsyncClient, session: AsyncSession, hours_ago: int | None, expected: str
) -> None:
    await session.execute(delete(JobRun).where(JobRun.trigger_type == "automatic"))
    if hours_ago is not None:
        ran_at = datetime.now(UTC) - timedelta(hours=hours_ago)
        session.add(
            JobRun(
                job_name="expiry",
                trigger_type="automatic",
                actor="scheduler",
                status="completed",
                started_at=ran_at,
                finished_at=ran_at,
            )
        )
    await session.commit()
    assert (await client.get("/api/v1/system")).json()["scheduler"]["state"] == expected
    assert await session.scalar(select(JobRun.id).limit(1)) or hours_ago is None


async def test_health_page_works_without_the_database(
    app: FastAPI, client: AsyncClient, settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine(settings.model_copy(update={"postgres_port": 1}).sqlalchemy_url())
    monkeypatch.setattr(app.state.system_service, "_sessions", create_session_factory(engine))
    response = await client.get("/api/v1/system")
    await engine.dispose()
    assert response.status_code == 503
    state = response.json()
    assert state["database"]["status"] == "unavailable"
    assert state["embedding"]["ready"] is True
    assert (state["stored"], state["scheduler"], state["recent_jobs"]) == (None, None, [])


async def test_an_unreachable_database_gives_a_clear_answer(settings: Settings) -> None:
    app = create_app(settings)
    body = {"subject_ref": "anyone", "query": "private question"}
    async with app.router.lifespan_context(app):
        working = app.state.engine
        broken = create_engine(settings.model_copy(update={"postgres_port": 1}).sqlalchemy_url())
        app.state.sessions.configure(bind=broken)
        key = {"x-api-key": settings.sample_agent_api_key.get_secret_value()}
        async with connect(app, headers=key) as agent:
            response = await agent.post("/api/v1/recall", json=body)
        app.state.sessions.configure(bind=working)
        await broken.dispose()
    assert response.status_code == 503
    assert "database cannot be reached" in response.json()["detail"]
