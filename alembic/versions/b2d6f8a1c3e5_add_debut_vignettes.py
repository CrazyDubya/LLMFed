"""Add debut_vignettes: runs of vignettes that build anticipation before a debut.

Revision ID: b2d6f8a1c3e5
Revises: a9c4e2f7b1d3
"""
from alembic import op
import sqlalchemy as sa

revision = "b2d6f8a1c3e5"
down_revision = "a9c4e2f7b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "debut_vignettes",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("started_on", sa.String(10), nullable=False),
        sa.Column("weeks", sa.Integer(), nullable=False),
        sa.Column("aired", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("anticipation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="running"),
        sa.Column("ended_on", sa.String(10), nullable=True),
        sa.Column("pop_gain", sa.Integer(), nullable=True),
        sa.Column("log", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_debut_vignettes_world_id", "debut_vignettes", ["world_id"])
    op.create_index("ix_debut_vignettes_federation_id", "debut_vignettes", ["federation_id"])
    op.create_index("ix_debut_vignettes_wrestler_id", "debut_vignettes", ["wrestler_id"])


def downgrade() -> None:
    op.drop_index("ix_debut_vignettes_wrestler_id", table_name="debut_vignettes")
    op.drop_index("ix_debut_vignettes_federation_id", table_name="debut_vignettes")
    op.drop_index("ix_debut_vignettes_world_id", table_name="debut_vignettes")
    op.drop_table("debut_vignettes")
