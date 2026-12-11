"""Add contract renewals: talks to extend a contract before it runs out."""

from alembic import op
import sqlalchemy as sa


revision = "4e1b7c9d2f60"
down_revision = "9c4f0e2b7a15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_renewals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id"), nullable=False),
        sa.Column("contract_id", sa.String(), sa.ForeignKey("contracts.id"), nullable=False),
        sa.Column("wrestler_id", sa.String(), sa.ForeignKey("game_wrestlers.id"), nullable=False),
        sa.Column("federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("current_salary", sa.Float(), nullable=False),
        sa.Column("ask_salary", sa.Float(), nullable=False),
        sa.Column("offer_salary", sa.Float(), nullable=True),
        sa.Column("counter_salary", sa.Float(), nullable=True),
        sa.Column("length_weeks", sa.Integer(), nullable=False, server_default="52"),
        sa.Column("offers_made", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deadline", sa.String(10), nullable=False),
        sa.Column("opened_date", sa.String(10), nullable=False),
        sa.Column("closed_date", sa.String(10), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("contract_id", "deadline", name="uq_contract_renewals_contract_deadline"),
    )
    op.create_index("ix_contract_renewals_world_id", "contract_renewals", ["world_id"])
    op.create_index("ix_contract_renewals_wrestler_id", "contract_renewals", ["wrestler_id"])
    op.create_index("ix_contract_renewals_federation_id", "contract_renewals", ["federation_id"])


def downgrade() -> None:
    op.drop_table("contract_renewals")
