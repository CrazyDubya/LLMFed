"""add brand titles and brand-only PPVs

Revision ID: c7e2a4b9d1f6
Revises: b6d9f2a5c8e1
"""
from alembic import op
import sqlalchemy as sa

revision = "c7e2a4b9d1f6"
down_revision = "b6d9f2a5c8e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("championships", sa.Column("brand_id", sa.String(), nullable=True))
    op.create_index("ix_championships_brand_id", "championships", ["brand_id"])
    op.add_column("ppv_events", sa.Column("brand_id", sa.String(), nullable=True))
    op.create_index("ix_ppv_events_brand_id", "ppv_events", ["brand_id"])


def downgrade() -> None:
    op.drop_index("ix_ppv_events_brand_id", table_name="ppv_events")
    with op.batch_alter_table("ppv_events") as batch:
        batch.drop_column("brand_id")
    op.drop_index("ix_championships_brand_id", table_name="championships")
    with op.batch_alter_table("championships") as batch:
        batch.drop_column("brand_id")
