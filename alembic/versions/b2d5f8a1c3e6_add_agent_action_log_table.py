"""Add the agent_action_log table the agent actions endpoint writes to.

A database built only from migrations did not have it, so
POST /agents/{agent_id}/actions failed. Databases built by create_all already
have it.

Revision ID: b2d5f8a1c3e6
Revises: a1c4e7b9d2f6
"""

from alembic import op
import sqlalchemy as sa


revision = "b2d5f8a1c3e6"
down_revision = "a1c4e7b9d2f6"
branch_labels = None
depends_on = None


TABLE = "agent_action_log"


def upgrade() -> None:
    # Offline SQL generation has no database to look at.
    if not op.get_context().as_sql and sa.inspect(op.get_bind()).has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("target_agent_id", sa.String(), nullable=True),
        sa.Column("chosen_action_id", sa.String(), nullable=False),
        sa.Column("commentary", sa.Text(), nullable=True),
        sa.Column("intensity", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_agent_action_log_event_id", TABLE, ["event_id"])
    op.create_index("ix_agent_action_log_agent_id", TABLE, ["agent_id"])


def downgrade() -> None:
    # Databases made by create_all had this table before this revision, so leave it.
    pass
