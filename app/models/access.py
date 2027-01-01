"""Who may use the service, and what the maintenance jobs did."""

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, String, func
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UuidPrimaryKey


class AgentApiKey(UuidPrimaryKey, CreatedAt, Base):
    """One agent's key. Only a salted hash is stored, so a key cannot be read back."""

    __tablename__ = "agent_api_keys"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'revoked')", name="status_allowed"),
        CheckConstraint("(status = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_complete"),
    )

    agent_name: Mapped[str] = mapped_column(String(60))
    # The readable start of the key. It identifies the key in lists and logs, and is not secret.
    key_prefix: Mapped[str] = mapped_column(String(20), unique=True)
    key_salt: Mapped[str] = mapped_column(String(32))
    key_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default=sql("'active'")
    )
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class JobRun(UuidPrimaryKey, Base):
    """One run of a maintenance job, saved when it starts and completed when it ends."""

    __tablename__ = "job_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'completed', 'failed')", name="status_allowed"),
        CheckConstraint("trigger_type IN ('manual', 'automatic')", name="trigger_type_allowed"),
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="finished_complete"),
        Index(None, "started_at"),
    )

    job_name: Mapped[str] = mapped_column(String(50))
    trigger_type: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(20), default="running", server_default=sql("'running'")
    )
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    duration_ms: Mapped[float | None]
    counts: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=sql("'{}'::jsonb")
    )
    # The kind of error only. Its message could repeat stored data.
    error: Mapped[str | None] = mapped_column(String(200))
