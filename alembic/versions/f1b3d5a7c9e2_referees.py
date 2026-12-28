"""Referees: a roster per promotion, and who refereed each match.

Revision ID: f1b3d5a7c9e2
Revises: e4a6c8b0d2f6
"""
from alembic import op
import sqlalchemy as sa

revision = "f1b3d5a7c9e2"
down_revision = "e4a6c8b0d2f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "referees",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("trait", sa.String(20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_referees_world_id", "referees", ["world_id"])
    op.create_index("ix_referees_federation_id", "referees", ["federation_id"])
    op.add_column("matches", sa.Column("referee_id", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("matches") as batch:
        batch.drop_column("referee_id")
    op.drop_index("ix_referees_federation_id", table_name="referees")
    op.drop_index("ix_referees_world_id", table_name="referees")
    op.drop_table("referees")
