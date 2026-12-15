"""add post_match_interviews: promos cut right after a match

Revision ID: f4b7d0a3e6c8
Revises: e3a6c9f2d5b7
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "f4b7d0a3e6c8"
down_revision = "e3a6c9f2d5b7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "post_match_interviews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id"), nullable=False),
        sa.Column("match_id", sa.String(), sa.ForeignKey("matches.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("call", sa.String(length=12), nullable=False, server_default="none"),
        sa.Column("target_wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("championship_id", sa.String(), sa.ForeignKey("championships.id"), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_score", sa.Float(), nullable=True),
        sa.Column("quality", sa.Float(), nullable=True),
        sa.Column("verdict_reason", sa.Text(), nullable=True),
        sa.Column("written_by", sa.String(length=10), nullable=False, server_default="player"),
        sa.Column("intent_id", sa.String(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("game_date", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("match_id", name="uq_post_match_interviews_match_id"),
    )
    op.create_index("ix_post_match_interviews_world_id", "post_match_interviews", ["world_id"])
    op.create_index("ix_post_match_interviews_federation_id", "post_match_interviews", ["federation_id"])
    op.create_index("ix_post_match_interviews_show_id", "post_match_interviews", ["show_id"])


def downgrade():
    op.drop_index("ix_post_match_interviews_show_id", table_name="post_match_interviews")
    op.drop_index("ix_post_match_interviews_federation_id", table_name="post_match_interviews")
    op.drop_index("ix_post_match_interviews_world_id", table_name="post_match_interviews")
    op.drop_table("post_match_interviews")
