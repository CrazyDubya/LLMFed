"""Add deals between promoters: loans and trades."""

from alembic import op
import sqlalchemy as sa


revision = "d2e7a9c4b813"
down_revision = "f4d8b0e6a3c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "promoter_deals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("world_id", sa.String(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("proposer_federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("partner_federation_id", sa.String(), sa.ForeignKey("game_federations.id"), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("proposed_on", sa.String(10), nullable=False),
        sa.Column("respond_by", sa.String(10), nullable=False),
        sa.Column("decided_on", sa.String(10), nullable=True),
        sa.Column("starts_on", sa.String(10), nullable=True),
        sa.Column("ends_on", sa.String(10), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_promoter_deals_world_id", "promoter_deals", ["world_id"])
    op.create_index("ix_promoter_deals_proposer_federation_id", "promoter_deals", ["proposer_federation_id"])
    op.create_index("ix_promoter_deals_partner_federation_id", "promoter_deals", ["partner_federation_id"])
    op.add_column("contracts", sa.Column("loan_deal_id", sa.String(), nullable=True))
    op.create_index("ix_contracts_loan_deal_id", "contracts", ["loan_deal_id"])


def downgrade() -> None:
    op.drop_index("ix_contracts_loan_deal_id", table_name="contracts")
    with op.batch_alter_table("contracts") as batch:
        batch.drop_column("loan_deal_id")
    op.drop_table("promoter_deals")
