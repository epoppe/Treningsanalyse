"""Add personal GPS segment library.

Revision ID: d9a1f4c82e15
Revises: c8d4e2a91b70
"""

from alembic import op
import sqlalchemy as sa

revision = "d9a1f4c82e15"
down_revision = "c8d4e2a91b70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "segments",
        sa.Column("segment_id", sa.String(length=40), primary_key=True),
        sa.Column("family_id", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("custom_name", sa.String(length=160), nullable=True),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("length_class", sa.String(length=30), nullable=True),
        sa.Column("topography", sa.String(length=20), nullable=True),
        sa.Column("grade_class", sa.String(length=30), nullable=True),
        sa.Column("geometry_type", sa.String(length=20), nullable=True),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("elevation_gain_m", sa.Float(), nullable=True),
        sa.Column("elevation_loss_m", sa.Float(), nullable=True),
        sa.Column("average_grade", sa.Float(), nullable=True),
        sa.Column("start_lat", sa.Float(), nullable=False),
        sa.Column("start_lon", sa.Float(), nullable=False),
        sa.Column("end_lat", sa.Float(), nullable=False),
        sa.Column("end_lon", sa.Float(), nullable=False),
        sa.Column("bbox_min_lat", sa.Float(), nullable=True),
        sa.Column("bbox_max_lat", sa.Float(), nullable=True),
        sa.Column("bbox_min_lon", sa.Float(), nullable=True),
        sa.Column("bbox_max_lon", sa.Float(), nullable=True),
        sa.Column("geometry_version", sa.Integer(), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("is_favorite", sa.Boolean(), nullable=False),
        sa.Column("is_hidden", sa.Boolean(), nullable=False),
        sa.Column("parent_segment_id", sa.String(length=40), nullable=True),
        sa.Column("activity_count", sa.Integer(), nullable=False),
        sa.Column("day_count", sa.Integer(), nullable=False),
        sa.Column("effort_count", sa.Integer(), nullable=False),
        sa.Column("approved_effort_count", sa.Integer(), nullable=False),
        sa.Column("best_elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("median_elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("last_elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("last_effort_at", sa.DateTime(), nullable=True),
        sa.Column("first_effort_at", sa.DateTime(), nullable=True),
        sa.Column("rtree_id", sa.Integer(), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("rtree_id", name="uq_segments_rtree_id"),
    )
    op.create_index("ix_segments_family_id", "segments", ["family_id"])
    op.create_index("ix_segments_parent_segment_id", "segments", ["parent_segment_id"])

    op.create_table(
        "segment_geometries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("segment_id", sa.String(length=40), sa.ForeignKey("segments.segment_id"), nullable=False),
        sa.Column("geometry_version", sa.Integer(), nullable=False),
        sa.Column("points", sa.JSON(), nullable=False),
        sa.Column("elevation_profile", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("segment_id", "geometry_version", name="uq_segment_geometry_version"),
    )
    op.create_index("ix_segment_geometries_segment_id", "segment_geometries", ["segment_id"])

    op.create_table(
        "segment_efforts",
        sa.Column("effort_id", sa.String(length=40), primary_key=True),
        sa.Column("segment_id", sa.String(length=40), sa.ForeignKey("segments.segment_id"), nullable=False),
        sa.Column("geometry_version", sa.Integer(), nullable=False),
        sa.Column("activity_id", sa.String(length=255), sa.ForeignKey("activities.activity_id"), nullable=False),
        sa.Column("passage_number", sa.Integer(), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(), nullable=True),
        sa.Column("end_timestamp", sa.DateTime(), nullable=True),
        sa.Column("start_distance_m", sa.Float(), nullable=True),
        sa.Column("end_distance_m", sa.Float(), nullable=True),
        sa.Column("elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("moving_seconds", sa.Float(), nullable=True),
        sa.Column("paused_seconds", sa.Float(), nullable=True),
        sa.Column("actual_distance_m", sa.Float(), nullable=True),
        sa.Column("average_pace", sa.Float(), nullable=True),
        sa.Column("average_speed_kmh", sa.Float(), nullable=True),
        sa.Column("average_hr", sa.Float(), nullable=True),
        sa.Column("median_hr", sa.Float(), nullable=True),
        sa.Column("maximum_hr", sa.Float(), nullable=True),
        sa.Column("start_hr", sa.Float(), nullable=True),
        sa.Column("end_hr", sa.Float(), nullable=True),
        sa.Column("hr_change", sa.Float(), nullable=True),
        sa.Column("hr_coverage", sa.Float(), nullable=True),
        sa.Column("average_cadence", sa.Float(), nullable=True),
        sa.Column("average_power", sa.Float(), nullable=True),
        sa.Column("power_per_kg", sa.Float(), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("elevation_gain_m", sa.Float(), nullable=True),
        sa.Column("elevation_loss_m", sa.Float(), nullable=True),
        sa.Column("net_elevation_m", sa.Float(), nullable=True),
        sa.Column("average_grade", sa.Float(), nullable=True),
        sa.Column("distance_before_m", sa.Float(), nullable=True),
        sa.Column("time_before_s", sa.Float(), nullable=True),
        sa.Column("activity_fraction_before", sa.Float(), nullable=True),
        sa.Column("activity_type", sa.String(length=50), nullable=True),
        sa.Column("match_score", sa.Float(), nullable=True),
        sa.Column("gps_coverage", sa.Float(), nullable=True),
        sa.Column("sequence_score", sa.Float(), nullable=True),
        sa.Column("timing_quality", sa.String(length=20), nullable=True),
        sa.Column("timing_precision_s", sa.Float(), nullable=True),
        sa.Column("quality", sa.String(length=20), nullable=True),
        sa.Column("quality_flags", sa.JSON(), nullable=True),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("rankable", sa.Boolean(), nullable=False),
        sa.Column("rejected", sa.Boolean(), nullable=False),
        sa.Column("source_data_hash", sa.String(length=64), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "segment_id",
            "geometry_version",
            "activity_id",
            "passage_number",
            name="uq_segment_effort_passage",
        ),
    )
    op.create_index("ix_segment_efforts_segment_id", "segment_efforts", ["segment_id"])
    op.create_index("ix_segment_efforts_activity_id", "segment_efforts", ["activity_id"])

    op.create_table(
        "segment_relations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("parent_segment_id", sa.String(length=40), sa.ForeignKey("segments.segment_id"), nullable=False),
        sa.Column("child_segment_id", sa.String(length=40), sa.ForeignKey("segments.segment_id"), nullable=False),
        sa.Column("relation_type", sa.String(length=30), nullable=False),
        sa.UniqueConstraint("parent_segment_id", "child_segment_id", "relation_type", name="uq_segment_relation"),
    )
    op.create_index("ix_segment_relations_parent_segment_id", "segment_relations", ["parent_segment_id"])
    op.create_index("ix_segment_relations_child_segment_id", "segment_relations", ["child_segment_id"])

    op.create_table(
        "segment_overrides",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("segment_id", sa.String(length=40), nullable=True),
        sa.Column("effort_id", sa.String(length=40), nullable=True),
        sa.Column("activity_id", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_segment_overrides_segment_id", "segment_overrides", ["segment_id"])
    op.create_index("ix_segment_overrides_effort_id", "segment_overrides", ["effort_id"])
    op.create_index("ix_segment_overrides_activity_id", "segment_overrides", ["activity_id"])

    op.create_table(
        "segment_track_cells",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("activity_id", sa.String(length=255), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("cell_x", sa.Integer(), nullable=False),
        sa.Column("cell_y", sa.Integer(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("altitude", sa.Float(), nullable=True),
        sa.Column("distance_m", sa.Float(), nullable=True),
    )
    op.create_index("ix_segment_track_cells_activity_id", "segment_track_cells", ["activity_id"])
    op.create_index("ix_segment_track_cells_cell", "segment_track_cells", ["cell_x", "cell_y"])

    op.create_table(
        "segment_activity_state",
        sa.Column("activity_id", sa.String(length=255), primary_key=True),
        sa.Column("source_data_hash", sa.String(length=64), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "segment_discovery_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("phase", sa.String(length=30), nullable=True),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("processed", sa.Integer(), nullable=False),
        sa.Column("valid_gps", sa.Integer(), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("segment_count", sa.Integer(), nullable=False),
        sa.Column("effort_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("cursor_activity_id", sa.String(length=255), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS segment_rtree USING rtree("
            "id, min_lat, max_lat, min_lon, max_lon)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TABLE IF EXISTS segment_rtree")
    op.drop_table("segment_discovery_jobs")
    op.drop_table("segment_activity_state")
    op.drop_index("ix_segment_track_cells_cell", table_name="segment_track_cells")
    op.drop_index("ix_segment_track_cells_activity_id", table_name="segment_track_cells")
    op.drop_table("segment_track_cells")
    op.drop_table("segment_overrides")
    op.drop_table("segment_relations")
    op.drop_table("segment_efforts")
    op.drop_table("segment_geometries")
    op.drop_table("segments")
