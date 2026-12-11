"""Add a last-seen tick per player and a cache for their away digest."""

from alembic import op
import sqlalchemy as sa


revision = "b5c2e8f1a4d7"
down_revision = "7a3d5e1c9b28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.add_column(sa.Column("last_seen_tick", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("away_digest", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.drop_column("away_digest")
        batch.drop_column("last_seen_tick")
