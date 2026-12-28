"""Shortlisted prospects carry how closely they've been scouted.

Revision ID: a3c5e7f9b1d4
Revises: f2b4d6e8a0c3
"""
from alembic import op
import sqlalchemy as sa

revision = "a3c5e7f9b1d4"
down_revision = "f2b4d6e8a0c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("scouting_shortlist_entries") as batch:
        batch.add_column(sa.Column("scout_level", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("scouting_shortlist_entries") as batch:
        batch.drop_column("scout_level")
