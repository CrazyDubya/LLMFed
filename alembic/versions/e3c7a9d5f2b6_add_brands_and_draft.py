"""Add brands, brand rosters and the yearly brand draft; tag shows with a brand."""

from alembic import op
import sqlalchemy as sa


revision = "e3c7a9d5f2b6"
down_revision = "d2b6f8c4e1a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brands",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("show_name", sa.String(60), nullable=False),
        sa.Column("show_day", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("split_date", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("federation_id", "name", name="uq_brand_name"),
    )
    op.create_index("ix_brands_world_id", "brands", ["world_id"])
    op.create_index("ix_brands_federation_id", "brands", ["federation_id"])

    op.create_table(
        "brand_rosters",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("brand_id", sa.String(), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("how", sa.String(20), nullable=False, server_default="assigned"),
        sa.Column("is_protected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("assigned_date", sa.String(10), nullable=False),
        sa.UniqueConstraint("federation_id", "wrestler_id", name="uq_brand_roster_wrestler"),
    )
    op.create_index("ix_brand_rosters_world_id", "brand_rosters", ["world_id"])
    op.create_index("ix_brand_rosters_federation_id", "brand_rosters", ["federation_id"])
    op.create_index("ix_brand_rosters_brand_id", "brand_rosters", ["brand_id"])

    op.create_table(
        "brand_drafts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("opened_date", sa.String(10), nullable=False),
        sa.Column("draft_date", sa.String(10), nullable=False),
        sa.Column("picks", sa.JSON(), nullable=False),
        sa.Column("trades", sa.JSON(), nullable=False),
        sa.UniqueConstraint("federation_id", "year", name="uq_brand_draft_year"),
    )
    op.create_index("ix_brand_drafts_world_id", "brand_drafts", ["world_id"])
    op.create_index("ix_brand_drafts_federation_id", "brand_drafts", ["federation_id"])

    op.add_column("shows", sa.Column("brand_id", sa.String(), nullable=True))
    op.create_index("ix_shows_brand_id", "shows", ["brand_id"])


def downgrade() -> None:
    op.drop_index("ix_shows_brand_id", table_name="shows")
    with op.batch_alter_table("shows") as batch_op:
        batch_op.drop_column("brand_id")
    op.drop_table("brand_drafts")
    op.drop_table("brand_rosters")
    op.drop_table("brands")
