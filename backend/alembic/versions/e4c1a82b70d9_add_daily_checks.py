"""Legg til valgfri dagsjekk.

Revision ID: e4c1a82b70d9
Revises: d6e2a91c4b70
"""

from alembic import op
import sqlalchemy as sa

revision = "e4c1a82b70d9"
down_revision = "d6e2a91c4b70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_checks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("check_date", sa.Date(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("surplus", sa.Integer(), nullable=True),
        sa.Column("legs", sa.String(length=32), nullable=True),
        sa.Column("pain", sa.Integer(), nullable=True),
        sa.Column("illness", sa.Boolean(), nullable=True),
        sa.Column("available_minutes", sa.Integer(), nullable=True),
    )
    op.create_index("idx_daily_check_day", "daily_checks", ["check_date", "recorded_at"])


def downgrade() -> None:
    op.drop_index("idx_daily_check_day", table_name="daily_checks")
    op.drop_table("daily_checks")
