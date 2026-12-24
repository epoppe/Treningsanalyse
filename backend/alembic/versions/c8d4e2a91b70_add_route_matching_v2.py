"""Add GPS route index fields, route groups and index job state.

Revision ID: c8d4e2a91b70
Revises: b7e1c4a92d10
"""

from alembic import op
import sqlalchemy as sa

revision = "c8d4e2a91b70"
down_revision = "b7e1c4a92d10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("activity_route_fingerprints") as batch:
        batch.add_column(sa.Column("sport_type", sa.String(length=50), nullable=True))
        batch.add_column(sa.Column("gps_coverage", sa.Float(), nullable=True))
        batch.add_column(sa.Column("is_loop", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("route_shape", sa.String(length=30), nullable=True))
        batch.add_column(sa.Column("source_data_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("simplified_geometry", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("coarse_segments", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("observed_distance_m", sa.Float(), nullable=True))
        batch.add_column(sa.Column("match_distance_m", sa.Float(), nullable=True))
        batch.add_column(sa.Column("rtree_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("quality_flags", sa.JSON(), nullable=True))
        batch.create_index("ix_activity_route_fingerprints_source_data_hash", ["source_data_hash"])
        batch.create_unique_constraint("uq_activity_route_fingerprints_rtree_id", ["rtree_id"])

    with op.batch_alter_table("activity_route_matches") as batch:
        batch.add_column(sa.Column("similarity_pct", sa.Float(), nullable=True))
        batch.add_column(sa.Column("coverage_a", sa.Float(), nullable=True))
        batch.add_column(sa.Column("coverage_b", sa.Float(), nullable=True))
        batch.add_column(sa.Column("median_distance_m", sa.Float(), nullable=True))
        batch.add_column(sa.Column("p95_distance_m", sa.Float(), nullable=True))
        batch.add_column(sa.Column("max_distance_m", sa.Float(), nullable=True))
        batch.add_column(sa.Column("sequence_score", sa.Float(), nullable=True))
        batch.add_column(sa.Column("distance_similarity", sa.Float(), nullable=True))
        batch.add_column(sa.Column("direction", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("category", sa.String(length=30), nullable=True))
        batch.add_column(sa.Column("secure", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("comparable", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("warnings", sa.JSON(), nullable=True))

    op.create_table(
        "route_groups",
        sa.Column("route_id", sa.String(length=40), primary_key=True),
        sa.Column("auto_name", sa.String(length=120), nullable=False),
        sa.Column("user_name", sa.String(length=120), nullable=True),
        sa.Column("representative_activity_id", sa.String(length=255), sa.ForeignKey("activities.activity_id"), nullable=True),
        sa.Column("typical_distance_m", sa.Float(), nullable=True),
        sa.Column("activity_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_activity_at", sa.DateTime(), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(), nullable=True),
        sa.Column("mean_similarity", sa.Float(), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "route_memberships",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("route_id", sa.String(length=40), sa.ForeignKey("route_groups.route_id"), nullable=False),
        sa.Column("activity_id", sa.String(length=255), sa.ForeignKey("activities.activity_id"), nullable=False),
        sa.Column("direction", sa.String(length=40), nullable=True),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("secure", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("membership_source", sa.String(length=20), nullable=False, server_default="auto"),
        sa.Column("excluded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("activity_id", name="uq_route_membership_activity"),
    )
    op.create_index("ix_route_memberships_route_id", "route_memberships", ["route_id"])
    op.create_index("ix_route_memberships_activity_id", "route_memberships", ["activity_id"])
    op.create_table(
        "route_match_overrides",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("activity_id", sa.String(length=255), sa.ForeignKey("activities.activity_id"), nullable=False),
        sa.Column("route_id", sa.String(length=40), nullable=True),
        sa.Column("other_activity_id", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_route_match_overrides_activity_id", "route_match_overrides", ["activity_id"])
    op.create_table(
        "route_index_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="idle"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_gps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("route_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched_activities", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cursor_activity_id", sa.String(length=255), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("algorithm_version", sa.String(length=30), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS activity_route_rtree USING rtree("
            "id, min_lat, max_lat, min_lon, max_lon)"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TABLE IF EXISTS activity_route_rtree")
    op.drop_table("route_index_jobs")
    op.drop_index("ix_route_match_overrides_activity_id", table_name="route_match_overrides")
    op.drop_table("route_match_overrides")
    op.drop_index("ix_route_memberships_activity_id", table_name="route_memberships")
    op.drop_index("ix_route_memberships_route_id", table_name="route_memberships")
    op.drop_table("route_memberships")
    op.drop_table("route_groups")
    with op.batch_alter_table("activity_route_matches") as batch:
        for column in (
            "warnings",
            "comparable",
            "secure",
            "category",
            "direction",
            "distance_similarity",
            "sequence_score",
            "max_distance_m",
            "p95_distance_m",
            "median_distance_m",
            "coverage_b",
            "coverage_a",
            "similarity_pct",
        ):
            batch.drop_column(column)
    with op.batch_alter_table("activity_route_fingerprints") as batch:
        batch.drop_constraint("uq_activity_route_fingerprints_rtree_id", type_="unique")
        batch.drop_index("ix_activity_route_fingerprints_source_data_hash")
        for column in (
            "quality_flags",
            "rtree_id",
            "match_distance_m",
            "observed_distance_m",
            "coarse_segments",
            "simplified_geometry",
            "source_data_hash",
            "route_shape",
            "is_loop",
            "gps_coverage",
            "sport_type",
        ):
            batch.drop_column(column)
