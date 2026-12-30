"""Angles on the card: backstage confrontations, interviews and attacks book and run with a show."""

import random
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import angle_service
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, ShowDB, ShowSegmentDB,
    StorylineDB, StorylineParticipantDB, WorldDB, WrestlerStatsDB,
)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _world(db, *, charisma=60):
    db.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=3))
    fed = GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=1000, is_active=True)
    db.add(fed)
    people = []
    for name in ("Ace", "Brute", "Cole"):
        w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name, popularity=50, condition=90)
        db.add(w)
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id=w.id, charisma=charisma, mic_skill=charisma))
        people.append(w)
    show = ShowDB(world_id="w1", federation_id="f1", name="Mayhem", show_type="weekly", game_date="2026-03-01")
    db.add(show)
    db.flush()
    return show, people


def _feud(db, a, b, *, heat=60, status="active"):
    sl = StorylineDB(world_id="w1", federation_id="f1", name="Bad Blood", storyline_type="feud",
                     status=status, heat=heat)
    db.add(sl)
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id=sl.id, wrestler_id=a.id, role="protagonist"),
                StorylineParticipantDB(storyline_id=sl.id, wrestler_id=b.id, role="antagonist")])
    db.flush()
    return sl


def _run(db, show, seg):
    logged = []
    random.seed(7)
    rating, lines = angle_service.run(db, seg, show, "2026-03-01",
                                      lambda *args, **kw: logged.append(args))
    return rating, lines, logged


def test_attack_heats_the_feud_more_than_an_interview(db):
    show, (ace, brute, _) = _world(db)
    feud = _feud(db, ace, brute, heat=60)
    attack = angle_service.add_to_card(db, show, "attack", ace, brute, position=1)
    rating, lines, logged = _run(db, show, attack)
    attack_heat = feud.heat - 60
    assert attack.is_completed and attack.rating == rating
    assert attack.description == "Angle: Ace attacks Brute"
    assert brute.condition == 90 - angle_service.ATTACK_CONDITION_COST
    assert logged[0][0] == "angle_attack"

    feud.heat = 60
    talk = angle_service.add_to_card(db, show, "interview", ace, brute, position=2)
    _run(db, show, talk)
    assert talk.description == "Interview: Ace calls out Brute"
    assert 0 < feud.heat - 60 < attack_heat
    assert brute.condition == 90 - angle_service.ATTACK_CONDITION_COST


def test_attack_with_no_feud_starts_one(db):
    show, (ace, _, cole) = _world(db)
    seg = angle_service.add_to_card(db, show, "attack", ace, cole, position=1)
    _, lines, _ = _run(db, show, seg)
    feud = db.query(StorylineDB).one()
    assert {p.wrestler_id for p in feud.participants} == {ace.id, cole.id}
    assert "score to settle" in lines[-1]


def test_a_strong_solo_interview_lifts_the_speaker(db):
    show, (ace, _, _) = _world(db, charisma=95)
    ace.popularity = 90
    seg = angle_service.add_to_card(db, show, "interview", ace, None, position=1)
    rating, _, _ = _run(db, show, seg)
    assert rating >= 3.5
    assert ace.popularity == 91
    assert seg.crowd_reaction == "pop"


def test_hot_feud_left_off_the_matches_gets_the_npc_angle(db):
    show, (ace, brute, cole) = _world(db)
    _feud(db, ace, brute, heat=85, status="climax")
    kind, a, b = angle_service.npc_angle_for_card(db, show, booked_ids={cole.id})
    assert kind == "attack" and {a.id, b.id} == {ace.id, brute.id}
    assert angle_service.npc_angle_for_card(db, show, booked_ids={ace.id}) is None


@pytest.mark.parametrize("kind, target, message", [
    ("backstage", None, "needs a second wrestler"),
    ("attack", "self", "two different wrestlers"),
    ("attack", "outsider", "Wrestler not found in this world"),
])
def test_angle_route_rejects_bad_casts(booking_client, kind, target, message):  # noqa: F811
    b = booking_client
    target_id = {"self": b.wrestler_ids[0], "outsider": b.outsider_id}.get(target)
    response = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": kind, "wrestler_id": b.wrestler_ids[0], "target_wrestler_id": target_id,
    })
    assert response.status_code == 400, response.text
    assert message in response.json()["message"]


def test_booked_attack_shows_on_the_card_and_runs_with_the_show(booking_client):  # noqa: F811
    b = booking_client
    a_id, t_id = b.wrestler_ids
    with b.sessions.begin() as db:
        for wid in (a_id, t_id):
            db.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id,
                              wrestler_id=wid, start_date="2026-01-01"))
    show = b.client.post(f"/game/federations/{b.federation_id}/shows",
                         json={"name": "Same-day show", "game_date": "2026-01-04"}).json()
    match = b.client.post(f"/game/shows/{show['id']}/matches", json={"participant_ids": [b.bench_id, b.roster_ids[3]]})
    assert match.status_code == 201, match.text
    booked = b.client.post(f"/game/shows/{show['id']}/angles", json={
        "kind": "attack", "wrestler_id": a_id, "target_wrestler_id": t_id,
    })
    assert booked.status_code == 201, booked.text
    body = booked.json()
    assert body["segment_type"] == "angle" and body["angle_kind"] == "attack"
    assert body["promo_speaker"]["wrestler_id"] == a_id
    assert body["promo_target"]["wrestler_id"] == t_id

    tick = b.client.post(f"/game/worlds/{b.world_id}/tick")
    assert tick.status_code == 200, tick.text
    card = b.client.get(f"/game/shows/{show['id']}/card").json()
    angle = next(s for s in card["segments"] if s["segment_type"] == "angle")
    assert angle["is_completed"] and angle["rating"] is not None
    assert angle["angle_kind"] == "attack" and angle["promo_target"]["name"]
    with b.sessions() as db:
        assert db.get(GameWrestlerDB, t_id).condition < 70
        assert db.query(GameNarrativeLogDB).filter_by(event_type="angle_attack").count() == 1
        assert db.query(ShowSegmentDB).filter_by(show_id=show["id"], segment_type="angle").one().angle["kind"] == "attack"


def test_angle_route_rejects_rival_federation_wrestlers(booking_client):  # noqa: F811
    b = booking_client
    w_a1_id, w_a_debut_id, w_b1_id = b.roster_ids[0], b.roster_ids[1], b.roster_ids[2]
    with b.sessions.begin() as db:
        db.query(ContractDB).filter(ContractDB.wrestler_id.in_([w_a1_id, w_a_debut_id, w_b1_id])).delete()
        rival = GameFederationDB(world_id=b.world_id, name="Rival Fed")
        db.add(rival)
        db.flush()
        db.add_all([
            ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=w_a1_id, start_date="2026-01-01"),
            ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=w_a_debut_id, start_date="2026-01-01"),
            ContractDB(world_id=b.world_id, federation_id=rival.id, wrestler_id=w_b1_id, start_date="2026-01-01"),
        ])

    r1 = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "attack", "wrestler_id": w_a1_id, "target_wrestler_id": w_b1_id, "surprise": False,
    })
    r2 = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "attack", "wrestler_id": w_a_debut_id, "target_wrestler_id": w_b1_id, "surprise": True,
    })
    r3 = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "attack", "wrestler_id": w_b1_id, "target_wrestler_id": w_a1_id, "surprise": False,
    })
    assert r1.status_code == 400, r1.text
    assert r2.status_code == 400, r2.text
    assert r3.status_code == 400, r3.text
    assert "active roster" in r1.json()["message"]
    assert "active roster" in r2.json()["message"]
    assert "active roster" in r3.json()["message"]


def test_angle_route_allows_loaned_in_and_rejects_loaned_out_wrestler(booking_client):  # noqa: F811
    b = booking_client
    home_id, loaned_in_id, loaned_out_id = b.roster_ids[0], b.roster_ids[1], b.roster_ids[2]
    with b.sessions.begin() as db:
        db.query(ContractDB).filter(ContractDB.wrestler_id.in_([home_id, loaned_in_id, loaned_out_id])).delete()
        partner = GameFederationDB(world_id=b.world_id, name="Partner Fed")
        db.add(partner)
        db.flush()
        db.add_all([
            ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=home_id, start_date="2026-01-01"),
            # Loaned in: lender contract is "loaned", borrowing federation holds active stand-in contract
            ContractDB(world_id=b.world_id, federation_id=partner.id, wrestler_id=loaned_in_id,
                       status="loaned", start_date="2026-01-01"),
            ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=loaned_in_id,
                       status="active", start_date="2026-01-04"),
            # Loaned out: own contract is "loaned", partner holds active stand-in contract
            ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=loaned_out_id,
                       status="loaned", start_date="2026-01-01"),
            ContractDB(world_id=b.world_id, federation_id=partner.id, wrestler_id=loaned_out_id,
                       status="active", start_date="2026-01-04"),
        ])

    allowed = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "backstage", "wrestler_id": home_id, "target_wrestler_id": loaned_in_id,
    })
    assert allowed.status_code == 201, allowed.text

    blocked = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "backstage", "wrestler_id": home_id, "target_wrestler_id": loaned_out_id,
    })
    assert blocked.status_code == 400, blocked.text
    assert "active roster" in blocked.json()["message"]
