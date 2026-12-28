"""Legg til varige analyseresultater.

Revision ID: c7d1e4a82b90
Revises: b4e7c19a62d0
"""

from alembic import op
import sqlalchemy as sa

revision = "c7d1e4a82b90"
down_revision = "b4e7c19a62d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysis_result_snapshots",
        sa.Column("snapshot_id", sa.String(length=40), primary_key=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("cache_key", sa.String(length=240), nullable=False),
        sa.Column("period", sa.String(length=20), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("params", sa.JSON(), nullable=True),
        sa.Column("calculated_at", sa.DateTime(), nullable=False),
        sa.Column("data_version", sa.String(length=160), nullable=False),
        sa.Column("algorithm_version", sa.String(length=40), nullable=True),
        sa.Column("model_version", sa.String(length=40), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_type", sa.String(length=80), nullable=True),
        sa.Column("job_id", sa.String(length=40), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "kind",
            "cache_key",
            "data_version",
            name="uq_analysis_result_snapshot_version",
        ),
    )
    op.create_index("ix_analysis_result_snapshots_kind", "analysis_result_snapshots", ["kind"])
    op.create_index("ix_analysis_result_snapshots_cache_key", "analysis_result_snapshots", ["cache_key"])
    op.create_index("ix_analysis_result_snapshots_data_version", "analysis_result_snapshots", ["data_version"])
    op.create_index("ix_analysis_result_snapshots_status", "analysis_result_snapshots", ["status"])


def downgrade() -> None:
    op.drop_index("ix_analysis_result_snapshots_status", table_name="analysis_result_snapshots")
    op.drop_index("ix_analysis_result_snapshots_data_version", table_name="analysis_result_snapshots")
    op.drop_index("ix_analysis_result_snapshots_cache_key", table_name="analysis_result_snapshots")
    op.drop_index("ix_analysis_result_snapshots_kind", table_name="analysis_result_snapshots")
    op.drop_table("analysis_result_snapshots")
