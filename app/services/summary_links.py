"""Keeping summaries consistent with the events they were made from."""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event, MemorySummary, Subject, SummarySourceLink


async def lock_subject(session: AsyncSession, subject_id: uuid.UUID) -> bool:
    """Make changes to one person's memories take turns. False if the person no longer exists."""
    locked = await session.scalar(
        select(Subject.id).where(Subject.id == subject_id).with_for_update()
    )
    return locked is not None


async def dissolve_summaries(
    session: AsyncSession,
    event_ids: Sequence[uuid.UUID],
    *,
    reason: str,
    trigger_type: str = "automatic",
    actor: str = "memory_writer",
) -> int:
    """Delete every summary made from any of these events, with its links and embedding.

    A summary's text cannot have one source removed from it, so it goes as a whole. Its source
    events become ordinary memories again, and the next consolidation can summarise them afresh.
    """
    summaries = (
        await session.execute(
            select(MemorySummary.id, MemorySummary.subject_id)
            .join(SummarySourceLink, SummarySourceLink.summary_id == MemorySummary.id)
            .where(SummarySourceLink.event_id.in_(event_ids))
            .distinct()
        )
    ).all()
    if not summaries:
        return 0
    summary_ids = [summary.id for summary in summaries]
    await session.execute(
        update(Event)
        .where(
            Event.id.in_(
                select(SummarySourceLink.event_id).where(
                    SummarySourceLink.summary_id.in_(summary_ids)
                )
            )
        )
        .values(is_consolidated=False)
    )
    await session.execute(delete(MemorySummary).where(MemorySummary.id.in_(summary_ids)))
    session.add_all(
        AuditLog(
            action="summary.deleted",
            trigger_type=trigger_type,
            actor=actor,
            subject_id=summary.subject_id,
            details={"summary_id": str(summary.id), "reason": reason},
        )
        for summary in summaries
    )
    return len(summaries)
