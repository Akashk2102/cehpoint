from datetime import UTC, datetime

from sqlalchemy import or_, select, text

from app.core.errors import SubjectNotFoundError
from app.db.session import SessionFactory
from app.models import Embedding, Event, RetentionPolicy, Subject
from app.schemas.memory import (
    RecalledMemory,
    RecallRequest,
    RecallResponse,
    ScoreWeights,
)
from app.services import scoring
from app.services.embedder import Embedder

# Candidates are chosen by meaning, then re-ranked by the combined score. A pool wider than the
# requested limit lets a fresh or important memory overtake one that is only slightly closer.
MIN_POOL = 50
POOL_PER_RESULT = 5


class RecallService:
    def __init__(self, sessions: SessionFactory, embedder: Embedder, weights: ScoreWeights) -> None:
        self._sessions = sessions
        self._embedder = embedder
        self._default_weights = weights

    async def recall(self, request: RecallRequest) -> RecallResponse:
        [query_vector] = await self._embedder.embed([request.query])
        now = datetime.now(UTC)
        weights = request.weights or self._default_weights
        distance = Embedding.vector.cosine_distance(query_vector)

        async with self._sessions() as session:
            subject_id = await session.scalar(
                select(Subject.id).where(Subject.external_ref == request.subject_ref)
            )
            if subject_id is None:
                raise SubjectNotFoundError

            # Without this, the HNSW index could stop early and miss this person's memories
            # because its nearest neighbours belong to other people.
            await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            statement = (
                select(Event, RetentionPolicy.half_life_days, distance.label("distance"))
                .join(Embedding, Embedding.event_id == Event.id)
                .join(RetentionPolicy, RetentionPolicy.category == Event.category)
                .where(
                    Embedding.subject_id == subject_id,
                    or_(Event.expires_at.is_(None), Event.expires_at > now),
                )
                .order_by(distance)
                .limit(max(MIN_POOL, request.limit * POOL_PER_RESULT))
            )
            if request.categories:
                statement = statement.where(Event.category.in_(request.categories))
            rows = (await session.execute(statement)).all()

        memories = [
            RecalledMemory(
                event_id=event.id,
                category=event.category,
                content=event.content,
                metadata=event.event_metadata,
                source=event.source,
                session_id=event.session_id,
                occurred_at=event.occurred_at,
                expires_at=event.expires_at,
                scores=scoring.score(
                    meaning=scoring.meaning(cosine_distance),
                    recency=scoring.recency(event.occurred_at, now, half_life_days),
                    importance=event.importance,
                    weights=weights,
                ),
            )
            for event, half_life_days, cosine_distance in rows
        ]
        memories.sort(key=lambda memory: memory.scores.combined_score, reverse=True)
        return RecallResponse(
            subject_id=subject_id, weights=weights, results=memories[: request.limit]
        )
