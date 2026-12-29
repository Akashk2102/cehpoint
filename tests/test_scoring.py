from datetime import UTC, datetime, timedelta

import pytest

from app.schemas.memory import ScoreWeights
from app.services import scoring

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(("age_days", "expected"), [(0, 1.0), (30, 0.5), (60, 0.25), (-1, 1.0)])
def test_recency_halves_every_half_life(age_days: int, expected: float) -> None:
    occurred_at = NOW - timedelta(days=age_days)
    assert scoring.recency(occurred_at, NOW, half_life_days=30) == pytest.approx(expected)


@pytest.mark.parametrize(("distance", "expected"), [(0, 1), (0.25, 0.75), (1, 0), (1.8, 0)])
def test_meaning_stays_between_zero_and_one(distance: float, expected: float) -> None:
    assert scoring.meaning(distance) == pytest.approx(expected)


def test_combined_score_is_the_weighted_sum() -> None:
    parts = scoring.score(
        meaning=0.8,
        recency=0.5,
        importance=0.2,
        strength=0.4,
        weights=ScoreWeights(meaning=0.55, recency=0.2, importance=0.15, strength=0.1),
    )
    assert parts.combined_score == pytest.approx(0.44 + 0.1 + 0.03 + 0.04)
