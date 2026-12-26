"""Retiring a title and bringing it back: history kept, hidden from booking, lineage continues."""

import pytest

from game_service import custom_roster_service as workshop
from game_service import title_retirement_service as retirement
from models.game_models import ChampionshipDB, ChampionshipHistoryDB, GameFederationDB, ShowDB, WorldDB, WorldNewsDB
from tests.test_stakes import TODAY, _seed, client  # noqa: F401  (client is a pytest fixture)
from tests.test_stakes import db  # noqa: F401  (pytest fixture)


def _title(db, holder="ace"):  # noqa: F811
    db.add(ChampionshipDB(id="tv", world_id="w", federation_id="f", name="Television Title", prestige=60,
                          current_holder_id=holder, current_reign_start="2026-03-01", defenses=4))
    db.flush()
    if holder:
        db.add(ChampionshipHistoryDB(championship_id="tv", wrestler_id=holder, reign_start="2026-03-01"))
        db.flush()


def _retire(db, title_id="tv"):  # noqa: F811
    workshop.retire_title(db, db.get(WorldDB, "w"), db.get(GameFederationDB, "f"), db.get(ChampionshipDB, title_id),
                          lambda *a: None)


def test_retiring_ends_the_reign_keeps_the_history_and_hides_the_title(db):  # noqa: F811
    _seed(db)
    _title(db)
    _retire(db)
    tv = db.get(ChampionshipDB, "tv")
    assert not tv.is_active and tv.current_holder_id is None and tv.retired_on == TODAY
    reign = db.query(ChampionshipHistoryDB).filter_by(championship_id="tv").one()
    assert reign.reign_end == TODAY and reign.how_lost == "retired" and reign.defenses == 4
    assert retirement.retired(db, "f") == [{"championship_id": "tv", "name": "Television Title", "retired_on": TODAY,
                                           "prestige": 60, "reigns": 1, "last_champion": "Ace"}]


def test_bringing_it_back_continues_the_lineage(db):  # noqa: F811
    _seed(db)
    _title(db)
    _retire(db)
    out = retirement.revive(db, "f", "tv")
    assert out["retired_on"] == TODAY and out["revived_on"] == TODAY
    tv = db.get(ChampionshipDB, "tv")
    assert tv.is_active and tv.retired_on is None and tv.current_holder_id is None and tv.defenses == 0
    assert db.query(ChampionshipHistoryDB).filter_by(championship_id="tv").count() == 1  # history kept, same id
    assert retirement.retired(db, "f") == []
    assert db.query(WorldNewsDB).one().headline == "The Television Title is back"
    with pytest.raises(retirement.RetirementError, match="still in use"):
        retirement.revive(db, "f", "tv")


def test_refusals(db):  # noqa: F811
    _seed(db)
    _title(db)
    _retire(db)
    with pytest.raises(retirement.RetirementError, match="isn't at your promotion"):
        retirement.revive(db, "elsewhere", "tv")
    db.add(ChampionshipDB(id="tv2", world_id="w", federation_id="f", name="television title", is_active=True))
    db.add(ChampionshipDB(id="old", world_id="w", federation_id="f", name="Old", is_active=False,
                          unified_into_id="tv2"))
    db.flush()
    with pytest.raises(retirement.RetirementError, match="already has an active title"):
        retirement.revive(db, "f", "tv")
    with pytest.raises(retirement.RetirementError, match="unified into another title"):
        retirement.revive(db, "f", "old")


def test_routes(client):  # noqa: F811
    c, sessions, ids = client
    with sessions.begin() as s:
        show = s.get(ShowDB, ids.show)
        s.add(ChampionshipDB(id="belt", world_id=show.world_id, federation_id=show.federation_id, name="Belt"))
        fed_id = show.federation_id
    base = f"/game/federations/{fed_id}/championships"
    assert c.post(f"{base}/belt/retire").status_code == 200  # the Workshop's retire
    retired = c.get(f"{base}/retired").json()["titles"]
    assert [t["championship_id"] for t in retired] == ["belt"] and retired[0]["retired_on"] == "2026-01-04"
    assert "belt" not in [t["id"] for t in c.get(base).json()]  # hidden from booking lists
    assert c.post(f"{base}/belt/revive").status_code == 200
    assert "belt" in [t["id"] for t in c.get(base).json()]
    assert c.post(f"{base}/belt/revive").status_code == 409
