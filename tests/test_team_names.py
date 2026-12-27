"""Team name generator: three suggestions from styles, hometowns and surnames, with no duplicates in a world."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import live_show_service, team_name_service as tn
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowSegmentDB, TagTeamDB,
    WorldDB, WrestlerStatsDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid, name, town in (("a", "Bram Vale", "Chicago, IL"), ("b", "Silas Thorne", "Chicago, IL"),
                            ("c", "Nico Quill", "Austin, TX"), ("d", "Teo Ashby", "Tulsa, OK")):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=name, hometown=town))
        db.add(WrestlerStatsDB(wrestler_id=wid, power=90, aerial=20, speed=20))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    db.add(TagTeamDB(id="t1", world_id="w", name="Old Name", wrestler1_id="a", wrestler2_id="b", is_active=True))
    db.add(TagTeamDB(id="t2", world_id="w", name="The Wrecking Crew", wrestler1_id="c", wrestler2_id="d",
                     is_active=True))
    db.flush()


def test_three_suggestions_from_styles_hometowns_and_surnames(db):
    _seed(db)
    a, b = db.get(GameWrestlerDB, "a"), db.get(GameWrestlerDB, "b")
    names = tn.suggest(db, "w", a, b)
    assert len(names) == 3 and len(set(names)) == 3
    assert any("Chicago" in n for n in names)
    assert "Thorne & Vale" in names
    assert tn.suggest(db, "w", b, a) == names    # the same pair always gets the same three


def test_no_duplicates_in_a_world(db):
    _seed(db)
    c, d = db.get(GameWrestlerDB, "c"), db.get(GameWrestlerDB, "d")
    for pool_name in tn.suggest(db, "w", c, d):
        assert pool_name.lower() != "the wrecking crew"   # another team already has it
    db.add(TagTeamDB(world_id="w", name="Thorne & Vale", wrestler1_id="c", wrestler2_id="a", is_active=False))
    db.flush()
    assert "Thorne & Vale" not in tn.suggest(db, "w", db.get(GameWrestlerDB, "a"), db.get(GameWrestlerDB, "b"))


def test_renaming_rules(db):
    _seed(db)
    team = db.get(TagTeamDB, "t1")
    with pytest.raises(tn.TeamNameError, match="already called"):
        tn.rename(db, team, "f", "the wrecking  crew")
    with pytest.raises(tn.TeamNameError, match="3 to 60"):
        tn.rename(db, team, "f", "ab")
    db.add(GameFederationDB(id="g", world_id="w", name="G"))
    db.flush()
    with pytest.raises(tn.TeamNameError, match="isn't one of yours"):
        tn.rename(db, team, "g", "Windy City Wreckers")
    assert tn.rename(db, team, "f", "  Windy   City Wreckers ").name == "Windy City Wreckers"
    listing = tn.teams(db, "f", "w")
    assert [t["name"] for t in listing["teams"]] == ["The Wrecking Crew", "Windy City Wreckers"]


def test_cards_call_the_team_by_its_name(db):
    _seed(db)
    m = MatchDB(id="m", world_id="w", match_type="tag_team")
    db.add(m)
    db.flush()
    for wid, team in (("a", 0), ("b", 0), ("c", 1), ("d", 1)):
        db.add(MatchParticipantDB(match_id="m", wrestler_id=wid, role="competitor", team=team))
    seg = ShowSegmentDB(show_id="s", match_id="m", position=1, segment_type="match")
    db.add(seg)
    db.flush()
    names = {w.id: w.name for w in db.query(GameWrestlerDB)}
    assert live_show_service._segment_title(db, seg, names) == (
        "Old Name (Bram Vale & Silas Thorne) vs The Wrecking Crew (Nico Quill & Teo Ashby)")
