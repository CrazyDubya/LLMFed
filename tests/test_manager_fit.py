"""Manager fit scores and the top three pairings."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import manager_fit_service as mf
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB, ManagerClientDB, ManagerDB,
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


def _wrestler(db, wid, name, mic, alignment="heel", archetype=None):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=name, alignment=alignment))
    db.add(WrestlerStatsDB(wrestler_id=wid, mic_skill=mic))
    db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    if archetype:
        db.add(GimmickHistoryDB(wrestler_id=wid, gimmick_name=name, archetype=archetype, is_active=True))


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    db.add(ManagerDB(id="m1", world_id="w", federation_id="f", name="Heyward", alignment="heel",
                     archetype="flamboyant_mouthpiece", mic_skill=90))
    db.add(ManagerDB(id="m2", world_id="w", federation_id="f", name="Corny", alignment="face",
                     archetype="old_school", mic_skill=70))
    db.add(ManagerDB(id="gone", world_id="w", federation_id="f", name="Retired", mic_skill=99, is_active=False))
    _wrestler(db, "brute", "Brute", 30, "heel", "monster_heel")
    _wrestler(db, "talker", "Talker", 95, "heel", "cocky_technician")
    _wrestler(db, "kid", "Kid", 40, "face", "underdog_face")
    _wrestler(db, "taken", "Taken", 10, "heel", "monster_heel")
    db.add(ManagerClientDB(world_id="w", manager_id="m1", client_wrestler_id="taken", is_active=True))
    db.flush()


def test_ranking_prefers_the_biggest_mic_gap_and_matching_style(db):
    _seed(db)
    view = mf.fits(db, "f")
    top = view["top"]
    assert (top[0]["manager_id"], top[0]["wrestler_id"]) == ("m1", "brute")
    assert top[0]["score"] == 50 + 30 + 20
    assert (top[1]["manager_id"], top[1]["wrestler_id"]) == ("m2", "kid")
    assert len(top) == 2  # only two active managers, each used once
    assert top[0]["manager_busy"] is True  # still listed: a manager can take more than one client
    assert all(p["wrestler_id"] != "taken" for p in view["pairs"])
    assert all(p["manager_id"] != "gone" for p in view["pairs"])


def test_no_gap_scores_nothing_for_the_mic(db):
    _seed(db)
    talker = [p for p in mf.fits(db, "f")["pairs"] if p["wrestler_id"] == "talker"]
    assert all(p["gap_points"] == 0 for p in talker)


@pytest.mark.parametrize("m,w,points", [("heel", "heel", 30), ("face", "heel", 0), ("tweener", "face", 15),
                                        ("heel", "tweener", 15)])
def test_alignment_mismatch(m, w, points):
    mgr = ManagerDB(alignment=m, archetype="old_school", mic_skill=50)
    assert mf.score(mgr, 50, w, None)["alignment_points"] == points


def test_unknown_archetype_pair_gets_the_default():
    mgr = ManagerDB(alignment="heel", archetype="corporate_suit", mic_skill=50)
    assert mf.score(mgr, 50, "heel", "daredevil")["archetype_points"] == mf.DEFAULT_AFFINITY


def test_empty_promotion(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    db.flush()
    assert mf.fits(db, "f") == {"federation_id": "f", "top": [], "pairs": []}
