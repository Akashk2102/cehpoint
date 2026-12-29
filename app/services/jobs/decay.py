"""Weakening old, unimportant memories.

    strength = 1                                                   if protected or recent
    strength = max(0.05, 0.5 ^ ((age - grace) / (half_life × (1 + importance))))   otherwise

Strength is worked out from the age each time, not multiplied down on every run. Running the job
twice, or missing a day, therefore gives the same result.
"""

from datetime import datetime

from sqlalchemy import Double, case, cast, extract, func, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, MemorySummary, RetentionPolicy

GRACE_DAYS = 7
PROTECTED_IMPORTANCE = 0.8
MIN_STRENGTH = 0.05
# Smaller differences are not worth writing to the database.
MIN_CHANGE = 0.001
# Keeps 0.5 ^ x inside the range PostgreSQL can represent.
MAX_HALVINGS = 500


def strength_formula(model: type[Event] | type[MemorySummary], now: datetime):
    age_days = cast(extract("epoch", literal(now) - model.occurred_at), Double) / 86_400
    halvings = func.greatest(age_days - GRACE_DAYS, 0) / (
        RetentionPolicy.half_life_days * (1 + model.importance)
    )
    faded = func.power(cast(0.5, Double), func.least(halvings, MAX_HALVINGS))
    return case(
        (model.importance >= PROTECTED_IMPORTANCE, 1.0),
        else_=func.greatest(faded, MIN_STRENGTH),
    )


async def decay(session: AsyncSession, now: datetime) -> dict[str, int]:
    counts = {"memories_checked": 0, "strength_changed": 0, "protected_by_importance": 0}
    for model in (Event, MemorySummary):
        unexpired = or_(model.expires_at.is_(None), model.expires_at > now)
        checked, protected = (
            await session.execute(
                select(
                    func.count(),
                    func.count().filter(model.importance >= PROTECTED_IMPORTANCE),
                ).where(unexpired)
            )
        ).one()
        strength = strength_formula(model, now)
        changed = await session.execute(
            update(model)
            .where(
                RetentionPolicy.category == model.category,
                unexpired,
                func.abs(model.strength - strength) > MIN_CHANGE,
            )
            .values(strength=strength)
            .execution_options(synchronize_session=False)
        )
        counts["memories_checked"] += checked
        counts["protected_by_importance"] += protected
        counts["strength_changed"] += changed.rowcount
    return counts
