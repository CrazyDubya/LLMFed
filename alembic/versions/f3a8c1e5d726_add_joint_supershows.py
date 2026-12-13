"""Add joint supershows: the deal's show, and which promotion booked each segment."""

from alembic import op
import sqlalchemy as sa


revision = "f3a8c1e5d726"
down_revision = "d2e7a9c4b813"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("promoter_deals") as batch:
        batch.add_column(sa.Column("show_id", sa.String(), nullable=True))
        batch.create_index("ix_promoter_deals_show_id", ["show_id"])
    with op.batch_alter_table("show_segments") as batch:
        batch.add_column(sa.Column("booked_by_federation_id", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("show_segments") as batch:
        batch.drop_column("booked_by_federation_id")
    with op.batch_alter_table("promoter_deals") as batch:
        batch.drop_index("ix_promoter_deals_show_id")
        batch.drop_column("show_id")
