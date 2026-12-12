"""Add optional venue economics for regular shows and presets."""

from alembic import op
import sqlalchemy as sa


revision = "6a3ac052cffd"
down_revision = "c8d4f2a6e913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shows", sa.Column("region", sa.String(50), nullable=True))
    op.add_column("shows", sa.Column("venue_cost", sa.Float(), nullable=True))
    op.add_column("show_presets", sa.Column("region", sa.String(50), nullable=True))


def downgrade() -> None:
    op.drop_column("show_presets", "region")
    op.drop_column("shows", "venue_cost")
    op.drop_column("shows", "region")
