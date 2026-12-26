"""A franchise that runs itself: guidance, the queue of planned moves, and the record of decisions.

Revision ID: c1f7a3e95b20
Revises: b4d6f8a0c2e5
"""
from alembic import op
import sqlalchemy as sa

revision = "c1f7a3e95b20"
down_revision = "b4d6f8a0c2e5"
branch_labels = None
depends_on = None


def _shared():
    return (
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "franchise_guidance", *_shared(),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False, unique=True),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("guidance", sa.JSON(), nullable=False),
        sa.Column("memory", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_franchise_guidance_world_id", "franchise_guidance", ["world_id"])
    op.create_table(
        "franchise_orders", *_shared(),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("move", sa.String(30), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("due_when", sa.JSON(), nullable=False),
        sa.Column("after_order_id", sa.String(), nullable=True),
        sa.Column("fallback", sa.String(10), nullable=False),
        sa.Column("repeat", sa.String(10), nullable=False),
        sa.Column("expires_on", sa.String(10), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("tries", sa.Integer(), nullable=False),
        sa.Column("last_note", sa.Text(), nullable=True),
        sa.Column("created_on", sa.String(10), nullable=False),
        sa.Column("finished_on", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_franchise_orders_world_id", "franchise_orders", ["world_id"])
    op.create_index("ix_franchise_orders_federation_id", "franchise_orders", ["federation_id"])
    op.create_table(
        "franchise_decisions", *_shared(),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("tick", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("game_date", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("headline", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("outcome_on", sa.String(10), nullable=True),
        sa.Column("answer_by", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_franchise_decisions_world_id", "franchise_decisions", ["world_id"])
    op.create_index("ix_franchise_decisions_fed_tick", "franchise_decisions", ["federation_id", "tick"])


def downgrade() -> None:
    op.drop_table("franchise_decisions")
    op.drop_table("franchise_orders")
    op.drop_table("franchise_guidance")
