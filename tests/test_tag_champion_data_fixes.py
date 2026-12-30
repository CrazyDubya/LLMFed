"""Tag champions recorded before co-champions, and leftover second holders."""

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core_engine import match_aftermath

from models.db_models import Base
from models.game_models import (
    ChampionshipDB,
    ChampionshipHistoryDB,
    ContractDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    TagTeamDB,
)

MIGRATION = Path(__file__).parents[1] / "alembic/versions/f9b1c3d5e7a2_backfill_tag_champion_partners.py"


def _upgrade(engine):
    spec = importlib.util.spec_from_file_location("backfill", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()


def test_backfill_fills_partner_only_for_signed_tag_teams():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for title_id, holder, is_tag in (("tag", "a", True), ("loner", "c", True), ("singles", "a", False)):
            db.add(ChampionshipDB(id=title_id, world_id="w", federation_id="f", name=title_id,
                                  is_tag_team=is_tag, current_holder_id=holder))
            db.add(ChampionshipHistoryDB(championship_id=title_id, wrestler_id=holder, reign_start="2026-01-01"))
        db.add(TagTeamDB(id="team", world_id="w", name="Team", wrestler1_id="b", wrestler2_id="a"))
        db.add(ContractDB(world_id="w", wrestler_id="b", federation_id="f", status="active",
                          salary_weekly=1, start_date="2026-01-01", end_date="2027-01-01"))
        db.commit()

    _upgrade(engine)

    with Session(engine) as db:
        tag = db.get(ChampionshipDB, "tag")
        assert (tag.current_holder2_id, tag.current_holder_team_id) == ("b", "team")
        assert db.query(ChampionshipHistoryDB).filter_by(championship_id="tag").one().wrestler2_id == "b"
        assert db.get(ChampionshipDB, "loner").current_holder2_id is None
        assert db.get(ChampionshipDB, "singles").current_holder2_id is None


def test_lone_tag_champion_winning_with_a_partner_is_a_defense():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for wid in ("a", "b", "c", "d"):
            db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.upper()))
        belt = ChampionshipDB(id="tag", world_id="w", federation_id="f", name="Tag", is_tag_team=True,
                              current_holder_id="a", defenses=0)
        match = MatchDB(world_id="w", match_type="tag_team", is_title_match=True, championship_id="tag",
                        is_completed=True, winner_id="b", finish_type="pinfall")
        db.add_all([belt, match, ChampionshipHistoryDB(championship_id="tag", wrestler_id="a",
                                                       reign_start="2026-01-01")])
        db.flush()
        people = [MatchParticipantDB(match_id=match.id, wrestler_id=wid, team=team, is_winner=team == 1)
                  for wid, team in (("b", 1), ("a", 1), ("c", 2), ("d", 2))]
        db.add_all(people)
        db.flush()

        match_aftermath._handle_title_result(db, match, people[:2], people[2:], "2026-02-01")
        db.flush()

        assert belt.defenses == 1
        assert set(belt.holder_ids) == {"a", "b"}
        reign = db.query(ChampionshipHistoryDB).filter_by(championship_id="tag").one()
        assert {reign.wrestler_id, reign.wrestler2_id} == {"a", "b"} and reign.reign_end is None
