"""Deciding when a newer fact replaces an older one, and recording it.

Nothing is deleted. A replaced event keeps its text, points at the newest version, and stays
visible in recall below it.
"""

import re
import uuid
from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Embedding, Event
from app.services.summary_links import dissolve_summaries

# Two texts this close state the same thing with another value: "My phone number is A" and
# "My phone number is B".
NEAR_IDENTICAL = 0.80
# Less similar texts count only if the newer one also says that something changed.
SIMILAR = 0.50
CHANGE_WORDS = re.compile(
    r"\b(now|new|instead|no longer|anymore|chang(?:e|ed|ing)|updat(?:e|ed|ing)|mov(?:ed|ing)"
    r"|switch(?:ed|ing)?|shifted|revised|replaced|corrected|correction)\b",
    re.IGNORECASE,
)


def looks_like_update(newer_text: str, similarity: float) -> bool:
    """A cautious guess from the wording. It can be wrong, so callers should prefer fact_key."""
    if similarity >= NEAR_IDENTICAL:
        return True
    return similarity >= SIMILAR and CHANGE_WORDS.search(newer_text) is not None


async def replace_outdated(
    session: AsyncSession, event: Event, vector: list[float], now: datetime
) -> list[uuid.UUID]:
    """Link `event` with other versions of the same fact. Return the events it replaced."""
    if event.fact_key is not None:
        reason, similarity = "fact_key", None
        matches = await _same_key(session, event, now)
    else:
        reason = "similar_text"
        matches, similarity = await _most_similar(session, event, vector, now)

    newer = [match for match in matches if match.occurred_at > event.occurred_at]
    older = [match for match in matches if match.occurred_at <= event.occurred_at]
    current = max(newer, key=lambda match: match.occurred_at, default=event)
    outdated = [event, *older] if current is not event else older
    if not outdated:
        return []

    outdated_ids = [item.id for item in outdated]
    await dissolve_summaries(session, outdated_ids, reason="source_superseded")
    # Versions replaced earlier are pointed at the newest one too, so there are no chains to walk.
    await session.execute(
        update(Event)
        .where(Event.superseded_by_id.in_(outdated_ids))
        .values(superseded_by_id=current.id)
    )
    for item in outdated:
        item.superseded_by_id = current.id
        item.superseded_at = now
        item.superseded_reason = reason
        session.add(
            AuditLog(
                action="event.superseded",
                trigger_type="automatic",
                actor="memory_writer",
                subject_id=event.subject_id,
                details={
                    "event_id": str(item.id),
                    "superseded_by_event_id": str(current.id),
                    "reason": reason,
                    "similarity": similarity,
                },
            )
        )
    await session.flush()
    return outdated_ids if current is event else []


def _current_versions(event: Event, now: datetime):
    return (
        Event.subject_id == event.subject_id,
        Event.category == event.category,
        Event.id != event.id,
        Event.superseded_at.is_(None),
        or_(Event.expires_at.is_(None), Event.expires_at > now),
    )


async def _same_key(session: AsyncSession, event: Event, now: datetime) -> list[Event]:
    return list(
        await session.scalars(
            select(Event).where(*_current_versions(event, now), Event.fact_key == event.fact_key)
        )
    )


async def _most_similar(
    session: AsyncSession, event: Event, vector: list[float], now: datetime
) -> tuple[list[Event], float | None]:
    # Ordering by similarity instead of distance skips the approximate index: a person has few
    # facts per category, and an exact answer matters here.
    similarity = (1 - Embedding.vector.cosine_distance(vector)).label("similarity")
    row = (
        await session.execute(
            select(Event, similarity)
            .join(Embedding, Embedding.event_id == Event.id)
            # A guess never overrides a fact the caller has named.
            .where(*_current_versions(event, now), Event.fact_key.is_(None))
            .order_by(similarity.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return [], None
    match, value = row
    newer_text = max(match, event, key=lambda item: item.occurred_at).content
    if not looks_like_update(newer_text, value):
        return [], None
    return [match], round(value, 4)
