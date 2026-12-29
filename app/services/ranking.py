"""Turning search hits into a ranked list. Pure functions: no database access."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from app.models import Event, MemorySummary
from app.schemas.memory import ScoreParts, ScoreWeights
from app.services import scoring


@dataclass
class Candidate:
    item: Event | MemorySummary
    half_life_days: float
    meaning: float
    # For a summary, the events it was made from.
    source_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    matched_through: uuid.UUID | None = None
    scores: ScoreParts | None = None

    @property
    def superseded(self) -> bool:
        return isinstance(self.item, Event) and self.item.superseded_at is not None


def rank(candidates: Sequence[Candidate], weights: ScoreWeights, now: datetime) -> list[Candidate]:
    """Best first. A replaced fact always comes after the fact that replaced it."""
    by_id = {candidate.item.id: candidate for candidate in candidates}
    replacements = {
        candidate.item.id: by_id[candidate.item.superseded_by_id]
        for candidate in candidates
        if candidate.superseded and candidate.item.superseded_by_id in by_id
    }

    # "I prefer English" can match a question about language better than "speak Hindi instead".
    # The match shows that the question is about this fact, so its current version gets the credit.
    own_meaning = {candidate.item.id: candidate.meaning for candidate in candidates}
    for old_id, current in replacements.items():
        if own_meaning[old_id] > current.meaning:
            current.meaning = own_meaning[old_id]
            current.matched_through = old_id

    for candidate in candidates:
        candidate.scores = scoring.score(
            meaning=candidate.meaning,
            recency=scoring.recency(candidate.item.occurred_at, now, candidate.half_life_days),
            importance=candidate.item.importance,
            strength=candidate.item.strength,
            weights=weights,
        )

    def position(candidate: Candidate) -> tuple[float, bool, float]:
        own = candidate.scores.combined_score
        current = replacements.get(candidate.item.id)
        ceiling = min(own, current.scores.combined_score) if current else own
        return (-ceiling, candidate.superseded, -own)

    return sorted(candidates, key=position)


def drop_repeats(ranked: Sequence[Candidate]) -> list[Candidate]:
    """Avoid returning a summary and its own source events together.

    If the summary ranks first, its sources are dropped because it already covers them. If a
    source ranks first, the summary is dropped and the other sources can still appear.
    """
    seen_events: set[uuid.UUID] = set()
    covered_events: set[uuid.UUID] = set()
    kept = []
    for candidate in ranked:
        if isinstance(candidate.item, MemorySummary):
            if candidate.source_ids & seen_events:
                continue
            covered_events |= candidate.source_ids
        else:
            if candidate.item.id in covered_events:
                continue
            seen_events.add(candidate.item.id)
        kept.append(candidate)
    return kept
