"""Legg til personlig rekordarkiv.

Revision ID: e1c7a9b24d80
Revises: d9a1f4c82e15
"""

from alembic import op
import sqlalchemy as sa

revision = "e1c7a9b24d80"
down_revision = "d9a1f4c82e15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "record_definitions",
        sa.Column("record_definition_id", sa.String(length=80), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("sport_type", sa.String(length=40), nullable=False),
        sa.Column("metric", sa.String(length=40), nullable=False),
        sa.Column("optimization_direction", sa.String(length=16), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("minimum_prior_distance_m", sa.Float(), nullable=True),
        sa.Column("minimum_prior_duration_seconds", sa.Float(), nullable=True),
        sa.Column("maximum_average_hr", sa.Float(), nullable=True),
        sa.Column("target_speed", sa.Float(), nullable=True),
        sa.Column("speed_tolerance", sa.Float(), nullable=True),
        sa.Column("route_id", sa.String(length=40), nullable=True),
        sa.Column("segment_id", sa.String(length=40), nullable=True),
        sa.Column("direction", sa.String(length=16), nullable=True),
        sa.Column("start_type", sa.String(length=30), nullable=True),
        sa.Column("quality_policy", sa.String(length=30), nullable=True),
        sa.Column("time_basis", sa.String(length=20), nullable=True),
        sa.Column("adjustment_type", sa.String(length=40), nullable=True),
        sa.Column("definition_version", sa.String(length=30), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
    )
    op.create_index("ix_record_definitions_category", "record_definitions", ["category"])

    op.create_table(
        "record_candidates",
        sa.Column("candidate_id", sa.String(length=40), primary_key=True),
        sa.Column("record_definition_id", sa.String(length=80), sa.ForeignKey("record_definitions.record_definition_id"), nullable=False),
        sa.Column("activity_id", sa.String(length=255), sa.ForeignKey("activities.activity_id"), nullable=False),
        sa.Column("effort_id", sa.String(length=40), nullable=True),
        sa.Column("effort_key", sa.String(length=80), nullable=False),
        sa.Column("activity_date", sa.Date(), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(), nullable=True),
        sa.Column("end_timestamp", sa.DateTime(), nullable=True),
        sa.Column("start_elapsed_s", sa.Float(), nullable=True),
        sa.Column("end_elapsed_s", sa.Float(), nullable=True),
        sa.Column("start_distance_m", sa.Float(), nullable=True),
        sa.Column("end_distance_m", sa.Float(), nullable=True),
        sa.Column("elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("moving_seconds", sa.Float(), nullable=True),
        sa.Column("distance_m", sa.Float(), nullable=True),
        sa.Column("metric_value", sa.Float(), nullable=True),
        sa.Column("average_hr", sa.Float(), nullable=True),
        sa.Column("maximum_hr", sa.Float(), nullable=True),
        sa.Column("average_speed", sa.Float(), nullable=True),
        sa.Column("average_power", sa.Float(), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("elevation_gain", sa.Float(), nullable=True),
        sa.Column("elevation_loss", sa.Float(), nullable=True),
        sa.Column("quality_status", sa.String(length=30), nullable=False),
        sa.Column("quality_flags", sa.JSON(), nullable=True),
        sa.Column("source_type", sa.String(length=40), nullable=False),
        sa.Column("source_data_hash", sa.String(length=64), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=False),
        sa.Column("definition_version", sa.String(length=30), nullable=False),
        sa.Column("model_version", sa.String(length=40), nullable=True),
        sa.Column("prior_distance_m", sa.Float(), nullable=True),
        sa.Column("prior_elapsed_s", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("record_definition_id", "activity_id", "effort_key", name="uq_record_candidate_effort"),
    )
    op.create_index("ix_record_candidates_record_definition_id", "record_candidates", ["record_definition_id"])
    op.create_index("ix_record_candidates_activity_id", "record_candidates", ["activity_id"])
    op.create_index("ix_record_candidates_activity_date", "record_candidates", ["activity_date"])
    op.create_index("ix_record_candidates_quality_status", "record_candidates", ["quality_status"])
    op.create_index("ix_record_candidates_def_date", "record_candidates", ["record_definition_id", "activity_date"])

    op.create_table(
        "record_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("record_definition_id", sa.String(length=80), nullable=False),
        sa.Column("candidate_id", sa.String(length=40), nullable=False),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("achieved_date", sa.Date(), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("previous_value", sa.Float(), nullable=True),
        sa.Column("improvement", sa.Float(), nullable=True),
        sa.Column("improvement_pct", sa.Float(), nullable=True),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_record_history_record_definition_id", "record_history", ["record_definition_id"])
    op.create_index("ix_record_history_candidate_id", "record_history", ["candidate_id"])
    op.create_index("ix_record_history_achieved_date", "record_history", ["achieved_date"])

    op.create_table(
        "record_achievements",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_key", sa.String(length=120), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("record_definition_id", sa.String(length=80), nullable=False),
        sa.Column("candidate_id", sa.String(length=40), nullable=False),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("achieved_date", sa.Date(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("historical", sa.Boolean(), nullable=False),
        sa.Column("dashboard_visible", sa.Boolean(), nullable=False),
        sa.Column("badges", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("event_key", name="uq_record_achievement_event"),
    )
    op.create_index("ix_record_achievements_event_type", "record_achievements", ["event_type"])
    op.create_index("ix_record_achievements_record_definition_id", "record_achievements", ["record_definition_id"])
    op.create_index("ix_record_achievements_activity_id", "record_achievements", ["activity_id"])
    op.create_index("ix_record_achievements_achieved_date", "record_achievements", ["achieved_date"])

    op.create_table(
        "record_overrides",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("candidate_id", sa.String(length=40), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=True),
        sa.Column("start_type", sa.String(length=30), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_record_overrides_candidate_id", "record_overrides", ["candidate_id"])

    op.create_table(
        "record_processing_state",
        sa.Column("activity_id", sa.String(length=255), primary_key=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("source_data_hash", sa.String(length=64), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_record_processing_state_status", "record_processing_state", ["status"])

    op.create_table(
        "record_milestones",
        sa.Column("milestone_id", sa.String(length=80), primary_key=True),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("threshold_seconds", sa.Float(), nullable=False),
        sa.Column("comparison", sa.String(length=20), nullable=False),
        sa.Column("user_defined", sa.Boolean(), nullable=False),
        sa.Column("first_candidate_id", sa.String(length=40), nullable=True),
        sa.Column("first_activity_id", sa.String(length=255), nullable=True),
        sa.Column("first_date", sa.Date(), nullable=True),
        sa.Column("uncertain", sa.Boolean(), nullable=False),
    )

    op.create_table(
        "record_athlete_profile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("birth_date_source", sa.String(length=40), nullable=True),
        sa.Column("favorite_distances", sa.JSON(), nullable=True),
        sa.Column("notify_categories", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "record_index_jobs",
        sa.Column("job_id", sa.String(length=40), primary_key=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("processed", sa.Integer(), nullable=False),
        sa.Column("remaining", sa.Integer(), nullable=False),
        sa.Column("candidates", sa.Integer(), nullable=False),
        sa.Column("accepted", sa.Integer(), nullable=False),
        sa.Column("review", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("record_index_jobs")
    op.drop_table("record_athlete_profile")
    op.drop_table("record_milestones")
    op.drop_table("record_processing_state")
    op.drop_table("record_overrides")
    op.drop_table("record_achievements")
    op.drop_table("record_history")
    op.drop_table("record_candidates")
    op.drop_table("record_definitions")
