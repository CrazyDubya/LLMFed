"""Add single-column indexes on eight foreign key columns across core tables.

Revision ID: f8a1c3e5b7d9
Revises: c4e8a1d7b530
"""
from alembic import op

revision = "f8a1c3e5b7d9"
down_revision = "c4e8a1d7b530"
branch_labels = None
depends_on = None

_INDEXES = (
    ("ix_show_segments_match_id", "show_segments", ["match_id"]),
    ("ix_show_segments_promo_id", "show_segments", ["promo_id"]),
    ("ix_matches_championship_id", "matches", ["championship_id"]),
    ("ix_matches_winner_id", "matches", ["winner_id"]),
    ("ix_championships_current_holder_id", "championships", ["current_holder_id"]),
    ("ix_storylines_federation_id", "storylines", ["federation_id"]),
    ("ix_players_federation_id", "players", ["federation_id"]),
    ("ix_players_wrestler_id", "players", ["wrestler_id"]),
)


def upgrade() -> None:
    for name, table_name, columns in _INDEXES:
        op.create_index(name, table_name, columns, if_not_exists=True)


def downgrade() -> None:
    for name, table_name, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table_name, if_exists=True)
