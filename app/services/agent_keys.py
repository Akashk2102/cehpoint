"""API keys for agents: creating, checking, listing and revoking them."""

import secrets
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.core import keys
from app.core.errors import ApiKeyNotFoundError
from app.db.session import SessionFactory
from app.models import AgentApiKey, AuditLog

# Writing the time on every request would be wasteful.
LAST_USED_ACCURACY = timedelta(minutes=1)
# Compared when no key has the given prefix, so that an unknown key takes as long as a wrong one.
_DUMMY_SALT = keys.new_salt()
_DUMMY_HASH = secrets.token_hex(32)


def state_of(key: AgentApiKey, now: datetime) -> Literal["active", "expired", "revoked"]:
    if key.status == "revoked":
        return "revoked"
    if key.expires_at is not None and key.expires_at <= now:
        return "expired"
    return "active"


@dataclass(frozen=True)
class NewKey:
    record: AgentApiKey
    # The full key. It exists only in this answer.
    secret: str


class AgentKeyService:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    async def create(self, agent_name: str, expires_in_days: int | None, actor: str) -> NewKey:
        secret = keys.new_key()
        now = datetime.now(UTC)
        record = _record(secret, agent_name)
        record.created_at = now
        if expires_in_days is not None:
            record.expires_at = now + timedelta(days=expires_in_days)
        async with self._sessions.begin() as session:
            session.add(record)
            await session.flush()
            session.add(_audit("api_key.created", record, actor))
        return NewKey(record, secret)

    async def register_sample_key(self, secret: str, agent_name: str) -> None:
        """Make the key from .env known. One that was revoked stays revoked."""
        record = _record(secret, agent_name)
        async with self._sessions.begin() as session:
            added = await session.scalar(
                insert(AgentApiKey)
                .values(
                    agent_name=agent_name,
                    key_prefix=record.key_prefix,
                    key_salt=record.key_salt,
                    key_hash=record.key_hash,
                )
                .on_conflict_do_nothing(index_elements=[AgentApiKey.key_prefix])
                .returning(AgentApiKey.id)
            )
            if added:
                record.id = added
                session.add(_audit("api_key.created", record, "system:start-up"))

    async def find(self, secret: str) -> AgentApiKey | None:
        """The stored key that this secret belongs to, whatever its state."""
        prefix = keys.prefix_of(secret)
        if prefix is None:
            return None
        async with self._sessions() as session:
            record = await session.scalar(
                select(AgentApiKey).where(AgentApiKey.key_prefix == prefix)
            )
        salt, expected = (
            (record.key_salt, record.key_hash) if record else (_DUMMY_SALT, _DUMMY_HASH)
        )
        return record if keys.matches(secret, salt, expected) else None

    async def mark_used(self, key: AgentApiKey) -> None:
        now = datetime.now(UTC)
        if key.last_used_at is not None and now - key.last_used_at < LAST_USED_ACCURACY:
            return
        async with self._sessions.begin() as session:
            await session.execute(
                update(AgentApiKey).where(AgentApiKey.id == key.id).values(last_used_at=now)
            )

    async def list(self) -> list[AgentApiKey]:
        async with self._sessions() as session:
            return [
                *await session.scalars(
                    select(AgentApiKey).order_by(AgentApiKey.created_at.desc(), AgentApiKey.id)
                )
            ]

    async def count_by_state(self) -> dict[str, int]:
        now = datetime.now(UTC)
        found = Counter(state_of(key, now) for key in await self.list())
        return {state: found[state] for state in ("active", "expired", "revoked")}

    async def revoke(self, key: uuid.UUID | str, actor: str) -> AgentApiKey:
        """Switch a key off for good, by its id or prefix. Revoking twice changes nothing."""
        wanted = (
            AgentApiKey.id == key if isinstance(key, uuid.UUID) else AgentApiKey.key_prefix == key
        )
        async with self._sessions.begin() as session:
            record = await session.scalar(select(AgentApiKey).where(wanted).with_for_update())
            if record is None:
                raise ApiKeyNotFoundError
            if record.status != "revoked":
                record.status = "revoked"
                record.revoked_at = datetime.now(UTC)
                session.add(_audit("api_key.revoked", record, actor))
        return record


def _record(secret: str, agent_name: str) -> AgentApiKey:
    salt = keys.new_salt()
    return AgentApiKey(
        id=uuid.uuid4(),
        agent_name=agent_name,
        key_prefix=keys.prefix_of(secret),
        key_salt=salt,
        key_hash=keys.hash_key(secret, salt),
        status="active",
    )


def _audit(action: str, key: AgentApiKey, actor: str) -> AuditLog:
    return AuditLog(
        action=action,
        trigger_type="automatic" if actor.startswith("system:") else "manual",
        actor=actor,
        details={"agent_name": key.agent_name, "key_prefix": key.key_prefix},
    )
