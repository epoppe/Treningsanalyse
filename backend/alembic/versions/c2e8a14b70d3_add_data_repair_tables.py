"""Legg til reparasjonsjobber, kontrollpunkter og forsøksregister.

Revision ID: c2e8a14b70d3
Revises: a91c4e7b20d1
"""

from alembic import op
import sqlalchemy as sa

revision = "c2e8a14b70d3"
down_revision = "a91c4e7b20d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_repair_jobs",
        sa.Column("job_id", sa.String(length=40), primary_key=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("params", sa.JSON(), nullable=True),
        sa.Column("progress", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_data_repair_jobs_status", "data_repair_jobs", ["status"])
    op.create_table(
        "data_repair_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.String(length=40), nullable=False),
        sa.Column("phase", sa.String(length=64), nullable=False),
        sa.Column("last_completed_date", sa.Date(), nullable=True),
        sa.Column("last_activity_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("job_id", "phase", name="uq_data_repair_checkpoint_job_phase"),
    )
    op.create_index("ix_data_repair_checkpoints_job_id", "data_repair_checkpoints", ["job_id"])
    op.create_table(
        "data_repair_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("metric_id", sa.String(length=64), nullable=False),
        sa.Column("target_key", sa.String(length=255), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_outcome", sa.String(length=64), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("metric_id", "target_key", "source", name="uq_data_repair_attempt_metric_target"),
    )
    op.create_index("ix_data_repair_attempts_metric_id", "data_repair_attempts", ["metric_id"])
    op.create_index("ix_data_repair_attempts_target_key", "data_repair_attempts", ["target_key"])
    with op.batch_alter_table("garmin_history_checkpoints") as batch:
        batch.add_column(sa.Column("job_id", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("start_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("end_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("selected_metrics", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("repair_mode", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("phase", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("parameters_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("garmin_history_checkpoints") as batch:
        batch.drop_column("parameters_hash")
        batch.drop_column("phase")
        batch.drop_column("repair_mode")
        batch.drop_column("selected_metrics")
        batch.drop_column("end_date")
        batch.drop_column("start_date")
        batch.drop_column("job_id")
    op.drop_index("ix_data_repair_attempts_target_key", table_name="data_repair_attempts")
    op.drop_index("ix_data_repair_attempts_metric_id", table_name="data_repair_attempts")
    op.drop_table("data_repair_attempts")
    op.drop_index("ix_data_repair_checkpoints_job_id", table_name="data_repair_checkpoints")
    op.drop_table("data_repair_checkpoints")
    op.drop_index("ix_data_repair_jobs_status", table_name="data_repair_jobs")
    op.drop_table("data_repair_jobs")
