"""What the service remembers: people, events, summaries, and their embeddings."""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.embedding_model import EMBEDDING_DIM
from app.models.base import Base, CreatedAt, UuidPrimaryKey


class Subject(UuidPrimaryKey, CreatedAt, Base):
    """A person whose memories we hold."""

    __tablename__ = "subjects"

    external_ref: Mapped[str] = mapped_column(String(200), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))


class Event(UuidPrimaryKey, CreatedAt, Base):
    """One remembered fact or message."""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("importance BETWEEN 0 AND 1", name="importance_range"),
        CheckConstraint("strength BETWEEN 0 AND 1", name="strength_range"),
        CheckConstraint(
            "(superseded_at IS NULL) = (superseded_reason IS NULL)"
            " AND (superseded_by_id IS NULL OR superseded_at IS NOT NULL)",
            name="superseded_complete",
        ),
        CheckConstraint(
            "superseded_reason IN ('fact_key', 'similar_text')", name="superseded_reason_allowed"
        ),
        ForeignKeyConstraint(
            ["superseded_by_id", "subject_id"],
            ["events.id", "events.subject_id"],
            ondelete="SET NULL (superseded_by_id)",
        ),
        Index(None, "superseded_by_id"),
        Index(None, "subject_id", "fact_key"),
        # Target of the composite foreign keys that stop memories of two people from mixing.
        UniqueConstraint("id", "subject_id"),
        Index(None, "subject_id", "category"),
        Index(None, "expires_at"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(ForeignKey("retention_policies.category"))
    # The caller's name for the fact, such as preferred_language. The newest one is current.
    fact_key: Mapped[str | None] = mapped_column(String(100))
    session_id: Mapped[str | None] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    # "metadata" is reserved by SQLAlchemy, so only the Python attribute has another name.
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    source: Mapped[str] = mapped_column(String(100))
    importance: Mapped[float] = mapped_column(Float)
    # Starts at 1. The decay job lowers it over time.
    strength: Mapped[float] = mapped_column(Float, default=1.0, server_default=text("1.0"))
    is_consolidated: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # When it happened, which can be earlier than created_at. Age and expiry count from here.
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime | None]
    # Set when a newer event replaced this one. Always points at the newest version.
    superseded_by_id: Mapped[uuid.UUID | None]
    superseded_at: Mapped[datetime | None]
    superseded_reason: Mapped[str | None] = mapped_column(String(20))


class MemorySummary(UuidPrimaryKey, CreatedAt, Base):
    """A shorter text derived from several events."""

    __tablename__ = "memory_summaries"
    __table_args__ = (
        CheckConstraint("strength BETWEEN 0 AND 1", name="strength_range"),
        CheckConstraint("importance BETWEEN 0 AND 1", name="importance_range"),
        UniqueConstraint("id", "subject_id"),
        Index(None, "subject_id", "category"),
        Index(None, "expires_at"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(ForeignKey("retention_policies.category"))
    summary_text: Mapped[str] = mapped_column(Text)
    # How the text was made: "extractive", or "ollama:" and the model name.
    summarizer: Mapped[str] = mapped_column(String(200), server_default=text("'extractive'"))
    importance: Mapped[float] = mapped_column(Float)
    strength: Mapped[float] = mapped_column(Float, default=1.0, server_default=text("1.0"))
    # The time of the latest source event.
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The earliest expiry among the source events, so a summary never outlives its sources.
    expires_at: Mapped[datetime | None]


class SummarySourceLink(CreatedAt, Base):
    """Records which events a summary was made from.

    The event key has no cascade and is checked at commit. An erasure that removes an event but
    leaves a summary derived from it is therefore rejected by the database itself.
    """

    __tablename__ = "summary_source_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["summary_id", "subject_id"],
            ["memory_summaries.id", "memory_summaries.subject_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["event_id", "subject_id"],
            ["events.id", "events.subject_id"],
            deferrable=True,
            initially="DEFERRED",
        ),
        Index(None, "event_id"),
    )

    summary_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    subject_id: Mapped[uuid.UUID]


class Embedding(UuidPrimaryKey, CreatedAt, Base):
    """The vector for exactly one event or one summary. Deleted together with it."""

    __tablename__ = "embeddings"
    __table_args__ = (
        CheckConstraint("num_nonnulls(event_id, summary_id) = 1", name="one_owner"),
        ForeignKeyConstraint(
            ["event_id", "subject_id"], ["events.id", "events.subject_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["summary_id", "subject_id"],
            ["memory_summaries.id", "memory_summaries.subject_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("event_id"),
        UniqueConstraint("summary_id"),
        Index(None, "subject_id"),
        Index(
            "ix_embeddings_vector_hnsw",
            "vector",
            postgresql_using="hnsw",
            postgresql_ops={"vector": "vector_cosine_ops"},
        ),
    )

    subject_id: Mapped[uuid.UUID]
    event_id: Mapped[uuid.UUID | None]
    summary_id: Mapped[uuid.UUID | None]
    model_name: Mapped[str] = mapped_column(String(200))
    vector: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
