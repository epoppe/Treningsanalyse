"""Add Garmin health timeseries, daily wellness aggregates and history checkpoints.

Revision ID: b7e1c4a92d10
Revises: a4c8e2b91f70
"""

from alembic import op
import sqlalchemy as sa

revision = "b7e1c4a92d10"
down_revision = "a4c8e2b91f70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "garmin_health_timeseries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("calendar_date", sa.Date(), nullable=False),
        sa.Column("metric_type", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("measurement_unit", sa.String(length=32), nullable=True),
        sa.Column("timestamp_unit", sa.String(length=32), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("invalid_sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_sample_utc", sa.DateTime(), nullable=True),
        sa.Column("last_sample_utc", sa.DateTime(), nullable=True),
        sa.Column("nominal_interval_seconds", sa.Float(), nullable=True),
        sa.Column("coverage_status", sa.String(length=32), nullable=False, server_default="unknown"),
        sa.Column("quality_flags", sa.JSON(), nullable=True),
        sa.Column("samples", sa.JSON(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("calendar_date", "metric_type", name="uq_garmin_health_timeseries_day_metric"),
    )
    op.create_index("ix_garmin_health_timeseries_calendar_date", "garmin_health_timeseries", ["calendar_date"])
    op.create_index("ix_garmin_health_timeseries_metric_type", "garmin_health_timeseries", ["metric_type"])

    op.create_table(
        "garmin_daily_wellness",
        sa.Column("calendar_date", sa.Date(), primary_key=True),
        sa.Column("steps", sa.Integer(), nullable=True),
        sa.Column("step_goal", sa.Integer(), nullable=True),
        sa.Column("steps_source", sa.String(length=64), nullable=True),
        sa.Column("intensity_moderate_minutes", sa.Float(), nullable=True),
        sa.Column("intensity_vigorous_minutes", sa.Float(), nullable=True),
        sa.Column("intensity_weighted_minutes", sa.Float(), nullable=True),
        sa.Column("intensity_weekly_goal", sa.Float(), nullable=True),
        sa.Column("intensity_source", sa.String(length=64), nullable=True),
        sa.Column("source_endpoint", sa.String(length=255), nullable=True),
        sa.Column("coverage_status", sa.String(length=32), nullable=True),
        sa.Column("quality_flags", sa.JSON(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "garmin_history_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_key", sa.String(length=128), nullable=False),
        sa.Column("metric_type", sa.String(length=64), nullable=False),
        sa.Column("last_completed_date", sa.Date(), nullable=True),
        sa.Column("last_activity_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("garmin_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_key", "metric_type", name="uq_garmin_history_checkpoint_job_metric"),
    )
    op.create_index("ix_garmin_history_checkpoints_job_key", "garmin_history_checkpoints", ["job_key"])

    op.drop_index("idx_activities_missing_training_effect", table_name="activities")
    op.create_index(
        "idx_activities_missing_training_effect",
        "activities",
        ["start_time"],
        sqlite_where=sa.text("total_training_effect IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("idx_activities_missing_training_effect", table_name="activities")
    op.create_index(
        "idx_activities_missing_training_effect",
        "activities",
        ["start_time"],
        sqlite_where=sa.text("(total_training_effect IS NULL OR total_training_effect <= 0)"),
    )
    op.drop_index("ix_garmin_history_checkpoints_job_key", table_name="garmin_history_checkpoints")
    op.drop_table("garmin_history_checkpoints")
    op.drop_table("garmin_daily_wellness")
    op.drop_index("ix_garmin_health_timeseries_metric_type", table_name="garmin_health_timeseries")
    op.drop_index("ix_garmin_health_timeseries_calendar_date", table_name="garmin_health_timeseries")
    op.drop_table("garmin_health_timeseries")
