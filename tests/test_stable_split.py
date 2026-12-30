"""Stable split angle: a betrayal splits the group, starts a feud and costs the rest morale."""

import random
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import angle_service
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, ShowDB, StableDB, StableMemberDB, StorylineDB,
    StorylineParticipantDB, WorldDB, WrestlerStatsDB,
)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()
    engine.dispose()


def _seed(db, members=("Ace", "Brute", "Cole", "Dax")):
    db.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=3))
    db.add(GameFederationDB(id="f1", world_id="w1", name="Fed", is_npc=True))
    people = {}
    for name in (*members, "Loner"):
        w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name, popularity=50, condition=90,
                           morale=70)
        db.add(w)
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id=w.id))
        db.add(ContractDB(world_id="w1", federation_id="f1", wrestler_id=w.id, status="active",
                          start_date="2026-01-01", end_date="2027-01-01"))
        people[name] = w
    stable = StableDB(id="st", world_id="w1", federation_id="f1", name="The Pack", is_active=True)
    db.add(stable)
    db.flush()
    for i, name in enumerate(members):
        db.add(StableMemberDB(stable_id="st", wrestler_id=people[name].id, role="leader" if i == 0 else "member"))
    show = ShowDB(world_id="w1", federation_id="f1", name="Mayhem", show_type="weekly", game_date="2026-03-01")
    db.add(show)
    db.flush()
    return show, people


def _run(db, show, seg):
    random.seed(3)
    return angle_service.run(db, seg, show, "2026-03-01", lambda *a, **k: None)


def test_betrayal_splits_the_stable_starts_a_feud_and_costs_the_rest_morale(db):
    show, p = _seed(db)
    seg = angle_service.add_to_card(db, show, "betrayal", p["Brute"], p["Ace"], position=1)
    assert seg.segment_type == "angle" and seg.description == "Angle: Brute turns on Ace"
    rating, lines = _run(db, show, seg)
    members = {m.wrestler_id for m in db.query(StableMemberDB).filter_by(stable_id="st", is_active=True)}
    assert p["Brute"].id not in members and members == {p["Ace"].id, p["Cole"].id, p["Dax"].id}
    assert "Brute has left The Pack." in lines
    feud = db.query(StorylineDB).filter_by(storyline_type="betrayal").one()
    cast = {x.wrestler_id for x in db.query(StorylineParticipantDB).filter_by(storyline_id=feud.id)}
    assert cast == {p["Brute"].id, p["Ace"].id} and feud.heat >= angle_service.BETRAYAL_START_HEAT
    assert feud.name == "Betrayal: Brute vs Ace"
    assert [p[n].morale for n in ("Ace", "Cole", "Dax")] == [62, 62, 62]
    assert p["Brute"].morale == 70 and p["Ace"].condition == 84


def test_a_two_member_stable_dissolves(db):
    show, p = _seed(db, members=("Ace", "Brute"))
    seg = angle_service.add_to_card(db, show, "betrayal", p["Brute"], p["Ace"], position=1)
    _run(db, show, seg)
    assert db.get(StableDB, "st").is_active is False


def test_only_stablemates_can_betray_each_other(db):
    show, p = _seed(db)
    with pytest.raises(ValueError, match="aren't in the same stable"):
        angle_service.add_to_card(db, show, "betrayal", p["Loner"], p["Ace"], position=1)
    with pytest.raises(ValueError, match="needs a second wrestler"):
        angle_service.validate("betrayal", p["Ace"].id, None)


def test_if_the_group_already_split_it_plays_as_an_attack(db):
    show, p = _seed(db)
    seg = angle_service.add_to_card(db, show, "betrayal", p["Brute"], p["Ace"], position=1)
    db.query(StableMemberDB).filter_by(wrestler_id=p["Brute"].id).update({"is_active": False})
    db.flush()
    _rating, lines = _run(db, show, seg)
    assert not any("has left" in line for line in lines)
    assert p["Cole"].morale == 70 and p["Ace"].condition == 84


def test_the_route_takes_a_betrayal_and_refuses_non_stablemates(booking_client):  # noqa: F811
    b = booking_client
    with b.sessions.begin() as s:
        for wid in b.wrestler_ids:
            s.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id,
                             wrestler_id=wid, start_date="2026-01-01"))
    r = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "betrayal", "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": b.wrestler_ids[1]})
    assert r.status_code == 400 and "same stable" in r.json()["message"]
