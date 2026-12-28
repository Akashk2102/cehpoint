"""initial schema

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

DEFAULT_POLICIES = [
    {
        "category": "contact_details",
        "description": "Phone numbers, addresses and other ways to reach the person.",
        "ttl_days": 365,
        "half_life_days": 180,
    },
    {
        "category": "case_facts",
        "description": "Facts about the person's case, such as its status and price quotes.",
        "ttl_days": 1095,
        "half_life_days": 90,
    },
    {
        "category": "preferences",
        "description": "How the person likes to be served, such as language and call times.",
        "ttl_days": 730,
        "half_life_days": 120,
    },
    {
        "category": "conversation",
        "description": "Everyday messages with no lasting fact in them.",
        "ttl_days": 180,
        "half_life_days": 14,
    },
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("trigger_type", sa.String(length=20), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("subject_id", sa.UUID(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "trigger_type IN ('manual', 'automatic', 'erasure')",
            name=op.f("ck_audit_logs_trigger_type_allowed"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_subject_id"), "audit_logs", ["subject_id"], unique=False)
    op.create_table(
        "retention_policies",
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("ttl_days", sa.Integer(), nullable=False),
        sa.Column("half_life_days", sa.Double(), nullable=False),
        sa.Column("auto_delete", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "half_life_days > 0", name=op.f("ck_retention_policies_half_life_positive")
        ),
        sa.CheckConstraint("ttl_days > 0", name=op.f("ck_retention_policies_ttl_positive")),
        sa.PrimaryKeyConstraint("category", name=op.f("pk_retention_policies")),
    )
    op.create_table(
        "subjects",
        sa.Column("external_ref", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subjects")),
        sa.UniqueConstraint("external_ref", name=op.f("uq_subjects_external_ref")),
    )
    op.create_table(
        "erasure_requests",
        sa.Column("subject_id", sa.UUID(), nullable=True),
        sa.Column("subject_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("requested_by", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'failed')",
            name=op.f("ck_erasure_requests_status_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["subjects.id"],
            name=op.f("fk_erasure_requests_subject_id"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_erasure_requests")),
    )
    op.create_index(
        op.f("ix_erasure_requests_subject_id"), "erasure_requests", ["subject_id"], unique=False
    )
    op.create_table(
        "events",
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("session_id", sa.String(length=200), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("strength", sa.Float(), server_default=sa.text("1.0"), nullable=False),
        sa.Column("is_consolidated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("importance BETWEEN 0 AND 1", name=op.f("ck_events_importance_range")),
        sa.CheckConstraint("strength BETWEEN 0 AND 1", name=op.f("ck_events_strength_range")),
        sa.ForeignKeyConstraint(
            ["category"], ["retention_policies.category"], name=op.f("fk_events_category")
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"], ["subjects.id"], name=op.f("fk_events_subject_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sa.UniqueConstraint("id", "subject_id", name=op.f("uq_events_id_subject_id")),
    )
    op.create_index(op.f("ix_events_expires_at"), "events", ["expires_at"], unique=False)
    op.create_index(
        op.f("ix_events_subject_id_category"), "events", ["subject_id", "category"], unique=False
    )
    op.create_table(
        "memory_summaries",
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("importance", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "importance BETWEEN 0 AND 1", name=op.f("ck_memory_summaries_importance_range")
        ),
        sa.ForeignKeyConstraint(
            ["category"], ["retention_policies.category"], name=op.f("fk_memory_summaries_category")
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["subjects.id"],
            name=op.f("fk_memory_summaries_subject_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_summaries")),
        sa.UniqueConstraint("id", "subject_id", name=op.f("uq_memory_summaries_id_subject_id")),
    )
    op.create_index(
        op.f("ix_memory_summaries_expires_at"), "memory_summaries", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_memory_summaries_subject_id_category"),
        "memory_summaries",
        ["subject_id", "category"],
        unique=False,
    )
    op.create_table(
        "deletion_certificates",
        sa.Column("erasure_request_id", sa.UUID(), nullable=False),
        sa.Column("subject_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("events_deleted", sa.Integer(), nullable=False),
        sa.Column("embeddings_deleted", sa.Integer(), nullable=False),
        sa.Column("summaries_deleted", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["erasure_request_id"],
            ["erasure_requests.id"],
            name=op.f("fk_deletion_certificates_erasure_request_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deletion_certificates")),
        sa.UniqueConstraint(
            "erasure_request_id", name=op.f("uq_deletion_certificates_erasure_request_id")
        ),
    )
    op.create_table(
        "embeddings",
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("event_id", sa.UUID(), nullable=True),
        sa.Column("summary_id", sa.UUID(), nullable=True),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("vector", Vector(384), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "num_nonnulls(event_id, summary_id) = 1", name=op.f("ck_embeddings_one_owner")
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "subject_id"],
            ["events.id", "events.subject_id"],
            name=op.f("fk_embeddings_event_id_subject_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["summary_id", "subject_id"],
            ["memory_summaries.id", "memory_summaries.subject_id"],
            name=op.f("fk_embeddings_summary_id_subject_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embeddings")),
        sa.UniqueConstraint("event_id", name=op.f("uq_embeddings_event_id")),
        sa.UniqueConstraint("summary_id", name=op.f("uq_embeddings_summary_id")),
    )
    op.create_index(op.f("ix_embeddings_subject_id"), "embeddings", ["subject_id"], unique=False)
    op.create_index(
        "ix_embeddings_vector_hnsw",
        "embeddings",
        ["vector"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"vector": "vector_cosine_ops"},
    )
    op.create_table(
        "summary_source_links",
        sa.Column("summary_id", sa.UUID(), nullable=False),
        sa.Column("event_id", sa.UUID(), nullable=False),
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["event_id", "subject_id"],
            ["events.id", "events.subject_id"],
            name=op.f("fk_summary_source_links_event_id_subject_id"),
            initially="DEFERRED",
            deferrable=True,
        ),
        sa.ForeignKeyConstraint(
            ["summary_id", "subject_id"],
            ["memory_summaries.id", "memory_summaries.subject_id"],
            name=op.f("fk_summary_source_links_summary_id_subject_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("summary_id", "event_id", name=op.f("pk_summary_source_links")),
    )
    op.create_index(
        op.f("ix_summary_source_links_event_id"), "summary_source_links", ["event_id"], unique=False
    )

    policies = sa.table(
        "retention_policies",
        sa.column("category", sa.String),
        sa.column("description", sa.Text),
        sa.column("ttl_days", sa.Integer),
        sa.column("half_life_days", sa.Double),
    )
    op.bulk_insert(policies, DEFAULT_POLICIES)

    op.execute(
        """
        CREATE FUNCTION reject_audit_log_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only';
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_log_change()
        """
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_summary_source_links_event_id"), table_name="summary_source_links")
    op.drop_table("summary_source_links")
    op.drop_index(
        "ix_embeddings_vector_hnsw",
        table_name="embeddings",
        postgresql_using="hnsw",
        postgresql_ops={"vector": "vector_cosine_ops"},
    )
    op.drop_index(op.f("ix_embeddings_subject_id"), table_name="embeddings")
    op.drop_table("embeddings")
    op.drop_table("deletion_certificates")
    op.drop_index(op.f("ix_memory_summaries_subject_id_category"), table_name="memory_summaries")
    op.drop_index(op.f("ix_memory_summaries_expires_at"), table_name="memory_summaries")
    op.drop_table("memory_summaries")
    op.drop_index(op.f("ix_events_subject_id_category"), table_name="events")
    op.drop_index(op.f("ix_events_expires_at"), table_name="events")
    op.drop_table("events")
    op.drop_index(op.f("ix_erasure_requests_subject_id"), table_name="erasure_requests")
    op.drop_table("erasure_requests")
    op.drop_table("subjects")
    op.drop_table("retention_policies")
    op.drop_index(op.f("ix_audit_logs_subject_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_created_at"), table_name="audit_logs")
    op.drop_table("audit_logs")
    op.execute("DROP FUNCTION reject_audit_log_change()")
