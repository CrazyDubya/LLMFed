"""Rival promoters: personas behind the AI promotions, regard and grudges, talks, truces and invasions."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import llm_policy
from game_service import rival_service as rivals
from game_service.world_service import create_world, get_free_agents
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, InvasionDB, PlayerDB, RivalPromoterDB, RivalStandingDB,
    ShowDB, UserDB, WorldNewsDB,
)


class Feed:
    def __init__(self):
        self.lines = []

    def __call__(self, text, **kwargs):
        self.lines.append((text, kwargs))


def _day(d: str, n: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def _next(d: str, weekday: int) -> str:
    while date.fromisoformat(d).weekday() != weekday:
        d = _day(d, 1)
    return d


def _seed(db, seed=7, roster=6):
    world = create_world(db, "Rivals", world_config={"seed": seed})
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    fed = feds[0]
    fed.is_npc, fed.momentum = False, 50
    free = get_free_agents(db, world.id)
    for w in free[:roster]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active",
                          start_date=world.current_game_date))
    rival = feds[1]
    rival.momentum = 50
    for w in free[roster:roster + 3]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=rival.id, status="active",
                          start_date=world.current_game_date))
    for uid in ("u-boss", "u-out"):
        if db.get(UserDB, uid) is None:
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id))
    db.flush()
    rivals.ensure_rivals(db, world)
    return world, fed, rival


def _show(db, world, fed, days_out, name="Show"):
    show = ShowDB(world_id=world.id, federation_id=fed.id, name=name, game_date=_day(world.current_game_date, days_out))
    db.add(show)
    db.flush()
    return show


def _signed(db, fed):
    return [c.wrestler_id for c in db.query(ContractDB).filter_by(federation_id=fed.id, status="active")]


def _style(db, rival, style):
    rivals.promoter(db, rival.id).style = style
    db.flush()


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


def test_every_ai_promotion_gets_a_promoter_once_and_the_same_one_from_the_same_seed(db):
    world, fed, rival = _seed(db)
    ai = rivals._ai_feds(db, world.id)
    assert fed.id not in {f.id for f in ai}
    people = db.query(RivalPromoterDB).filter_by(world_id=world.id).all()
    assert len(people) == len(ai) and len({p.name for p in people}) == len(people)
    assert all(p.style in rivals.STYLES for p in people)
    assert db.query(RivalStandingDB).filter_by(player_federation_id=fed.id).count() == len(ai)
    assert rivals.ensure_rivals(db, world) is False

    world2, _, rival2 = _seed(db)
    p1, p2 = rivals.promoter(db, rival.id), rivals.promoter(db, rival2.id)
    assert (p1.name, p1.style) == (p2.name, p2.style)


def test_respect_warms_a_rival_and_they_take_one_call_a_week(db):
    world, fed, rival = _seed(db)
    _style(db, rival, "old_school")
    with llm_policy.offline():
        row = rivals.talk(db, world, fed.id, rival.id, "respect", "Big fan of how you run things.")
    assert row.outcome == "warmed" and row.regard_change == 8 and row.voiced_by_ai is False
    assert row.reply in rivals.TEMPLATES["warmed"]
    assert rivals._standing(db, rival.id, fed.id).regard == 8
    with pytest.raises(ValueError, match="won't take another call"):
        rivals.talk(db, world, fed.id, rival.id, "respect", None)
    with pytest.raises(ValueError, match="approaches"):
        rivals.talk(db, world, fed.id, rival.id, "bribe", None)


def test_trash_talk_leaves_a_grudge_and_blocks_a_truce_until_it_cools(db):
    world, fed, rival = _seed(db)
    _style(db, rival, "upstart")
    with llm_policy.offline():
        row = rivals.talk(db, world, fed.id, rival.id, "trash_talk", "Your shows put people to sleep.")
    st = rivals._standing(db, rival.id, fed.id)
    assert row.outcome == "insulted" and st.regard == -10
    assert st.grudges[-1]["reason"] == "talked trash about us"

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert rivals.talk(db, world, fed.id, rival.id, "truce", None).outcome == "refused"

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert rivals.talk(db, world, fed.id, rival.id, "apologize", "I was out of line.").outcome == "forgave"
    assert st.grudges == []

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert rivals.talk(db, world, fed.id, rival.id, "truce", None).outcome == "truce"
    assert st.truce_until == _day(world.current_game_date, rivals.TRUCE_DAYS)

    show = _show(db, world, rival, 5)
    with pytest.raises(ValueError, match="truce"):
        rivals.plan_invasion(db, world, fed.id, show.id, _signed(db, fed)[:2])


def test_a_dare_brings_a_rival_to_your_next_show(db):
    world, fed, rival = _seed(db)
    _style(db, rival, "showman")
    mine = _show(db, world, fed, 6, "Monday Mayhem")
    with llm_policy.offline():
        row = rivals.talk(db, world, fed.id, rival.id, "challenge", "Come and try it.")
    assert row.outcome == "challenge_taken"
    inv = db.query(InvasionDB).one()
    assert (inv.invader_federation_id, inv.target_federation_id, inv.show_id) == (rival.id, fed.id, mine.id)
    assert inv.reason == "challenge" and len(inv.wrestler_ids) == 2


def test_planning_an_invasion_checks_the_show_and_the_wrestlers(db):
    world, fed, rival = _seed(db)
    theirs, mine = _show(db, world, rival, 5), _show(db, world, fed, 5)
    roster = _signed(db, fed)
    with pytest.raises(ValueError, match="AI promotions"):
        rivals.plan_invasion(db, world, fed.id, mine.id, roster[:1])
    with pytest.raises(ValueError, match="one to 3"):
        rivals.plan_invasion(db, world, fed.id, theirs.id, roster[:4])
    with pytest.raises(ValueError, match="signed to you"):
        rivals.plan_invasion(db, world, fed.id, theirs.id, _signed(db, rival)[:1])
    far = _show(db, world, rival, 40)
    with pytest.raises(ValueError, match="days out"):
        rivals.plan_invasion(db, world, fed.id, far.id, roster[:1])
    inv = rivals.plan_invasion(db, world, fed.id, theirs.id, roster[:2])
    with pytest.raises(ValueError, match="already have"):
        rivals.plan_invasion(db, world, fed.id, _show(db, world, rival, 8).id, roster[2:3])
    with pytest.raises(ValueError, match="being invaded"):
        rivals.respond(db, world, fed.id, inv.id, "brawl")
    assert rivals.call_off(db, world, fed.id, inv.id).status == "called_off"


def test_zero_momentum_and_popularity_are_kept_not_reset_to_fifty(db):
    world, fed, rival = _seed(db)
    show = _show(db, world, rival, 2, "Zero Night")
    team = _signed(db, fed)[:1]
    fed.momentum, rival.momentum = 0, 0
    db.get(GameWrestlerDB, team[0]).popularity = 0
    inv = rivals.plan_invasion(db, world, fed.id, show.id, team)
    show.is_completed = True
    rivals.tick(db, world, show.game_date, Feed())
    fx = rivals.SUCCESS if inv.succeeded else rivals.FAILURE
    assert fed.momentum == max(0, fx["invader_momentum"])
    assert rival.momentum == max(0, fx["target_momentum"])
    assert db.get(GameWrestlerDB, team[0]).popularity == max(0, fx["invader_popularity"])


def test_borrowed_wrestlers_cannot_be_sent_on_an_invasion(db):
    world, fed, rival = _seed(db)
    show = _show(db, world, rival, 5)
    contract = db.query(ContractDB).filter_by(federation_id=fed.id, status="active").first()
    contract.loan_deal_id = "deal-1"
    db.flush()
    with pytest.raises(ValueError, match="signed to you"):
        rivals.plan_invasion(db, world, fed.id, show.id, [contract.wrestler_id])
    assert contract.wrestler_id not in {w["id"] for w in rivals.view(db, world, fed.id)["roster"]}


def test_an_invasion_resolves_after_the_show_and_the_rival_remembers(db):
    world, fed, rival = _seed(db)
    show = _show(db, world, rival, 2, "Saturday Slam")
    team = _signed(db, fed)[:2]
    before = {w: db.get(GameWrestlerDB, w).popularity for w in team}
    inv = rivals.plan_invasion(db, world, fed.id, show.id, team)
    feed = Feed()
    rivals.tick(db, world, _day(world.current_game_date, 1), feed)
    assert inv.status == "planned"
    show.is_completed = True
    rivals.tick(db, world, show.game_date, feed)
    assert inv.status == "done" and inv.succeeded is not None
    fx = rivals.SUCCESS if inv.succeeded else rivals.FAILURE
    assert fed.momentum == 50 + fx["invader_momentum"] and rival.momentum == 50 + fx["target_momentum"]
    assert all(db.get(GameWrestlerDB, w).popularity == max(0, min(100, before[w] + fx["invader_popularity"]))
               for w in team)
    news = db.get(WorldNewsDB, inv.news_id)
    assert news.category == "invasion" and "Saturday Slam" in news.headline
    st = rivals._standing(db, rival.id, fed.id)
    assert st.regard == rivals.INVADED_REGARD and st.grudges[-1]["reason"] == "invaded Saturday Slam"
    assert feed.lines and feed.lines[0][1]["federation_ids"] == [fed.id]


def test_a_sore_rival_announces_an_invasion_and_your_answer_counts(db):
    world, fed, rival = _seed(db)
    _style(db, rival, "upstart")
    st = rivals._standing(db, rival.id, fed.id)
    st.regard = -90
    monday = _next(_day(world.current_game_date, 1), rivals.MONDAY)
    world.current_game_date = monday
    show = _show(db, world, fed, 5, "Friday Fury")
    feed = Feed()
    called = []
    for n in range(40):  # the move rolls from the seed; give it Mondays until it lands
        day = _day(monday, 7 * n)
        world.current_game_date = day
        show.game_date = _day(day, 5)
        st.regard, st.last_invasion_date = -90, None
        rivals.tick(db, world, day, feed)
        if db.query(InvasionDB).count():
            called.append(day)
            break
    assert called, "a hostile upstart should invade within forty Mondays"
    inv = db.query(InvasionDB).one()
    assert (inv.invader_federation_id, inv.target_federation_id, inv.reason) == (rival.id, fed.id, "grudge")
    assert "Friday Fury" in feed.lines[-1][0] and feed.lines[-1][1]["federation_ids"] == [fed.id]
    with pytest.raises(ValueError, match="invading promotion"):
        rivals.call_off(db, world, fed.id, inv.id)
    rivals.respond(db, world, fed.id, inv.id, "security")
    show.is_completed = True
    rivals.tick(db, world, show.game_date, feed)
    assert inv.status == "done" and inv.response == "security"
    assert inv.effects["target_momentum"] == (rivals.SUCCESS if inv.succeeded else rivals.FAILURE)[
        "target_momentum"] + rivals.SECURITY_MOMENTUM


def test_a_cancelled_show_calls_the_invasion_off(db):
    world, fed, rival = _seed(db)
    show = _show(db, world, rival, 3)
    inv = rivals.plan_invasion(db, world, fed.id, show.id, _signed(db, fed)[:1])
    show.is_canceled = True
    rivals.tick(db, world, _day(world.current_game_date, 1), Feed())
    assert inv.status == "called_off" and inv.effects["why"] == "The show was cancelled"


def test_regard_cools_and_old_grudges_fade_on_mondays(db):
    world, fed, rival = _seed(db)
    st = rivals._standing(db, rival.id, fed.id)
    monday = _next(_day(world.current_game_date, 1), rivals.MONDAY)
    st.regard = -5
    st.grudges = [{"date": _day(monday, -200), "reason": "old", "weight": 5},
                  {"date": _day(monday, -10), "reason": "new", "weight": 5}]
    st.truce_until = _day(monday, -1)
    rivals._drift(db, world, monday)
    assert st.regard == -5 + rivals.DRIFT_PER_WEEK
    assert [g["reason"] for g in st.grudges] == ["new"] and st.truce_until is None


def test_the_view_shows_only_your_side(db):
    world, fed, rival = _seed(db)
    _show(db, world, rival, 4, "Their Show")
    v = rivals.view(db, world, fed.id)
    names = {r["federation_id"] for r in v["rivals"]}
    assert rival.id in names and fed.id not in names
    r = next(r for r in v["rivals"] if r["federation_id"] == rival.id)
    assert r["mood"] == "Neutral" and [s["name"] for s in r["shows"]] == ["Their Show"]
    assert len(v["roster"]) == len(_signed(db, fed)) and v["approaches"] == list(rivals.APPROACHES)


def test_the_rival_voice_is_a_key_moment_feature():
    assert rivals.FEATURE in llm_policy.KEY_MOMENT_FEATURES


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "rivals.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        world, fed, rival = _seed(db)
        _style(db, rival, "old_school")
        show = _show(db, world, rival, 4, "Route Show")
        ids = {"world": world.id, "rival": rival.id, "show": show.id, "roster": _signed(db, fed)[:2]}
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
        yield client, tokens, ids
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_routes_round_trip(api):
    client, tokens, ids = api
    base = f"/game/worlds/{ids['world']}/rivals"
    boss = tokens["boss"]
    assert client.get(base, headers=tokens["out"]).status_code == 404
    v = client.get(base, headers=boss).json()
    assert any(r["federation_id"] == ids["rival"] for r in v["rivals"])

    talked = client.post(f"{base}/{ids['rival']}/talks", headers=boss, json={"approach": "respect"})
    assert talked.status_code == 200, talked.text
    assert talked.json()["talks"][0]["outcome"] == "warmed"
    again = client.post(f"{base}/{ids['rival']}/talks", headers=boss, json={"approach": "respect"})
    assert again.status_code == 409

    planned = client.post(f"{base}/invasions", headers=boss,
                          json={"show_id": ids["show"], "wrestler_ids": ids["roster"]})
    assert planned.status_code == 200, planned.text
    inv = planned.json()["invasions"][0]
    assert inv["direction"] == "out" and inv["status"] == "planned" and len(inv["wrestlers"]) == 2
    off = client.post(f"{base}/invasions/{inv['id']}/call-off", headers=boss)
    assert off.json()["invasions"][0]["status"] == "called_off"
    assert client.post(f"{base}/invasions/missing/response", headers=boss,
                       json={"response": "brawl"}).status_code == 404
