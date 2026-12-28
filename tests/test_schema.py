"""Guarantees the database enforces on its own, whatever the application code does."""

import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.embedding_model import EMBEDDING_DIM
from app.models import (
    AuditLog,
    Base,
    Embedding,
    Event,
    MemorySummary,
    RetentionPolicy,
    Subject,
    SummarySourceLink,
)


async def add_subject(session: AsyncSession) -> Subject:
    subject = Subject(external_ref=f"schema-{uuid.uuid4()}")
    session.add(subject)
    await session.flush()
    return subject


async def add_event(session: AsyncSession, subject: Subject) -> Event:
    event = Event(
        subject_id=subject.id,
        category="case_facts",
        content="Original fact",
        source="test",
        importance=0.5,
    )
    session.add(event)
    await session.flush()
    return event


async def add_summary(session: AsyncSession, event: Event) -> MemorySummary:
    summary = MemorySummary(
        subject_id=event.subject_id,
        category="case_facts",
        summary_text="Derived text",
        importance=0.5,
    )
    session.add(summary)
    await session.flush()
    session.add_all(
        [
            SummarySourceLink(
                summary_id=summary.id, event_id=event.id, subject_id=event.subject_id
            ),
            Embedding(
                subject_id=event.subject_id,
                summary_id=summary.id,
                model_name="test",
                vector=[0.1] * EMBEDDING_DIM,
            ),
        ]
    )
    await session.flush()
    return summary


async def test_migration_matches_the_models(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        differences = await connection.run_sync(
            lambda sync: compare_metadata(MigrationContext.configure(sync), Base.metadata)
        )
    assert differences == []


async def test_default_retention_policies_exist(session: AsyncSession) -> None:
    policies = {policy.category for policy in await session.scalars(select(RetentionPolicy))}
    assert policies == {"contact_details", "case_facts", "preferences", "conversation"}


async def test_hnsw_index_exists(session: AsyncSession) -> None:
    definition = await session.scalar(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_embeddings_vector_hnsw'")
    )
    assert "USING hnsw" in definition
    assert "vector_cosine_ops" in definition


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_logs SET actor = 'x'", "DELETE FROM audit_logs", "TRUNCATE audit_logs"],
)
async def test_audit_log_cannot_be_changed(session: AsyncSession, statement: str) -> None:
    session.add(AuditLog(action="test", trigger_type="manual", actor="test"))
    await session.flush()
    with pytest.raises(DBAPIError, match="append-only"):
        await session.execute(text(statement))


async def test_event_cannot_be_deleted_while_its_summary_survives(session: AsyncSession) -> None:
    event = await add_event(session, await add_subject(session))
    await add_summary(session, event)
    await session.commit()

    await session.execute(delete(Event).where(Event.id == event.id))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_deleting_a_person_removes_everything_derived_from_them(
    session: AsyncSession,
) -> None:
    subject = await add_subject(session)
    await add_summary(session, await add_event(session, subject))
    await session.commit()

    await session.execute(delete(Subject).where(Subject.id == subject.id))
    await session.commit()
    for model in (Event, MemorySummary, SummarySourceLink, Embedding):
        remaining = await session.scalar(
            select(func.count()).select_from(model).where(model.subject_id == subject.id)
        )
        assert remaining == 0, model.__tablename__


async def test_summary_cannot_use_another_persons_event(session: AsyncSession) -> None:
    first = await add_event(session, await add_subject(session))
    second = await add_event(session, await add_subject(session))
    summary = await add_summary(session, first)
    session.add(
        SummarySourceLink(summary_id=summary.id, event_id=second.id, subject_id=first.subject_id)
    )
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_embedding_must_belong_to_exactly_one_item(session: AsyncSession) -> None:
    subject = await add_subject(session)
    session.add(Embedding(subject_id=subject.id, model_name="test", vector=[0.1] * EMBEDDING_DIM))
    with pytest.raises(IntegrityError, match="one_owner"):
        await session.flush()
