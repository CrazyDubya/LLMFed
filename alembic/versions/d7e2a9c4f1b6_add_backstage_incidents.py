"""Add backstage_incidents: fights, no-shows, pranks and refusals, and how the promoter handled them.

Revision ID: d7e2a9c4f1b6
Revises: c5a1e7d3b9f4
"""
from alembic import op
import sqlalchemy as sa

revision = "d7e2a9c4f1b6"
down_revision = "c5a1e7d3b9f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "backstage_incidents",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("other_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("occurred_on", sa.String(10), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("response", sa.String(20), nullable=True),
        sa.Column("handled_on", sa.String(10), nullable=True),
        sa.Column("fine_amount", sa.Float(), nullable=True),
        sa.Column("suspended_until", sa.String(10), nullable=True),
        sa.Column("storyline_id", sa.String(), sa.ForeignKey("storylines.id"), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_backstage_incidents_world_id", "backstage_incidents", ["world_id"])
    op.create_index("ix_backstage_incidents_federation_id", "backstage_incidents", ["federation_id"])
    op.create_index("ix_backstage_incidents_wrestler_id", "backstage_incidents", ["wrestler_id"])


def downgrade() -> None:
    op.drop_index("ix_backstage_incidents_wrestler_id", table_name="backstage_incidents")
    op.drop_index("ix_backstage_incidents_federation_id", table_name="backstage_incidents")
    op.drop_index("ix_backstage_incidents_world_id", table_name="backstage_incidents")
    op.drop_table("backstage_incidents")
