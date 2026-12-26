"""Legg til versjonerte dashboard-snapshots.

Revision ID: a91c4e7b20d1
Revises: f4b8c21d90ae
"""

from alembic import op
import sqlalchemy as sa

revision = "a91c4e7b20d1"
down_revision = "f4b8c21d90ae"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_snapshots",
        sa.Column("snapshot_id", sa.String(length=40), primary_key=True),
        sa.Column("profile_id", sa.String(length=40), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(), nullable=False),
        sa.Column("data_version", sa.String(length=160), nullable=False),
        sa.Column("activity_version", sa.String(length=80), nullable=True),
        sa.Column("health_version", sa.String(length=80), nullable=True),
        sa.Column("goal_version", sa.String(length=80), nullable=True),
        sa.Column("plan_version", sa.String(length=80), nullable=True),
        sa.Column("model_version", sa.String(length=40), nullable=True),
        sa.Column("algorithm_version", sa.String(length=40), nullable=True),
        sa.Column("calculation_mode", sa.String(length=20), nullable=False),
        sa.Column("quality_status", sa.String(length=30), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_type", sa.String(length=80), nullable=True),
        sa.Column("job_id", sa.String(length=40), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "as_of_date",
            "calculation_mode",
            "data_version",
            name="uq_dashboard_snapshot_version",
        ),
    )
    op.create_index("ix_dashboard_snapshots_as_of_date", "dashboard_snapshots", ["as_of_date"])
    op.create_index("ix_dashboard_snapshots_data_version", "dashboard_snapshots", ["data_version"])
    op.create_index("ix_dashboard_snapshots_status", "dashboard_snapshots", ["status"])


def downgrade() -> None:
    op.drop_index("ix_dashboard_snapshots_status", table_name="dashboard_snapshots")
    op.drop_index("ix_dashboard_snapshots_data_version", table_name="dashboard_snapshots")
    op.drop_index("ix_dashboard_snapshots_as_of_date", table_name="dashboard_snapshots")
    op.drop_table("dashboard_snapshots")
