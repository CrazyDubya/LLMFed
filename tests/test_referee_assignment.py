"""Referee per match: a promoter picks who works a match, and the AI puts its best referees on the big ones."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import referee_service
from game_service.show_service import create_show, npc_book_card
from game_service.world_service import create_world
from models.game_models import (
    Base, GameFederationDB, MatchDB, RefereeDB, ShowDB, ShowSegmentDB,
)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


def _refs(s, fed_id):
    fed = s.get(GameFederationDB, fed_id)
    return referee_service.ensure_roster(s, fed)


def test_promoter_picks_one_of_their_own_active_referees(booking_client):  # noqa: F811
    b = booking_client
    with b.sessions.begin() as s:
        refs = _refs(s, b.federation_id)
        pick, benched = refs[0].id, refs[1].id
        refs[1].is_active = False
        other = GameFederationDB(world_id=b.world_id, name="Elsewhere Wrestling")
        s.add(other)
        s.flush()
        stranger = _refs(s, other.id)[0].id
    url = f"/game/shows/{b.show_id}/matches"
    body = {"participant_ids": b.wrestler_ids}
    r = b.client.post(url, json={**body, "referee_id": stranger})
    assert r.status_code == 400 and "doesn't work for your promotion" in r.json()["message"]
    r = b.client.post(url, json={**body, "referee_id": benched})
    assert r.status_code == 400 and "isn't working shows" in r.json()["message"]
    with b.sessions() as s:
        assert s.query(MatchDB).count() == 0  # a refused pick books nothing
    r = b.client.post(url, json={**body, "referee_id": pick})
    assert r.status_code == 201
    with b.sessions() as s:
        match = s.get(MatchDB, r.json()["match_id"])
        assert match.referee_id == pick
        # The engine uses the pick rather than the rota.
        show = s.get(ShowDB, b.show_id)
        assert referee_service.for_match(s, match, show).id == pick


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_ai_puts_its_most_experienced_referees_on_the_main_event_and_title_matches(db):
    world = create_world(db, "Refs", world_config={"seed": 3})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    refs = sorted(referee_service.ensure_roster(db, fed), key=lambda r: r.name)
    veteran, second = refs[-1], refs[-2]
    # Past matches: the veteran has worked the most, the second next.
    for ref, n in ((veteran, 3), (second, 2)):
        for _ in range(n):
            db.add(MatchDB(world_id=world.id, match_type="singles", is_completed=True, referee_id=ref.id))
    db.flush()
    show = create_show(db, world.id, fed.id, "Weekly", game_date="2026-02-02")
    npc_book_card(db, show)
    rows = (db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .filter(ShowSegmentDB.show_id == show.id).order_by(ShowSegmentDB.position).all())
    assert len(rows) >= 2
    assert rows[-1].referee_id == veteran.id
    titles = [m for m in rows[:-1] if m.is_title_match]
    if titles:
        assert titles[-1].referee_id == second.id


def test_assign_by_importance_leaves_a_chosen_referee_alone(db):
    world = create_world(db, "Refs two", world_config={"seed": 4})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    refs = referee_service.ensure_roster(db, fed)
    show = create_show(db, world.id, fed.id, "Weekly", game_date="2026-02-03")
    chosen = refs[0].id
    opener = MatchDB(world_id=world.id, match_type="singles")
    main = MatchDB(world_id=world.id, match_type="singles", referee_id=chosen)
    db.add_all([opener, main])
    db.flush()
    assert referee_service.assign_by_importance(db, show, [opener, main]) == []
    assert main.referee_id == chosen and opener.referee_id is None
    db.query(RefereeDB).filter_by(federation_id=fed.id).update({"is_active": False})
    main.referee_id = None
    assert referee_service.assign_by_importance(db, show, [opener, main]) == []
