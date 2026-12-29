"""Follow a promotion or a title.

Revision ID: b1d3f5a7c9e2
Revises: a0c2e4f6b8d1
"""
from alembic import op
import sqlalchemy as sa

revision = "b1d3f5a7c9e2"
down_revision = "a0c2e4f6b8d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subject_follows",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("last_state", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "kind", "subject_id", name="uq_subject_follow_user_subject"),
    )
    op.create_index("ix_subject_follows_user_id", "subject_follows", ["user_id"])
    op.create_index("ix_subject_follows_world_id", "subject_follows", ["world_id"])


def downgrade() -> None:
    op.drop_table("subject_follows")
