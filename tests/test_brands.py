"""Brands: split a promotion into weekly shows with their own rosters, and hold a yearly draft."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import brand_service as brands
from game_service import show_service
from game_service.world_service import _generate_npc_wrestler, create_world, get_free_agents
from models.ids import stable_key
from models.game_models import (
    Base, BrandDraftDB, BrandRosterDB, ContractDB, GameFederationDB, PlayerDB, ShowDB,
    TagTeamDB, UserDB,
)

PLAN = [{"name": "Red", "show_name": "Monday Mayhem", "show_day": 0},
        {"name": "Blue", "show_name": "Friday Fury", "show_day": 4}]


def _log(*_args, **_kwargs):
    return None


def _seed(db, seed=41, roster=12):
    world = create_world(db, "Brands", world_config={"seed": seed, "intergender": True})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    fed.is_npc, fed.budget = False, 300000
    signed = len(brands._signed(db, fed.id))
    for w in get_free_agents(db, world.id)[:max(0, roster - signed)]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active",
                          start_date=world.current_game_date))
    for uid in ("u-boss", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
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


def _rows(db, fed):
    return {r.wrestler_id: r for r in db.query(BrandRosterDB).filter_by(federation_id=fed.id)}


def test_split_checks_the_plan_and_deals_out_the_roster(db):
    world, fed = _seed(db)
    with pytest.raises(ValueError, match="two or three"):
        brands.split(db, world, fed.id, PLAN[:1], _log)
    with pytest.raises(ValueError, match="own show day"):
        brands.split(db, world, fed.id, [PLAN[0], {**PLAN[1], "show_day": 0}], _log)
    with pytest.raises(ValueError, match="share a name"):
        brands.split(db, world, fed.id, [PLAN[0], {**PLAN[1], "name": "red"}], _log)

    roster = brands._signed(db, fed.id)
    a, b = roster[0], roster[1]
    db.add(TagTeamDB(world_id=world.id, name="Team", wrestler1_id=a.id, wrestler2_id=b.id))
    db.flush()
    made = brands.split(db, world, fed.id, PLAN, _log)
    assert [m.name for m in made] == ["Red", "Blue"]
    rows = _rows(db, fed)
    assert set(rows) == {w.id for w in roster}
    counts = [sum(1 for r in rows.values() if r.brand_id == m.id) for m in made]
    assert abs(counts[0] - counts[1]) <= 2 and min(counts) >= brands.MIN_PER_BRAND
    assert rows[a.id].brand_id == rows[b.id].brand_id  # a tag team goes together
    with pytest.raises(ValueError, match="already split"):
        brands.split(db, world, fed.id, PLAN, _log)


def test_a_small_roster_cannot_split(db):
    world, fed = _seed(db, roster=0)
    for c in db.query(ContractDB).filter_by(federation_id=fed.id).all()[3:]:
        c.status = "released"
    db.flush()
    with pytest.raises(ValueError, match="need at least 8"):
        brands.split(db, world, fed.id, PLAN, _log)
    assert brands.view(db, world, fed.id)["can_split"] is False


def test_a_brand_show_books_only_its_own_roster(db):
    world, fed = _seed(db)
    red, blue = brands.split(db, world, fed.id, PLAN, _log)
    rows = _rows(db, fed)
    reds = [w for w, r in rows.items() if r.brand_id == red.id]
    blues = [w for w, r in rows.items() if r.brand_id == blue.id]
    show = show_service.create_show(db, world.id, fed.id, "Monday Mayhem", game_date=world.current_game_date,
                                    brand_id=red.id)
    with pytest.raises(ValueError, match="works for Blue"):
        show_service.book_match(db, show.id, world.id, [reds[0], blues[0]])
    with pytest.raises(ValueError, match="works for Blue"):
        show_service.book_promo_segment(db, show.id, wrestler_id=blues[0], world_id=world.id)
    show_service.book_match(db, show.id, world.id, reds[:2])

    # A new signing has no brand yet and can work either show.
    newcomer, stats = _generate_npc_wrestler(world.id)
    db.add(newcomer)
    db.flush()
    stats.wrestler_id = newcomer.id
    db.add(stats)
    db.add(ContractDB(world_id=world.id, wrestler_id=newcomer.id, federation_id=fed.id, status="active",
                      start_date=world.current_game_date))
    db.flush()
    assert newcomer.id in brands.show_roster_ids(db, show)
    show_service.book_match(db, show.id, world.id, [newcomer.id, reds[2]])

    # A show with no brand, like a PPV, uses everyone.
    ppv = show_service.create_show(db, world.id, fed.id, "Supershow", "ppv", game_date=world.current_game_date)
    assert brands.show_roster_ids(db, ppv) is None
    show_service.book_match(db, ppv.id, world.id, [reds[0], blues[0]])


def test_the_ai_booker_and_draft_my_card_stay_on_brand(db):
    world, fed = _seed(db)
    red, _blue = brands.split(db, world, fed.id, PLAN, _log)
    allowed = {w for w, r in _rows(db, fed).items() if r.brand_id == red.id}
    show = show_service.create_show(db, world.id, fed.id, "Monday Mayhem", game_date=world.current_game_date,
                                    brand_id=red.id)
    show_service.npc_book_card(db, show)
    db.flush()
    used = {p.wrestler_id for seg in show.segments if seg.match for p in seg.match.participants}
    assert used and used <= allowed


def test_moves_trades_and_protection_wait_for_draft_week(db):
    world, fed = _seed(db)
    red, blue = brands.split(db, world, fed.id, PLAN, _log)
    rows = _rows(db, fed)
    r0 = next(w for w, r in rows.items() if r.brand_id == red.id)
    b0 = next(w for w, r in rows.items() if r.brand_id == blue.id)
    for call in (lambda: brands.assign(db, world, fed.id, r0, blue.id),
                 lambda: brands.trade(db, world, fed.id, r0, b0),
                 lambda: brands.protect(db, world, fed.id, r0, True)):
        with pytest.raises(ValueError, match="draft week"):
            call()

    db.add(BrandDraftDB(world_id=world.id, federation_id=fed.id, year=2026, status="open",
                        opened_date=world.current_game_date, draft_date="2026-04-15", picks=[], trades=[]))
    db.flush()
    brands.trade(db, world, fed.id, r0, b0)
    rows = _rows(db, fed)
    assert rows[r0].brand_id == blue.id and rows[b0].brand_id == red.id
    brands.assign(db, world, fed.id, r0, red.id)
    assert _rows(db, fed)[r0].brand_id == red.id
    reds = [w for w, r in _rows(db, fed).items() if r.brand_id == red.id]
    for wid in reds[:brands.PROTECT_PER_BRAND]:
        brands.protect(db, world, fed.id, wid, True)
    with pytest.raises(ValueError, match="can protect 3"):
        brands.protect(db, world, fed.id, reds[brands.PROTECT_PER_BRAND], True)
    assert len(brands.open_draft(db, fed.id).trades) == 2


def _draft_year(seed=41):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        world, fed = _seed(db, seed=seed)
        world.current_game_date = "2026-02-01"
        lines = []

        def _log(event_type, text, *_args):
            lines.append((event_type, text))
        red, blue = brands.split(db, world, fed.id, PLAN, _log)
        star = next(w for w, r in _rows(db, fed).items() if r.brand_id == blue.id)
        for day in ("2026-04-07", "2026-04-08"):
            brands.tick(db, world, day, _log)
        assert brands.open_draft(db, fed.id) is not None
        brands.protect(db, world, fed.id, star, True)
        for day in ("2026-04-09", "2026-04-15"):
            brands.tick(db, world, day, _log)
        draft = db.query(BrandDraftDB).filter_by(federation_id=fed.id, year=2026).one()
        rows = _rows(db, fed)
        result = {
            "status": draft.status, "picks": [(p["brand_id"] == red.id, stable_key(p["wrestler_id"])) for p in draft.picks],
            "star_kept": rows[star].brand_id == blue.id and rows[star].how == "kept",
            "everyone": set(rows) == {w.id for w in brands._signed(db, fed.id)},
            "logged": [t for t, _ in lines],
            "after": brands.view(db, world, fed.id)["last_draft"]["total"],
        }
        return result
    finally:
        db.close()
        engine.dispose()


def test_draft_week_then_the_draft():
    first = _draft_year()
    assert first["status"] == "done"
    assert first["star_kept"] and first["everyone"]
    assert first["after"] == len(first["picks"]) and first["picks"]
    assert first["logged"] == ["brands"] * 3  # the split, draft week, the draft
    assert first == _draft_year()  # same seed, same draft


def test_a_late_split_skips_this_years_draft(db):
    world, fed = _seed(db)
    world.current_game_date = "2026-04-01"
    brands.split(db, world, fed.id, PLAN, _log)
    brands.tick(db, world, "2026-04-08", _log)
    assert brands.open_draft(db, fed.id) is None


def test_leavers_lose_their_brand_and_unify_ends_the_split(db):
    world, fed = _seed(db)
    red, _blue = brands.split(db, world, fed.id, PLAN, _log)
    leaver = next(iter(_rows(db, fed)))
    db.query(ContractDB).filter_by(federation_id=fed.id, wrestler_id=leaver).one().status = "released"
    db.flush()
    brands.sync(db, fed.id)
    assert leaver not in _rows(db, fed)
    upcoming = show_service.create_show(db, world.id, fed.id, "Later", game_date="2026-12-01", brand_id=red.id)
    brands.unify(db, world, fed.id, _log)
    assert brands.brands(db, fed.id) == [] and _rows(db, fed) == {}
    assert db.get(ShowDB, upcoming.id).brand_id is None


def test_a_big_ai_promotion_splits_and_airs_a_show_per_brand(db, monkeypatch):
    from game_service.world_ticker import WorldTicker

    world, fed = _seed(db, roster=brands.NPC_SPLIT_ROSTER)
    monkeypatch.setattr(brands, "NPC_SPLIT_ROSTER", min(brands.NPC_SPLIT_ROSTER, len(brands._signed(db, fed.id))))
    fed.is_npc = True
    db.query(PlayerDB).delete()
    world.current_game_date = "2026-04-07"
    db.flush()
    ticker = WorldTicker(db, world.id)
    for _ in range(8):
        ticker.tick()
    made = brands.brands(db, fed.id)
    assert len(made) == 2
    shows = db.query(ShowDB).filter(ShowDB.federation_id == fed.id, ShowDB.show_type == "weekly",
                                    ShowDB.game_date > "2026-04-07").all()
    assert {s.brand_id for s in shows} == {b.id for b in made}
    by_id = {b.id: b for b in made}
    for s in shows:  # each brand airs on its own day, under its own show name
        assert brands._weekday(s.game_date) == by_id[s.brand_id].show_day
        assert s.name.startswith(by_id[s.brand_id].show_name)


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "brands.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        world, fed = _seed(db)
        wid, fid = world.id, fed.id
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("boss", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, wid, fid
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_routes_round_trip(api):
    client, tokens, wid, fid = api
    base = f"/game/worlds/{wid}/brands"
    boss = tokens["boss"]
    v = client.get(base, headers=boss).json()
    assert v["split"] is False and v["can_split"] is True
    assert client.get(base, headers=tokens["out"]).status_code == 404
    assert client.post(base, headers=boss, json={"brands": PLAN[:1]}).status_code == 422
    v = client.post(base, headers=boss, json={"brands": PLAN}).json()
    assert [b["day_name"] for b in v["brands"]] == ["Monday", "Friday"]
    red, blue = v["brands"]
    assert client.post(base, headers=boss, json={"brands": PLAN}).status_code == 409
    r = client.put(f"{base}/{red['id']}", headers=boss, json={"show_name": "Monday Night Mayhem"})
    assert r.json()["brands"][0]["show_name"] == "Monday Night Mayhem"
    assert client.put(f"{base}/{red['id']}", headers=boss, json={"show_day": 4}).status_code == 409
    assert client.put(f"{base}/nope", headers=boss, json={"name": "X"}).status_code == 404
    mover = red["wrestlers"][0]["id"]
    r = client.put(f"/game/worlds/{wid}/brand-roster/{mover}", headers=boss, json={"brand_id": blue["id"]})
    assert r.status_code == 409 and "draft week" in r.json()["message"]

    show = client.post(f"/game/federations/{fid}/shows", headers=boss, json={
        "name": "Monday Night Mayhem", "game_date": "2026-12-01", "brand_id": red["id"]})
    assert show.status_code == 201 and show.json()["brand_id"] == red["id"]
    card = client.get(f"/game/shows/{show.json()['id']}/card", headers=boss).json()
    assert card["brand_name"] == "Red" and mover in card["brand_wrestler_ids"]
    assert blue["wrestlers"][0]["id"] not in card["brand_wrestler_ids"]
    r = client.post(f"/game/shows/{show.json()['id']}/matches", headers=boss,
                    json={"participant_ids": [mover, blue["wrestlers"][0]["id"]]})
    assert r.status_code == 400 and "works for Blue" in r.json()["message"]
    assert client.post(f"/game/federations/{fid}/shows", headers=boss, json={
        "name": "X", "game_date": "2026-12-01", "brand_id": "nope"}).status_code == 404

    v = client.delete(base, headers=boss).json()
    assert v["split"] is False
