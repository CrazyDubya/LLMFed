"""Kayfabe press: recurring writers, scoops that settle, press conferences after big shows, and leaks."""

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


def _seed(db, seed=7, roster=6):
    world = create_world(db, "Press", world_config={"seed": seed})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    fed.is_npc, fed.budget, fed.momentum = False, 300000, 50
    for w in get_free_agents(db, world.id)[:roster]:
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


def _roster(db, fed):
    return [w for w, _ in press._signed(db, fed.id)]


def _only(db, world, fed):
    """Leave one promotion active, so every scoop is about it."""
    for f in db.query(GameFederationDB).filter_by(world_id=world.id):
        f.is_active = f.id == fed.id
    db.flush()


def _next_sunday(d: str) -> str:
    while date.fromisoformat(d).weekday() != press.SUNDAY:
        d = _day(d, 1)
    return d


def test_the_cast_arrives_once_with_a_footing_in_every_promotion(db):
    world, fed = _seed(db)
    assert press.ensure_reporters(db, world) is True
    cast = press.reporters(db, world.id)
    assert [r.style for r in cast] == ["insider", "straight", "mark", "hater"]
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).all()
    for r in cast:
        assert set(r.sources) == {f.id for f in feds} == set(r.attitude)
    assert cast[3].attitude[fed.id] < 0 < cast[2].attitude[fed.id]
    assert press.ensure_reporters(db, world) is False


def test_sunday_scoops_are_real_when_the_writer_is_reliable(db, monkeypatch):
    world, fed = _seed(db)
    _only(db, world, fed)
    press.ensure_reporters(db, world)
    for r in press.reporters(db, world.id):
        r.accuracy, r.sources = 1.0, {fed.id: 100}
    monkeypatch.setattr(press, "FILE_RATE", {k: 1.0 for k in press.FILE_RATE})
    sad = _roster(db, fed)[0]
    sad.morale = 20
    db.flush()
    press.file_scoops(db, world, world.current_game_date)
    scoops = db.query(ScoopDB).filter_by(federation_id=fed.id).all()
    assert scoops and all(s.is_true for s in scoops if s.kind != "hype")
    assert any(s.subject_wrestler_id == sad.id and s.kind == "unhappy" for s in scoops)
    # One writer per story: nobody files the same scoop twice while it's pending.
    assert len({(s.kind, s.subject_wrestler_id) for s in scoops}) == len(scoops)
    news = db.query(WorldNewsDB).filter_by(world_id=world.id, category="rumors").all()
    assert len(news) == len(scoops) and all(n.is_kayfabe is False for n in news)
    # The promoter can't see whether a pending scoop is true.
    v = press.view(db, world, fed.id)
    assert v["scoops"] and all(s["status"] == "pending" and "is_true" not in s for s in v["scoops"])


def test_unreliable_writers_make_things_up(db, monkeypatch):
    world, fed = _seed(db)
    _only(db, world, fed)
    press.ensure_reporters(db, world)
    for r in press.reporters(db, world.id):
        r.accuracy = 0.0
    monkeypatch.setattr(press, "FILE_RATE", {k: 1.0 for k in press.FILE_RATE})
    for w in _roster(db, fed):
        w.morale = 90
    db.flush()
    press.file_scoops(db, world, world.current_game_date)
    scoops = db.query(ScoopDB).filter_by(federation_id=fed.id).all()
    assert scoops and not any(s.is_true for s in scoops)
    mark = next(r for r in press.reporters(db, world.id) if r.style == "mark")
    assert {s.kind for s in scoops if s.reporter_id == mark.id} <= {"hype"}


def test_scoops_settle_a_month_later_and_a_denial_can_backfire(db):
    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    ledger, wire = press.reporters(db, world.id)[:2]
    today = world.current_game_date
    w = _roster(db, fed)[0]
    true_one = press._file(db, world, ledger, fed, "unhappy", w.id, f"{w.name} is unhappy", True, today)
    false_one = press._file(db, world, wire, fed, "money", None, "Money is tight", False, today)
    true_one.stance, false_one.stance = "denied", "confirmed"
    cred = (ledger.credibility, wire.credibility)
    press._resolve_due(db, world, _day(today, press.RESOLVE_DAYS - 1), _log)
    assert true_one.status == false_one.status == "pending"
    press._resolve_due(db, world, _day(today, press.RESOLVE_DAYS), _log)
    assert (true_one.status, false_one.status) == ("true", "false")
    assert (ledger.credibility, wire.credibility) == (cred[0] + 5, cred[1] - 5)
    assert fed.momentum == 50 - 3 - 2  # denied a true story, played along with a false one
    assert db.query(WorldNewsDB).filter(WorldNewsDB.headline.like("%was right%")).count() == 1


def _ppv(db, world, fed, rating=2.5):
    a, b = _roster(db, fed)[:2]
    show = show_service.create_show(db, world.id, fed.id, "Route Rumble", "ppv", game_date=world.current_game_date)
    show_service.book_match(db, show.id, world.id, [a.id, b.id])
    db.flush()
    match = db.query(MatchDB).filter(MatchDB.id == show.segments[0].match_id).one()
    match.winner_id, match.is_completed = a.id, True
    show.is_completed, show.overall_rating = True, rating
    db.flush()
    return show, a, b


def test_a_pay_per_view_brings_the_press_and_answers_move_things(db):
    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, a, b = _ppv(db, world, fed)
    ledger = press.reporters(db, world.id)[0]
    rumour = press._file(db, world, ledger, fed, "money", None, "Money is tight", False, world.current_game_date)
    press.tick(db, world, world.current_game_date, _log)
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    assert [q["id"] for q in conf.questions] == ["main", "feud", "rumor", "heckle"]
    assert "a mess" in conf.questions[-1]["text"]
    press.tick(db, world, world.current_game_date, _log)  # one conference per show
    assert db.query(PressConferenceDB).filter_by(show_id=show.id).count() == 1

    with pytest.raises(ValueError, match="isn't an answer"):
        press.answer(db, world, fed.id, conf.id, {"main": "shout"})
    with pytest.raises(ValueError, match="not found"):
        press.answer(db, world, fed.id, "nope", {})
    morale, pop = a.morale, a.popularity
    hater = press.reporters(db, world.id)[3]
    grudge = hater.attitude[fed.id]
    press.answer(db, world, fed.id, conf.id, {"main": "put_over", "feud": "fire_up", "rumor": "deny",
                                              "heckle": "fire_back"})
    assert conf.status == "answered" and len(conf.effects) == 4
    assert (a.morale, a.popularity) == (min(100, morale + 5), min(100, (pop or 0) + 1))
    rel = db.query(WrestlerRelationshipDB).filter_by(wrestler1_id=min(a.id, b.id),
                                                     wrestler2_id=max(a.id, b.id)).one()
    assert rel.rivalry_heat == 10
    assert fed.momentum == 50 + 1 + 2
    assert hater.attitude[fed.id] == grudge - 15
    assert rumour.stance == "denied"
    assert db.query(WorldNewsDB).filter_by(category="press").count() == 1
    with pytest.raises(ValueError, match="over"):
        press.answer(db, world, fed.id, conf.id, {})


def test_a_skipped_press_conference_costs_momentum(db):
    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, *_ = _ppv(db, world, fed)
    press.tick(db, world, world.current_game_date, _log)
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    press.tick(db, world, conf.expires_date, _log)
    assert conf.status == "open"
    press.tick(db, world, _day(conf.expires_date, 1), _log)
    assert conf.status == "expired" and fed.momentum == 49


def test_ai_promotions_face_the_press_and_answer_in_character(db):
    from game_service import rival_service

    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, a, b = _ppv(db, world, fed)
    fed.is_npc = True
    db.query(PlayerDB).delete()
    db.flush()
    rival_service.ensure_rivals(db, world)
    boss = rival_service.promoter(db, fed.id)
    boss.style = "shark"
    press.AI_LEAN_CHANCE, saved = 1.0, press.AI_LEAN_CHANCE
    press.AI_NO_COMMENT_CHANCE, saved_nc = 0.0, press.AI_NO_COMMENT_CHANCE
    try:
        events = press.tick(db, world, world.current_game_date, _log)
    finally:
        press.AI_LEAN_CHANCE, press.AI_NO_COMMENT_CHANCE = saved, saved_nc
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    assert conf.status == "answered"
    assert conf.answers == {"main": "put_over", "feud": "fire_up", "heckle": "fire_back"}
    assert len(conf.effects) == 3
    assert any("faced the press" in e for e in events)
    rel = db.query(WrestlerRelationshipDB).filter_by(wrestler1_id=min(a.id, b.id),
                                                     wrestler2_id=max(a.id, b.id)).one()
    assert rel.rivalry_heat == 10
    news = db.query(WorldNewsDB).filter_by(category="press").one()
    assert f"{boss.name}, the" in news.body
    press.tick(db, world, world.current_game_date, _log)  # once per show
    assert db.query(PressConferenceDB).filter_by(show_id=show.id).count() == 1


def test_ai_press_answers_replay_the_same_from_the_same_seed():
    def run():
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        world, fed = _seed(session, seed=21)
        press.ensure_reporters(session, world)
        show, *_ = _ppv(session, world, fed)
        fed.is_npc = True
        session.flush()
        press.tick(session, world, world.current_game_date, _log)
        answers = session.query(PressConferenceDB).filter_by(show_id=show.id).one().answers
        session.close()
        engine.dispose()
        return answers

    assert run() == run()


def test_writers_reword_questions_in_their_own_voice_when_the_world_allows(db, monkeypatch):
    from game_service import character_agent, llm_policy

    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, a, b = _ppv(db, world, fed)
    seen = {}

    def fake_call(system, user, fallback="", **kwargs):
        seen["feature"], seen["prompt"] = kwargs.get("feature"), user
        return (f"MAIN: So {a.name} beat {b.name}. Who on earth is left for them?\n"
                f"FEUD: Word is {a.name} and {b.name} aren't done. Care to comment?\n"
                "HECKLE: " + "x" * 300)

    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "press")
    monkeypatch.setattr(character_agent, "_llm_call", fake_call)
    press.tick(db, world, world.current_game_date, _log)
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    qs = {q["id"]: q for q in conf.questions}
    assert seen["feature"] == "press" and "snarky critic" in seen["prompt"]
    assert qs["main"]["text"].startswith(f"So {a.name} beat")
    assert qs["main"]["template"].startswith(f"{a.name} won the main event")
    assert qs["feud"]["text"].startswith("Word is")
    assert "template" not in qs["heckle"]  # too long, so the template stays
    assert [c["key"] for c in qs["main"]["choices"]] == ["put_over", "credit_both", "no_comment"]


def test_a_rewording_that_drops_a_name_keeps_the_template(db, monkeypatch):
    from game_service import character_agent, llm_policy

    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, a, b = _ppv(db, world, fed)
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: True)
    monkeypatch.setattr(character_agent, "_llm_call", lambda *a_, **k: "MAIN: What's next for the champ?")
    press.tick(db, world, world.current_game_date, _log)
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    main = next(q for q in conf.questions if q["id"] == "main")
    assert a.name in main["text"] and "template" not in main


def test_no_llm_means_template_questions(db, monkeypatch):
    from game_service import character_agent

    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    show, a, _ = _ppv(db, world, fed)
    monkeypatch.setattr(character_agent, "_llm_call", lambda *a_, **k: pytest.fail("no LLM call expected"))
    press.tick(db, world, world.current_game_date, _log)
    conf = db.query(PressConferenceDB).filter_by(show_id=show.id).one()
    assert conf.questions[0]["text"].startswith(f"{a.name} won the main event")


def test_leaks_once_a_week_and_only_to_a_writer_who_takes_your_call(db):
    world, fed = _seed(db)
    press.ensure_reporters(db, world)
    ledger, _, _, hater = press.reporters(db, world.id)
    hater.attitude = {**hater.attitude, fed.id: -50}
    with pytest.raises(ValueError, match="won't take your call"):
        press.leak(db, world, fed.id, hater.id)
    with pytest.raises(ValueError, match="not found"):
        press.leak(db, world, fed.id, "nope")
    source = ledger.sources[fed.id]
    scoop = press.leak(db, world, fed.id, ledger.id)
    assert scoop.is_true and scoop.stance == "leaked" and fed.momentum == 51
    assert ledger.sources[fed.id] == min(100, source + 10)
    with pytest.raises(ValueError, match="this week"):
        press.leak(db, world, fed.id, ledger.id)
    v = press.view(db, world, fed.id)
    assert v["leak"] == {"available": False, "next_date": _day(world.current_game_date, press.LEAK_COOLDOWN_DAYS)}
    assert next(r for r in v["reporters"] if r["id"] == hater.id)["takes_leaks"] is False
    world.current_game_date = _day(world.current_game_date, press.LEAK_COOLDOWN_DAYS)
    press.leak(db, world, fed.id, ledger.id)


def test_scoops_replay_the_same_from_the_same_seed():
    claims = []
    for _ in range(2):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with sessionmaker(bind=engine)() as db:
            world, fed = _seed(db, seed=99)
            for w in _roster(db, fed)[:2]:
                w.morale = 10
            db.flush()
            press.tick(db, world, _next_sunday(world.current_game_date), _log)
            claims.append(sorted(s.claim for s in db.query(ScoopDB).all()))
        engine.dispose()
    assert claims[0] == claims[1]


def test_the_world_ticker_runs_the_press(db):
    from game_service.world_ticker import WorldTicker
    world, fed = _seed(db)
    for _ in range(8):
        WorldTicker(db, world.id).tick()
    assert db.query(ReporterDB).filter_by(world_id=world.id).count() == len(press.CAST)


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "press.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        world, fed = _seed(db)
        press.ensure_reporters(db, world)
        show, *_ = _ppv(db, world, fed)
        press.tick(db, world, world.current_game_date, _log)
        wid = world.id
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
        yield client, tokens, wid
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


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
