"""Finance weeks: each promotion's weekly money, line by line, for financial statements.

Revision ID: a7c9e1b3d5f8
Revises: f1b3d5a7c9e2
"""
from alembic import op
import sqlalchemy as sa

revision = "a7c9e1b3d5f8"
down_revision = "f1b3d5a7c9e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_weeks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("week_ending", sa.String(10), nullable=False),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.Column("net", sa.Float(), nullable=False, server_default="0"),
        sa.Column("budget_after", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_finance_weeks_world_id", "finance_weeks", ["world_id"])
    op.create_index("ix_finance_weeks_federation_id", "finance_weeks", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_finance_weeks_federation_id", table_name="finance_weeks")
    op.drop_index("ix_finance_weeks_world_id", table_name="finance_weeks")
    op.drop_table("finance_weeks")
