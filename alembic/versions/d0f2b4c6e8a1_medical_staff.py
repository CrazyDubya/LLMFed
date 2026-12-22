"""The business office hires medical staff.

Revision ID: d0f2b4c6e8a1
Revises: c9e1a3b5d7f0
"""
from alembic import op
import sqlalchemy as sa

revision = "d0f2b4c6e8a1"
down_revision = "c9e1a3b5d7f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("federation_business") as batch:
        batch.add_column(sa.Column("medical_level", sa.String(10), nullable=False, server_default="none"))


def downgrade() -> None:
    with op.batch_alter_table("federation_business") as batch:
        batch.drop_column("medical_level")
