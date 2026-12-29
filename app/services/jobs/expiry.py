"""Deleting memories that are past their retention limit."""

import uuid
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event, RetentionPolicy
from app.services.summary_links import dissolve_summaries, lock_subject


def _expired(now: datetime):
    return (
        select(Event)
        .join(RetentionPolicy, RetentionPolicy.category == Event.category)
        .where(Event.expires_at <= now)
    )


async def subjects_with_expired_events(session: AsyncSession, now: datetime) -> list[uuid.UUID]:
    return list(
        await session.scalars(
            _expired(now)
            .where(RetentionPolicy.auto_delete)
            .with_only_columns(Event.subject_id)
            .distinct()
        )
    )


async def count_kept_expired(session: AsyncSession, now: datetime) -> int:
    """Expired memories that stay stored, but hidden, because auto_delete is off."""
    return await session.scalar(
        _expired(now).where(RetentionPolicy.auto_delete.is_(False)).with_only_columns(func.count())
    )


async def expire_subject(
    session: AsyncSession, subject_id: uuid.UUID, now: datetime, *, actor: str, trigger_type: str
) -> tuple[int, int]:
    """Delete one person's expired events. Return how many events and summaries went."""
    if not await lock_subject(session, subject_id):
        return 0, 0
    events = list(
        await session.scalars(
            _expired(now).where(Event.subject_id == subject_id, RetentionPolicy.auto_delete)
        )
    )
    if not events:
        return 0, 0
    event_ids = [event.id for event in events]
    # Summaries hold text from their sources, so they must go before the sources can.
    summaries_deleted = await dissolve_summaries(
        session, event_ids, reason="source_expired", trigger_type=trigger_type, actor=actor
    )
    session.add_all(
        AuditLog(
            action="event.expired",
            trigger_type=trigger_type,
            actor=actor,
            subject_id=subject_id,
            details={
                "event_id": str(event.id),
                "category": event.category,
                "expired_at": event.expires_at.isoformat(),
            },
        )
        for event in events
    )
    # Embeddings are removed with their events by the database.
    await session.execute(
        delete(Event).where(Event.id.in_(event_ids)).execution_options(synchronize_session=False)
    )
    return len(events), summaries_deleted
