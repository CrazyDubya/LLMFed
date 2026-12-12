"""Add wrestling schools and trainees for developmental."""

from alembic import op
import sqlalchemy as sa


revision = "d2b6f8c4e1a5"
down_revision = "c1a5e7b3d9f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "schools",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False, unique=True),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("coach_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=True),
        sa.Column("opened_date", sa.String(10), nullable=False),
        sa.Column("last_scouted_date", sa.String(10), nullable=True),
        sa.Column("graduates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_schools_world_id", "schools", ["world_id"])

    op.create_table(
        "trainees",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False, unique=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="scouted"),
        sa.Column("region", sa.String(30), nullable=False),
        sa.Column("potential", sa.Integer(), nullable=False),
        sa.Column("report_low", sa.Integer(), nullable=False),
        sa.Column("report_high", sa.Integer(), nullable=False),
        sa.Column("weeks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hurt_weeks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_report", sa.Text(), nullable=True),
        sa.Column("scouted_date", sa.String(10), nullable=False),
        sa.Column("enrolled_date", sa.String(10), nullable=True),
        sa.Column("finished_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_trainees_world_id", "trainees", ["world_id"])
    op.create_index("ix_trainees_federation_id", "trainees", ["federation_id"])


def downgrade() -> None:
    op.drop_index("ix_trainees_federation_id", table_name="trainees")
    op.drop_index("ix_trainees_world_id", table_name="trainees")
    op.drop_table("trainees")
    op.drop_index("ix_schools_world_id", table_name="schools")
    op.drop_table("schools")
