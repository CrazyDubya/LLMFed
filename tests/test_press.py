from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Kayfabe press: recurring writers, scoops that settle, press conferences after big shows, and leaks."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import press_service as press
from game_service import show_service
from game_service.world_service import create_world, get_free_agents
from models.game_models import (
    Base, ContractDB, GameFederationDB, MatchDB, PlayerDB, PressConferenceDB, ReporterDB, ScoopDB,
    UserDB, WorldNewsDB, WrestlerRelationshipDB,
)


def _log(*_args, **_kwargs):
    return None


def _day(d: str, n: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


async def _seed(db, seed=7, roster=6):
    world = await create_world(db, "Press", world_config={"seed": seed})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    fed.is_npc, fed.budget, fed.momentum = False, 300000, 50
    for w in (await get_free_agents(db, world.id))[:roster]:
        db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=fed.id, status="active",
                          start_date=world.current_game_date))
    for uid in ("u-boss", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id))
    await db.flush()
    return world, fed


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


async def _roster(db, fed):
    return [w for w, _ in await press._signed(db, fed.id)]


async def _only(db, world, fed):
    """Leave one promotion active, so every scoop is about it."""
    for f in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id)):
        f.is_active = f.id == fed.id
    await db.flush()


def _next_sunday(d: str) -> str:
    while date.fromisoformat(d).weekday() != press.SUNDAY:
        d = _day(d, 1)
    return d


async def test_the_cast_arrives_once_with_a_footing_in_every_promotion(db):
    world, fed = await _seed(db)
    assert await press.ensure_reporters(db, world) is True
    cast = await press.reporters(db, world.id)
    assert [r.style for r in cast] == ["insider", "straight", "mark", "hater"]
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).all())
    for r in cast:
        assert set(r.sources) == {f.id for f in feds} == set(r.attitude)
    assert cast[3].attitude[fed.id] < 0 < cast[2].attitude[fed.id]
    assert await press.ensure_reporters(db, world) is False


async def test_sunday_scoops_are_real_when_the_writer_is_reliable(db, monkeypatch):
    world, fed = await _seed(db)
    await _only(db, world, fed)
    await press.ensure_reporters(db, world)
    for r in await press.reporters(db, world.id):
        r.accuracy, r.sources = 1.0, {fed.id: 100}
    monkeypatch.setattr(press, "FILE_RATE", {k: 1.0 for k in press.FILE_RATE})
    sad = (await _roster(db, fed))[0]
    sad.morale = 20
    await db.flush()
    await press.file_scoops(db, world, world.current_game_date)
    scoops = list((await db.scalars(select(ScoopDB).filter_by(federation_id=fed.id))).all())
    assert scoops and all(s.is_true for s in scoops if s.kind != "hype")
    assert any(s.subject_wrestler_id == sad.id and s.kind == "unhappy" for s in scoops)
    # One writer per story: nobody files the same scoop twice while it's pending.
    assert len({(s.kind, s.subject_wrestler_id) for s in scoops}) == len(scoops)
    news = list((await db.scalars(select(WorldNewsDB).filter_by(world_id=world.id, category="rumors"))).all())
    assert len(news) == len(scoops) and all(n.is_kayfabe is False for n in news)
    # The promoter can't see whether a pending scoop is true.
    v = await press.view(db, world, fed.id)
    assert v["scoops"] and all(s["status"] == "pending" and "is_true" not in s for s in v["scoops"])


async def test_unreliable_writers_make_things_up(db, monkeypatch):
    world, fed = await _seed(db)
    await _only(db, world, fed)
    await press.ensure_reporters(db, world)
    for r in await press.reporters(db, world.id):
        r.accuracy = 0.0
    monkeypatch.setattr(press, "FILE_RATE", {k: 1.0 for k in press.FILE_RATE})
    for w in await _roster(db, fed):
        w.morale = 90
    await db.flush()
    await press.file_scoops(db, world, world.current_game_date)
    scoops = list((await db.scalars(select(ScoopDB).filter_by(federation_id=fed.id))).all())
    assert scoops and not any(s.is_true for s in scoops)
    mark = next(r for r in await press.reporters(db, world.id) if r.style == "mark")
    assert {s.kind for s in scoops if s.reporter_id == mark.id} <= {"hype"}


async def test_scoops_settle_a_month_later_and_a_denial_can_backfire(db):
    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    ledger, wire = (await press.reporters(db, world.id))[:2]
    today = world.current_game_date
    w = (await _roster(db, fed))[0]
    true_one = await press._file(db, world, ledger, fed, "unhappy", w.id, f"{w.name} is unhappy", True, today)
    false_one = await press._file(db, world, wire, fed, "money", None, "Money is tight", False, today)
    true_one.stance, false_one.stance = "denied", "confirmed"
    cred = (ledger.credibility, wire.credibility)
    await press._resolve_due(db, world, _day(today, press.RESOLVE_DAYS - 1), _log)
    assert true_one.status == false_one.status == "pending"
    await press._resolve_due(db, world, _day(today, press.RESOLVE_DAYS), _log)
    assert (true_one.status, false_one.status) == ("true", "false")
    assert (ledger.credibility, wire.credibility) == (cred[0] + 5, cred[1] - 5)
    assert fed.momentum == 50 - 3 - 2  # denied a true story, played along with a false one
    assert (await db.scalar(select(func.count()).select_from(WorldNewsDB).where(WorldNewsDB.headline.like("%was right%"))) or 0) == 1


async def _ppv(db, world, fed, rating=2.5):
    a, b = (await _roster(db, fed))[:2]
    show = await show_service.create_show(db, world.id, fed.id, "Route Rumble", "ppv", game_date=world.current_game_date)
    await show_service.book_match(db, show.id, world.id, [a.id, b.id])
    await db.flush()
    match = (await db.scalars(select(MatchDB).where(MatchDB.id == show.segments[0].match_id))).one()
    match.winner_id, match.is_completed = a.id, True
    show.is_completed, show.overall_rating = True, rating
    await db.flush()
    return show, a, b


async def test_a_pay_per_view_brings_the_press_and_answers_move_things(db):
    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, a, b = await _ppv(db, world, fed)
    ledger = (await press.reporters(db, world.id))[0]
    rumour = await press._file(db, world, ledger, fed, "money", None, "Money is tight", False, world.current_game_date)
    await press.tick(db, world, world.current_game_date, _log)
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    assert [q["id"] for q in conf.questions] == ["main", "feud", "rumor", "heckle"]
    assert "a mess" in conf.questions[-1]["text"]
    await press.tick(db, world, world.current_game_date, _log)  # one conference per show
    assert (await db.scalar(select(func.count()).select_from(PressConferenceDB).filter_by(show_id=show.id)) or 0) == 1

    with pytest.raises(ValueError, match="isn't an answer"):
        await press.answer(db, world, fed.id, conf.id, {"main": "shout"})
    with pytest.raises(ValueError, match="not found"):
        await press.answer(db, world, fed.id, "nope", {})
    morale, pop = a.morale, a.popularity
    hater = (await press.reporters(db, world.id))[3]
    grudge = hater.attitude[fed.id]
    await press.answer(db, world, fed.id, conf.id, {"main": "put_over", "feud": "fire_up", "rumor": "deny",
                                              "heckle": "fire_back"})
    assert conf.status == "answered" and len(conf.effects) == 4
    assert (a.morale, a.popularity) == (min(100, morale + 5), min(100, (pop or 0) + 1))
    rel = (await db.scalars(select(WrestlerRelationshipDB).filter_by(wrestler1_id=min(a.id, b.id), wrestler2_id=max(a.id, b.id)))).one()
    assert rel.rivalry_heat == 10
    assert fed.momentum == 50 + 1 + 2
    assert hater.attitude[fed.id] == grudge - 15
    assert rumour.stance == "denied"
    assert (await db.scalar(select(func.count()).select_from(WorldNewsDB).filter_by(category="press")) or 0) == 1
    with pytest.raises(ValueError, match="over"):
        await press.answer(db, world, fed.id, conf.id, {})


async def test_a_skipped_press_conference_costs_momentum(db):
    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, *_ = await _ppv(db, world, fed)
    await press.tick(db, world, world.current_game_date, _log)
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    await press.tick(db, world, conf.expires_date, _log)
    assert conf.status == "open"
    await press.tick(db, world, _day(conf.expires_date, 1), _log)
    assert conf.status == "expired" and fed.momentum == 49


async def test_ai_promotions_face_the_press_and_answer_in_character(db):
    from game_service import rival_service

    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, a, b = await _ppv(db, world, fed)
    fed.is_npc = True
    (await db.execute(delete(PlayerDB))).rowcount
    await db.flush()
    await rival_service.ensure_rivals(db, world)
    boss = await rival_service.promoter(db, fed.id)
    boss.style = "shark"
    press.AI_LEAN_CHANCE, saved = 1.0, press.AI_LEAN_CHANCE
    press.AI_NO_COMMENT_CHANCE, saved_nc = 0.0, press.AI_NO_COMMENT_CHANCE
    try:
        events = await press.tick(db, world, world.current_game_date, _log)
    finally:
        press.AI_LEAN_CHANCE, press.AI_NO_COMMENT_CHANCE = saved, saved_nc
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    assert conf.status == "answered"
    assert conf.answers == {"main": "put_over", "feud": "fire_up", "heckle": "fire_back"}
    assert len(conf.effects) == 3
    assert any("faced the press" in e for e in events)
    rel = (await db.scalars(select(WrestlerRelationshipDB).filter_by(wrestler1_id=min(a.id, b.id), wrestler2_id=max(a.id, b.id)))).one()
    assert rel.rivalry_heat == 10
    news = (await db.scalars(select(WorldNewsDB).filter_by(category="press"))).one()
    assert f"{boss.name}, the" in news.body
    await press.tick(db, world, world.current_game_date, _log)  # once per show
    assert (await db.scalar(select(func.count()).select_from(PressConferenceDB).filter_by(show_id=show.id)) or 0) == 1


async def test_ai_press_answers_replay_the_same_from_the_same_seed():
    async def run():
        engine = make_test_async_engine()
        async with engine.begin() as _conn:
            await _conn.run_sync(Base.metadata.create_all)
        session = async_sessionmaker(bind=engine, expire_on_commit=False)()
        world, fed = await _seed(session, seed=21)
        await press.ensure_reporters(session, world)
        show, *_ = await _ppv(session, world, fed)
        fed.is_npc = True
        await session.flush()
        await press.tick(session, world, world.current_game_date, _log)
        answers = (await session.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one().answers
        await session.close()
        await engine.dispose()
        return answers

    assert await run() == await run()


async def test_writers_reword_questions_in_their_own_voice_when_the_world_allows(db, monkeypatch):
    from game_service import character_agent, llm_policy

    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, a, b = await _ppv(db, world, fed)
    seen = {}

    def fake_call(system, user, fallback="", **kwargs):
        seen["feature"], seen["prompt"] = kwargs.get("feature"), user
        return (f"MAIN: So {a.name} beat {b.name}. Who on earth is left for them?\n"
                f"FEUD: Word is {a.name} and {b.name} aren't done. Care to comment?\n"
                "HECKLE: " + "x" * 300)

    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "press")
    monkeypatch.setattr(character_agent, "_llm_call", fake_call)
    await press.tick(db, world, world.current_game_date, _log)
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    qs = {q["id"]: q for q in conf.questions}
    assert seen["feature"] == "press" and "snarky critic" in seen["prompt"]
    assert qs["main"]["text"].startswith(f"So {a.name} beat")
    assert qs["main"]["template"].startswith(f"{a.name} won the main event")
    assert qs["feud"]["text"].startswith("Word is")
    assert "template" not in qs["heckle"]  # too long, so the template stays
    assert [c["key"] for c in qs["main"]["choices"]] == ["put_over", "credit_both", "no_comment"]


async def test_a_rewording_that_drops_a_name_keeps_the_template(db, monkeypatch):
    from game_service import character_agent, llm_policy

    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, a, b = await _ppv(db, world, fed)
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: True)
    monkeypatch.setattr(character_agent, "_llm_call", lambda *a_, **k: "MAIN: What's next for the champ?")
    await press.tick(db, world, world.current_game_date, _log)
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    main = next(q for q in conf.questions if q["id"] == "main")
    assert a.name in main["text"] and "template" not in main


async def test_no_llm_means_template_questions(db, monkeypatch):
    from game_service import character_agent

    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    show, a, _ = await _ppv(db, world, fed)
    monkeypatch.setattr(character_agent, "_llm_call", lambda *a_, **k: pytest.fail("no LLM call expected"))
    await press.tick(db, world, world.current_game_date, _log)
    conf = (await db.scalars(select(PressConferenceDB).filter_by(show_id=show.id))).one()
    assert conf.questions[0]["text"].startswith(f"{a.name} won the main event")


async def test_leaks_once_a_week_and_only_to_a_writer_who_takes_your_call(db):
    world, fed = await _seed(db)
    await press.ensure_reporters(db, world)
    ledger, _, _, hater = await press.reporters(db, world.id)
    hater.attitude = {**hater.attitude, fed.id: -50}
    with pytest.raises(ValueError, match="won't take your call"):
        await press.leak(db, world, fed.id, hater.id)
    with pytest.raises(ValueError, match="not found"):
        await press.leak(db, world, fed.id, "nope")
    source = ledger.sources[fed.id]
    scoop = await press.leak(db, world, fed.id, ledger.id)
    assert scoop.is_true and scoop.stance == "leaked" and fed.momentum == 51
    assert ledger.sources[fed.id] == min(100, source + 10)
    with pytest.raises(ValueError, match="this week"):
        await press.leak(db, world, fed.id, ledger.id)
    v = await press.view(db, world, fed.id)
    assert v["leak"] == {"available": False, "next_date": _day(world.current_game_date, press.LEAK_COOLDOWN_DAYS)}
    assert next(r for r in v["reporters"] if r["id"] == hater.id)["takes_leaks"] is False
    world.current_game_date = _day(world.current_game_date, press.LEAK_COOLDOWN_DAYS)
    await press.leak(db, world, fed.id, ledger.id)


async def test_scoops_replay_the_same_from_the_same_seed():
    claims = []
    for _ in range(2):
        engine = make_test_async_engine()
        async with engine.begin() as _conn:
            await _conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
            world, fed = await _seed(db, seed=99)
            for w in (await _roster(db, fed))[:2]:
                w.morale = 10
            await db.flush()
            await press.tick(db, world, _next_sunday(world.current_game_date), _log)
            claims.append(sorted(s.claim for s in list((await db.scalars(select(ScoopDB))).all())))
        await engine.dispose()
    assert claims[0] == claims[1]


async def test_the_world_ticker_runs_the_press(db):
    from game_service.world_ticker import WorldTicker
    world, fed = await _seed(db)
    for _ in range(8):
        await WorldTicker(db, world.id).tick()
    assert (await db.scalar(select(func.count()).select_from(ReporterDB).filter_by(world_id=world.id)) or 0) == len(press.CAST)


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "press.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        world, fed = await _seed(db)
        await press.ensure_reporters(db, world)
        show, *_ = await _ppv(db, world, fed)
        await press.tick(db, world, world.current_game_date, _log)
        wid = world.id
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
        yield client, tokens, wid
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_routes_round_trip(api):
    client, tokens, wid = api
    base = f"/game/worlds/{wid}/press"
    boss = tokens["boss"]
    assert client.get(base, headers=tokens["out"]).status_code == 404
    v = client.get(base, headers=boss).json()
    assert len(v["reporters"]) == 4 and v["leak"]["available"] is True
    conf = v["conferences"][0]
    assert conf["status"] == "open" and conf["questions"][0]["reporter"]
    r = client.post(f"{base}/conferences/{conf['id']}/answers", headers=boss, json={"answers": {"main": "nope"}})
    assert r.status_code == 409
    assert client.post(f"{base}/conferences/nope/answers", headers=boss, json={}).status_code == 404
    v = client.post(f"{base}/conferences/{conf['id']}/answers", headers=boss,
                    json={"answers": {"main": "credit_both"}}).json()
    assert v["conferences"][0]["status"] == "answered" and v["conferences"][0]["answers"]["feud"] == "no_comment"
    friend = next(x for x in v["reporters"] if x["takes_leaks"])
    v = client.post(f"{base}/leaks", headers=boss, json={"reporter_id": friend["id"]}).json()
    assert v["leak"]["available"] is False and v["scoops"][0]["stance"] == "leaked"
    r = client.post(f"{base}/leaks", headers=boss, json={"reporter_id": friend["id"]})
    assert r.status_code == 409 and "this week" in r.json()["message"]
    assert client.post(f"{base}/leaks", headers=tokens["out"], json={"reporter_id": friend["id"]}).status_code == 404
