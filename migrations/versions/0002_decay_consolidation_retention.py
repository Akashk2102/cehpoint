"""newer-fact precedence, decay, consolidation and retention flags

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("fact_key", sa.String(100)))
    op.add_column("events", sa.Column("superseded_by_id", sa.UUID()))
    op.add_column("events", sa.Column("superseded_at", sa.DateTime(timezone=True)))
    op.add_column("events", sa.Column("superseded_reason", sa.String(20)))
    # Only the pointer is cleared if the newer event is deleted. superseded_at still shows that
    # the event was replaced.
    op.create_foreign_key(
        op.f("fk_events_superseded_by_id_subject_id"),
        "events",
        "events",
        ["superseded_by_id", "subject_id"],
        ["id", "subject_id"],
        ondelete="SET NULL (superseded_by_id)",
    )
    op.create_check_constraint(
        op.f("ck_events_superseded_complete"),
        "events",
        "(superseded_at IS NULL) = (superseded_reason IS NULL)"
        " AND (superseded_by_id IS NULL OR superseded_at IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_events_superseded_reason_allowed"),
        "events",
        "superseded_reason IN ('fact_key', 'similar_text')",
    )
    op.create_index(op.f("ix_events_superseded_by_id"), "events", ["superseded_by_id"])
    op.create_index(op.f("ix_events_subject_id_fact_key"), "events", ["subject_id", "fact_key"])

    op.add_column(
        "memory_summaries",
        sa.Column("strength", sa.Float(), server_default=sa.text("1.0"), nullable=False),
    )
    op.add_column(
        "memory_summaries",
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "memory_summaries",
        sa.Column(
            "summarizer", sa.String(200), server_default=sa.text("'extractive'"), nullable=False
        ),
    )
    op.create_check_constraint(
        op.f("ck_memory_summaries_strength_range"),
        "memory_summaries",
        "strength BETWEEN 0 AND 1",
    )

    for flag in ("auto_consolidate", "replace_outdated"):
        op.add_column(
            "retention_policies",
            sa.Column(flag, sa.Boolean(), server_default=sa.text("false"), nullable=False),
        )
    op.execute(
        "UPDATE retention_policies SET auto_consolidate = true WHERE category = 'conversation'"
    )
    op.execute(
        "UPDATE retention_policies SET replace_outdated = true"
        " WHERE category IN ('contact_details', 'case_facts', 'preferences')"
    )


def downgrade() -> None:
    for flag in ("replace_outdated", "auto_consolidate"):
        op.drop_column("retention_policies", flag)
    op.drop_constraint(op.f("ck_memory_summaries_strength_range"), "memory_summaries")
    for column in ("summarizer", "occurred_at", "strength"):
        op.drop_column("memory_summaries", column)
    op.drop_index(op.f("ix_events_subject_id_fact_key"), "events")
    op.drop_index(op.f("ix_events_superseded_by_id"), "events")
    op.drop_constraint(op.f("ck_events_superseded_reason_allowed"), "events")
    op.drop_constraint(op.f("ck_events_superseded_complete"), "events")
    op.drop_constraint(op.f("fk_events_superseded_by_id_subject_id"), "events")
    for column in ("superseded_reason", "superseded_at", "superseded_by_id", "fact_key"):
        op.drop_column("events", column)
