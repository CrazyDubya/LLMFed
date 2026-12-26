"""Contracts carry clauses: creative control, a title guarantee, no trades.

Revision ID: f2b4d6e8a0c3
Revises: e1a3c5d7f9b2
"""
from alembic import op
import sqlalchemy as sa

revision = "f2b4d6e8a0c3"
down_revision = "e1a3c5d7f9b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("contracts") as batch:
        batch.add_column(sa.Column("clauses", sa.JSON(), nullable=True))
    with op.batch_alter_table("contract_renewals") as batch:
        batch.add_column(sa.Column("offer_clauses", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("contract_renewals") as batch:
        batch.drop_column("offer_clauses")
    with op.batch_alter_table("contracts") as batch:
        batch.drop_column("clauses")
