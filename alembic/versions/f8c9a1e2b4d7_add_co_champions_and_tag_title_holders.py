"""Add co-champion and tag team holder columns to championships and championship_history.

Revision ID: f8c9a1e2b4d7
Revises: d3f5a7c9e1b4
"""

from alembic import op
import sqlalchemy as sa


revision = "f8c9a1e2b4d7"
down_revision = "d3f5a7c9e1b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("championships", sa.Column("current_holder2_id", sa.String(), nullable=True))
    op.add_column("championships", sa.Column("current_holder_team_id", sa.String(), nullable=True))
    op.add_column("championship_history", sa.Column("wrestler2_id", sa.String(), nullable=True))
    op.add_column("championship_history", sa.Column("tag_team_id", sa.String(), nullable=True))
    op.create_index("ix_championship_history_wrestler2_id", "championship_history", ["wrestler2_id"])


def downgrade() -> None:
    op.drop_index("ix_championship_history_wrestler2_id", table_name="championship_history")
    with op.batch_alter_table("championship_history") as batch_op:
        batch_op.drop_column("tag_team_id")
        batch_op.drop_column("wrestler2_id")
    with op.batch_alter_table("championships") as batch_op:
        batch_op.drop_column("current_holder_team_id")
        batch_op.drop_column("current_holder2_id")
