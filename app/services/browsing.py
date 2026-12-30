"""Read-only views for operators: people, what is stored about them, and the audit trail."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import SubjectNotFoundError
from app.db.session import SessionFactory
from app.models import AuditLog, Event, MemorySummary, Subject, SummarySourceLink
from app.schemas.browsing import (
    AuditEntry,
    AuditPage,
    AuditTrigger,
    EventStatus,
    StoredEvent,
    StoredSummary,
    SubjectMemories,
    SubjectOverview,
    SubjectPage,
)


class BrowsingService:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    async def subjects(self, *, search: str | None, limit: int, offset: int) -> SubjectPage:
        condition = (
            or_(
                Subject.external_ref.icontains(search, autoescape=True),
                Subject.display_name.icontains(search, autoescape=True),
            )
            if search
            else True
        )
        async with self._sessions() as session:
            total = await session.scalar(select(func.count()).select_from(Subject).where(condition))
            rows = await session.execute(
                _overview()
                .where(condition)
                .order_by(Subject.external_ref)
                .limit(limit)
                .offset(offset)
            )
            return SubjectPage(
                total=total, items=[SubjectOverview(**row) for row in rows.mappings()]
            )

    async def memories(
        self, subject_id: uuid.UUID, *, status: EventStatus, limit: int, offset: int
    ) -> SubjectMemories:
        async with self._sessions() as session:
            row = (await session.execute(_overview().where(Subject.id == subject_id))).mappings()
            subject = row.first()
            if subject is None:
                raise SubjectNotFoundError
            conditions = [Event.subject_id == subject_id]
            if status is EventStatus.ACTIVE:
                conditions.append(Event.superseded_at.is_(None))
            elif status is EventStatus.SUPERSEDED:
                conditions.append(Event.superseded_at.is_not(None))
            total = await session.scalar(select(func.count()).select_from(Event).where(*conditions))
            events = await session.scalars(
                select(Event)
                .where(*conditions)
                .order_by(Event.occurred_at.desc(), Event.id)
                .limit(limit)
                .offset(offset)
            )
            summaries = await session.scalars(
                select(MemorySummary)
                .where(MemorySummary.subject_id == subject_id)
                .order_by(MemorySummary.occurred_at.desc(), MemorySummary.id)
            )
            sources, used_in = await self._links(session, subject_id)
            now = datetime.now(UTC)
            return SubjectMemories(
                subject=SubjectOverview(**subject),
                total_events=total,
                events=[_describe_event(event, used_in[event.id], now) for event in events],
                summaries=[
                    _describe_summary(summary, sources[summary.id]) for summary in summaries
                ],
            )

    @staticmethod
    async def _links(session: AsyncSession, subject_id: uuid.UUID):
        """The source events of each summary, and the summaries each event is used in."""
        sources, used_in = defaultdict(list), defaultdict(list)
        for summary_id, event_id in await session.execute(
            select(SummarySourceLink.summary_id, SummarySourceLink.event_id)
            .where(SummarySourceLink.subject_id == subject_id)
            .order_by(SummarySourceLink.summary_id, SummarySourceLink.event_id)
        ):
            sources[summary_id].append(event_id)
            used_in[event_id].append(summary_id)
        return sources, used_in

    async def audit(
        self,
        *,
        trigger_type: AuditTrigger | None,
        action: str | None,
        subject_id: uuid.UUID | None,
        before_id: int | None,
        limit: int,
    ) -> AuditPage:
        # One more than asked for shows whether there is another page.
        statement = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit + 1)
        if trigger_type:
            statement = statement.where(AuditLog.trigger_type == trigger_type)
        if action:
            statement = statement.where(AuditLog.action == action)
        if subject_id:
            statement = statement.where(AuditLog.subject_id == subject_id)
        if before_id:
            statement = statement.where(AuditLog.id < before_id)
        async with self._sessions() as session:
            entries = [*await session.scalars(statement)]
        shown = entries[:limit]
        return AuditPage(
            items=[AuditEntry.model_validate(entry, from_attributes=True) for entry in shown],
            next_before_id=shown[-1].id if len(entries) > limit else None,
        )


def _overview():
    def count(model, *conditions):
        return (
            select(func.count())
            .select_from(model)
            .where(model.subject_id == Subject.id, *conditions)
            .scalar_subquery()
        )

    latest = (
        select(func.max(Event.occurred_at)).where(Event.subject_id == Subject.id).scalar_subquery()
    )
    return select(
        Subject.id,
        Subject.external_ref.label("subject_ref"),
        Subject.display_name,
        Subject.created_at,
        count(Event, Event.superseded_at.is_(None)).label("active_events"),
        count(Event, Event.superseded_at.is_not(None)).label("superseded_events"),
        count(MemorySummary).label("summaries"),
        latest.label("last_event_at"),
    )


def _describe_event(event: Event, summary_ids: list[uuid.UUID], now: datetime) -> StoredEvent:
    return StoredEvent(
        id=event.id,
        category=event.category,
        content=event.content,
        fact_key=event.fact_key,
        session_id=event.session_id,
        source=event.source,
        importance=event.importance,
        strength=event.strength,
        occurred_at=event.occurred_at,
        expires_at=event.expires_at,
        expired=event.expires_at is not None and event.expires_at <= now,
        superseded=event.superseded_at is not None,
        superseded_by_event_id=event.superseded_by_id,
        superseded_reason=event.superseded_reason,
        summary_ids=summary_ids,
    )


def _describe_summary(summary: MemorySummary, source_event_ids: list[uuid.UUID]) -> StoredSummary:
    return StoredSummary(
        id=summary.id,
        category=summary.category,
        summary_text=summary.summary_text,
        summarizer=summary.summarizer,
        importance=summary.importance,
        strength=summary.strength,
        occurred_at=summary.occurred_at,
        expires_at=summary.expires_at,
        source_event_ids=source_event_ids,
    )
