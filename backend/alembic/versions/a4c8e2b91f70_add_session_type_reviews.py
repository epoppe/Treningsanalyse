"""Lagre manuell vurdering av økttype uten å endre treningsfeedback."""

from alembic import op
import sqlalchemy as sa

revision = "a4c8e2b91f70"
down_revision = "f3a91c0e7b44"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_type_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("manual_session_type", sa.String(length=64), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column(
            "reviewed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("predicted_session_type_at_review", sa.String(length=64), nullable=True),
        sa.Column("predicted_confidence_at_review", sa.Float(), nullable=True),
        sa.Column("classifier_version_at_review", sa.String(length=64), nullable=True),
        sa.Column("classification_source_at_review", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.activity_id"]),
        sa.UniqueConstraint("activity_id", name="uq_session_type_review_activity"),
    )


def downgrade() -> None:
    op.drop_table("session_type_reviews")
