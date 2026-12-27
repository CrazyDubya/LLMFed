"""Copy last week's card onto an upcoming show."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import card_copy_service as cc
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PromoDB,
    ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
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
    db.add(WorldDB(id="w", name="W", current_game_date="2026-02-01"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid in "abcdef":
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.upper()))
        db.add(WrestlerStatsDB(wrestler_id=wid))
        if wid != "f":
            db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="Title", current_holder_id="a"))
    db.add(ShowDB(id="old", world_id="w", federation_id="f", name="Last Week", game_date="2026-01-25",
                  is_completed=True))
    db.add(ShowDB(id="new", world_id="w", federation_id="f", name="This Week", game_date="2026-02-01"))
    db.flush()
    pos = 0

    def match(people, title=False, mtype="singles"):
        nonlocal pos
        pos += 1
        m = MatchDB(world_id="w", is_completed=True, match_type=mtype, is_title_match=title,
                    championship_id="t" if title else None)
        db.add(m)
        db.flush()
        db.add(ShowSegmentDB(show_id="old", match_id=m.id, position=pos, segment_type="match"))
        db.add_all(MatchParticipantDB(match_id=m.id, wrestler_id=p, is_winner=(i == 0)) for i, p in enumerate(people))

    match("ab", title=True)
    match("cd")
    match("ef")
    pos += 1
    promo = PromoDB(world_id="w", wrestler_id="c", target_wrestler_id="a", promo_type="in_ring", game_date="2026-01-25",
                    content="You and me.")
    db.add(promo)
    db.flush()
    db.add(ShowSegmentDB(show_id="old", promo_id=promo.id, position=pos, segment_type="promo"))
    db.add(ShowSegmentDB(show_id="old", position=pos + 1, segment_type="angle", description="Backstage brawl"))
    db.flush()


def _booked(db, show_id):
    segs = db.query(ShowSegmentDB).filter_by(show_id=show_id).order_by(ShowSegmentDB.position).all()
    out = []
    for s in segs:
        if s.match_id:
            ids = [p.wrestler_id for p in db.query(MatchParticipantDB).filter_by(match_id=s.match_id)
                   .order_by(MatchParticipantDB.id)]
            out.append(("match", "".join(ids), db.get(MatchDB, s.match_id).is_title_match))
        else:
            out.append((s.segment_type, None, None))
    return out


def test_copies_matches_and_promos_and_skips_what_cannot_be_rebooked(db):
    _seed(db)
    db.get(GameWrestlerDB, "d").is_injured = True
    db.flush()
    report = cc.copy_last(db, db.get(ShowDB, "new"))
    assert report["source_show"] == "Last Week"
    assert [c["label"] for c in report["copied"]] == ["A vs. B", "Promo: C and A"]
    assert report["skipped"] == [
        {"label": "C vs. D", "reason": "D is injured"},
        {"label": "E vs. F", "reason": "F is no longer signed here"},
        {"label": "Backstage brawl", "reason": "angles and other segments aren't copied"},
    ]
    booked = _booked(db, "new")
    assert booked[0] == ("match", "ab", True) and booked[1][0] == "promo"


def test_wrestlers_already_on_the_card_are_not_booked_twice(db):
    _seed(db)
    cc.copy_last(db, db.get(ShowDB, "new"))
    again = cc.copy_last(db, db.get(ShowDB, "new"))
    assert again["copied"] == []
    assert again["skipped"][0]["reason"] == "A is already on this card"


def test_no_earlier_show_and_finished_shows_are_refused(db):
    _seed(db)
    db.query(ShowSegmentDB).filter_by(show_id="old").delete()
    db.query(ShowDB).filter_by(id="old").delete()
    db.flush()
    with pytest.raises(cc.CopyError):
        cc.copy_last(db, db.get(ShowDB, "new"))
    db.get(ShowDB, "new").is_completed = True
    with pytest.raises(cc.CopyError):
        cc.copy_last(db, db.get(ShowDB, "new"))


def test_a_brand_show_copies_from_the_same_brand(db):
    _seed(db)
    db.get(ShowDB, "old").brand_id = "red"
    db.add(ShowDB(id="blue", world_id="w", federation_id="f", name="Blue", game_date="2026-01-28", is_completed=True,
                  brand_id="blue"))
    db.get(ShowDB, "new").brand_id = "red"
    db.flush()
    assert cc.source_show(db, db.get(ShowDB, "new")).id == "old"


def test_route_refuses_a_world_with_no_played_show_and_outsiders(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_engine(f"sqlite:///{tmp_path / 'cc.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        s.commit()
    who = {"user": "u-host"}

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "CC", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    fid = r.json()["federation_id"]
    with sessions() as s:
        world = s.get(WorldDB, r.json()["world_id"])
        show = ShowDB(world_id=world.id, federation_id=fid, name="Next", game_date=world.current_game_date)
        s.add(show)
        s.commit()
        sid = show.id
    res = client.post(f"/game/shows/{sid}/copy-last-card")
    assert res.status_code == 409 and "no earlier played show" in res.text
    who["user"] = "u-out"
    assert client.post(f"/game/shows/{sid}/copy-last-card").status_code in (403, 404)
    client.close()
    engine.dispose()
