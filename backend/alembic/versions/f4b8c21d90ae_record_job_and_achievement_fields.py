"""Utvid rekordjobb og prestasjonshendelser.

Revision ID: f4b8c21d90ae
Revises: e1c7a9b24d80
"""

from alembic import op
import sqlalchemy as sa

revision = "f4b8c21d90ae"
down_revision = "e1c7a9b24d80"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("record_achievements") as batch:
        batch.add_column(sa.Column("detected_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("record_index_jobs") as batch:
        batch.alter_column("status", existing_type=sa.String(length=20), type_=sa.String(length=32))
        batch.add_column(sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("failed_activity_ids", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("error_categories", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("checkpoint_activity_id", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("algorithm_version", sa.String(length=30), nullable=True))
        batch.add_column(sa.Column("finished_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("record_index_jobs") as batch:
        batch.drop_column("finished_at")
        batch.drop_column("algorithm_version")
        batch.drop_column("checkpoint_activity_id")
        batch.drop_column("error_categories")
        batch.drop_column("failed_activity_ids")
        batch.drop_column("skipped")
        batch.alter_column("status", existing_type=sa.String(length=32), type_=sa.String(length=20))
    with op.batch_alter_table("record_achievements") as batch:
        batch.drop_column("detected_at")
