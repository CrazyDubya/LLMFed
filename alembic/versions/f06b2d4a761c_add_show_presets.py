"""Add reusable show presets and empty card slots."""

from alembic import op
import sqlalchemy as sa


revision = "f06b2d4a761c"
down_revision = "f3a8c2d91045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "show_presets",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("show_type", sa.String(20), nullable=False),
        sa.Column("venue", sa.String(100), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("slots", sa.JSON(), nullable=False),
    )
    op.create_index("ix_show_presets_world_federation", "show_presets", ["world_id", "federation_id"])
    op.add_column("show_segments", sa.Column("slot", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_index("ix_show_presets_world_federation", table_name="show_presets")
    op.drop_table("show_presets")
    with op.batch_alter_table("show_segments") as batch_op:
        batch_op.drop_column("slot")
