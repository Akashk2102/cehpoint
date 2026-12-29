"""Newer facts take over from older ones, and nothing disappears without a trace."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event
from app.schemas.memory import ScoreWeights
from app.services.ranking import Candidate, rank
from app.services.replacement import looks_like_update

ENGLISH = "I prefer to speak in English."
HINDI = "From now on, please speak to me in Hindi instead of English."
QUESTION = "Which language does the client prefer to speak?"


def days_ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


@pytest.fixture
def recall(client: AsyncClient, subject_ref: str):
    async def send(query: str, **fields) -> list[dict]:
        body = {"subject_ref": subject_ref, "query": query, "limit": 50, **fields}
        response = await client.post("/api/v1/recall", json=body)
        assert response.status_code == 200, response.text
        return response.json()["results"]

    return send


async def test_language_switch_outranks_the_old_preference(remember, recall) -> None:
    old = (await remember(ENGLISH, category="preferences", occurred_at=days_ago(60))).json()
    new = (await remember(HINDI, category="preferences", occurred_at=days_ago(50))).json()
    assert new["superseded_event_ids"] == [old["event_id"]]

    first, second = await recall(QUESTION)
    assert first["content"] == HINDI
    assert first["superseded"] is False
    # The old wording is closer to the question, so its match is credited to the new fact.
    assert first["matched_through_event_id"] == old["event_id"]
    assert first["scores"]["meaning"] == second["scores"]["meaning"]

    assert second["content"] == ENGLISH
    assert second["superseded"] is True
    assert second["superseded_by_event_id"] == new["event_id"]
    assert second["superseded_reason"] == "similar_text"

    assert [m["content"] for m in await recall(QUESTION, include_superseded=False)] == [HINDI]


async def test_replacement_is_audited(remember, session: AsyncSession) -> None:
    old = (await remember(ENGLISH, category="preferences")).json()
    new = (await remember(HINDI, category="preferences")).json()
    entry = (
        await session.scalars(
            select(AuditLog).where(
                AuditLog.subject_id == old["subject_id"], AuditLog.action == "event.superseded"
            )
        )
    ).one()
    assert entry.trigger_type == "automatic"
    assert entry.details["event_id"] == old["event_id"]
    assert entry.details["superseded_by_event_id"] == new["event_id"]
    assert entry.details["reason"] == "similar_text"


async def test_a_fact_key_works_whatever_the_wording(remember, recall) -> None:
    fields = {"category": "contact_details", "fact_key": "city"}
    await remember("Based in Pune.", occurred_at=days_ago(9), **fields)
    await remember("We shifted to Jaipur last month.", occurred_at=days_ago(1), **fields)
    current, old = await recall("Which city does the client live in?")
    assert "Jaipur" in current["content"]
    assert old["superseded_reason"] == "fact_key"


async def test_different_fact_keys_are_never_merged(remember) -> None:
    text = "The phone number is +91 00000 1111{}."
    await remember(text.format(1), category="contact_details", fact_key="phone")
    second = await remember(text.format(2), category="contact_details", fact_key="daughter_phone")
    # A guess from the wording must not touch facts that have been named.
    third = await remember(text.format(3), category="contact_details")
    assert second.json()["superseded_event_ids"] == []
    assert third.json()["superseded_event_ids"] == []


async def test_every_old_version_points_at_the_newest(remember, session: AsyncSession) -> None:
    ids = [
        (await remember(f"Stage {n}", fact_key="status", occurred_at=days_ago(9 - n))).json()[
            "event_id"
        ]
        for n in range(3)
    ]
    versions = await session.scalars(select(Event).where(Event.id.in_(ids)))
    rows = {event.id: event.superseded_by_id for event in versions}
    newest = uuid.UUID(ids[2])
    assert rows == {uuid.UUID(ids[0]): newest, uuid.UUID(ids[1]): newest, newest: None}


async def test_an_old_fact_added_late_does_not_replace_a_newer_one(remember, recall) -> None:
    new = (await remember("Stage 2", fact_key="status", occurred_at=days_ago(1))).json()
    late = (await remember("Stage 1", fact_key="status", occurred_at=days_ago(30))).json()
    assert late["superseded_event_ids"] == []
    assert late["superseded_by_event_id"] == new["event_id"]
    assert [m["content"] for m in await recall("stage")] == ["Stage 2", "Stage 1"]


async def test_simultaneous_updates_leave_one_current_version(
    remember, session: AsyncSession
) -> None:
    responses = await asyncio.gather(*(remember(f"Stage {n}", fact_key="status") for n in range(6)))
    subject_id = responses[0].json()["subject_id"]
    current = await session.scalars(
        select(Event).where(Event.subject_id == subject_id, Event.superseded_at.is_(None))
    )
    assert len(current.all()) == 1


async def test_small_talk_is_not_replaced(remember) -> None:
    await remember("The new office is nice.", category="conversation")
    again = await remember("The new office is nice.", category="conversation")
    assert again.json()["superseded_event_ids"] == []


async def test_deleting_the_newest_version_keeps_the_mark_on_the_old_one(
    remember, session: AsyncSession
) -> None:
    old = (await remember("Stage 1", fact_key="status")).json()["event_id"]
    new = (await remember("Stage 2", fact_key="status")).json()["event_id"]
    await session.execute(delete(Event).where(Event.id == new))
    await session.commit()
    event = await session.get(Event, old)
    assert event.superseded_by_id is None
    assert event.superseded_at is not None


@pytest.mark.parametrize("fact_key", ["", "Has Spaces", "UPPER", "x" * 101])
async def test_malformed_fact_keys_are_rejected(remember, fact_key: str) -> None:
    assert (await remember("A fact.", fact_key=fact_key)).status_code == 422


@pytest.mark.parametrize(
    ("newer", "similarity", "expected"),
    [
        ("My number is 2.", 0.85, True),
        ("My number is 2.", 0.75, False),
        ("My number has changed to 2.", 0.55, True),
        ("My number has changed to 2.", 0.45, False),
        # "renewed" contains "new" but is another word.
        ("I renewed it.", 0.55, False),
    ],
)
def test_wording_guess(newer: str, similarity: float, expected: bool) -> None:
    assert looks_like_update(newer, similarity) is expected


def test_a_replaced_fact_never_ranks_above_its_replacement() -> None:
    now = datetime.now(UTC)
    new = Event(id=uuid.uuid4(), importance=0.0, strength=0.05, occurred_at=now)
    old = Event(
        id=uuid.uuid4(),
        importance=1.0,
        strength=1.0,
        occurred_at=now,
        superseded_by_id=new.id,
        superseded_at=now,
    )
    weights = ScoreWeights(meaning=0, recency=0, importance=0.5, strength=0.5)
    ranked = rank([Candidate(old, 30, 0.9), Candidate(new, 30, 0.1)], weights, now)
    assert [candidate.item.id for candidate in ranked] == [new.id, old.id]
