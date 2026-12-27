"""Title unification: champion against champion, one title retires into the other, lineage kept; splits."""

import pytest

from game_service import unification_service as unify
from models.game_models import ChampionshipDB, ChampionshipHistoryDB, GameNarrativeLogDB, MatchDB
from tests.test_stakes import TODAY, _finish, _seed, client  # noqa: F401  (client is a pytest fixture)
from tests.test_stakes import db  # noqa: F401  (pytest fixture)


def _titles(db, a_holder="ace", b_holder="brute"):  # noqa: F811
    db.add(ChampionshipDB(id="world", world_id="w", federation_id="f", name="World Title", prestige=70,
                          current_holder_id=a_holder, current_reign_start="2026-01-01", defenses=3))
    db.add(ChampionshipDB(id="intl", world_id="w", federation_id="f", name="International Title", prestige=80,
                          current_holder_id=b_holder, current_reign_start="2026-02-01", defenses=2))
    db.flush()
    db.add(ChampionshipHistoryDB(championship_id="world", wrestler_id=a_holder, reign_start="2026-01-01"))
    db.add(ChampionshipHistoryDB(championship_id="intl", wrestler_id=b_holder, reign_start="2026-02-01"))
    db.flush()


def _book(db, match):  # noqa: F811
    match.is_title_match, match.championship_id = True, "world"
    db.flush()
    return unify.attach(db, match, "intl")


def test_winner_unifies_and_the_other_title_retires(db):  # noqa: F811
    match = _seed(db)
    _titles(db)
    assert _book(db, match) == {"keep": "world", "retire": "intl"}
    _finish(db, match, winner="brute")
    world, intl = db.get(ChampionshipDB, "world"), db.get(ChampionshipDB, "intl")
    assert world.current_holder_id == "brute" and world.prestige >= 85
    assert not intl.is_active and intl.unified_into_id == "world" and intl.current_holder_id is None
    reign = db.query(ChampionshipHistoryDB).filter_by(championship_id="intl").one()
    assert reign.reign_end == TODAY and reign.how_lost == "unified"
    assert match.notes["unified"]["retired_name"] == "International Title"
    assert db.query(GameNarrativeLogDB).filter_by(event_type="title_unified").count() == 1


def test_lineage_keeps_both_lines(db):  # noqa: F811
    match = _seed(db)
    _titles(db)
    _book(db, match)
    _finish(db, match, winner="ace")
    line = unify.lineage(db, db.get(ChampionshipDB, "world"))
    assert line["unified_from"] == [{"championship_id": "intl", "name": "International Title"}]
    assert [(r["wrestler"], r["title"]) for r in line["reigns"]] == [
        ("Ace", "World Title"), ("Brute", "International Title")]


def test_a_draw_unifies_nothing(db):  # noqa: F811
    match = _seed(db)
    _titles(db)
    _book(db, match)
    match.is_completed, match.winner_id = True, None
    db.flush()
    assert unify.settle(db, match, TODAY) is None
    assert db.get(ChampionshipDB, "intl").is_active


@pytest.mark.parametrize("problem,words", [
    ("not_title", "title match"), ("same", "different title"), ("holders", "two champions"),
    ("vacant", "need a champion"), ("other_fed", "same promotion"),
])
def test_attach_refuses_what_isnt_a_unification(db, problem, words):  # noqa: F811
    match = _seed(db)
    _titles(db, b_holder="cole" if problem == "holders" else "brute")
    match.is_title_match, match.championship_id = problem != "not_title", "world"
    if problem == "vacant":
        db.get(ChampionshipDB, "intl").current_holder_id = None
    if problem == "other_fed":
        from models.game_models import GameFederationDB
        db.add(GameFederationDB(id="g", world_id="w", name="Other"))
        db.flush()
        db.get(ChampionshipDB, "intl").federation_id = "g"
    db.flush()
    with pytest.raises(unify.UnificationError, match=words):
        unify.attach(db, match, "world" if problem == "same" else "intl")


def test_split_carves_a_vacant_title_with_its_parent(db):  # noqa: F811
    _seed(db)
    _titles(db)
    child = unify.split(db, "f", "intl", "Television Title")
    assert child.parent_id == "intl" and child.current_holder_id is None and child.prestige == 65
    assert unify.lineage(db, child)["split_from"] == {"championship_id": "intl", "name": "International Title"}
    with pytest.raises(unify.UnificationError, match="already has"):
        unify.split(db, "f", "intl", "world title")
    with pytest.raises(unify.UnificationError, match="isn't at your promotion"):
        unify.split(db, "elsewhere", "intl", "Other Title")


def test_booking_route_attaches_the_unification(client):  # noqa: F811
    c, sessions, ids = client
    a, b = ids.wrestlers[:2]
    with sessions.begin() as s:
        from models.game_models import ShowDB
        show = s.get(ShowDB, ids.show)
        s.add(ChampionshipDB(id="t1", world_id=show.world_id, federation_id=show.federation_id, name="One",
                             current_holder_id=a))
        s.add(ChampionshipDB(id="t2", world_id=show.world_id, federation_id=show.federation_id, name="Two",
                             current_holder_id=b))
    r = c.post(f"/game/shows/{ids.show}/matches", json={
        "participant_ids": [a, b], "is_title_match": True, "championship_id": "t1", "unify_championship_id": "t2"})
    assert r.status_code == 201, r.text
    with sessions() as s:
        assert s.get(MatchDB, r.json()["match_id"]).notes["unify_with"] == "t2"
    bad = c.post(f"/game/shows/{ids.show}/matches", json={
        "participant_ids": [a, ids.wrestlers[2]], "is_title_match": True, "championship_id": "t1",
        "unify_championship_id": "t2"})
    assert bad.status_code == 400 and "two champions" in bad.text
