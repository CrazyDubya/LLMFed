"""Add celebrity_appearances: a fictional celebrity booked on a show.

Revision ID: c7e1a3d5f9b2
Revises: b2d6f8a1c3e5
"""
from alembic import op
import sqlalchemy as sa

revision = "c7e1a3d5f9b2"
down_revision = "b2d6f8a1c3e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "celebrity_appearances",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id"), nullable=False),
        sa.Column("celebrity", sa.String(40), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("fee", sa.Float(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="booked"),
        sa.Column("outcome", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_celebrity_appearances_world_id", "celebrity_appearances", ["world_id"])
    op.create_index("ix_celebrity_appearances_federation_id", "celebrity_appearances", ["federation_id"])
    op.create_index("ix_celebrity_appearances_show_id", "celebrity_appearances", ["show_id"])


def downgrade() -> None:
    op.drop_index("ix_celebrity_appearances_show_id", table_name="celebrity_appearances")
    op.drop_index("ix_celebrity_appearances_federation_id", table_name="celebrity_appearances")
    op.drop_index("ix_celebrity_appearances_world_id", table_name="celebrity_appearances")
    op.drop_table("celebrity_appearances")
