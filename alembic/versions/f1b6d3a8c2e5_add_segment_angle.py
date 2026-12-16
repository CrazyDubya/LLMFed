"""Add show_segments.angle for backstage, interview and attack segments.

Revision ID: f1b6d3a8c2e5
Revises: e4a7c2d9b1f3
"""
from alembic import op
import sqlalchemy as sa

revision = "f1b6d3a8c2e5"
down_revision = "e4a7c2d9b1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("show_segments") as batch:
        batch.add_column(sa.Column("angle", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("show_segments") as batch:
        batch.drop_column("angle")
