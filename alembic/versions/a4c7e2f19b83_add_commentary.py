"""Add the commentary booth: a federation's announce team and a match's booth lines."""

from alembic import op
import sqlalchemy as sa


revision = "a4c7e2f19b83"
down_revision = "7b3e9d21c4a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("game_federations", sa.Column("commentary_team", sa.JSON(), nullable=True))
    op.add_column("matches", sa.Column("commentary", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("commentary")
    with op.batch_alter_table("game_federations") as batch:
        batch.drop_column("commentary_team")
