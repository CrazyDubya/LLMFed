"""Add backstage talks: a promoter's word with a wrestler, and the promises made."""

from alembic import op
import sqlalchemy as sa


revision = "7a3d5e1c9b28"
down_revision = "4e1b7c9d2f60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "backstage_talks",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("talk_date", sa.String(10), nullable=False),
        sa.Column("approach", sa.String(30), nullable=False),
        sa.Column("words", sa.Text(), nullable=True),
        sa.Column("reply", sa.Text(), nullable=False),
        sa.Column("voiced_by_ai", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("grievance", sa.String(30), nullable=True),
        sa.Column("morale_change", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("promise_kind", sa.String(20), nullable=True),
        sa.Column("championship_id", sa.String(), sa.ForeignKey("championships.id"), nullable=True),
        sa.Column("promise_deadline", sa.String(10), nullable=True),
        sa.Column("promise_status", sa.String(10), nullable=True),
        sa.Column("promise_closed_date", sa.String(10), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_backstage_talks_world_id", "backstage_talks", ["world_id"])
    op.create_index("ix_backstage_talks_federation_id", "backstage_talks", ["federation_id"])
    op.create_index("ix_backstage_talks_wrestler_id", "backstage_talks", ["wrestler_id"])


def downgrade() -> None:
    op.drop_table("backstage_talks")
