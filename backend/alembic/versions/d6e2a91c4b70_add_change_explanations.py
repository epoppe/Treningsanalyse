"""Legg til registrerte endringsårsaker og resultatendringer.

Revision ID: d6e2a91c4b70
Revises: b3c8e1a70d42
"""

from alembic import op
import sqlalchemy as sa

revision = "d6e2a91c4b70"
down_revision = "b3c8e1a70d42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_change_causes",
        sa.Column("cause_id", sa.String(length=40), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=180), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("source_kind", sa.String(length=40), nullable=False),
        sa.Column("source_ref", sa.String(length=120), nullable=True),
        sa.Column("affected_start", sa.Date(), nullable=True),
        sa.Column("affected_end", sa.Date(), nullable=True),
        sa.Column("subject_type", sa.String(length=40), nullable=True),
        sa.Column("subject_count", sa.Integer(), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_data_change_cause_key"),
    )
    op.create_index("ix_data_change_causes_category", "data_change_causes", ["category"])
    op.create_index("ix_data_change_causes_recorded_at", "data_change_causes", ["recorded_at"])

    op.create_table(
        "result_change_events",
        sa.Column("event_id", sa.String(length=40), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=220), nullable=False),
        sa.Column("result_type", sa.String(length=40), nullable=False),
        sa.Column("result_id", sa.String(length=240), nullable=False),
        sa.Column("period", sa.String(length=40), nullable=True),
        sa.Column("analysis_start", sa.Date(), nullable=True),
        sa.Column("analysis_end", sa.Date(), nullable=True),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("previous_version", sa.String(length=160), nullable=True),
        sa.Column("new_version", sa.String(length=160), nullable=True),
        sa.Column("previous_value", sa.Float(), nullable=True),
        sa.Column("new_value", sa.Float(), nullable=True),
        sa.Column("previous_text", sa.String(length=120), nullable=True),
        sa.Column("new_text", sa.String(length=120), nullable=True),
        sa.Column("unit", sa.String(length=40), nullable=True),
        sa.Column("calculated_at", sa.DateTime(), nullable=False),
        sa.Column("previous_algorithm", sa.String(length=40), nullable=True),
        sa.Column("new_algorithm", sa.String(length=40), nullable=True),
        sa.Column("previous_model", sa.String(length=40), nullable=True),
        sa.Column("new_model", sa.String(length=40), nullable=True),
        sa.Column("cause_category", sa.String(length=40), nullable=False),
        sa.Column("cause_status", sa.String(length=20), nullable=False),
        sa.Column("causes", sa.JSON(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("comparable", sa.Boolean(), nullable=False),
        sa.Column("notify", sa.Boolean(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=True),
        sa.Column("achieved_at", sa.Date(), nullable=True),
        sa.Column("detected_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_result_change_event_key"),
    )
    op.create_index("ix_result_change_events_result_type", "result_change_events", ["result_type"])
    op.create_index("ix_result_change_events_result_id", "result_change_events", ["result_id"])
    op.create_index("ix_result_change_events_created_at", "result_change_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_result_change_events_created_at", table_name="result_change_events")
    op.drop_index("ix_result_change_events_result_id", table_name="result_change_events")
    op.drop_index("ix_result_change_events_result_type", table_name="result_change_events")
    op.drop_table("result_change_events")
    op.drop_index("ix_data_change_causes_recorded_at", table_name="data_change_causes")
    op.drop_index("ix_data_change_causes_category", table_name="data_change_causes")
    op.drop_table("data_change_causes")
