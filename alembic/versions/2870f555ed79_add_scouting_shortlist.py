"""Add federation scouting shortlist.

Revision ID: 2870f555ed79
Revises: d5ab620ee17a
"""

from alembic import op
import sqlalchemy as sa


revision = "2870f555ed79"
down_revision = "d5ab620ee17a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scouting_shortlist_entries",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("federation_id", "wrestler_id", name="uq_scouting_shortlist_federation_wrestler"),
    )


def downgrade() -> None:
    op.drop_table("scouting_shortlist_entries")
