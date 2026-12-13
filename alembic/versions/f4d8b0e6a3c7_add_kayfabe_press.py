"""Add reporters, their scoops and post-show press conferences."""

from alembic import op
import sqlalchemy as sa


revision = "f4d8b0e6a3c7"
down_revision = "e3c7a9d5f2b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reporters",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(20), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("outlet", sa.String(60), nullable=False),
        sa.Column("style", sa.String(10), nullable=False),
        sa.Column("accuracy", sa.Float(), nullable=False, server_default="0.7"),
        sa.Column("credibility", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("attitude", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_id", "key", name="uq_reporter_key"),
    )
    op.create_index("ix_reporters_world_id", "reporters", ["world_id"])

    op.create_table(
        "scoops",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reporter_id", sa.String(), sa.ForeignKey("reporters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("subject_wrestler_id", sa.String(), nullable=True),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("is_true", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("game_date", sa.String(10), nullable=False),
        sa.Column("resolves_by", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("stance", sa.String(10), nullable=True),
        sa.Column("news_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_scoops_world_id", "scoops", ["world_id"])
    op.create_index("ix_scoops_reporter_id", "scoops", ["reporter_id"])
    op.create_index("ix_scoops_federation_id", "scoops", ["federation_id"])

    op.create_table(
        "press_conferences",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("show_id", sa.String(), sa.ForeignKey("shows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("game_date", sa.String(10), nullable=False),
        sa.Column("expires_date", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("questions", sa.JSON(), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("effects", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("show_id", name="uq_press_conference_show"),
    )
    op.create_index("ix_press_conferences_world_id", "press_conferences", ["world_id"])
    op.create_index("ix_press_conferences_federation_id", "press_conferences", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_press_conferences_federation_id", table_name="press_conferences")
    op.drop_index("ix_press_conferences_world_id", table_name="press_conferences")
    op.drop_table("press_conferences")
    op.drop_index("ix_scoops_federation_id", table_name="scoops")
    op.drop_index("ix_scoops_reporter_id", table_name="scoops")
    op.drop_index("ix_scoops_world_id", table_name="scoops")
    op.drop_table("scoops")
    op.drop_index("ix_reporters_world_id", table_name="reporters")
    op.drop_table("reporters")
