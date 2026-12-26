"""Vignette runs gain a kind: a debut, or the return of an injured star.

Revision ID: e4a6c8b0d2f6
Revises: d3f5a7c9e1b4
"""
from alembic import op
import sqlalchemy as sa

revision = "e4a6c8b0d2f6"
down_revision = "d3f5a7c9e1b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("debut_vignettes") as batch:
        batch.add_column(sa.Column("kind", sa.String(10), nullable=False, server_default="debut"))


def downgrade() -> None:
    with op.batch_alter_table("debut_vignettes") as batch:
        batch.drop_column("kind")
