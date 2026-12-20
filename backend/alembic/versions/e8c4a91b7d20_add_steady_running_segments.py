"""Lagre beregnede stabile løpssegmenter per aktivitet."""

from alembic import op
import sqlalchemy as sa

revision = "e8c4a91b7d20"
down_revision = "c13644d93e71"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "steady_running_segment_state",
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("algorithm_version", sa.String(length=64), nullable=True),
        sa.Column("source_hash", sa.String(length=64), nullable=True),
        sa.Column("parameter_hash", sa.String(length=64), nullable=True),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("segment_count", sa.Integer(), nullable=False),
        sa.Column("grade_unknown_count", sa.Integer(), nullable=False),
        sa.Column("approved_duration_seconds", sa.Float(), nullable=False),
        sa.Column("approved_distance_m", sa.Float(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_attempt_status", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.activity_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("activity_id"),
    )
    op.create_table(
        "steady_running_segments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("start_timestamp", sa.String(length=64), nullable=False),
        sa.Column("end_timestamp", sa.String(length=64), nullable=False),
        sa.Column("start_offset_seconds", sa.Float(), nullable=False),
        sa.Column("end_offset_seconds", sa.Float(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=True),
        sa.Column("mean_speed_mps", sa.Float(), nullable=True),
        sa.Column("speed_cv_pct", sa.Float(), nullable=True),
        sa.Column("mean_heart_rate", sa.Float(), nullable=True),
        sa.Column("median_heart_rate", sa.Float(), nullable=True),
        sa.Column("heart_rate_mad", sa.Float(), nullable=True),
        sa.Column("heart_rate_drift_bpm", sa.Float(), nullable=True),
        sa.Column("mean_grade_pct", sa.Float(), nullable=True),
        sa.Column("median_grade_pct", sa.Float(), nullable=True),
        sa.Column("grade_variability", sa.Float(), nullable=True),
        sa.Column("elevation_gain_m", sa.Float(), nullable=True),
        sa.Column("elevation_loss_m", sa.Float(), nullable=True),
        sa.Column("mean_cadence", sa.Float(), nullable=True),
        sa.Column("mean_temperature", sa.Float(), nullable=True),
        sa.Column("heart_rate_coverage_pct", sa.Float(), nullable=True),
        sa.Column("speed_coverage_pct", sa.Float(), nullable=True),
        sa.Column("grade_unknown", sa.Boolean(), nullable=False),
        sa.Column("quality_flags", sa.JSON(), nullable=True),
        sa.Column("algorithm_version", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.activity_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("activity_id", "segment_index", name="uq_steady_running_segment_activity_index"),
    )
    op.create_index(
        "ix_steady_running_segments_activity_id",
        "steady_running_segments",
        ["activity_id"],
    )
    op.create_index(
        "ix_steady_running_segments_mean_speed_mps",
        "steady_running_segments",
        ["mean_speed_mps"],
    )
    op.create_index(
        "ix_steady_running_segments_speed_grade",
        "steady_running_segments",
        ["mean_speed_mps", "grade_unknown"],
    )


def downgrade() -> None:
    op.drop_index("ix_steady_running_segments_speed_grade", table_name="steady_running_segments")
    op.drop_index("ix_steady_running_segments_mean_speed_mps", table_name="steady_running_segments")
    op.drop_index("ix_steady_running_segments_activity_id", table_name="steady_running_segments")
    op.drop_table("steady_running_segments")
    op.drop_table("steady_running_segment_state")
