"""Legg til konteksttabeller for Garmin Personal API.

Revision ID: a8f3c1e70b24
Revises: c7d1e4a82b90
"""

from alembic import op
import sqlalchemy as sa

revision = "a8f3c1e70b24"
down_revision = "c7d1e4a82b90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "garmin_personal_hr_zones",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("sport", sa.String(length=32), nullable=False),
        sa.Column("snapshot_key", sa.String(length=64), nullable=False),
        sa.Column("training_method", sa.String(length=32), nullable=True),
        sa.Column("zone1_floor", sa.Integer(), nullable=True),
        sa.Column("zone2_floor", sa.Integer(), nullable=True),
        sa.Column("zone3_floor", sa.Integer(), nullable=True),
        sa.Column("zone4_floor", sa.Integer(), nullable=True),
        sa.Column("zone5_floor", sa.Integer(), nullable=True),
        sa.Column("max_heart_rate_used", sa.Integer(), nullable=True),
        sa.Column("resting_heart_rate_used", sa.Integer(), nullable=True),
        sa.Column("lactate_threshold_heart_rate_used", sa.Integer(), nullable=True),
        sa.Column("resting_hr_auto_update_used", sa.Integer(), nullable=True),
        sa.Column("unit", sa.String(length=16), nullable=True),
        sa.Column("unit_status", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.UniqueConstraint("sport", "snapshot_key", name="uq_garmin_personal_hr_zone_snapshot"),
    )
    op.create_index("ix_garmin_personal_hr_zones_sport", "garmin_personal_hr_zones", ["sport"])

    op.create_table(
        "garmin_personal_weight",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("record_key", sa.String(length=128), nullable=False),
        sa.Column("calendar_date", sa.Date(), nullable=False),
        sa.Column("measured_at_utc", sa.DateTime(), nullable=True),
        sa.Column("weight_kg", sa.Float(), nullable=True),
        sa.Column("bmi", sa.Float(), nullable=True),
        sa.Column("body_fat", sa.Float(), nullable=True),
        sa.Column("body_water", sa.Float(), nullable=True),
        sa.Column("bone_mass_raw", sa.Integer(), nullable=True),
        sa.Column("muscle_mass_raw", sa.Integer(), nullable=True),
        sa.Column("visceral_fat", sa.Integer(), nullable=True),
        sa.Column("metabolic_age", sa.Float(), nullable=True),
        sa.Column("composition_unit_status", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source", "record_key", name="uq_garmin_personal_weight_record"),
    )
    op.create_index("ix_garmin_personal_weight_calendar_date", "garmin_personal_weight", ["calendar_date"])

    op.create_table(
        "garmin_personal_workouts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("workout_index", sa.Integer(), nullable=False),
        sa.Column("workout_name", sa.String(length=255), nullable=True),
        sa.Column("sport", sa.String(length=64), nullable=True),
        sa.Column("manufacturer", sa.String(length=64), nullable=True),
        sa.Column("time_created", sa.String(length=64), nullable=True),
        sa.Column("workout_phrase", sa.String(length=255), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=True),
        sa.Column("link_status", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("activity_id", "workout_index", name="uq_garmin_personal_workout_activity_index"),
    )
    op.create_index("ix_garmin_personal_workouts_activity_id", "garmin_personal_workouts", ["activity_id"])

    op.create_table(
        "garmin_personal_workout_checks",
        sa.Column("activity_id", sa.String(length=255), primary_key=True),
        sa.Column("workout_count", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "garmin_personal_sleep_extras",
        sa.Column("calendar_date", sa.Date(), primary_key=True),
        sa.Column("sleep_time_seconds", sa.Integer(), nullable=True),
        sa.Column("nap_time_seconds", sa.Integer(), nullable=True),
        sa.Column("sleep_need_baseline", sa.Integer(), nullable=True),
        sa.Column("sleep_need_actual", sa.Integer(), nullable=True),
        sa.Column("sleep_need_unit_status", sa.String(length=32), nullable=False),
        sa.Column("sleep_window_confirmation", sa.String(length=64), nullable=True),
        sa.Column("sleep_from_device", sa.Integer(), nullable=True),
        sa.Column("naps", sa.JSON(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_endpoint", sa.String(length=255), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("garmin_personal_sleep_extras")
    op.drop_table("garmin_personal_workout_checks")
    op.drop_index("ix_garmin_personal_workouts_activity_id", table_name="garmin_personal_workouts")
    op.drop_table("garmin_personal_workouts")
    op.drop_index("ix_garmin_personal_weight_calendar_date", table_name="garmin_personal_weight")
    op.drop_table("garmin_personal_weight")
    op.drop_index("ix_garmin_personal_hr_zones_sport", table_name="garmin_personal_hr_zones")
    op.drop_table("garmin_personal_hr_zones")
