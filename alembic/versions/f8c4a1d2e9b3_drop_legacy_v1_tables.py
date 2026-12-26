"""Drop empty legacy v1 tables if present.

Revision ID: f8c4a1d2e9b3
Revises: c4e8a1d7b530
"""

from alembic import context, op
import sqlalchemy as sa


revision = "f8c4a1d2e9b3"
down_revision = "c4e8a1d7b530"
branch_labels = None
depends_on = None

# Ordered so reigns (which has a foreign key to titles.title_id) is dropped before titles.
LEGACY_V1_TABLES = (
    "reigns",
    "titles",
    "venues",
    "tier9_immutables",
    "card_revenue",
)


def upgrade() -> None:
    if context.is_offline_mode():
        return

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name in LEGACY_V1_TABLES:
        if table_name not in existing_tables:
            continue
        if table_name == "titles" and "reigns" in existing_tables:
            # Preserve titles if reigns still exists (reigns.title_id references titles.title_id).
            continue
        row_count = bind.execute(
            sa.select(sa.func.count()).select_from(sa.table(table_name))
        ).scalar_one()
        if row_count == 0:
            op.drop_table(table_name)
            existing_tables.remove(table_name)


def downgrade() -> None:
    # Explicit no-op: the legacy v1 tables (reigns, titles, venues, tier9_immutables,
    # card_revenue) are permanently retired and must not be recreated.
    pass
