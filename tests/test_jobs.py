import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Embedding,
    Event,
    MemorySummary,
    RetentionPolicy,
    SummarySourceLink,
)
from app.schemas.jobs import JobName

WEATHER = "The weather has been terrible here all week."
LAPTOP = "My laptop restarted in the middle of our last chat."


async def run_job(client: AsyncClient, job: str) -> dict[str, int]:
    response = await client.post(f"/api/v1/jobs/{job}")
    assert response.status_code == 200, response.text
    return response.json()["counts"]


@pytest.fixture
def chat(remember):
    """Save small talk from some days ago and return its event id."""

    async def send(content: str, days: float, **fields) -> uuid.UUID:
        occurred_at = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        response = await remember(
            content, **{"category": "conversation", "occurred_at": occurred_at, **fields}
        )
        assert response.status_code == 201, response.text
        return uuid.UUID(response.json()["event_id"])

    return send


async def audit_actions(session: AsyncSession, subject_id: uuid.UUID) -> list[AuditLog]:
    return [
        *await session.scalars(
            select(AuditLog).where(AuditLog.subject_id == subject_id).order_by(AuditLog.id)
        )
    ]


async def summaries_of(session: AsyncSession, event_id: uuid.UUID) -> list[MemorySummary]:
    return [
        *await session.scalars(
            select(MemorySummary)
            .join(SummarySourceLink, SummarySourceLink.summary_id == MemorySummary.id)
            .where(SummarySourceLink.event_id == event_id)
            .execution_options(populate_existing=True)
        )
    ]


async def expire_now(session: AsyncSession, event_id: uuid.UUID) -> None:
    await session.execute(
        update(Event)
        .where(Event.id == event_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await session.commit()


# --- Decay ---


@pytest.mark.parametrize(
    ("days", "importance", "expected"),
    [
        (3, 0.0, 1.0),  # inside the 7-day grace period
        (21, 0.0, 0.5),  # one 14-day half-life after it
        (35, 0.0, 0.25),
        (28, 0.5, 0.5),  # importance 0.5 stretches the half-life to 21 days
        (150, 0.0, 0.05),  # never below the minimum
        (150, 0.8, 1.0),  # protected
    ],
)
async def test_decay_formula(
    client: AsyncClient, chat, session: AsyncSession, days: int, importance: float, expected: float
) -> None:
    event_id = await chat(WEATHER, days, importance=importance)
    await run_job(client, "decay")
    strength = await session.scalar(select(Event.strength).where(Event.id == event_id))
    assert strength == pytest.approx(expected, abs=0.001)


async def test_decay_can_be_repeated_and_is_audited(
    client: AsyncClient, chat, session: AsyncSession, settings
) -> None:
    await chat(WEATHER, 40)
    assert (await run_job(client, "decay"))["strength_changed"] >= 1
    second = await run_job(client, "decay")
    assert second["strength_changed"] == 0

    entry = (
        await session.scalars(
            select(AuditLog)
            .where(AuditLog.action == "job.decay")
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
    ).one()
    assert entry.details == second
    assert (entry.actor, entry.trigger_type) == (f"admin:{settings.admin_username}", "manual")


async def test_faded_memories_rank_below_strong_ones(
    client: AsyncClient, chat, session: AsyncSession, subject_ref: str
) -> None:
    faded = await chat(WEATHER, 1)
    await chat(WEATHER, 1)
    await session.execute(update(Event).where(Event.id == faded).values(strength=0.05))
    await session.commit()
    body = {"subject_ref": subject_ref, "query": "weather"}
    results = (await client.post("/api/v1/recall", json=body)).json()["results"]
    assert results[1]["event_id"] == str(faded)
    assert results[1]["scores"]["strength"] == 0.05


# --- Consolidation ---


async def test_consolidation_links_a_summary_to_every_source(
    client: AsyncClient, chat, session: AsyncSession, subject_ref: str
) -> None:
    weather = [await chat(WEATHER, days, importance=days / 100) for days in (20, 30, 40)]
    laptop = await chat(LAPTOP, 25)
    recent = await chat(WEATHER, 2)
    important = await chat(WEATHER, 30, importance=0.9)
    await run_job(client, "consolidation")

    [summary] = await summaries_of(session, weather[0])
    linked = await session.scalars(
        select(SummarySourceLink.event_id).where(SummarySourceLink.summary_id == summary.id)
    )
    assert set(linked) == set(weather)
    assert summary.summary_text == WEATHER

    events = {
        event.id: event
        for event in await session.scalars(
            select(Event)
            .where(Event.id.in_([*weather, laptop, recent, important]))
            .execution_options(populate_existing=True)
        )
    }
    assert all(events[i].is_consolidated for i in weather)
    assert not any(events[i].is_consolidated for i in (laptop, recent, important))
    assert summary.importance == 0.4
    assert summary.expires_at == min(events[i].expires_at for i in weather)
    assert summary.occurred_at == max(events[i].occurred_at for i in weather)
    embeddings = await session.scalar(
        select(func.count()).select_from(Embedding).where(Embedding.summary_id == summary.id)
    )
    assert embeddings == 1

    # Recall returns the summary with its sources listed, not the sources again.
    body = {"subject_ref": subject_ref, "query": "weather", "limit": 50}
    results = (await client.post("/api/v1/recall", json=body)).json()["results"]
    returned = {result["event_id"] for result in results}
    [found] = [result for result in results if result["memory_type"] == "summary"]
    assert set(found["source_event_ids"]) == {str(i) for i in weather}
    assert returned == {None, str(laptop), str(recent), str(important)}


async def test_consolidation_can_be_repeated(
    client: AsyncClient, chat, session: AsyncSession
) -> None:
    first = await chat(WEATHER, 30)
    await chat(WEATHER, 31)
    await run_job(client, "consolidation")
    [before] = await summaries_of(session, first)
    assert (await run_job(client, "consolidation"))["summaries_created"] == 0
    [after] = await summaries_of(session, first)
    assert after.id == before.id


async def test_later_events_join_the_existing_summary(
    client: AsyncClient, chat, session: AsyncSession
) -> None:
    first = await chat(WEATHER, 30)
    await chat(WEATHER, 31)
    await run_job(client, "consolidation")
    third = await chat(WEATHER, 20)
    await run_job(client, "consolidation")

    [summary] = await summaries_of(session, first)
    assert [s.id for s in await summaries_of(session, third)] == [summary.id]
    links = await session.scalar(
        select(func.count())
        .select_from(SummarySourceLink)
        .where(SummarySourceLink.summary_id == summary.id)
    )
    assert links == 3


async def test_replacing_a_summarised_fact_removes_the_outdated_summary(
    client: AsyncClient, chat, remember, session: AsyncSession
) -> None:
    policy = "/api/v1/policies/preferences"
    await client.patch(policy, json={"auto_consolidate": True})
    try:
        old = await chat("Call me after 6 pm.", 30, category="preferences", fact_key="call_time")
        other = await chat("Please call me after 6 pm.", 30, category="preferences", fact_key="b")
        await run_job(client, "consolidation")
        assert await summaries_of(session, old)
        await remember("Call me before 10 am.", category="preferences", fact_key="call_time")
    finally:
        await client.patch(policy, json={"auto_consolidate": False})
    assert await summaries_of(session, old) == []
    session.expire_all()
    assert (await session.get(Event, other)).is_consolidated is False


# --- Retention expiry ---


async def test_expiry_deletes_the_event_and_embedding_and_records_it(
    client: AsyncClient, chat, session: AsyncSession
) -> None:
    expired, kept = await chat(WEATHER, 1), await chat(LAPTOP, 1)
    subject_id = (await session.get(Event, expired)).subject_id
    await expire_now(session, expired)
    counts = await run_job(client, "expiry")
    assert counts["events_deleted"] >= 1

    session.expire_all()
    assert await session.get(Event, expired) is None
    assert await session.get(Event, kept) is not None
    embedded = await session.scalars(
        select(Embedding.event_id).where(Embedding.subject_id == subject_id)
    )
    assert embedded.all() == [kept]

    [entry] = [e for e in await audit_actions(session, subject_id) if e.action == "event.expired"]
    assert entry.details["event_id"] == str(expired)
    assert entry.details["category"] == "conversation"
    assert WEATHER not in str(entry.details)


async def test_expiry_removes_dependent_summaries_and_frees_other_sources(
    client: AsyncClient, chat, session: AsyncSession
) -> None:
    expired, second, third = [await chat(WEATHER, days) for days in (30, 25, 20)]
    await run_job(client, "consolidation")
    [summary] = await summaries_of(session, expired)
    summary_id, subject_id = summary.id, summary.subject_id
    await expire_now(session, expired)
    await run_job(client, "expiry")

    session.expire_all()
    assert await session.get(MemorySummary, summary_id) is None
    assert (await session.get(Event, second)).is_consolidated is False
    actions = [entry.action for entry in await audit_actions(session, subject_id)]
    assert "summary.deleted" in actions
    assert "event.expired" in actions

    # The next consolidation summarises only what is left.
    await run_job(client, "consolidation")
    [rebuilt] = await summaries_of(session, second)
    linked = await session.scalars(
        select(SummarySourceLink.event_id).where(SummarySourceLink.summary_id == rebuilt.id)
    )
    assert set(linked) == {second, third}


async def test_scheduled_expiry_is_recorded_as_automatic(
    app: FastAPI, chat, session: AsyncSession
) -> None:
    event_id = await chat(WEATHER, 1)
    subject_id = (await session.get(Event, event_id)).subject_id
    await expire_now(session, event_id)
    await app.state.job_runner.run(JobName.EXPIRY, actor="scheduler", trigger_type="automatic")
    entry = (await audit_actions(session, subject_id))[-1]
    assert (entry.action, entry.trigger_type) == ("event.expired", "automatic")


async def test_auto_delete_off_hides_but_keeps_expired_events(
    client: AsyncClient, chat, session: AsyncSession, subject_ref: str
) -> None:
    event_id = await chat(WEATHER, 1)
    await expire_now(session, event_id)
    policy = "/api/v1/policies/conversation"
    await client.patch(policy, json={"auto_delete": False})
    try:
        assert (await run_job(client, "expiry"))["expired_but_kept"] >= 1
    finally:
        await client.patch(policy, json={"auto_delete": True})
    session.expire_all()
    assert await session.get(Event, event_id) is not None
    body = {"subject_ref": subject_ref, "query": "weather"}
    assert (await client.post("/api/v1/recall", json=body)).json()["results"] == []


# --- Running jobs ---


async def test_a_second_job_is_refused_while_one_is_running(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.job_runner._exclusive():
        response = await client.post("/api/v1/jobs/decay")
    assert response.status_code == 409
    assert (await client.post("/api/v1/jobs/decay")).status_code == 200


async def test_unknown_job_is_rejected(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/jobs/everything")).status_code == 422


async def test_all_policies_still_have_their_defaults(session: AsyncSession) -> None:
    """Guards the tests above, which change policies and must restore them."""
    flags = await session.execute(
        select(
            RetentionPolicy.category,
            RetentionPolicy.auto_delete,
            RetentionPolicy.auto_consolidate,
            RetentionPolicy.replace_outdated,
        ).order_by(RetentionPolicy.category)
    )
    assert [tuple(row) for row in flags] == [
        ("case_facts", True, False, True),
        ("contact_details", True, False, True),
        ("conversation", True, True, False),
        ("preferences", True, False, True),
    ]
