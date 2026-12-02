"""Add promoter talent offer terms.

Revision ID: c1122184ea79
Revises: 2870f555ed79
"""

from alembic import op
import sqlalchemy as sa

revision = "c1122184ea79"
down_revision = "2870f555ed79"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("talent_offers", sa.Column("source_contract_id", sa.String()))
    op.add_column("talent_offers", sa.Column("buyout_fee", sa.Float()))
    op.add_column("talent_offers", sa.Column("outcome", sa.Text()))


def downgrade() -> None:
    with op.batch_alter_table("talent_offers") as batch:
        batch.drop_column("outcome")
        batch.drop_column("buyout_fee")
        batch.drop_column("source_contract_id")
