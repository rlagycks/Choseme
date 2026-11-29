"""Persist local conversations, recommendation jobs and versioned catalog."""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "conversations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("active_request_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_conversations_owner_id", "conversations", ["owner_id"])
    op.create_table(
        "recommendation_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column(
            "conversation_id", sa.String(36), sa.ForeignKey("conversations.id"), nullable=False
        ),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recommendation_jobs_owner_id", "recommendation_jobs", ["owner_id"])
    op.create_index(
        "ix_recommendation_jobs_conversation_id", "recommendation_jobs", ["conversation_id"]
    )
    op.create_index("ix_jobs_status_created", "recommendation_jobs", ["status", "created_at"])
    op.create_table(
        "catalog_candidates",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("domain", sa.String(16), nullable=False),
        sa.Column("version", sa.String(80), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_index("ix_catalog_candidates_domain", "catalog_candidates", ["domain"])


def downgrade():
    op.drop_table("catalog_candidates")
    op.drop_table("recommendation_jobs")
    op.drop_table("conversations")
