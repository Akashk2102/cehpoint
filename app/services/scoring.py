"""The recall formula. Pure functions, so it can be tested and explained on its own."""

from datetime import datetime

from app.schemas.memory import ScoreParts, ScoreWeights

SECONDS_PER_DAY = 86_400


def recency(occurred_at: datetime, now: datetime, half_life_days: float) -> float:
    """1.0 for something that just happened, 0.5 after one half-life, 0.25 after two."""
    age_days = max((now - occurred_at).total_seconds(), 0) / SECONDS_PER_DAY
    return 0.5 ** (age_days / half_life_days)


def meaning(cosine_distance: float) -> float:
    """Cosine similarity, with unrelated or opposite texts counted as 0."""
    return min(max(1 - cosine_distance, 0.0), 1.0)


def score(
    *,
    meaning: float,
    recency: float,
    importance: float,
    strength: float,
    weights: ScoreWeights,
) -> ScoreParts:
    return ScoreParts(
        meaning=meaning,
        recency=recency,
        importance=importance,
        strength=strength,
        combined_score=(
            weights.meaning * meaning
            + weights.recency * recency
            + weights.importance * importance
            + weights.strength * strength
        ),
    )
