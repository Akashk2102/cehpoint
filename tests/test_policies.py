from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event, MemorySummary

URL = "/api/v1/policies/conversation"


@pytest.fixture
async def restore_policy(client: AsyncClient) -> AsyncIterator[None]:
    yield
    await client.patch(URL, json={"ttl_days": 180, "half_life_days": 14})


async def test_list_and_inspect(client: AsyncClient) -> None:
    policies = (await client.get("/api/v1/policies")).json()
    assert [policy["category"] for policy in policies] == [
        "case_facts",
        "contact_details",
        "conversation",
        "preferences",
    ]
    assert (await client.get(URL)).json() == policies[2]


async def test_unknown_category_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/policies/unknown")).status_code == 404
    response = await client.patch("/api/v1/policies/unknown", json={"ttl_days": 5})
    assert response.status_code == 404


async def test_update_changes_only_what_was_sent_and_is_audited(
    client: AsyncClient, session: AsyncSession, restore_policy: None
) -> None:
    before = (await client.get(URL)).json()
    after = (await client.patch(URL, json={"half_life_days": 21.5})).json()
    assert after["updated_at"] > before["updated_at"]
    assert after == {**before, "half_life_days": 21.5, "updated_at": after["updated_at"]}
    entry = (
        await session.scalars(
            select(AuditLog)
            .where(AuditLog.action == "policy.updated")
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
    ).one()
    assert entry.details == {
        "category": "conversation",
        "before": {"half_life_days": 14.0},
        "after": {"half_life_days": 21.5},
    }


async def test_a_new_limit_applies_to_stored_events_and_summaries(
    client: AsyncClient, remember, session: AsyncSession, restore_policy: None
) -> None:
    for days in (40, 30):
        occurred_at = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        body = await remember("Nice weather.", category="conversation", occurred_at=occurred_at)
    subject_id = body.json()["subject_id"]
    await client.post("/api/v1/jobs/consolidation")

    await client.patch(URL, json={"ttl_days": 60})
    events = (await session.scalars(select(Event).where(Event.subject_id == subject_id))).all()
    assert {event.expires_at - event.occurred_at for event in events} == {timedelta(days=60)}
    summary = (
        await session.scalars(select(MemorySummary).where(MemorySummary.subject_id == subject_id))
    ).one()
    assert summary.expires_at == min(event.expires_at for event in events)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"ttl_days": 0},
        {"ttl_days": 40_000},
        {"ttl_days": 1.5},
        {"ttl_days": None},
        {"half_life_days": 0},
        {"half_life_days": -1},
        {"auto_delete": None},
        {"category": "renamed"},
    ],
    ids=str,
)
async def test_invalid_changes_are_rejected(client: AsyncClient, changes: dict) -> None:
    before = (await client.get(URL)).json()
    assert (await client.patch(URL, json=changes)).status_code == 422
    assert (await client.get(URL)).json() == before
