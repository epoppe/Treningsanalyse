"""Dekkende indeks for billig aktivitetsversjon.

Revision ID: b3c8e1a70d42
Revises: a8f3c1e70b24
"""

from alembic import op
import sqlalchemy as sa

revision = "b3c8e1a70d42"
down_revision = "a8f3c1e70b24"
branch_labels = None
depends_on = None

INDEX_NAME = "idx_activities_data_version"
INDEX_COLUMNS = [
    "activity_id",
    "start_time",
    "duration",
    "distance",
    "average_heart_rate",
    "training_effect_label",
    "activity_type_id",
    "training_stress_score",
]


def upgrade() -> None:
    bind = op.get_bind()
    existing = {idx["name"] for idx in sa.inspect(bind).get_indexes("activities")}
    if INDEX_NAME not in existing:
        op.create_index(INDEX_NAME, "activities", INDEX_COLUMNS, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    existing = {idx["name"] for idx in sa.inspect(bind).get_indexes("activities")}
    if INDEX_NAME in existing:
        op.drop_index(INDEX_NAME, table_name="activities")
