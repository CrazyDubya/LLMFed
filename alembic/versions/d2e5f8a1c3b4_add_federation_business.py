"""add federation_business: ticket and production levers, TV talks, sponsors

Revision ID: d2e5f8a1c3b4
Revises: c1d4e7a9b2f3
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "d2e5f8a1c3b4"
down_revision = "c1d4e7a9b2f3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "federation_business",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False, unique=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("ticket_level", sa.String(length=10), nullable=False, server_default="standard"),
        sa.Column("production_level", sa.String(length=10), nullable=False, server_default="standard"),
        sa.Column("tv_contract", sa.JSON(), nullable=True),
        sa.Column("tv_talks", sa.JSON(), nullable=True),
        sa.Column("sponsors", sa.JSON(), nullable=True),
        sa.Column("last_week", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_federation_business_world_id", "federation_business", ["world_id"])


def downgrade():
    op.drop_index("ix_federation_business_world_id", table_name="federation_business")
    op.drop_table("federation_business")
