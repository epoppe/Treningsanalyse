"""Lagre tid over nøyaktig segmentlengde.

Revision ID: b4e7c19a62d0
Revises: c2e8a14b70d3
"""

from alembic import op
import sqlalchemy as sa

revision = "b4e7c19a62d0"
down_revision = "c2e8a14b70d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("segment_efforts", sa.Column("equal_length_seconds", sa.Float(), nullable=True))
    op.add_column(
        "segment_efforts",
        sa.Column("equal_length_computed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("segment_efforts", "equal_length_computed")
    op.drop_column("segment_efforts", "equal_length_seconds")
