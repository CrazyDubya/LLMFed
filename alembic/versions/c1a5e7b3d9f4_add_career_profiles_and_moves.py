"""Add career profiles and career moves for wrestler career mode."""

from alembic import op
import sqlalchemy as sa


revision = "c1a5e7b3d9f4"
down_revision = "b9f4d6a2c8e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "career_profiles",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False, unique=True),
        sa.Column("agent", sa.String(10), nullable=False, server_default="none"),
        sa.Column("agent_hired_date", sa.String(10), nullable=True),
        sa.Column("side_earnings", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hurt_until", sa.String(10), nullable=True),
        sa.Column("hurt_matches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("farewell_announced_date", sa.String(10), nullable=True),
        sa.Column("farewell_shows_left", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_career_profiles_world_id", "career_profiles", ["world_id"])

    op.create_table(
        "career_moves",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(15), nullable=False, server_default="done"),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("move_date", sa.String(10), nullable=False),
        sa.Column("decided_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_career_moves_world_id", "career_moves", ["world_id"])
    op.create_index("ix_career_moves_wrestler_id", "career_moves", ["wrestler_id"])
    op.create_index("ix_career_moves_federation_id", "career_moves", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_career_moves_federation_id", table_name="career_moves")
    op.drop_index("ix_career_moves_wrestler_id", table_name="career_moves")
    op.drop_index("ix_career_moves_world_id", table_name="career_moves")
    op.drop_table("career_moves")
    op.drop_index("ix_career_profiles_world_id", table_name="career_profiles")
    op.drop_table("career_profiles")
