"""Account pet, daily question responses and immutable growth issuance receipts."""
import sqlalchemy as sa

from alembic import op

revision = "0003_product"
down_revision = "0002_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("pets",
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("temperament", sa.String(16), nullable=False),
        sa.Column("creation_fingerprint", sa.String(64), nullable=False),
        sa.Column("initial_answers", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("growth_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(80), nullable=False),
        sa.Column("component", sa.String(24), nullable=False),
        sa.Column("awarded", sa.Boolean(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("decided", sa.Boolean(), nullable=False),
        sa.Column("awarded_date", sa.String(10)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "owner_id", "source", "source_id", "component", name="uq_growth_source"
        ),
    )
    op.create_index("ix_growth_events_owner_id", "growth_events", ["owner_id"])
    op.create_index("ix_growth_owner_day", "growth_events", ["owner_id", "awarded_date"])
    op.create_table("daily_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("provided_date", sa.String(10), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("pet_answer", sa.JSON()),
        sa.Column("rating", sa.String(16)),
        sa.Column("answer", sa.String(500)),
        sa.Column("rating_ever", sa.Boolean(), nullable=False),
        sa.Column("answer_ever", sa.Boolean(), nullable=False),
        sa.Column("learning_included", sa.Boolean(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "provided_date", "slot", name="uq_daily_owner_day_slot"))
    op.create_index("ix_daily_questions_owner_id", "daily_questions", ["owner_id"])
    op.create_table(
        "conversation_feedback",
        sa.Column(
            "conversation_id",
            sa.String(36),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("ratings", sa.JSON(), nullable=False),
        sa.Column("actual_choice", sa.String(500)),
        sa.Column("learning_included", sa.Boolean(), nullable=False))
    op.create_index("ix_conversation_feedback_owner_id", "conversation_feedback", ["owner_id"])


def downgrade():
    for name in ["conversation_feedback", "daily_questions", "growth_events", "pets"]:
        op.drop_table(name)
