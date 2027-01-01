from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import create_engine
from app.embedding_model import EMBEDDING_DIM
from app.models import AuditLog, Embedding, Event, Subject


async def recall(client: AsyncClient, subject_ref: str, query: str, **fields) -> list[dict]:
    response = await client.post(
        "/api/v1/recall", json={"subject_ref": subject_ref, "query": query, **fields}
    )
    assert response.status_code == 200, response.text
    return response.json()["results"]


async def test_health_reports_every_part(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == body["database"] == "ok"
    assert body["schema_version"] == "0003"
    assert body["pgvector_version"]


async def test_health_is_503_when_the_database_is_down(app: FastAPI, settings) -> None:
    working_engine = app.state.engine
    unreachable = settings.model_copy(update={"postgres_port": 1})
    app.state.engine = create_engine(unreachable.sqlalchemy_url())
    try:
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
            response = await client.get("/health")
    finally:
        await app.state.engine.dispose()
        app.state.engine = working_engine
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


async def test_write_stores_event_embedding_and_audit_entry(
    remember, session: AsyncSession
) -> None:
    response = await remember("The quote is Rs 50,000.", metadata={"channel": "chat"})
    assert response.status_code == 201, response.text
    body = response.json()

    event = await session.get(Event, body["event_id"])
    assert event.content == "The quote is Rs 50,000."
    assert event.event_metadata == {"channel": "chat"}
    assert event.strength == 1.0
    assert event.is_consolidated is False
    assert event.expires_at - event.occurred_at == timedelta(days=1095)

    embedding = (
        await session.scalars(select(Embedding).where(Embedding.event_id == event.id))
    ).one()
    assert len(embedding.vector) == EMBEDDING_DIM
    assert embedding.subject_id == event.subject_id

    audit = (
        await session.scalars(select(AuditLog).where(AuditLog.subject_id == event.subject_id))
    ).one()
    assert audit.action == "event.created"
    assert "50,000" not in str(audit.details)


async def test_recall_ranks_by_meaning_and_explains_the_score(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    await remember("I live in Kochi.", category="contact_details")
    await remember("I prefer to speak in Hindi.", category="preferences")
    await remember("My laptop restarted during the chat.", category="conversation")

    response = await client.post(
        "/api/v1/recall",
        json={"subject_ref": subject_ref, "query": "Which language does the client speak?"},
    )
    body = response.json()
    assert body["results"][0]["content"] == "I prefer to speak in Hindi."
    combined = []
    for result in body["results"]:
        scores = result["scores"]
        assert all(0 <= value <= 1 for value in scores.values())
        assert scores["combined_score"] == pytest.approx(
            sum(body["weights"][part] * scores[part] for part in body["weights"])
        )
        combined.append(scores["combined_score"])
    assert combined == sorted(combined, reverse=True)


async def test_newer_and_more_important_memories_win_when_meaning_is_equal(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    long_ago = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    text = "The case is under review."
    # Different keys, so that no event replaces another.
    old = (await remember(text, occurred_at=long_ago, fact_key="a")).json()["event_id"]
    new = (await remember(text, fact_key="b")).json()["event_id"]
    critical = (await remember(text, importance=1.0, fact_key="c")).json()["event_id"]

    results = await recall(client, subject_ref, "case review")
    assert [result["event_id"] for result in results] == [critical, new, old]
    # case_facts has a 90-day half-life.
    assert results[2]["scores"]["recency"] == pytest.approx(0.5, abs=0.001)


async def test_recall_never_returns_another_persons_memories(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    await remember("My phone number is +91 00000 11111.", category="contact_details")
    await remember(
        "My phone number is +91 00000 22222.",
        category="contact_details",
        subject_ref=f"{subject_ref}-other",
    )
    results = await recall(client, subject_ref, "phone number", limit=50)
    assert [result["content"] for result in results] == ["My phone number is +91 00000 11111."]


async def test_recall_honours_category_filter_and_limit(
    client: AsyncClient, remember, subject_ref: str
) -> None:
    for city in ("Pune", "Jaipur", "Kochi"):
        await remember(f"I lived in {city}.", category="contact_details")
    await remember("I like Pune.", category="preferences")

    results = await recall(client, subject_ref, "Pune", categories=["contact_details"], limit=2)
    assert len(results) == 2
    assert {result["category"] for result in results} == {"contact_details"}


async def test_recall_hides_expired_memories(
    client: AsyncClient, remember, subject_ref: str, session: AsyncSession
) -> None:
    event_id = (await remember("The case is closed.")).json()["event_id"]
    await session.execute(
        update(Event)
        .where(Event.id == event_id)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await session.commit()
    assert await recall(client, subject_ref, "case closed") == []


async def test_recall_for_an_unknown_person_is_404(client: AsyncClient, subject_ref: str) -> None:
    response = await client.post(
        "/api/v1/recall", json={"subject_ref": subject_ref, "query": "anything"}
    )
    assert response.status_code == 404
    assert subject_ref not in response.text


@pytest.mark.parametrize(
    "fields",
    [
        {"content": "   "},
        {"content": "x" * 2001},
        {"content": "bad\x00text"},
        {"importance": 1.1},
        {"importance": -0.1},
        {"metadata": {"note": "bad\x00text"}},
        {"metadata": {"note": "x" * 9000}},
        {"occurred_at": "2020-01-01T00:00:00"},
        {"occurred_at": "2999-01-01T00:00:00Z"},
        {"occurred_at": "2001-01-01T00:00:00Z"},
        {"category": "unknown"},
        {"unexpected": "field"},
    ],
    ids=lambda fields: next(iter(fields)),
)
async def test_invalid_events_are_rejected_and_leave_nothing_behind(
    remember, subject_ref: str, session: AsyncSession, fields: dict
) -> None:
    response = await remember(**{"content": "A valid sentence.", **fields})
    assert response.status_code == 422, response.text
    stored = await session.scalar(
        select(func.count()).select_from(Subject).where(Subject.external_ref == subject_ref)
    )
    assert stored == 0


async def test_validation_errors_do_not_repeat_the_submitted_text(remember) -> None:
    response = await remember("private-detail " * 200)
    assert response.status_code == 422
    assert "private-detail" not in response.text


@pytest.mark.parametrize(
    "raw", ['{"note": NaN}', '{"note": "\\ud800"}'], ids=["not-a-number", "broken-unicode"]
)
async def test_unstorable_metadata_is_a_422_not_a_crash(
    client: AsyncClient, subject_ref: str, raw: str
) -> None:
    body = (
        f'{{"subject_ref": "{subject_ref}", "category": "case_facts", '
        f'"content": "A valid sentence.", "metadata": {raw}}}'
    )
    response = await client.post(
        "/api/v1/events", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
