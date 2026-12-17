"""Add merch_sales: each wrestler's merch sales and cut, by promotion and month.

Revision ID: c5a1e7d3b9f4
Revises: b3e8d1f5a7c2
"""
from alembic import op
import sqlalchemy as sa

revision = "c5a1e7d3b9f4"
down_revision = "b3e8d1f5a7c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "merch_sales",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("revenue", sa.Float(), nullable=False, server_default="0"),
        sa.Column("cut", sa.Float(), nullable=False, server_default="0"),
        sa.Column("shows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("federation_id", "wrestler_id", "month", name="uq_merch_month"),
    )
    op.create_index("ix_merch_sales_world_id", "merch_sales", ["world_id"])
    op.create_index("ix_merch_sales_federation_id", "merch_sales", ["federation_id"])
    op.create_index("ix_merch_sales_wrestler_id", "merch_sales", ["wrestler_id"])


def downgrade() -> None:
    op.drop_index("ix_merch_sales_wrestler_id", table_name="merch_sales")
    op.drop_index("ix_merch_sales_federation_id", table_name="merch_sales")
    op.drop_index("ix_merch_sales_world_id", table_name="merch_sales")
    op.drop_table("merch_sales")
