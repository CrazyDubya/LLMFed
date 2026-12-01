"""Keep the legacy schema revision as an alias for the shared DDL.

Revision ID: 9a7c5fdfaba6
Revises: abc0cf32b69a

The original 9a7c5fdfaba6 duplicated abc0cf32b69a's schema, except
for the nullability and default of win_streak, which 3313c01b8b58
reconciles. Making abc0cf32b69a the parent keeps existing stamps
valid without replaying the shared DDL.
"""

revision = "9a7c5fdfaba6"
down_revision = "abc0cf32b69a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
