"""Lagre om aktivitetstemperatur kommer fra Frost eller MET."""

from alembic import op
import sqlalchemy as sa

revision = "f3a91c0e7b44"
down_revision = "e8c4a91b7d20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("weather_source", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("activities", "weather_source")
