from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Rival promoters: personas behind the AI promotions, regard and grudges, talks, truces and invasions."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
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


async def _seed(db, seed=7, roster=6):
    world = await create_world(db, "Rivals", world_config={"seed": seed})
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).all())
    fed = feds[0]
    fed.is_npc, fed.momentum = False, 50
    free = await get_free_agents(db, world.id)
    for w in free[:roster]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active",
                          start_date=world.current_game_date))
    rival = feds[1]
    rival.momentum = 50
    for w in free[roster:roster + 3]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=rival.id, status="active",
                          start_date=world.current_game_date))
    for uid in ("u-boss", "u-out"):
        if await db.get(UserDB, uid) is None:
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id))
    await db.flush()
    await rivals.ensure_rivals(db, world)
    return world, fed, rival


async def _show(db, world, fed, days_out, name="Show"):
    show = ShowDB(world_id=world.id, federation_id=fed.id, name=name, game_date=_day(world.current_game_date, days_out))
    db.add(show)
    await db.flush()
    return show


async def _signed(db, fed):
    return [c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(federation_id=fed.id, status="active"))]


async def _style(db, rival, style):
    (await rivals.promoter(db, rival.id)).style = style
    await db.flush()


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def test_every_ai_promotion_gets_a_promoter_once_and_the_same_one_from_the_same_seed(db):
    world, fed, rival = await _seed(db)
    ai = await rivals._ai_feds(db, world.id)
    assert fed.id not in {f.id for f in ai}
    people = list((await db.scalars(select(RivalPromoterDB).filter_by(world_id=world.id))).all())
    assert len(people) == len(ai) and len({p.name for p in people}) == len(people)
    assert all(p.style in rivals.STYLES for p in people)
    assert (await db.scalar(select(func.count()).select_from(RivalStandingDB).filter_by(player_federation_id=fed.id)) or 0) == len(ai)
    assert await rivals.ensure_rivals(db, world) is False

    world2, _, rival2 = await _seed(db)
    p1, p2 = await rivals.promoter(db, rival.id), await rivals.promoter(db, rival2.id)
    assert (p1.name, p1.style) == (p2.name, p2.style)


async def test_respect_warms_a_rival_and_they_take_one_call_a_week(db):
    world, fed, rival = await _seed(db)
    await _style(db, rival, "old_school")
    with llm_policy.offline():
        row = await rivals.talk(db, world, fed.id, rival.id, "respect", "Big fan of how you run things.")
    assert row.outcome == "warmed" and row.regard_change == 8 and row.voiced_by_ai is False
    assert row.reply in rivals.TEMPLATES["warmed"]
    assert (await rivals._standing(db, rival.id, fed.id)).regard == 8
    with pytest.raises(ValueError, match="won't take another call"):
        await rivals.talk(db, world, fed.id, rival.id, "respect", None)
    with pytest.raises(ValueError, match="approaches"):
        await rivals.talk(db, world, fed.id, rival.id, "bribe", None)


async def test_trash_talk_leaves_a_grudge_and_blocks_a_truce_until_it_cools(db):
    world, fed, rival = await _seed(db)
    await _style(db, rival, "upstart")
    with llm_policy.offline():
        row = await rivals.talk(db, world, fed.id, rival.id, "trash_talk", "Your shows put people to sleep.")
    st = await rivals._standing(db, rival.id, fed.id)
    assert row.outcome == "insulted" and st.regard == -10
    assert st.grudges[-1]["reason"] == "talked trash about us"

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert (await rivals.talk(db, world, fed.id, rival.id, "truce", None)).outcome == "refused"

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert (await rivals.talk(db, world, fed.id, rival.id, "apologize", "I was out of line.")).outcome == "forgave"
    assert st.grudges == []

    world.current_game_date = _day(world.current_game_date, 7)
    with llm_policy.offline():
        assert (await rivals.talk(db, world, fed.id, rival.id, "truce", None)).outcome == "truce"
    assert st.truce_until == _day(world.current_game_date, rivals.TRUCE_DAYS)

    show = await _show(db, world, rival, 5)
    with pytest.raises(ValueError, match="truce"):
        await rivals.plan_invasion(db, world, fed.id, show.id, (await _signed(db, fed))[:2])


async def test_a_dare_brings_a_rival_to_your_next_show(db):
    world, fed, rival = await _seed(db)
    await _style(db, rival, "showman")
    mine = await _show(db, world, fed, 6, "Monday Mayhem")
    with llm_policy.offline():
        row = await rivals.talk(db, world, fed.id, rival.id, "challenge", "Come and try it.")
    assert row.outcome == "challenge_taken"
    inv = (await db.scalars(select(InvasionDB))).one()
    assert (inv.invader_federation_id, inv.target_federation_id, inv.show_id) == (rival.id, fed.id, mine.id)
    assert inv.reason == "challenge" and len(inv.wrestler_ids) == 2


async def test_planning_an_invasion_checks_the_show_and_the_wrestlers(db):
    world, fed, rival = await _seed(db)
    theirs, mine = await _show(db, world, rival, 5), await _show(db, world, fed, 5)
    roster = await _signed(db, fed)
    with pytest.raises(ValueError, match="AI promotions"):
        await rivals.plan_invasion(db, world, fed.id, mine.id, roster[:1])
    with pytest.raises(ValueError, match="one to 3"):
        await rivals.plan_invasion(db, world, fed.id, theirs.id, roster[:4])
    with pytest.raises(ValueError, match="signed to you"):
        await rivals.plan_invasion(db, world, fed.id, theirs.id, (await _signed(db, rival))[:1])
    far = await _show(db, world, rival, 40)
    with pytest.raises(ValueError, match="days out"):
        await rivals.plan_invasion(db, world, fed.id, far.id, roster[:1])
    inv = await rivals.plan_invasion(db, world, fed.id, theirs.id, roster[:2])
    with pytest.raises(ValueError, match="already have"):
        await rivals.plan_invasion(db, world, fed.id, (await _show(db, world, rival, 8)).id, roster[2:3])
    with pytest.raises(ValueError, match="being invaded"):
        await rivals.respond(db, world, fed.id, inv.id, "brawl")
    assert (await rivals.call_off(db, world, fed.id, inv.id)).status == "called_off"


async def test_zero_momentum_and_popularity_are_kept_not_reset_to_fifty(db):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, rival, 2, "Zero Night")
    team = (await _signed(db, fed))[:1]
    fed.momentum, rival.momentum = 0, 0
    (await db.get(GameWrestlerDB, team[0])).popularity = 0
    inv = await rivals.plan_invasion(db, world, fed.id, show.id, team)
    show.is_completed = True
    await rivals.tick(db, world, show.game_date, Feed())
    fx = rivals.SUCCESS if inv.succeeded else rivals.FAILURE
    assert fed.momentum == max(0, fx["invader_momentum"])
    assert rival.momentum == max(0, fx["target_momentum"])
    assert (await db.get(GameWrestlerDB, team[0])).popularity == max(0, fx["invader_popularity"])


async def test_borrowed_wrestlers_cannot_be_sent_on_an_invasion(db):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, rival, 5)
    contract = (await db.scalars(select(ContractDB).filter_by(federation_id=fed.id, status="active"))).first()
    contract.loan_deal_id = "deal-1"
    await db.flush()
    with pytest.raises(ValueError, match="signed to you"):
        await rivals.plan_invasion(db, world, fed.id, show.id, [contract.wrestler_id])
    assert contract.wrestler_id not in {w["id"] for w in (await rivals.view(db, world, fed.id))["roster"]}


async def test_an_invasion_resolves_after_the_show_and_the_rival_remembers(db):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, rival, 2, "Saturday Slam")
    team = (await _signed(db, fed))[:2]
    before = {w: (await db.get(GameWrestlerDB, w)).popularity for w in team}
    inv = await rivals.plan_invasion(db, world, fed.id, show.id, team)
    feed = Feed()
    await rivals.tick(db, world, _day(world.current_game_date, 1), feed)
    assert inv.status == "planned"
    show.is_completed = True
    await rivals.tick(db, world, show.game_date, feed)
    assert inv.status == "done" and inv.succeeded is not None
    fx = rivals.SUCCESS if inv.succeeded else rivals.FAILURE
    assert fed.momentum == 50 + fx["invader_momentum"] and rival.momentum == 50 + fx["target_momentum"]
    assert all([(await db.get(GameWrestlerDB, w)).popularity == max(0, min(100, before[w] + fx["invader_popularity"]))
               for w in team])
    news = await db.get(WorldNewsDB, inv.news_id)
    assert news.category == "invasion" and "Saturday Slam" in news.headline
    st = await rivals._standing(db, rival.id, fed.id)
    assert st.regard == rivals.INVADED_REGARD and st.grudges[-1]["reason"] == "invaded Saturday Slam"
    assert feed.lines and feed.lines[0][1]["federation_ids"] == [fed.id]


async def test_a_sore_rival_announces_an_invasion_and_your_answer_counts(db):
    world, fed, rival = await _seed(db)
    await _style(db, rival, "upstart")
    st = await rivals._standing(db, rival.id, fed.id)
    st.regard = -90
    monday = _next(_day(world.current_game_date, 1), rivals.MONDAY)
    world.current_game_date = monday
    show = await _show(db, world, fed, 5, "Friday Fury")
    feed = Feed()
    called = []
    for n in range(40):  # the move rolls from the seed; give it Mondays until it lands
        day = _day(monday, 7 * n)
        world.current_game_date = day
        show.game_date = _day(day, 5)
        st.regard, st.last_invasion_date = -90, None
        await rivals.tick(db, world, day, feed)
        if (await db.scalar(select(func.count()).select_from(InvasionDB)) or 0):
            called.append(day)
            break
    assert called, "a hostile upstart should invade within forty Mondays"
    inv = (await db.scalars(select(InvasionDB))).one()
    assert (inv.invader_federation_id, inv.target_federation_id, inv.reason) == (rival.id, fed.id, "grudge")
    assert "Friday Fury" in feed.lines[-1][0] and feed.lines[-1][1]["federation_ids"] == [fed.id]
    with pytest.raises(ValueError, match="invading promotion"):
        await rivals.call_off(db, world, fed.id, inv.id)
    await rivals.respond(db, world, fed.id, inv.id, "security")
    show.is_completed = True
    await rivals.tick(db, world, show.game_date, feed)
    assert inv.status == "done" and inv.response == "security"
    assert inv.effects["target_momentum"] == (rivals.SUCCESS if inv.succeeded else rivals.FAILURE)[
        "target_momentum"] + rivals.SECURITY_MOMENTUM


async def test_a_cancelled_show_calls_the_invasion_off(db):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, rival, 3)
    inv = await rivals.plan_invasion(db, world, fed.id, show.id, (await _signed(db, fed))[:1])
    show.is_canceled = True
    await rivals.tick(db, world, _day(world.current_game_date, 1), Feed())
    assert inv.status == "called_off" and inv.effects["why"] == "The show was cancelled"


async def test_regard_cools_and_old_grudges_fade_on_mondays(db):
    world, fed, rival = await _seed(db)
    st = await rivals._standing(db, rival.id, fed.id)
    monday = _next(_day(world.current_game_date, 1), rivals.MONDAY)
    st.regard = -5
    st.grudges = [{"date": _day(monday, -200), "reason": "old", "weight": 5},
                  {"date": _day(monday, -10), "reason": "new", "weight": 5}]
    st.truce_until = _day(monday, -1)
    await rivals._drift(db, world, monday)
    assert st.regard == -5 + rivals.DRIFT_PER_WEEK
    assert [g["reason"] for g in st.grudges] == ["new"] and st.truce_until is None


async def test_the_view_shows_only_your_side(db):
    world, fed, rival = await _seed(db)
    await _show(db, world, rival, 4, "Their Show")
    v = await rivals.view(db, world, fed.id)
    names = {r["federation_id"] for r in v["rivals"]}
    assert rival.id in names and fed.id not in names
    r = next(r for r in v["rivals"] if r["federation_id"] == rival.id)
    assert r["mood"] == "Neutral" and [s["name"] for s in r["shows"]] == ["Their Show"]
    assert len(v["roster"]) == len(await _signed(db, fed)) and v["approaches"] == list(rivals.APPROACHES)


def test_the_rival_voice_is_a_key_moment_feature():
    assert rivals.FEATURE in llm_policy.KEY_MOMENT_FEATURES


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "rivals.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        world, fed, rival = await _seed(db)
        await _style(db, rival, "old_school")
        show = await _show(db, world, rival, 4, "Route Show")
        ids = {"world": world.id, "rival": rival.id, "show": show.id, "roster": (await _signed(db, fed))[:2]}
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("boss", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_routes_round_trip(api):
    client, tokens, ids, _ = api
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


@pytest.mark.parametrize("settings,server_on,spent,expected_calls", [
    ({"mode": "off"}, True, 0, 0),
    ({"mode": "full", "overrides": {"rival_promoter": False}}, True, 0, 0),
    ({"mode": "full", "daily_budget_usd": 0}, True, 0, 0),
    ({"mode": "full", "daily_budget_usd": 0.01}, True, 0.01, 0),
    ({"mode": "full"}, False, 0, 0),
    ({"mode": "key_moments"}, True, 0, 1),
    ({"mode": "full"}, True, 0, 1),
])
async def test_rival_route_obeys_policy_and_persists_usage(api, monkeypatch, fake_llm,
                                                    settings, server_on, spent, expected_calls):
    from models.core_models import WorldDB, WorldStateDB

    client, tokens, ids, sessions = api
    monkeypatch.setenv("LLMFED_USE_LLM", "1" if server_on else "0")
    fake_llm.cost_per_call = 0.01
    fake_llm.queue("You have earned my respect, promoter.")
    async with sessions() as db:
        world = await db.get(WorldDB, ids["world"])
        llm_policy.set_settings(world, settings)
        if spent:
            db.add(WorldStateDB(world_id=world.id, key=llm_policy.USAGE_KEY, value={
                llm_policy._today(): {"calls": 1, "cost_usd": spent, "by_feature": {
                    "promo": {"calls": 1, "cost_usd": spent}}}}))
        await db.commit()
    base = f"/game/worlds/{ids['world']}/rivals"
    url = f"{base}/{ids['rival']}/talks"
    before = len(fake_llm.calls)
    response = client.post(url, headers=tokens["boss"], json={"approach": "respect"})
    assert response.status_code == 200, response.text
    talk = response.json()["talks"][0]
    assert talk["outcome"] == "warmed"
    assert talk["voiced_by_ai"] is bool(expected_calls)
    assert len(fake_llm.calls) - before == expected_calls
    if not expected_calls:
        assert talk["reply"] in rivals.TEMPLATES["warmed"]
    else:
        assert talk["reply"] == "You have earned my respect, promoter."
    # A fresh session verifies that the scope flushed before the route committed.
    async with sessions() as db:
        today = (await llm_policy.usage_report(db, await db.get(WorldDB, ids["world"])))["today"]
        assert today["calls"] == int(bool(spent)) + expected_calls
        assert today["cost_usd"] == pytest.approx(spent + 0.01 * expected_calls)
        if expected_calls:
            assert today["by_feature"][rivals.FEATURE] == {"calls": 1, "cost_usd": 0.01}
        else:
            assert rivals.FEATURE not in today["by_feature"]
    assert client.post(url, headers=tokens["boss"], json={"approach": "respect"}).status_code == 409
    assert len(fake_llm.calls) - before == expected_calls


async def test_rival_mutation_waits_for_world_transaction_and_refreshes_game_date(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    from sqlalchemy import event

    from api_gateway.routes import rival_routes
    from game_service.world_service import lock_world_for_tick
    from models.core_models import WorldDB

    monkeypatch.setenv("LLMFED_USE_LLM", "0")
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'concurrent-rivals.db'}", connect_args={"timeout": 10}, poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        world, fed, rival = await _seed(db)
        world_id, fed_id, rival_id, old_day = world.id, fed.id, rival.id, world.current_game_date
        await db.commit()
    new_day = _day(old_day, 1)
    milestones = Queue()

    async def mutate():
        async with sessions() as db:
            # The route can load its world before another worker's tick commits.
            world = await db.get(WorldDB, world_id)
            assert world.current_game_date == old_day

            def before_write(conn, cursor, statement, parameters, context, executemany):
                if context.isupdate and context.compiled.statement.table.name == WorldDB.__tablename__:
                    milestones.put("world write")

            conn = await db.connection()
            event.listen(conn._proxied, "before_cursor_execute", before_write)

            async def agree_truce():
                milestones.put("mutation")
                assert world.current_game_date == new_day
                await rivals.talk(db, world, fed_id, rival_id, "truce", None)

            return await rival_routes._act(db, world, fed_id, agree_truce)

    try:
        import asyncio
        async with sessions() as ticking:
            with ThreadPoolExecutor(max_workers=1) as workers:
                world = await lock_world_for_tick(ticking, world_id)
                world.current_game_date = new_day
                await ticking.flush()
                pending = workers.submit(lambda: asyncio.run(mutate()))
                try:
                    # Observe the database write attempt instead of guessing with sleeps.
                    # There is no shared process lock here, as with separate server workers.
                    assert milestones.get(timeout=5) == "world write"
                    assert not pending.done()
                finally:
                    await ticking.commit()
                result = pending.result(timeout=10)
        assert result["game_date"] == new_day
        assert result["talks"][0]["game_date"] == new_day
        assert result["talks"][0]["outcome"] == "truce"
        async with sessions() as db:
            standing = await rivals._standing(db, rival_id, fed_id)
            assert standing.truce_until == _day(new_day, rivals.TRUCE_DAYS)
    finally:
        await engine.dispose()


async def test_direct_rival_service_respects_world_off(db, monkeypatch, fake_llm):
    world, fed, rival = await _seed(db)
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "off"})
    before = len(fake_llm.calls)
    row = await rivals.talk(db, world, fed.id, rival.id, "respect", None)
    assert not row.voiced_by_ai
    assert len(fake_llm.calls) == before
    assert llm_policy.current_world_id() is None


async def test_accepted_truce_cancels_both_directions_only_for_that_pair(db):
    world, fed, rival = await _seed(db)
    other_world, other_player, other_rival = await _seed(db, seed=8)
    other_world_plan = await rivals.plan_invasion(
        db, other_world, other_player.id, (await _show(db, other_world, other_rival, 5)).id,
        (await _signed(db, other_player))[:1],
    )
    theirs = await _show(db, world, rival, 5)
    mine = await _show(db, world, fed, 6)
    other = next(f for f in await rivals._ai_feds(db, world.id) if f.id != rival.id)
    other_show = await _show(db, world, fed, 8)
    outbound = await rivals.plan_invasion(db, world, fed.id, theirs.id, (await _signed(db, fed))[:1])
    inbound = await rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    assert inbound is not None and inbound.show_id == mine.id
    unrelated = InvasionDB(world_id=world.id, invader_federation_id=other.id, target_federation_id=fed.id,
                          show_id=other_show.id, wrestler_ids=[], planned_date=world.current_game_date,
                          show_date=other_show.game_date, reason="grudge", status="planned")
    history_show = await _show(db, world, rival, -2)
    completed = InvasionDB(world_id=world.id, invader_federation_id=fed.id, target_federation_id=rival.id,
                          show_id=history_show.id, wrestler_ids=(await _signed(db, fed))[:1],
                          planned_date=_day(history_show.game_date, -3), show_date=history_show.game_date,
                          reason="planned", status="done", succeeded=True, effects={"odds": 0.75},
                          news_id="earlier-invasion-news")
    db.add_all([unrelated, completed])
    await db.flush()
    with llm_policy.offline():
        assert (await rivals.talk(db, world, fed.id, rival.id, "truce", None)).outcome == "truce"
    await db.commit()
    for inv in (outbound, inbound):
        assert inv.status == "called_off" and inv.effects["why"] == "Truce agreed"
        assert inv.succeeded is None and inv.news_id is None
    assert unrelated.status == "planned"
    assert other_world_plan.status == "planned"
    assert (completed.status, completed.succeeded, completed.effects, completed.news_id) == (
        "done", True, {"odds": 0.75}, "earlier-invasion-news",
    )
    assert await rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge") is None
    # Remove the unrelated row before exercising the completed shows.
    unrelated.status = "called_off"
    theirs.is_completed = mine.is_completed = True
    st = await rivals._standing(db, rival.id, fed.id)
    regard, grudges = st.regard, list(st.grudges)
    before = {w.id: (w.popularity, w.condition) for w in await rivals._roster(db, fed.id) + await rivals._roster(db, rival.id)}
    feed = Feed()
    day = _next(mine.game_date, 2)  # no Monday drift
    await rivals.tick(db, world, day, feed)
    assert (fed.momentum, rival.momentum) == (50, 50)
    assert (st.regard, st.grudges) == (regard, grudges)
    assert all([((await db.get(GameWrestlerDB, wid)).popularity, (await db.get(GameWrestlerDB, wid)).condition) == values
               for wid, values in before.items()])
    assert not feed.lines and (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(world_id=world.id, category="invasion")) or 0) == 0
    # A cancelled plan is final; advancing beyond the ceasefire cannot revive it.
    await rivals.tick(db, world, _next(_day(st.truce_until, 1), 2), feed)
    assert outbound.status == inbound.status == "called_off"
    assert other_world_plan.status == "planned" and completed.status == "done"
    assert (fed.momentum, rival.momentum) == (50, 50)
    assert (st.regard, st.grudges) == (regard, grudges)
    assert not feed.lines and (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(world_id=world.id, category="invasion")) or 0) == 0


@pytest.mark.parametrize("incoming", [False, True])
@pytest.mark.parametrize("offset", [0, 1])
async def test_tick_defends_against_stale_plans_at_truce_boundary(db, incoming, offset):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, fed if incoming else rival, 5)
    if incoming:
        inv = await rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    else:
        inv = await rivals.plan_invasion(db, world, fed.id, show.id, (await _signed(db, fed))[:1])
    assert inv is not None
    # Simulate a legacy pending row that survived the original truce implementation.
    st = await rivals._standing(db, rival.id, fed.id)
    day = _next(show.game_date, 2)
    st.truce_until = _day(day, -offset)
    show.is_completed = True
    feed = Feed()
    await rivals.tick(db, world, day, feed)
    if offset == 0:
        assert inv.status == "called_off" and inv.news_id is None and inv.succeeded is None
        assert (fed.momentum, rival.momentum) == (50, 50)
        assert not feed.lines and not st.grudges
    else:
        assert inv.status == "done" and inv.news_id is not None


async def test_refused_truce_leaves_plan_intact(db):
    world, fed, rival = await _seed(db)
    inv = await rivals.plan_invasion(db, world, fed.id, (await _show(db, world, rival, 5)).id, (await _signed(db, fed))[:1])
    (await rivals._standing(db, rival.id, fed.id)).regard = -90
    with llm_policy.offline():
        assert (await rivals.talk(db, world, fed.id, rival.id, "truce", None)).outcome == "refused"
    assert inv.status == "planned"


@pytest.mark.parametrize("roll,won", [(0.0, True), (0.99, False)])
async def test_zero_stats_clamp_from_zero_on_invasion(db, monkeypatch, roll, won):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, rival, 5)
    team = (await _signed(db, fed))[:1]
    wrestler = await db.get(GameWrestlerDB, team[0])
    fed.momentum = rival.momentum = wrestler.popularity = 0
    inv = await rivals.plan_invasion(db, world, fed.id, show.id, team)
    monkeypatch.setattr(rivals.random, "random", lambda: roll)
    show.is_completed = True
    await rivals.tick(db, world, _next(show.game_date, 2), Feed())
    assert inv.succeeded is won
    fx = rivals.SUCCESS if won else rivals.FAILURE
    assert fed.momentum == max(0, fx["invader_momentum"])
    assert rival.momentum == max(0, fx["target_momentum"])
    assert wrestler.popularity == max(0, fx["invader_popularity"])


async def test_brawl_injury_does_not_revive_zero_condition(db, monkeypatch):
    world, fed, rival = await _seed(db)
    show = await _show(db, world, fed, 5)
    inv = await rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    assert inv is not None
    hurt = await db.get(GameWrestlerDB, inv.wrestler_ids[0])
    hurt.condition = 0
    await rivals.respond(db, world, fed.id, inv.id, "brawl")
    monkeypatch.setattr(rivals.random, "random", lambda: 0.0)
    monkeypatch.setattr(rivals.random, "choice", lambda choices: hurt)
    show.is_completed = True
    await rivals.tick(db, world, _next(show.game_date, 2), Feed())
    assert inv.effects["hurt"] == hurt.id and hurt.condition == 0


def test_strength_and_stat_defaults_preserve_zero():
    from types import SimpleNamespace

    assert rivals._strength([]) == 0.0
    assert rivals._strength([SimpleNamespace(popularity=0)]) == 0.0
    assert rivals._strength([SimpleNamespace(popularity=0), SimpleNamespace(popularity=80)]) == 40.0
    assert rivals._strength([SimpleNamespace(popularity=None)]) == 50.0
    assert rivals._stat(None, 100) == 100
    assert rivals._stat(0, 100) == 0
