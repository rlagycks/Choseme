"""Add age confirmation, training consent columns to pets, and preference_corrections."""
import sqlalchemy as sa

from alembic import op

revision = "0004_tastes_and_consent"
down_revision = "0003_product"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "pets",
        sa.Column("age_confirmed", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "pets",
        sa.Column(
            "shared_training_consent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "pets",
        sa.Column("consent_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "preference_corrections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("taste_key", sa.String(120), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "taste_key", name="uq_correction_owner_key"),
    )
    op.create_index(
        "ix_preference_corrections_owner_id", "preference_corrections", ["owner_id"]
    )


def downgrade():
    op.drop_table("preference_corrections")
    with op.batch_alter_table("pets") as batch_op:
        batch_op.drop_column("consent_updated_at")
        batch_op.drop_column("shared_training_consent")
        batch_op.drop_column("age_confirmed")
