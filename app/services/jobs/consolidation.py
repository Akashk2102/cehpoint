"""Merging old, related, unimportant events of one person into summaries."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Embedding,
    Event,
    MemorySummary,
    RetentionPolicy,
    SummarySourceLink,
)
from app.services.jobs.decay import PROTECTED_IMPORTANCE
from app.services.summary_links import dissolve_summaries, lock_subject

MIN_AGE_DAYS = 14
MIN_SIMILARITY = 0.60


@dataclass
class Cluster:
    events: list[Event]
    vectors: list[np.ndarray]
    # The summary these events already have, if any.
    summary_id: uuid.UUID | None = None
    new_events: int = 0

    def similarity(self, vector: np.ndarray) -> float:
        centre = np.mean(self.vectors, axis=0)
        return float(centre @ vector / (np.linalg.norm(centre) * np.linalg.norm(vector)))

    @property
    def needs_summary(self) -> bool:
        return self.new_events > 0 and len(self.events) > 1


@dataclass
class Group:
    """One person's memories in one category."""

    clusters: dict[uuid.UUID, Cluster] = field(default_factory=dict)
    loose: list[tuple[Event, np.ndarray]] = field(default_factory=list)


async def find_clusters(session: AsyncSession, now: datetime) -> list[Cluster]:
    """Clusters that need a new or updated summary. Similar input always gives the same result."""
    eligible = and_(
        Event.is_consolidated.is_(False),
        Event.importance < PROTECTED_IMPORTANCE,
        Event.occurred_at <= now - timedelta(days=MIN_AGE_DAYS),
    )
    rows = await session.execute(
        select(Event, Embedding.vector, SummarySourceLink.summary_id)
        .join(Embedding, Embedding.event_id == Event.id)
        .join(RetentionPolicy, RetentionPolicy.category == Event.category)
        .outerjoin(SummarySourceLink, SummarySourceLink.event_id == Event.id)
        .where(
            RetentionPolicy.auto_consolidate,
            Event.superseded_at.is_(None),
            or_(Event.expires_at.is_(None), Event.expires_at > now),
            or_(eligible, SummarySourceLink.summary_id.is_not(None)),
        )
        .order_by(Event.occurred_at, Event.content, Event.id)
    )
    groups: dict[tuple[uuid.UUID, str], Group] = defaultdict(Group)
    for event, vector, summary_id in rows:
        group = groups[event.subject_id, event.category]
        array = np.asarray(vector, dtype=np.float64)
        if summary_id is None:
            group.loose.append((event, array))
        elif summary_id in group.clusters:
            group.clusters[summary_id].events.append(event)
            group.clusters[summary_id].vectors.append(array)
        else:
            group.clusters[summary_id] = Cluster([event], [array], summary_id)
    return [
        cluster
        for group in groups.values()
        for cluster in _assign(list(group.clusters.values()), group.loose)
        if cluster.needs_summary
    ]


def _assign(clusters: list[Cluster], loose: Sequence[tuple[Event, np.ndarray]]) -> list[Cluster]:
    """Put each event, oldest first, into the most similar cluster or a new one."""
    for event, vector in loose:
        best = max(clusters, key=lambda cluster: cluster.similarity(vector), default=None)
        if best is not None and best.similarity(vector) >= MIN_SIMILARITY:
            best.events.append(event)
            best.vectors.append(vector)
            best.new_events += 1
        else:
            clusters.append(Cluster([event], [vector], new_events=1))
    for cluster in clusters:
        cluster.events.sort(key=lambda event: (event.occurred_at, event.content, event.id))
    return clusters


async def save_summary(
    session: AsyncSession,
    cluster: Cluster,
    *,
    text: str,
    summarizer: str,
    vector: list[float],
    model_name: str,
    now: datetime,
    actor: str,
    trigger_type: str,
) -> bool:
    """Store one summary with its links. False if its events changed since they were read."""
    subject_id = cluster.events[0].subject_id
    event_ids = [event.id for event in cluster.events]
    if not await lock_subject(session, subject_id):
        return False
    unchanged = await session.scalars(
        select(Event)
        .outerjoin(SummarySourceLink, SummarySourceLink.event_id == Event.id)
        .where(
            Event.id.in_(event_ids),
            Event.superseded_at.is_(None),
            or_(Event.expires_at.is_(None), Event.expires_at > now),
            or_(
                SummarySourceLink.summary_id.is_(None),
                SummarySourceLink.summary_id == cluster.summary_id,
            ),
        )
    )
    events = unchanged.all()
    if len(events) != len(event_ids):
        return False

    if cluster.summary_id is not None:
        await dissolve_summaries(
            session,
            event_ids,
            reason="replaced_by_updated_summary",
            trigger_type=trigger_type,
            actor=actor,
        )
    summary = MemorySummary(
        subject_id=subject_id,
        category=events[0].category,
        summary_text=text,
        summarizer=summarizer,
        importance=max(event.importance for event in events),
        strength=max(event.strength for event in events),
        occurred_at=max(event.occurred_at for event in events),
        expires_at=min((e.expires_at for e in events if e.expires_at is not None), default=None),
    )
    session.add(summary)
    await session.flush()
    session.add(
        Embedding(
            subject_id=subject_id, summary_id=summary.id, model_name=model_name, vector=vector
        )
    )
    session.add_all(
        SummarySourceLink(summary_id=summary.id, event_id=event_id, subject_id=subject_id)
        for event_id in event_ids
    )
    await session.execute(
        update(Event)
        .where(Event.id.in_(event_ids))
        .values(is_consolidated=True)
        .execution_options(synchronize_session=False)
    )
    session.add(
        AuditLog(
            action="summary.created",
            trigger_type=trigger_type,
            actor=actor,
            subject_id=subject_id,
            details={
                "summary_id": str(summary.id),
                "category": summary.category,
                "source_events": len(event_ids),
                "summarizer": summarizer,
            },
        )
    )
    return True
