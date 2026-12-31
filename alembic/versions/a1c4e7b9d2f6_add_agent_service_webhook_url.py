"""Add the webhook_url columns the agent service models expect.

A database built only from migrations had neither column, so every query on
agents or federations failed. Databases built by create_all already have them.

Revision ID: a1c4e7b9d2f6
Revises: f9b1c3d5e7a2
"""

from alembic import op
import sqlalchemy as sa


revision = "a1c4e7b9d2f6"
down_revision = "f9b1c3d5e7a2"
branch_labels = None
depends_on = None


TABLES = ("agents", "federations")


def upgrade() -> None:
    if op.get_context().as_sql:
        # Generating SQL offline: there is no database to look at.
        for table in TABLES:
            op.add_column(table, sa.Column("webhook_url", sa.String(), nullable=True))
        return
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    for table in TABLES:
        if table not in existing:
            continue
        if "webhook_url" not in {column["name"] for column in inspector.get_columns(table)}:
            op.add_column(table, sa.Column("webhook_url", sa.String(), nullable=True))


def downgrade() -> None:
    # Databases made by create_all had these columns before this revision, so leave them.
    pass
