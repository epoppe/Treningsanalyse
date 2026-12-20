"""Keep watch-local calendar dates and distinguish Garmin load from EPOC."""

from alembic import op
import sqlalchemy as sa

revision = "c13644d93e71"
down_revision = "b2485dfd8319"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("local_start_date", sa.Date()))
    op.create_index("ix_activities_local_start_date", "activities", ["local_start_date"])
    op.add_column("activities", sa.Column("garmin_training_load", sa.Float()))
    op.add_column("activities", sa.Column("legacy_epoc", sa.Float()))
    # The old importer stored activityTrainingLoad in epoc. Other scripts used
    # estimates. Keep exact numbers without claiming either unit or origin.
    op.execute("UPDATE activities SET legacy_epoc = epoc, epoc = NULL WHERE epoc IS NOT NULL")
    op.create_table(
        "activity_load_estimates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("activity_id", sa.String(255), nullable=False),
        sa.Column("value", sa.Float()),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("calculation_method", sa.String(64), nullable=False),
        sa.Column("algorithm_version", sa.String(64), nullable=False),
        sa.Column("input_fingerprint", sa.String(64)),
        sa.Column("inputs", sa.JSON()),
        sa.Column("quality_status", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True)),
        sa.Column("unit", sa.String(32), nullable=False),
    )
    op.create_index("ix_activity_load_estimates_activity_id", "activity_load_estimates", ["activity_id"])
    op.execute("""
        INSERT INTO activity_load_estimates
            (activity_id, value, metric_type, source, calculation_method, algorithm_version,
             input_fingerprint, quality_status, confidence, calculated_at, unit)
        SELECT a.activity_id, a.legacy_training_stress_score, 'legacy_load', 'legacy_activity',
               'legacy_mixed', COALESCE(p.algorithm_version, 'legacy-unversioned'),
               p.source_hash, 'unverified', 0, p.calculated_at, 'unknown'
        FROM activities a LEFT JOIN metric_provenance p
          ON p.entity_type = 'activity' AND p.entity_id = a.activity_id
         AND p.metric_key = 'training_stress_score'
        WHERE a.legacy_training_stress_score IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_table("activity_load_estimates")
    op.execute("UPDATE activities SET epoc = COALESCE(legacy_epoc, epoc, garmin_training_load)")
    op.drop_index("ix_activities_local_start_date", table_name="activities")
    for column in ("local_start_date", "garmin_training_load", "legacy_epoc"):
        op.drop_column("activities", column)
