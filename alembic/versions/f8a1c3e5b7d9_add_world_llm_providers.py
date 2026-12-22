"""Add world_llm_providers for encrypted per-world BYOK keys and managed tiers.

Revision ID: f8a1c3e5b7d9
Revises: d3f5a7c9e1b4
"""
from alembic import op
import sqlalchemy as sa

revision = "f8a1c3e5b7d9"
down_revision = "d3f5a7c9e1b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "world_llm_providers",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("access_mode", sa.String(20), nullable=False, server_default="server_default"),
        sa.Column("subscription_tier", sa.String(30), nullable=True),
        sa.Column("provider", sa.String(30), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("api_base", sa.String(255), nullable=True),
        sa.Column("encrypted_api_key", sa.Text(), nullable=True),
        sa.Column("key_hint", sa.String(32), nullable=True),
        sa.Column("last_test_ok", sa.Boolean(), nullable=True),
        sa.Column("last_test_latency_ms", sa.Integer(), nullable=True),
        sa.Column("last_test_error", sa.String(255), nullable=True),
        sa.Column("last_tested_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_world_llm_providers_world_id", "world_llm_providers", ["world_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_world_llm_providers_world_id", table_name="world_llm_providers")
    op.drop_table("world_llm_providers")
