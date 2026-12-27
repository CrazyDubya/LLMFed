"""What two promotions agree on for a while, like a bet between them.

Revision ID: d3f5b7c9e1a4
Revises: c2e4a6b8d0f3
"""
from alembic import op
import sqlalchemy as sa

revision = "d3f5b7c9e1a4"
down_revision = "c2e4a6b8d0f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "promotion_pacts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("proposer_federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("partner_federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("proposed_on", sa.String(10), nullable=False),
        sa.Column("respond_by", sa.String(10), nullable=False),
        sa.Column("starts_on", sa.String(10), nullable=True),
        sa.Column("ends_on", sa.String(10), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    for column in ("world_id", "status", "proposer_federation_id", "partner_federation_id"):
        op.create_index(f"ix_promotion_pacts_{column}", "promotion_pacts", [column])


def downgrade() -> None:
    op.drop_table("promotion_pacts")
