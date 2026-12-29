"""Tag team rankings and contending teams."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import tag_rankings_service as trs
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, TagTeamDB, WorldDB,
)

TODAY = "2026-06-01"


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
    db.add(WorldDB(id="w", name="W", current_game_date=TODAY))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid in "abcdefgh":
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.upper()))
        if wid != "h":
            db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    db.add_all([
        TagTeamDB(id="t1", world_id="w", name="Alpha", wrestler1_id="a", wrestler2_id="b", team_chemistry=50),
        TagTeamDB(id="t2", world_id="w", name="Bravo", wrestler1_id="c", wrestler2_id="d", team_chemistry=30),
        TagTeamDB(id="t3", world_id="w", name="Charlie", wrestler1_id="e", wrestler2_id="f", team_chemistry=0),
        TagTeamDB(id="t4", world_id="w", name="Outside", wrestler1_id="g", wrestler2_id="h"),
        TagTeamDB(id="t5", world_id="w", name="Split", wrestler1_id="a", wrestler2_id="c", is_active=False),
    ])
    db.flush()


def _tag(db, i, day, winners, losers, rating=3.0):
    db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date=day, is_completed=True))
    db.add(MatchDB(id=f"m{i}", world_id="w", is_completed=True, match_rating=rating, winner_id=winners[0],
                   match_type="tag_team"))
    db.flush()
    db.add(ShowSegmentDB(show_id=f"s{i}", match_id=f"m{i}", position=1, segment_type="match"))
    db.add_all(MatchParticipantDB(match_id=f"m{i}", wrestler_id=w, team=0, is_winner=True) for w in winners)
    db.add_all(MatchParticipantDB(match_id=f"m{i}", wrestler_id=w, team=1, is_winner=False) for w in losers)
    db.flush()


def test_teams_rank_by_wins_together_and_chemistry(db):
    _seed(db)
    _tag(db, 1, "2026-05-25", "ab", "cd", 4.0)
    _tag(db, 2, "2026-05-20", "cd", "ef", 3.0)
    view = trs.tag_rankings(db, db.get(GameFederationDB, "f"), TODAY)
    names = [(r["name"], r["wins"], r["losses"]) for r in view["ranked"]]
    assert names == [("Alpha", 1, 0), ("Bravo", 1, 1), ("Charlie", 0, 1)]
    alpha = view["ranked"][0]
    assert alpha["score"] == round(3 * (0.5 + 4.0 / 5) + 5.0, 1)


def test_matches_apart_or_on_opposite_sides_do_not_count(db):
    _seed(db)
    _tag(db, 1, "2026-05-25", "ac", "bd")  # Alpha's partners on opposite sides
    view = trs.tag_rankings(db, db.get(GameFederationDB, "f"), TODAY)
    assert view["ranked"] == []


def test_inactive_teams_and_teams_with_a_partner_elsewhere_are_left_out(db):
    _seed(db)
    _tag(db, 1, "2026-05-25", "gh", "ab")
    _tag(db, 2, "2026-05-24", "ac", "ef")
    names = [r["name"] for r in trs.tag_rankings(db, db.get(GameFederationDB, "f"), TODAY)["ranked"]]
    assert names == ["Alpha", "Charlie"]


def test_champions_sit_above_and_the_best_healthy_team_contends(db):
    _seed(db)
    db.add(ChampionshipDB(id="tt", world_id="w", federation_id="f", name="Tag Titles", is_tag_team=True,
                          current_holder_id="a"))
    _tag(db, 1, "2026-05-25", "ab", "cd", 4.0)
    _tag(db, 2, "2026-05-24", "cd", "ef", 4.0)
    _tag(db, 3, "2026-05-23", "ef", "cd", 2.0)
    db.get(GameWrestlerDB, "c").is_injured = True
    db.flush()
    view = trs.tag_rankings(db, db.get(GameFederationDB, "f"), TODAY)
    assert "Alpha" not in [r["name"] for r in view["ranked"]]
    assert view["titles"] == [{"championship_id": "tt", "title": "Tag Titles", "champion_team_id": "t1",
                               "champion_team": "Alpha", "contender_team_id": "t3", "contender_team": "Charlie"}]


def test_old_matches_drop_out_and_movement_is_tracked(db):
    _seed(db)
    _tag(db, 1, "2026-01-01", "ab", "cd")
    _tag(db, 2, "2026-05-29", "cd", "ef")
    view = trs.tag_rankings(db, db.get(GameFederationDB, "f"), TODAY)
    assert [r["name"] for r in view["ranked"]] == ["Bravo", "Charlie"]
    assert all(r["new"] for r in view["ranked"])
