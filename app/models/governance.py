"""Rules and records: retention, erasure, and the audit trail."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, String, Text, func
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UuidPrimaryKey


class RetentionPolicy(Base):
    """How long one category of memory is kept and how quickly it fades."""

    __tablename__ = "retention_policies"
    __table_args__ = (
        CheckConstraint("ttl_days > 0", name="ttl_positive"),
        CheckConstraint("half_life_days > 0", name="half_life_positive"),
    )

    category: Mapped[str] = mapped_column(String(50), primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    ttl_days: Mapped[int]
    half_life_days: Mapped[float]
    auto_delete: Mapped[bool] = mapped_column(default=True, server_default=sql("true"))
    auto_consolidate: Mapped[bool] = mapped_column(default=False, server_default=sql("false"))
    # Whether a newer fact of this category can replace an older one.
    replace_outdated: Mapped[bool] = mapped_column(default=False, server_default=sql("false"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ErasureRequest(UuidPrimaryKey, Base):
    """A request to forget a person. Outlives the person's own row."""

    __tablename__ = "erasure_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'completed', 'failed')", name="status_allowed"),
        Index(None, "subject_id"),
    )

    subject_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL")
    )
    # A keyed hash, so the record can be matched to a person later without storing who it was.
    subject_fingerprint: Mapped[str] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default=sql("'pending'")
    )
    requested_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]


class DeletionCertificate(UuidPrimaryKey, Base):
    """Proof of what one erasure removed. Holds counts only, never the erased content."""

    __tablename__ = "deletion_certificates"

    erasure_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("erasure_requests.id"), unique=True
    )
    subject_fingerprint: Mapped[str] = mapped_column(String(64))
    events_deleted: Mapped[int]
    embeddings_deleted: Mapped[int]
    summaries_deleted: Mapped[int]
    content_hash: Mapped[str] = mapped_column(String(64))
    issued_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditLog(CreatedAt, Base):
    """Append-only history. A database trigger blocks updates, deletes and truncation."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('manual', 'automatic', 'erasure')", name="trigger_type_allowed"
        ),
        Index(None, "subject_id"),
        Index(None, "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    action: Mapped[str] = mapped_column(String(100))
    trigger_type: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(200))
    # Deliberately not a foreign key: the trail must survive erasure of the person.
    subject_id: Mapped[uuid.UUID | None]
    # Counts, ids and categories only, never memory content.
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=sql("'{}'::jsonb")
    )
