"""add briefcases: title shots won in briefcase ladder matches

Revision ID: e3a6c9f2d5b7
Revises: d2e5f8a1c3b4
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "e3a6c9f2d5b7"
down_revision = "d2e5f8a1c3b4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "briefcases",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("holder_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("championship_id", sa.String(), sa.ForeignKey("championships.id"), nullable=True),
        sa.Column("won_match_id", sa.String(), sa.ForeignKey("matches.id"), nullable=True),
        sa.Column("won_on", sa.String(length=10), nullable=False),
        sa.Column("expires_on", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="held"),
        sa.Column("cash_in_show_id", sa.String(), sa.ForeignKey("shows.id"), nullable=True),
        sa.Column("cash_in_match_id", sa.String(), sa.ForeignKey("matches.id"), nullable=True),
        sa.Column("outcome", sa.String(length=10), nullable=True),
        sa.Column("closed_on", sa.String(length=10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_briefcases_world_id", "briefcases", ["world_id"])
    op.create_index("ix_briefcases_federation_id", "briefcases", ["federation_id"])


def downgrade():
    op.drop_index("ix_briefcases_federation_id", table_name="briefcases")
    op.drop_index("ix_briefcases_world_id", table_name="briefcases")
    op.drop_table("briefcases")
