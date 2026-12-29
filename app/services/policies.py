from sqlalchemy import Interval, cast, func, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PolicyNotFoundError
from app.db.session import SessionFactory
from app.models import AuditLog, Event, MemorySummary, RetentionPolicy, SummarySourceLink
from app.schemas.policies import PolicyUpdate


class PolicyService:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    async def list(self) -> list[RetentionPolicy]:
        async with self._sessions() as session:
            return [
                *await session.scalars(select(RetentionPolicy).order_by(RetentionPolicy.category))
            ]

    async def get(self, category: str) -> RetentionPolicy:
        async with self._sessions() as session:
            return await self._find(session, category)

    async def update(self, category: str, changes: PolicyUpdate, actor: str) -> RetentionPolicy:
        async with self._sessions.begin() as session:
            policy = await self._find(session, category, lock=True)
            wanted = changes.model_dump(exclude_unset=True)
            before = {name: getattr(policy, name) for name in wanted}
            for name, value in wanted.items():
                setattr(policy, name, value)
            if before.get("ttl_days", policy.ttl_days) != policy.ttl_days:
                await self._reset_expiry(session, category, policy.ttl_days)
            session.add(
                AuditLog(
                    action="policy.updated",
                    trigger_type="manual",
                    actor=actor,
                    details={"category": category, "before": before, "after": wanted},
                )
            )
            await session.flush()
            await session.refresh(policy)
            return policy

    @staticmethod
    async def _find(session: AsyncSession, category: str, *, lock: bool = False) -> RetentionPolicy:
        policy = await session.get(RetentionPolicy, category, with_for_update=lock or None)
        if policy is None:
            raise PolicyNotFoundError(category)
        return policy

    @staticmethod
    async def _reset_expiry(session: AsyncSession, category: str, ttl_days: int) -> None:
        """A new limit applies to memories that are already stored, not only to later ones."""
        lifetime = cast(func.make_interval(0, 0, 0, literal(ttl_days)), Interval)
        await session.execute(
            update(Event)
            .where(Event.category == category)
            .values(expires_at=Event.occurred_at + lifetime)
            .execution_options(synchronize_session=False)
        )
        earliest_source = (
            select(func.min(Event.expires_at))
            .join(SummarySourceLink, SummarySourceLink.event_id == Event.id)
            .where(SummarySourceLink.summary_id == MemorySummary.id)
            .scalar_subquery()
        )
        await session.execute(
            update(MemorySummary)
            .where(MemorySummary.category == category)
            .values(expires_at=earliest_source)
            .execution_options(synchronize_session=False)
        )
