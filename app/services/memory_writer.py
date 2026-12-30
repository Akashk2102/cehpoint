import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AlreadyExpiredError, UnknownCategoryError
from app.db.session import SessionFactory
from app.models import AuditLog, Embedding, Event, RetentionPolicy, Subject
from app.schemas.memory import EventCreate
from app.services.embedder import Embedder
from app.services.replacement import replace_outdated


@dataclass(frozen=True)
class SavedEvent:
    event: Event
    superseded_event_ids: list[uuid.UUID]


class MemoryWriter:
    def __init__(self, sessions: SessionFactory, embedder: Embedder) -> None:
        self._sessions = sessions
        self._embedder = embedder

    async def write(self, items: Sequence[EventCreate], actor: str) -> list[SavedEvent]:
        """Save events with their embeddings and audit entries: either all of them or none."""
        # Embedding is the slow part, so it happens before a database connection is taken.
        vectors = await self._embedder.embed([item.content for item in items])
        now = datetime.now(UTC)

        async with self._sessions.begin() as session:
            # The shared lock makes a policy change wait, so it also reaches these new events.
            policies = {
                policy.category: policy
                for policy in await session.scalars(
                    select(RetentionPolicy).with_for_update(read=True)
                )
            }
            subject_ids: dict[str, uuid.UUID] = {}
            saved = []
            for item, vector in zip(items, vectors, strict=True):
                if item.subject_ref not in subject_ids:
                    subject_ids[item.subject_ref] = await self._ensure_subject(session, item)
                event = self._build_event(item, subject_ids[item.subject_ref], policies, now)
                session.add(event)
                await session.flush()
                self._add_embedding_and_audit(session, event, vector, actor)
                replaced = []
                if policies[event.category].replace_outdated:
                    replaced = await replace_outdated(session, event, vector, now)
                saved.append(SavedEvent(event, replaced))
        return saved

    def _add_embedding_and_audit(
        self, session: AsyncSession, event: Event, vector: list[float], actor: str
    ) -> None:
        session.add_all(
            [
                Embedding(
                    subject_id=event.subject_id,
                    event_id=event.id,
                    model_name=self._embedder.model_name,
                    vector=vector,
                ),
                AuditLog(
                    action="event.created",
                    trigger_type="manual",
                    actor=actor,
                    subject_id=event.subject_id,
                    details={"event_id": str(event.id), "category": event.category},
                ),
            ]
        )

    @staticmethod
    async def _ensure_subject(session: AsyncSession, item: EventCreate) -> uuid.UUID:
        while True:
            # Safe when two requests introduce the same person at the same moment.
            await session.execute(
                insert(Subject)
                .values(external_ref=item.subject_ref, display_name=item.subject_name)
                .on_conflict_do_nothing(index_elements=[Subject.external_ref])
            )
            # The lock makes writes for one person take turns, so two new versions of a fact cannot
            # miss each other.
            subject_id = await session.scalar(
                select(Subject.id).where(Subject.external_ref == item.subject_ref).with_for_update()
            )
            # Empty if an erasure finished between the two steps. The person then starts afresh.
            if subject_id is not None:
                return subject_id

    @staticmethod
    def _build_event(
        item: EventCreate,
        subject_id: uuid.UUID,
        policies: dict[str, RetentionPolicy],
        now: datetime,
    ) -> Event:
        policy = policies.get(item.category)
        if policy is None:
            raise UnknownCategoryError(item.category, list(policies))
        occurred_at = item.occurred_at or now
        expires_at = occurred_at + timedelta(days=policy.ttl_days)
        if expires_at <= now:
            raise AlreadyExpiredError(item.category, policy.ttl_days)
        return Event(
            subject_id=subject_id,
            category=item.category,
            fact_key=item.fact_key,
            session_id=item.session_id,
            content=item.content,
            event_metadata=item.metadata,
            source=item.source,
            importance=item.importance,
            occurred_at=occurred_at,
            expires_at=expires_at,
        )
