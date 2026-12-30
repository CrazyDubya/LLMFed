"""Give existing tag champions their recorded partner.

Before co-champions, a tag title stored one holder. Without a second holder the
booker never puts that title on a card again. Fill it from the holder's tag team.

Revision ID: f9b1c3d5e7a2
Revises: f8c9a1e2b4d7
"""

from alembic import op
import sqlalchemy as sa


revision = "f9b1c3d5e7a2"
down_revision = "f8c9a1e2b4d7"
branch_labels = None
depends_on = None


titles = sa.table(
    "championships",
    sa.column("id", sa.String), sa.column("world_id", sa.String), sa.column("federation_id", sa.String),
    sa.column("is_tag_team", sa.Boolean), sa.column("current_holder_id", sa.String),
    sa.column("current_holder2_id", sa.String), sa.column("current_holder_team_id", sa.String),
)
reigns = sa.table(
    "championship_history",
    sa.column("championship_id", sa.String), sa.column("wrestler_id", sa.String),
    sa.column("wrestler2_id", sa.String), sa.column("tag_team_id", sa.String), sa.column("reign_end", sa.String),
)
teams = sa.table(
    "tag_teams",
    sa.column("id", sa.String), sa.column("world_id", sa.String), sa.column("wrestler1_id", sa.String),
    sa.column("wrestler2_id", sa.String), sa.column("formed_date", sa.String), sa.column("dissolved_date", sa.String),
)
contracts = sa.table(
    "contracts",
    sa.column("wrestler_id", sa.String), sa.column("federation_id", sa.String), sa.column("status", sa.String),
)


def upgrade() -> None:
    if op.get_context().as_sql:
        return
    bind = op.get_bind()
    lone = bind.execute(sa.select(titles).where(
        titles.c.is_tag_team.is_(True), titles.c.current_holder_id.isnot(None),
        titles.c.current_holder2_id.is_(None),
    )).mappings().all()
    for title in lone:
        holder = title["current_holder_id"]
        for team in bind.execute(sa.select(teams).where(
            teams.c.world_id == title["world_id"], teams.c.dissolved_date.is_(None),
            sa.or_(teams.c.wrestler1_id == holder, teams.c.wrestler2_id == holder),
        ).order_by(teams.c.formed_date.desc(), teams.c.id)).mappings():
            partner = team["wrestler2_id"] if team["wrestler1_id"] == holder else team["wrestler1_id"]
            signed = bind.execute(sa.select(contracts.c.wrestler_id).where(
                contracts.c.wrestler_id == partner, contracts.c.federation_id == title["federation_id"],
                contracts.c.status == "active",
            )).first()
            if signed is None:
                continue
            bind.execute(titles.update().where(titles.c.id == title["id"]).values(
                current_holder2_id=partner, current_holder_team_id=team["id"]))
            bind.execute(reigns.update().where(
                reigns.c.championship_id == title["id"], reigns.c.wrestler_id == holder,
                reigns.c.reign_end.is_(None),
            ).values(wrestler2_id=partner, tag_team_id=team["id"]))
            break


def downgrade() -> None:
    # Data only; the partners stay recorded.
    pass
