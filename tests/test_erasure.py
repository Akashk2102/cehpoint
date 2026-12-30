"""Right to erasure: nothing about the person is left, and nobody else is affected."""

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from asyncpg.exceptions import DeadlockDetectedError
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.embedding_model import EMBEDDING_DIM
from app.models import (
    AuditLog,
    DeletionCertificate,
    Embedding,
    ErasureRequest,
    Event,
    MemorySummary,
    Subject,
    SummarySourceLink,
)
from app.services import erasure as erasure_module

OWNED = (Event, Embedding, MemorySummary, SummarySourceLink)


class Person:
    """Someone with facts, a replaced fact, and overlapping summaries."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client
        # A word that appears in everything stored about this person, and nowhere else.
        self.secret = f"secret{uuid.uuid4().hex[:12]}"
        self.ref = f"ref-{self.secret}"
        self.id: uuid.UUID

    async def remember(self, content: str, **fields) -> uuid.UUID:
        response = await self.client.post(
            "/api/v1/events",
            json={
                "subject_ref": self.ref,
                "subject_name": f"Name {self.secret}",
                "category": "contact_details",
                "content": f"{content} {self.secret}",
                "metadata": {"note": self.secret},
                "session_id": f"session-{self.secret}",
                **fields,
            },
        )
        assert response.status_code == 201, response.text
        self.id = uuid.UUID(response.json()["subject_id"])
        return uuid.UUID(response.json()["event_id"])

    async def fill(self, session: AsyncSession) -> None:
        old = datetime.now(UTC) - timedelta(days=20)
        await self.remember("My phone is +91 00000 11111", fact_key="phone")
        await self.remember("My phone is now +91 00000 22222", fact_key="phone")
        talk = [
            await self.remember(line, category="conversation", occurred_at=old.isoformat())
            for line in ("The weather is bad", "The weather is very bad", "My laptop restarted")
        ]
        # Summaries that share events form a chain: A-B, B-C. No single event reaches both.
        for number, sources in enumerate((talk[:2], talk[1:])):
            summary = MemorySummary(
                subject_id=self.id,
                category="conversation",
                summary_text=f"Summary {number} {self.secret}",
                importance=0.2,
            )
            session.add(summary)
            await session.flush()
            session.add_all(
                [
                    Embedding(
                        subject_id=self.id,
                        summary_id=summary.id,
                        model_name="test",
                        vector=[0.1] * EMBEDDING_DIM,
                    ),
                    *(
                        SummarySourceLink(
                            summary_id=summary.id, event_id=event_id, subject_id=self.id
                        )
                        for event_id in sources
                    ),
                ]
            )
        await session.commit()

    async def erase(self, **fields):
        body = {"subject_ref": self.ref, "requested_by": "privacy desk", **fields}
        return await self.client.post("/api/v1/erasure", json=body)

    async def recall(self):
        return await self.client.post(
            "/api/v1/recall", json={"subject_ref": self.ref, "query": "What is the phone number?"}
        )


@pytest.fixture
async def person(client: AsyncClient, session: AsyncSession) -> Person:
    person = Person(client)
    await person.fill(session)
    return person


@pytest.fixture
async def neighbour(client: AsyncClient, session: AsyncSession) -> Person:
    neighbour = Person(client)
    await neighbour.fill(session)
    return neighbour


async def owned_rows(session: AsyncSession, subject_id: uuid.UUID) -> dict[str, list[str]]:
    """Every stored row of one person, as text."""
    return {
        table: list(
            await session.scalars(
                text(f"SELECT t::text FROM {table} t WHERE subject_id = :id ORDER BY 1"),
                {"id": subject_id},
            )
        )
        for table in (*(model.__tablename__ for model in OWNED), "audit_logs")
    }


async def tables_mentioning(session: AsyncSession, word: str) -> set[str]:
    """Search every column of every table, so a table added later is covered too."""
    tables = await session.scalars(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    )
    return {
        table
        for table in tables.all()
        if await session.scalar(
            text(f'SELECT count(*) FROM "{table}" t WHERE t::text ILIKE :word'),
            {"word": f"%{word}%"},
        )
    }


async def test_nothing_about_the_person_is_left_anywhere(
    person: Person, session: AsyncSession
) -> None:
    # Proves that the search finds the person while they are still stored.
    assert await tables_mentioning(session, person.secret) == {
        "subjects",
        "events",
        "memory_summaries",
    }
    await session.commit()

    response = await person.erase()
    assert response.status_code == 201, response.text

    assert await tables_mentioning(session, person.secret) == set()
    for model in OWNED:
        left = await session.scalar(
            select(func.count()).select_from(model).where(model.subject_id == person.id)
        )
        assert left == 0, model.__tablename__
    assert await session.get(Subject, person.id) is None


async def test_recall_finds_nothing_after_erasure(person: Person) -> None:
    before = await person.recall()
    assert before.json()["results"]
    await person.erase()
    after = await person.recall()
    assert after.status_code == 404
    assert person.secret not in after.text


async def test_certificate_has_exact_counts(person: Person, session: AsyncSession) -> None:
    body = (await person.erase(reason="consent_withdrawn")).json()
    certificate = body["certificate"]
    # 5 events with one embedding each, and 2 summaries with one each.
    assert (
        certificate["events_deleted"],
        certificate["embeddings_deleted"],
        certificate["summaries_deleted"],
    ) == (5, 7, 2)
    assert body["status"] == "completed"
    assert body["reason"] == "consent_withdrawn"

    request = await session.get(ErasureRequest, uuid.UUID(body["id"]))
    assert request.subject_id is None
    assert request.completed_at >= request.requested_at
    assert request.subject_fingerprint == certificate["subject_fingerprint"]


async def test_other_people_are_untouched(
    person: Person, neighbour: Person, session: AsyncSession
) -> None:
    before = await owned_rows(session, neighbour.id)
    assert all(before.values())
    await session.commit()

    await person.erase()

    assert await owned_rows(session, neighbour.id) == before
    assert (await neighbour.recall()).json()["results"]


async def test_summaries_made_by_the_real_job_are_erased(
    client: AsyncClient, session: AsyncSession
) -> None:
    person = Person(client)
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    for line in ("The weather is terrible", "The weather is so terrible", "Terrible weather"):
        await person.remember(line, category="conversation", occurred_at=old)
    assert (await client.post("/api/v1/jobs/consolidation")).status_code == 200
    stored = await session.scalar(
        select(func.count()).select_from(MemorySummary).where(MemorySummary.subject_id == person.id)
    )
    assert stored == 1
    await session.commit()

    certificate = (await person.erase()).json()["certificate"]
    assert (certificate["events_deleted"], certificate["summaries_deleted"]) == (3, 1)
    assert await tables_mentioning(session, person.secret) == set()


async def test_audit_entry_is_anonymous_and_older_entries_survive(
    person: Person, session: AsyncSession
) -> None:
    older = select(func.count()).select_from(AuditLog).where(AuditLog.subject_id == person.id)
    before = await session.scalar(older)
    assert before > 0

    body = (await person.erase()).json()

    entry = (
        await session.scalars(
            select(AuditLog).where(AuditLog.details["erasure_request_id"].astext == body["id"])
        )
    ).one()
    assert (entry.action, entry.trigger_type) == ("subject.erased", "erasure")
    assert entry.subject_id is None
    assert str(person.id) not in json.dumps(entry.details)
    assert entry.details["source_links_deleted"] == 4
    assert await session.scalar(older) == before


async def test_certificate_hash_can_be_checked_by_anyone(
    client: AsyncClient, person: Person
) -> None:
    created = (await person.erase()).json()
    fetched = (await client.get(f"/api/v1/erasure/{created['id']}")).json()
    assert fetched == created

    certificate = fetched["certificate"]
    assert certificate.pop("hash_matches") is True
    expected = certificate.pop("content_hash")
    canonical = json.dumps(certificate, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(canonical.encode()).hexdigest() == expected


async def test_a_changed_certificate_is_noticed(
    client: AsyncClient, person: Person, session: AsyncSession
) -> None:
    created = (await person.erase()).json()
    stored = await session.get(DeletionCertificate, uuid.UUID(created["certificate"]["id"]))
    stored.events_deleted += 1
    await session.commit()
    fetched = (await client.get(f"/api/v1/erasure/{created['id']}")).json()
    assert fetched["certificate"]["hash_matches"] is False


async def test_past_erasures_can_be_matched_to_a_known_person(
    client: AsyncClient, person: Person
) -> None:
    created = (await person.erase()).json()
    found = (await client.get("/api/v1/erasure", params={"subject_ref": person.ref})).json()
    assert (found["total"], found["items"]) == (1, [created])
    assert person.ref not in json.dumps(found)
    # A plain hash could be reversed by trying likely client ids.
    assert created["subject_fingerprint"] != hashlib.sha256(person.ref.encode()).hexdigest()

    other = (await client.get("/api/v1/erasure", params={"subject_ref": "someone-else"})).json()
    assert other == {"total": 0, "items": []}


async def test_newest_erasure_is_listed_first(client: AsyncClient, person: Person) -> None:
    created = (await person.erase()).json()
    page = (await client.get("/api/v1/erasure", params={"limit": 1})).json()
    assert page["total"] >= 1
    assert [item["id"] for item in page["items"]] == [created["id"]]


async def test_unknown_people_and_erasures_are_404(client: AsyncClient, subject_ref: str) -> None:
    body = {"subject_ref": subject_ref, "requested_by": "privacy desk"}
    assert (await client.post("/api/v1/erasure", json=body)).status_code == 404
    assert (await client.get(f"/api/v1/erasure/{uuid.uuid4()}")).status_code == 404


async def test_erasing_twice_is_404(person: Person) -> None:
    assert (await person.erase()).status_code == 201
    assert (await person.erase()).status_code == 404


async def test_the_permanent_record_refuses_the_persons_identity(
    person: Person, session: AsyncSession
) -> None:
    for note in (f"asked by {person.ref}", f"NAME {person.secret} by email"):
        response = await person.erase(requested_by=note)
        assert response.status_code == 422
        assert person.secret not in response.text
    assert (await person.erase(reason=f"free text {person.secret}")).status_code == 422
    assert await session.get(Subject, person.id) is not None


async def test_a_failure_deletes_nothing_and_is_recorded(
    client: AsyncClient, person: Person, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = await owned_rows(session, person.id)
    await session.commit()

    def broken(_) -> str:
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        # The last step before saving, after every row has been deleted.
        patch.setattr(erasure_module, "content_hash", broken)
        with pytest.raises(RuntimeError, match="disk full"):
            await person.erase()

    assert await owned_rows(session, person.id) == before
    await session.commit()
    [failed] = (await client.get("/api/v1/erasure", params={"subject_ref": person.ref})).json()[
        "items"
    ]
    assert (failed["status"], failed["certificate"]) == ("failed", None)

    # Trying again works, and the failed request no longer points at the person.
    assert (await person.erase()).status_code == 201
    request = await session.get(ErasureRequest, uuid.UUID(failed["id"]))
    assert request.subject_id is None


async def test_a_deadlock_is_tried_again(
    person: Person, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = erasure_module._delete_everything
    calls = 0

    async def deadlock_once(*args):
        nonlocal calls
        calls += 1
        deleted = await real(*args)
        if calls == 1:
            raise DBAPIError("DELETE", None, DeadlockDetectedError("deadlock detected"))
        return deleted

    monkeypatch.setattr(erasure_module, "_delete_everything", deadlock_once)
    response = await person.erase()
    assert (response.status_code, calls) == (201, 2)
    assert response.json()["certificate"]["events_deleted"] == 5
    recorded = await session.scalar(
        select(func.count())
        .select_from(ErasureRequest)
        .where(ErasureRequest.subject_fingerprint == response.json()["subject_fingerprint"])
    )
    assert recorded == 1


async def test_saving_during_an_erasure_never_fails_or_leaves_old_data(
    app: FastAPI, person: Person, session: AsyncSession
) -> None:
    old_id = person.id
    erased, *saved = await asyncio.gather(
        person.erase(), *(person.remember(f"Message {n}") for n in range(6))
    )
    assert erased.status_code == 201
    assert len(saved) == 6
    left = await session.scalar(
        select(func.count()).select_from(Event).where(Event.subject_id == old_id)
    )
    assert left == 0
    # Each message was either erased with the person, or belongs to a new, separate record.
    kept = await session.scalar(
        select(func.count())
        .select_from(Event)
        .join(Subject, Subject.id == Event.subject_id)
        .where(Subject.external_ref == person.ref)
    )
    assert erased.json()["certificate"]["events_deleted"] + kept == 5 + 6


async def test_a_person_can_come_back_without_their_past(person: Person) -> None:
    old_id = person.id
    await person.erase()
    await person.remember("I am new here")
    assert person.id != old_id
    results = (await person.recall()).json()["results"]
    assert [memory["content"] for memory in results] == [f"I am new here {person.secret}"]
