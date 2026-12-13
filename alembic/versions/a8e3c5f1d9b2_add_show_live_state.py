"""Add shows.live_state: where a show stands while it runs live, segment by segment."""

from alembic import op
import sqlalchemy as sa


revision = "a8e3c5f1d9b2"
down_revision = "f7d2b8e4a6c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shows", sa.Column("live_state", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("shows", "live_state")
