"""Add booked alignment turns and their results to promo segments."""

from alembic import op
import sqlalchemy as sa


revision = "ed2f107c5b8a"
down_revision = "c8d4f2a6e913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name == "sqlite":
        op.execute(
            "ALTER TABLE show_segments ADD COLUMN promo_turn_wrestler_id VARCHAR "
            "REFERENCES game_wrestlers (id)"
        )
    else:
        op.add_column("show_segments", sa.Column(
            "promo_turn_wrestler_id", sa.String(),
            sa.ForeignKey("game_wrestlers.id", name="fk_show_segments_promo_turn_wrestler_id"),
            nullable=True,
        ))
    op.add_column("show_segments", sa.Column("promo_turn_alignment", sa.String(20), nullable=True))
    op.add_column("show_segments", sa.Column("promo_turn_result", sa.Text(), nullable=True))


def downgrade() -> None:
    sqlite = op.get_context().dialect.name == "sqlite"
    if sqlite and op.get_context().as_sql:
        op.drop_column("show_segments", "promo_turn_wrestler_id")
        op.drop_column("show_segments", "promo_turn_alignment")
        op.drop_column("show_segments", "promo_turn_result")
        return
    with op.batch_alter_table("show_segments") as batch:
        if not sqlite:
            batch.drop_constraint("fk_show_segments_promo_turn_wrestler_id", type_="foreignkey")
        batch.drop_column("promo_turn_wrestler_id")
        batch.drop_column("promo_turn_alignment")
        batch.drop_column("promo_turn_result")
