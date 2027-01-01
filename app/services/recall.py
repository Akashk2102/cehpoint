import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Select, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import SubjectNotFoundError
from app.db.session import SessionFactory
from app.models import (
    AuditLog,
    Embedding,
    Event,
    MemorySummary,
    RetentionPolicy,
    Subject,
    SummarySourceLink,
)
from app.schemas.memory import RecalledMemory, RecallRequest, RecallResponse, ScoreWeights
from app.services import scoring
from app.services.embedder import Embedder
from app.services.ranking import Candidate, drop_repeats, rank

# Candidates are chosen by meaning, then re-ranked by the combined score. A pool wider than the
# requested limit lets a fresh or important memory overtake one that is only slightly closer.
MIN_POOL = 50
POOL_PER_RESULT = 5


class RecallService:
    def __init__(self, sessions: SessionFactory, embedder: Embedder, weights: ScoreWeights) -> None:
        self._sessions = sessions
        self._embedder = embedder
        self.default_weights = weights

    async def recall(self, request: RecallRequest, actor: str) -> RecallResponse:
        [query_vector] = await self._embedder.embed([request.query])
        now = datetime.now(UTC)
        weights = request.weights or self.default_weights

        async with self._sessions() as session:
            subject_id = await session.scalar(
                select(Subject.id).where(Subject.external_ref == request.subject_ref)
            )
            if subject_id is None:
                raise SubjectNotFoundError
            candidates = await self._find_candidates(
                session, subject_id, query_vector, request, now
            )

            ranked = rank(candidates, weights, now)
            if not request.include_superseded:
                ranked = [candidate for candidate in ranked if not candidate.superseded]
            results = [_describe(c) for c in drop_repeats(ranked)[: request.limit]]
            # Who looked at whose memories, and how many. The question itself is not recorded.
            session.add(
                AuditLog(
                    action="memory.recalled",
                    trigger_type="manual",
                    actor=actor,
                    subject_id=subject_id,
                    details={"memories_returned": len(results)},
                )
            )
            await session.commit()
        return RecallResponse(subject_id=subject_id, weights=weights, results=results)

    async def _find_candidates(
        self,
        session: AsyncSession,
        subject_id: uuid.UUID,
        query_vector: list[float],
        request: RecallRequest,
        now: datetime,
    ) -> list[Candidate]:
        # Without this, the HNSW index could stop early and miss this person's memories
        # because its nearest neighbours belong to other people.
        await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        distance = Embedding.vector.cosine_distance(query_vector)
        search = _search(subject_id, distance, now)
        nearest = search.order_by(distance).limit(max(MIN_POOL, request.limit * POOL_PER_RESULT))
        if request.categories:
            nearest = nearest.where(RetentionPolicy.category.in_(request.categories))
        candidates = await _load(session, nearest)

        # A replaced fact can match while its current version is too far away to be in the pool.
        found = {candidate.item.id for candidate in candidates}
        missing = {
            candidate.item.superseded_by_id
            for candidate in candidates
            if candidate.superseded and candidate.item.superseded_by_id
        } - found
        if missing:
            candidates += await _load(session, search.where(Event.id.in_(missing)))
        await _add_sources(session, candidates)
        return candidates


def _search(subject_id: uuid.UUID, distance, now: datetime) -> Select:
    """Unexpired events and summaries of one person, with half-life and distance."""
    expires_at = func.coalesce(Event.expires_at, MemorySummary.expires_at)
    return (
        select(Event, MemorySummary, RetentionPolicy.half_life_days, distance)
        .select_from(Embedding)
        .outerjoin(Event, Event.id == Embedding.event_id)
        .outerjoin(MemorySummary, MemorySummary.id == Embedding.summary_id)
        .join(
            RetentionPolicy,
            RetentionPolicy.category == func.coalesce(Event.category, MemorySummary.category),
        )
        .where(Embedding.subject_id == subject_id, or_(expires_at.is_(None), expires_at > now))
    )


async def _load(session: AsyncSession, statement: Select) -> list[Candidate]:
    return [
        Candidate(
            item=event or summary,
            half_life_days=half_life_days,
            meaning=scoring.meaning(distance),
        )
        for event, summary, half_life_days, distance in await session.execute(statement)
    ]


async def _add_sources(session: AsyncSession, candidates: Sequence[Candidate]) -> None:
    summaries = [c for c in candidates if isinstance(c.item, MemorySummary)]
    if not summaries:
        return
    links = await session.execute(
        select(SummarySourceLink.summary_id, SummarySourceLink.event_id).where(
            SummarySourceLink.summary_id.in_([c.item.id for c in summaries])
        )
    )
    sources: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for summary_id, event_id in links:
        sources[summary_id].add(event_id)
    for candidate in summaries:
        candidate.source_ids = frozenset(sources[candidate.item.id])


def _describe(candidate: Candidate) -> RecalledMemory:
    item = candidate.item
    shared = {
        "category": item.category,
        "occurred_at": item.occurred_at,
        "expires_at": item.expires_at,
        "matched_through_event_id": candidate.matched_through,
        "scores": candidate.scores,
    }
    if isinstance(item, MemorySummary):
        return RecalledMemory(
            memory_type="summary",
            event_id=None,
            summary_id=item.id,
            source_event_ids=sorted(candidate.source_ids),
            content=item.summary_text,
            metadata={"summarizer": item.summarizer},
            source="consolidation",
            session_id=None,
            superseded=False,
            superseded_by_event_id=None,
            superseded_reason=None,
            **shared,
        )
    return RecalledMemory(
        memory_type="event",
        event_id=item.id,
        summary_id=None,
        source_event_ids=[item.id],
        content=item.content,
        metadata=item.event_metadata,
        source=item.source,
        session_id=item.session_id,
        superseded=candidate.superseded,
        superseded_by_event_id=item.superseded_by_id,
        superseded_reason=item.superseded_reason,
        **shared,
    )
