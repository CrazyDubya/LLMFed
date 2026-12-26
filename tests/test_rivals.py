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
from game_service.ticker_query_helpers import get_federation_roster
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
    warning = next(line for line in feed.lines if "Friday Fury" in line[0])
    assert warning[1]["federation_ids"] == [fed.id]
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
        yield client, tokens, ids, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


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
def test_rival_route_obeys_policy_and_persists_usage(api, monkeypatch, fake_llm,
                                                    settings, server_on, spent, expected_calls):
    from models.core_models import WorldDB, WorldStateDB

    client, tokens, ids, sessions = api
    monkeypatch.setenv("LLMFED_USE_LLM", "1" if server_on else "0")
    fake_llm.cost_per_call = 0.01
    fake_llm.queue("You have earned my respect, promoter.")
    with sessions() as db:
        world = db.get(WorldDB, ids["world"])
        llm_policy.set_settings(world, settings)
        if spent:
            db.add(WorldStateDB(world_id=world.id, key=llm_policy.USAGE_KEY, value={
                llm_policy._today(): {"calls": 1, "cost_usd": spent, "by_feature": {
                    "promo": {"calls": 1, "cost_usd": spent}}}}))
        db.commit()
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
    with sessions() as db:
        today = llm_policy.usage_report(db, db.get(WorldDB, ids["world"]))["today"]
        assert today["calls"] == int(bool(spent)) + expected_calls
        assert today["cost_usd"] == pytest.approx(spent + 0.01 * expected_calls)
        if expected_calls:
            assert today["by_feature"][rivals.FEATURE] == {"calls": 1, "cost_usd": 0.01}
        else:
            assert rivals.FEATURE not in today["by_feature"]
    assert client.post(url, headers=tokens["boss"], json={"approach": "respect"}).status_code == 409
    assert len(fake_llm.calls) - before == expected_calls


def test_rival_mutation_waits_for_world_transaction_and_refreshes_game_date(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    from sqlalchemy import event

    from api_gateway.routes import rival_routes
    from game_service.world_service import lock_world_for_tick
    from models.core_models import WorldDB

    monkeypatch.setenv("LLMFED_USE_LLM", "0")
    engine = create_engine(f"sqlite:///{tmp_path / 'concurrent-rivals.db'}", connect_args={"timeout": 10})
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        world, fed, rival = _seed(db)
        world_id, fed_id, rival_id, old_day = world.id, fed.id, rival.id, world.current_game_date
        db.commit()
    new_day = _day(old_day, 1)
    milestones = Queue()

    def mutate():
        with sessions() as db:
            # The route can load its world before another worker's tick commits.
            world = db.get(WorldDB, world_id)
            assert world.current_game_date == old_day

            def before_write(conn, cursor, statement, parameters, context, executemany):
                if context.isupdate and context.compiled.statement.table.name == WorldDB.__tablename__:
                    milestones.put("world write")

            event.listen(db.connection(), "before_cursor_execute", before_write)

            def agree_truce():
                milestones.put("mutation")
                assert world.current_game_date == new_day
                rivals.talk(db, world, fed_id, rival_id, "truce", None)

            return rival_routes._act(db, world, fed_id, agree_truce)

    try:
        with sessions() as ticking, ThreadPoolExecutor(max_workers=1) as workers:
            world = lock_world_for_tick(ticking, world_id)
            world.current_game_date = new_day
            ticking.flush()
            pending = workers.submit(mutate)
            try:
                # Observe the database write attempt instead of guessing with sleeps.
                # There is no shared process lock here, as with separate server workers.
                assert milestones.get(timeout=5) == "world write"
                assert not pending.done()
            finally:
                ticking.commit()
            result = pending.result(timeout=10)
        assert result["game_date"] == new_day
        assert result["talks"][0]["game_date"] == new_day
        assert result["talks"][0]["outcome"] == "truce"
        with sessions() as db:
            standing = rivals._standing(db, rival_id, fed_id)
            assert standing.truce_until == _day(new_day, rivals.TRUCE_DAYS)
    finally:
        engine.dispose()


def test_direct_rival_service_respects_world_off(db, monkeypatch, fake_llm):
    world, fed, rival = _seed(db)
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "off"})
    before = len(fake_llm.calls)
    row = rivals.talk(db, world, fed.id, rival.id, "respect", None)
    assert not row.voiced_by_ai
    assert len(fake_llm.calls) == before
    assert llm_policy.current_world_id() is None


def test_accepted_truce_cancels_both_directions_only_for_that_pair(db):
    world, fed, rival = _seed(db)
    other_world, other_player, other_rival = _seed(db, seed=8)
    other_world_plan = rivals.plan_invasion(
        db, other_world, other_player.id, _show(db, other_world, other_rival, 5).id,
        _signed(db, other_player)[:1],
    )
    theirs = _show(db, world, rival, 5)
    mine = _show(db, world, fed, 6)
    other = next(f for f in rivals._ai_feds(db, world.id) if f.id != rival.id)
    other_show = _show(db, world, fed, 8)
    outbound = rivals.plan_invasion(db, world, fed.id, theirs.id, _signed(db, fed)[:1])
    inbound = rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    assert inbound is not None and inbound.show_id == mine.id
    unrelated = InvasionDB(world_id=world.id, invader_federation_id=other.id, target_federation_id=fed.id,
                          show_id=other_show.id, wrestler_ids=[], planned_date=world.current_game_date,
                          show_date=other_show.game_date, reason="grudge", status="planned")
    history_show = _show(db, world, rival, -2)
    completed = InvasionDB(world_id=world.id, invader_federation_id=fed.id, target_federation_id=rival.id,
                          show_id=history_show.id, wrestler_ids=_signed(db, fed)[:1],
                          planned_date=_day(history_show.game_date, -3), show_date=history_show.game_date,
                          reason="planned", status="done", succeeded=True, effects={"odds": 0.75},
                          news_id="earlier-invasion-news")
    db.add_all([unrelated, completed])
    db.flush()
    with llm_policy.offline():
        assert rivals.talk(db, world, fed.id, rival.id, "truce", None).outcome == "truce"
    db.commit()
    for inv in (outbound, inbound):
        assert inv.status == "called_off" and inv.effects["why"] == "Truce agreed"
        assert inv.succeeded is None and inv.news_id is None
    assert unrelated.status == "planned"
    assert other_world_plan.status == "planned"
    assert (completed.status, completed.succeeded, completed.effects, completed.news_id) == (
        "done", True, {"odds": 0.75}, "earlier-invasion-news",
    )
    assert rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge") is None
    # Remove the unrelated row before exercising the completed shows.
    unrelated.status = "called_off"
    theirs.is_completed = mine.is_completed = True
    st = rivals._standing(db, rival.id, fed.id)
    regard, grudges = st.regard, list(st.grudges)
    before = {
        w.id: (w.popularity, w.condition)
        for w in (
            get_federation_roster(
                db, fed.id, active_only=True, exclude_loans=True,
                order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
            )
            + get_federation_roster(
                db, rival.id, active_only=True, exclude_loans=True,
                order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
            )
        )
    }
    feed = Feed()
    day = _next(mine.game_date, 2)  # no Monday drift
    rivals.tick(db, world, day, feed)
    assert (fed.momentum, rival.momentum) == (50, 50)
    assert (st.regard, st.grudges) == (regard, grudges)
    assert all((db.get(GameWrestlerDB, wid).popularity, db.get(GameWrestlerDB, wid).condition) == values
               for wid, values in before.items())
    assert not feed.lines and db.query(WorldNewsDB).filter_by(world_id=world.id, category="invasion").count() == 0
    # A cancelled plan is final; advancing beyond the ceasefire cannot revive it.
    rivals.tick(db, world, _next(_day(st.truce_until, 1), 2), feed)
    assert outbound.status == inbound.status == "called_off"
    assert other_world_plan.status == "planned" and completed.status == "done"
    assert (fed.momentum, rival.momentum) == (50, 50)
    assert (st.regard, st.grudges) == (regard, grudges)
    assert not feed.lines and db.query(WorldNewsDB).filter_by(world_id=world.id, category="invasion").count() == 0


@pytest.mark.parametrize("incoming", [False, True])
@pytest.mark.parametrize("offset", [0, 1])
def test_tick_defends_against_stale_plans_at_truce_boundary(db, incoming, offset):
    world, fed, rival = _seed(db)
    show = _show(db, world, fed if incoming else rival, 5)
    if incoming:
        inv = rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    else:
        inv = rivals.plan_invasion(db, world, fed.id, show.id, _signed(db, fed)[:1])
    assert inv is not None
    # Simulate a legacy pending row that survived the original truce implementation.
    st = rivals._standing(db, rival.id, fed.id)
    day = _next(show.game_date, 2)
    st.truce_until = _day(day, -offset)
    show.is_completed = True
    feed = Feed()
    rivals.tick(db, world, day, feed)
    if offset == 0:
        assert inv.status == "called_off" and inv.news_id is None and inv.succeeded is None
        assert (fed.momentum, rival.momentum) == (50, 50)
        assert not feed.lines and not st.grudges
    else:
        assert inv.status == "done" and inv.news_id is not None


def test_refused_truce_leaves_plan_intact(db):
    world, fed, rival = _seed(db)
    inv = rivals.plan_invasion(db, world, fed.id, _show(db, world, rival, 5).id, _signed(db, fed)[:1])
    rivals._standing(db, rival.id, fed.id).regard = -90
    with llm_policy.offline():
        assert rivals.talk(db, world, fed.id, rival.id, "truce", None).outcome == "refused"
    assert inv.status == "planned"


@pytest.mark.parametrize("roll,won", [(0.0, True), (0.99, False)])
def test_zero_stats_clamp_from_zero_on_invasion(db, monkeypatch, roll, won):
    world, fed, rival = _seed(db)
    show = _show(db, world, rival, 5)
    team = _signed(db, fed)[:1]
    wrestler = db.get(GameWrestlerDB, team[0])
    fed.momentum = rival.momentum = wrestler.popularity = 0
    inv = rivals.plan_invasion(db, world, fed.id, show.id, team)
    monkeypatch.setattr(rivals.random, "random", lambda: roll)
    show.is_completed = True
    rivals.tick(db, world, _next(show.game_date, 2), Feed())
    assert inv.succeeded is won
    fx = rivals.SUCCESS if won else rivals.FAILURE
    assert fed.momentum == max(0, fx["invader_momentum"])
    assert rival.momentum == max(0, fx["target_momentum"])
    assert wrestler.popularity == max(0, fx["invader_popularity"])


def test_brawl_injury_does_not_revive_zero_condition(db, monkeypatch):
    world, fed, rival = _seed(db)
    show = _show(db, world, fed, 5)
    inv = rivals._schedule_ai_invasion(db, world, rival, fed, world.current_game_date, "challenge")
    assert inv is not None
    hurt = db.get(GameWrestlerDB, inv.wrestler_ids[0])
    hurt.condition = 0
    rivals.respond(db, world, fed.id, inv.id, "brawl")
    monkeypatch.setattr(rivals.random, "random", lambda: 0.0)
    monkeypatch.setattr(rivals.random, "choice", lambda choices: hurt)
    show.is_completed = True
    rivals.tick(db, world, _next(show.game_date, 2), Feed())
    assert inv.effects["hurt"] == hurt.id and hurt.condition == 0


def test_strength_and_stat_defaults_preserve_zero():
    from types import SimpleNamespace

    assert rivals._strength([]) == 0.0
    assert rivals._strength([SimpleNamespace(popularity=0)]) == 0.0
    assert rivals._strength([SimpleNamespace(popularity=0), SimpleNamespace(popularity=80)]) == 40.0
    assert rivals._strength([SimpleNamespace(popularity=None)]) == 50.0
    assert rivals._stat(None, 100) == 100
    assert rivals._stat(0, 100) == 0
