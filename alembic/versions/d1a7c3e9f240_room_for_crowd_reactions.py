"""Room for a whole crowd reaction on each move of a match.

Reactions such as "This is awesome!" plus a clap-along run past 30 characters.
SQLite never minded; Postgres refused the match.

Revision ID: d1a7c3e9f240
Revises: c4e8a1d7b530
"""

import sqlalchemy as sa
from alembic import op

revision = "d1a7c3e9f240"
down_revision = "c4e8a1d7b530"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "sqlite":  # which never checks a length
        op.alter_column("match_events", "crowd_reaction", existing_type=sa.String(length=30), type_=sa.Text(),
                        existing_nullable=True)


def downgrade() -> None:
    if op.get_context().dialect.name != "sqlite":
        op.execute("UPDATE match_events SET crowd_reaction = substr(crowd_reaction, 1, 30)")
        op.alter_column("match_events", "crowd_reaction", existing_type=sa.Text(), type_=sa.String(length=30),
                        existing_nullable=True)
