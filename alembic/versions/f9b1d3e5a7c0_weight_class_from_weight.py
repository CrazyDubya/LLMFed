"""A wrestler's weight class follows from what they weigh.

It was picked at random before, so it could say cruiserweight about a 120 kg wrestler.

Revision ID: f9b1d3e5a7c0
Revises: e8a0c2d4f6b9
"""
from alembic import op

revision = "f9b1d3e5a7c0"
down_revision = "e8a0c2d4f6b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE game_wrestlers SET weight_class = CASE"
        " WHEN weight_kg <= 82 THEN 'lightweight'"
        " WHEN weight_kg <= 93 THEN 'cruiserweight'"
        " WHEN weight_kg <= 102 THEN 'middleweight'"
        " WHEN weight_kg < 113 THEN 'heavyweight'"
        " ELSE 'super_heavyweight' END"
        " WHERE weight_kg IS NOT NULL")


def downgrade() -> None:
    """The random classes aren't kept anywhere, so there's nothing to put back."""
