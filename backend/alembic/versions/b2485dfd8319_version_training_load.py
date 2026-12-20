"""Separate unclassified legacy scores, original TSS and derived load."""

from alembic import op
import sqlalchemy as sa

revision = "b2485dfd8319"
down_revision = "a71c2e8f0b03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("legacy_training_stress_score", sa.Float()))
    op.add_column("activities", sa.Column("original_tss", sa.Float()))
    op.add_column("activities", sa.Column("tss_algorithm_version", sa.String(64)))
    op.add_column("activities", sa.Column("tss_method", sa.String(64)))
    op.add_column("activities", sa.Column("tss_quality_status", sa.String(32)))
    op.add_column("activities", sa.Column("tss_source_hash", sa.String(64)))
    op.add_column("activities", sa.Column("tss_calculated_at", sa.DateTime(timezone=True)))
    # Previous releases copied EPOC or estimates into this column. Never guess
    # that it came from Garmin, even when the value differs from current EPOC.
    op.execute(
        "UPDATE activities SET legacy_training_stress_score = training_stress_score, "
        "training_stress_score = NULL WHERE training_stress_score IS NOT NULL"
    )
    op.create_table(
        "daily_training_load",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("tss", sa.Float()),
        sa.Column("coverage_status", sa.String(32), nullable=False),
        sa.Column("ctl_state", sa.Float(), nullable=False),
        sa.Column("atl_state", sa.Float(), nullable=False),
        sa.Column("algorithm_version", sa.String(64), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("daily_training_load")
    op.execute(
        "UPDATE activities SET training_stress_score = "
        "COALESCE(legacy_training_stress_score, original_tss, training_stress_score)"
    )
    for column in (
        "legacy_training_stress_score", "original_tss", "tss_algorithm_version",
        "tss_method", "tss_quality_status", "tss_source_hash", "tss_calculated_at",
    ):
        op.drop_column("activities", column)
