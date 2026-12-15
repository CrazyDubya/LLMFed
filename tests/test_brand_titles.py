"""Brand titles and brand-only PPVs."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import brand_service as brands
from game_service import show_service
from game_service.world_service import create_world, get_free_agents
from models.game_models import (
    Base, BrandDraftDB, BrandRosterDB, ChampionshipDB, ContractDB, GameFederationDB, PlayerDB, PPVEventDB,
    ShowDB, UserDB,
)

PLAN = [{"name": "Red", "show_name": "Monday Mayhem", "show_day": 0},
        {"name": "Blue", "show_name": "Friday Fury", "show_day": 4}]


def _log(*_args, **_kwargs):
    return None


def _seed(db, roster=12):
    world = create_world(db, "Brand titles", world_config={"seed": 41, "intergender": True})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    fed.is_npc, fed.budget = False, 300000
    signed = len(brands._signed(db, fed.id))
    for w in get_free_agents(db, world.id)[:max(0, roster - signed)]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active",
                          start_date=world.current_game_date))
    db.add(UserDB(id="u-boss", username="boss", email="boss@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id))
    db.flush()
    return world, fed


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


def _split(db):
    world, fed = _seed(db)
    red, blue = brands.split(db, world, fed.id, PLAN, _log)
    rows = {r.wrestler_id: r.brand_id for r in db.query(BrandRosterDB).filter_by(federation_id=fed.id)}
    reds = [w for w, b in rows.items() if b == red.id]
    blues = [w for w, b in rows.items() if b == blue.id]
    return world, fed, red, blue, reds, blues


def _title(db, world, fed, name, holder=None, prestige=40, brand=None):
    title = ChampionshipDB(world_id=world.id, federation_id=fed.id, name=name, prestige=prestige, division="open",
                           current_holder_id=holder, current_reign_start=world.current_game_date if holder else None,
                           brand_id=brand.id if brand else None)
    db.add(title)
    db.flush()
    return title


def test_a_brand_title_is_defended_on_its_brand_and_on_shared_shows_only(db):
    world, fed, red, blue, reds, blues = _split(db)
    title = _title(db, world, fed, "Red Television Title", holder=reds[0])
    brands.set_title_brand(db, world, fed.id, title.id, red.id)

    blue_show = show_service.create_show(db, world.id, fed.id, "Friday Fury", game_date=world.current_game_date,
                                         brand_id=blue.id)
    with pytest.raises(ValueError, match="belongs to Red"):
        show_service.book_match(db, blue_show.id, world.id, blues[:2], is_title_match=True,
                                championship_id=title.id)
    red_show = show_service.create_show(db, world.id, fed.id, "Monday Mayhem", game_date=world.current_game_date,
                                        brand_id=red.id)
    show_service.book_match(db, red_show.id, world.id, reds[:2], is_title_match=True, championship_id=title.id)
    shared = show_service.create_show(db, world.id, fed.id, "Supershow", "ppv", game_date=world.current_game_date)
    show_service.book_match(db, shared.id, world.id, [reds[0], blues[0]], is_title_match=True,
                            championship_id=title.id)


def test_a_title_stays_with_its_champions_brand(db):
    world, fed, red, blue, reds, _blues = _split(db)
    title = _title(db, world, fed, "Red Television Title", holder=reds[0])
    with pytest.raises(ValueError, match="works for Red"):
        brands.set_title_brand(db, world, fed.id, title.id, blue.id)
    brands.set_title_brand(db, world, fed.id, title.id, red.id)
    assert title.brand_id == red.id
    brands.set_title_brand(db, world, fed.id, title.id, None)
    assert title.brand_id is None
    with pytest.raises(ValueError, match="not found"):
        brands.set_title_brand(db, world, fed.id, "nope", red.id)


def test_a_title_cannot_move_while_booked_on_another_brands_show(db):
    world, fed, red, blue, reds, blues = _split(db)
    vacant = _title(db, world, fed, "Open Title")
    blue_show = show_service.create_show(db, world.id, fed.id, "Friday Fury", game_date="2026-12-04",
                                         brand_id=blue.id)
    show_service.book_match(db, blue_show.id, world.id, blues[:2], is_title_match=True, championship_id=vacant.id)
    with pytest.raises(ValueError, match="booked on Friday Fury"):
        brands.set_title_brand(db, world, fed.id, vacant.id, red.id)
    brands.set_title_brand(db, world, fed.id, vacant.id, blue.id)


def test_the_title_moves_with_its_champion_in_draft_week(db):
    world, fed, red, blue, reds, blues = _split(db)
    title = _title(db, world, fed, "Red Television Title", holder=reds[0], brand=red)
    db.add(BrandDraftDB(world_id=world.id, federation_id=fed.id, year=2026, status="open",
                        opened_date=world.current_game_date, draft_date="2026-04-15", picks=[], trades=[]))
    db.flush()
    brands.trade(db, world, fed.id, reds[0], blues[0])
    assert title.brand_id == blue.id


def test_a_new_champion_from_another_brand_takes_the_title_home(db):
    world, fed, red, blue, reds, blues = _split(db)
    title = _title(db, world, fed, "Red Television Title", holder=reds[0], brand=red)
    title.current_holder_id = blues[0]  # won it at a shared PPV
    db.flush()
    brands.tick(db, world, world.current_game_date, _log)
    assert title.brand_id == blue.id


def test_the_ai_booker_puts_only_its_brands_titles_on_the_line(db):
    world, fed, red, blue, reds, blues = _split(db)
    for t in db.query(ChampionshipDB).filter_by(federation_id=fed.id):
        t.is_active = False
    blue_title = _title(db, world, fed, "Blue Title", holder=blues[0], prestige=90, brand=blue)
    red_title = _title(db, world, fed, "Red Title", holder=reds[0], prestige=60, brand=red)
    assert brands.titles_for_show(ShowDB(brand_id=red.id), [blue_title, red_title]) == [red_title]
    assert brands.titles_for_show(ShowDB(brand_id=None), [blue_title, red_title]) == [blue_title, red_title]
    show = show_service.create_show(db, world.id, fed.id, "Monday Mayhem", game_date=world.current_game_date,
                                    brand_id=red.id)
    show_service.npc_book_card(db, show)
    db.flush()
    used = {seg.match.championship_id for seg in show.segments if seg.match and seg.match.championship_id}
    assert blue_title.id not in used


def test_a_brand_only_ppv_books_that_brand_and_unify_clears_it(db):
    world, fed, red, blue, reds, blues = _split(db)
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Red Rumble", scheduled_date="2026-12-20")
    db.add(event)
    db.flush()
    brands.set_ppv_brand(db, world, fed.id, event.id, red.id)
    show = show_service.create_ppv_show(db, fed, event)
    assert show.brand_id == red.id
    with pytest.raises(ValueError, match="works for Blue"):
        show_service.book_match(db, show.id, world.id, [reds[0], blues[0]])
    show_service.book_match(db, show.id, world.id, reds[:2])
    with pytest.raises(ValueError, match="already booked"):
        brands.set_ppv_brand(db, world, fed.id, event.id, blue.id)

    title = _title(db, world, fed, "Red Title", holder=reds[0], brand=red)
    brands.unify(db, world, fed.id, _log)
    assert event.brand_id is None and title.brand_id is None and show.brand_id is None


def test_a_ppv_announced_by_hand_keeps_its_brand(db):
    world, fed, red, _blue, _reds, _blues = _split(db)
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Red Rumble", scheduled_date="2026-12-20")
    db.add(event)
    db.flush()
    brands.set_ppv_brand(db, world, fed.id, event.id, red.id)
    show = show_service.create_show(db, world.id, fed.id, "Red Rumble", "ppv", game_date="2026-12-20")
    assert event.show_id == show.id and show.brand_id == red.id


def test_a_past_ppv_cannot_change_brand(db):
    world, fed, red, _blue, _reds, _blues = _split(db)
    event = PPVEventDB(world_id=world.id, federation_id=fed.id, name="Old", scheduled_date="2026-01-01",
                       is_completed=True)
    db.add(event)
    db.flush()
    with pytest.raises(ValueError, match="already happened"):
        brands.set_ppv_brand(db, world, fed.id, event.id, red.id)


def test_an_ai_split_gives_brands_the_titles_their_champions_hold(db):
    world, fed = _seed(db, roster=16)
    for t in db.query(ChampionshipDB).filter_by(federation_id=fed.id):
        t.is_active = False
    roster = brands._signed(db, fed.id)
    top = _title(db, world, fed, "World Title", holder=roster[0].id, prestige=90)
    mid = _title(db, world, fed, "Television Title", holder=roster[1].id, prestige=50)
    vacant = _title(db, world, fed, "Vacant Title", prestige=30)
    brands._npc_split(db, world, fed, _log)
    rows = {r.wrestler_id: r.brand_id for r in db.query(BrandRosterDB).filter_by(federation_id=fed.id)}
    assert top.brand_id is None and vacant.brand_id is None
    assert mid.brand_id == rows[roster[1].id]


# -- routes -----------------------------------------------------------------

@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("LLMFED_NOTIFY", "off")
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as session:
        world, fed = _seed(session)
        wid, fid = world.id, fed.id
        session.commit()

    def get_db():
        with sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="u-boss"))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            yield client, sessions, wid, fid
    finally:
        engine.dispose()


def test_routes(api):
    client, sessions, wid, fid = api
    v = client.post(f"/game/worlds/{wid}/brands", json={"brands": PLAN}).json()
    red, blue = v["brands"]
    holder = red["wrestlers"][0]["id"]
    with sessions() as session:
        title = ChampionshipDB(world_id=wid, federation_id=fid, name="Red Television Title", prestige=40,
                               division="open", current_holder_id=holder)
        event = PPVEventDB(world_id=wid, federation_id=fid, name="Red Rumble", scheduled_date="2026-12-20")
        session.add_all([title, event])
        session.commit()
        tid, pid = title.id, event.id
    v = client.get(f"/game/worlds/{wid}/brands").json()
    row = next(t for t in v["titles"] if t["id"] == tid)
    assert row["brand_id"] is None and row["holder_brand_id"] == red["id"]
    assert any(p["id"] == pid for p in v["ppvs"])

    r = client.put(f"/game/worlds/{wid}/brand-titles/{tid}", json={"brand_id": blue["id"]})
    assert r.status_code == 409
    v = client.put(f"/game/worlds/{wid}/brand-titles/{tid}", json={"brand_id": red["id"]}).json()
    assert next(t for t in v["titles"] if t["id"] == tid)["brand_id"] == red["id"]
    assert client.put(f"/game/worlds/{wid}/brand-titles/nope", json={"brand_id": None}).status_code == 404
    v = client.put(f"/game/worlds/{wid}/brand-ppvs/{pid}", json={"brand_id": red["id"]}).json()
    assert next(p for p in v["ppvs"] if p["id"] == pid)["brand_id"] == red["id"]
    v = client.put(f"/game/worlds/{wid}/brand-ppvs/{pid}", json={"brand_id": None}).json()
    assert next(p for p in v["ppvs"] if p["id"] == pid)["brand_id"] is None
