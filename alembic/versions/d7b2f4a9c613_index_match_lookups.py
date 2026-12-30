"""Index the columns every match, title and referee lookup goes through.

Finding a match's show meant reading every segment ever booked, and that
grew with the world's age.

Revision ID: d7b2f4a9c613
Revises: d1a7c3e9f240
"""
from alembic import op

revision = "d7b2f4a9c613"
down_revision = "d1a7c3e9f240"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_show_segments_match_id", "show_segments", "match_id"),
    ("ix_matches_championship_id", "matches", "championship_id"),
    ("ix_matches_referee_id", "matches", "referee_id"),
)


def upgrade() -> None:
    for name, table, column in INDEXES:
        op.create_index(name, table, [column], if_not_exists=True)


def downgrade() -> None:
    for name, table, _column in reversed(INDEXES):
        op.drop_index(name, table_name=table, if_exists=True)
