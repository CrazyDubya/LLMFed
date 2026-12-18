"""While you were away: the digest of days a player missed, and what stays out of it."""

from sqlalchemy.ext.asyncio import create_async_engine
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from sqlalchemy.pool import NullPool

from agent_service.database import get_db
from api_gateway import websocket_hub
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, character_agent, llm_policy
from models.core_models import UserDB, WorldDB
from models.db_models import Base
from models.federation_models import ContractRenewalDB, GameFederationDB, TalentOfferDB
from models.game_models import PlayerDB
from models.intent_models import WrestlerIntentDB
from models.show_models import GameNarrativeLogDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from models.talk_models import BackstageTalkDB
from models.wrestler_models import ContractDB, GameWrestlerDB

HOST, GUEST, OUTSIDER, WRESTLER = "host", "guest", "outsider", "wrestler"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    advance_jobs.reset()

    async def publish_tick(world_id, result, *, auto):
        return None

    async def publish_advance(job):
        return None

    monkeypatch.setattr(websocket_hub, "publish_tick", publish_tick)
    monkeypatch.setattr(websocket_hub, "publish_advance", publish_advance)
    yield
    advance_jobs.reset()


@pytest.fixture
async def api(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'game.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30}, poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, OUTSIDER, WRESTLER):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


def _shared_world(as_user, guest="promoter"):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 3, "world_config": {"seed": 5}},
        "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
    })
    assert response.status_code == 201, response.text
    world_id = response.json()["world_id"]
    code = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json={}).json()["code"]
    join = {"world_id": world_id, "invite_code": code}
    if guest == "promoter":
        join.update(player_type="promoter", federation_name="Guest Wrestling")
        response = as_user(GUEST).post("/game/players", json=join)
    else:
        join.update(player_type="wrestler", wrestler_name="The Rookie")
        response = as_user(WRESTLER).post("/game/players", json=join)
    assert response.status_code == 201, response.text
    return world_id


async def _player(db, world_id, user_id):
    return (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id))).one()


def _plus(date, days):
    return (datetime.strptime(date, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


async def _skip_days(sessions, world_id, days):
    """Move the clock on without running the days, so the test sets what happened."""
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        start_tick, start_date = world.current_tick or 0, world.current_game_date
        world.current_tick = start_tick + days
        world.current_game_date = _plus(start_date, days)
    return start_tick, start_date


async def _roster(db, federation_id, count):
    """Sign ``count`` free wrestlers to the federation and return their contracts."""
    fed = await db.get(GameFederationDB, federation_id)
    signed = select(ContractDB.wrestler_id).where(ContractDB.status == "active")
    players = select(PlayerDB.wrestler_id).where(PlayerDB.wrestler_id.isnot(None))
    free = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == fed.world_id, ~GameWrestlerDB.id.in_(signed), ~GameWrestlerDB.id.in_(players)).order_by(GameWrestlerDB.id).limit(count))).all())
    assert len(free) == count
    contracts = [ContractDB(world_id=fed.world_id, wrestler_id=w.id, federation_id=federation_id,
                            start_date="2026-01-01") for w in free]
    db.add_all(contracts)
    await db.flush()
    return contracts


def _digest(as_user, user_id, world_id):
    response = as_user(user_id).get(f"/game/worlds/{world_id}/digest")
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_first_look_starts_the_clock(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)

    digest = _digest(as_user, GUEST, world_id)
    assert digest["days_away"] == 0
    assert digest["opener"] == "You're all caught up."
    assert all(section["lines"] == [] for section in digest["sections"].values())
    async with sessions() as db:
        world = await db.get(WorldDB, world_id)
        assert (await _player(db, world_id, GUEST)).last_seen_tick == world.current_tick


async def test_a_guest_sees_their_own_days_and_only_public_lines_about_rivals(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, GUEST, world_id)
    tick, date = await _skip_days(sessions, world_id, 3)
    day2 = _plus(date, 2)

    async with sessions.begin() as db:
        guest_fed = (await _player(db, world_id, GUEST)).federation_id
        host_fed = (await _player(db, world_id, HOST)).federation_id
        walked, asking, mine_in_log = await _roster(db, guest_fed, 3)
        host_star, = await _roster(db, host_fed, 1)
        free_agent = (await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id, ~GameWrestlerDB.id.in_(select(ContractDB.wrestler_id).where(ContractDB.status == "active"))))).first()
        assert free_agent is not None
        db.add_all([
            # Guest's own records in the window.
            ShowDB(world_id=world_id, federation_id=guest_fed, name="Guest Weekly", game_date=day2,
                   is_completed=True, overall_rating=3.4, attendance=4200),
            ShowDB(world_id=world_id, federation_id=guest_fed, name="Old Show", game_date=date,
                   is_completed=True, overall_rating=2.0, attendance=100),
            ContractRenewalDB(world_id=world_id, contract_id=walked.id, wrestler_id=walked.wrestler_id,
                              federation_id=guest_fed, status="walked", current_salary=1000, ask_salary=2000,
                              deadline=_plus(date, 20), opened_date=date, closed_date=day2),
            ContractRenewalDB(world_id=world_id, contract_id=asking.id, wrestler_id=asking.wrestler_id,
                              federation_id=guest_fed, status="countered", current_salary=1000, ask_salary=1500,
                              deadline=_plus(date, 25), opened_date=date),
            TalentOfferDB(world_id=world_id, federation_id=guest_fed, wrestler_id=free_agent.id,
                          salary_offered=1800, status="expired", offered_date=_plus(date, 1),
                          expires_date=day2),
            WrestlerIntentDB(world_id=world_id, federation_id=guest_fed, wrestler_id=asking.wrestler_id,
                             intent_type="request_match", status="pending", created_date=day2),
            # The host's own business: none of it is the guest's to see.
            ShowDB(world_id=world_id, federation_id=host_fed, name="Host Secret Show", game_date=day2,
                   is_completed=True, overall_rating=4.9, attendance=9000),
            ContractRenewalDB(world_id=world_id, contract_id=host_star.id, wrestler_id=host_star.wrestler_id,
                              federation_id=host_fed, status="open", current_salary=1000, ask_salary=9999,
                              deadline=_plus(date, 10), opened_date=date),
            WrestlerIntentDB(world_id=world_id, federation_id=host_fed, wrestler_id=host_star.wrestler_id,
                             intent_type="request_title_shot", status="pending", created_date=day2),
            BackstageTalkDB(world_id=world_id, federation_id=host_fed, wrestler_id=host_star.wrestler_id,
                            talk_date=day2, approach="promise_title_shot", reply="Hold you to it.",
                            outcome="promised", promise_kind="title_shot", promise_deadline=_plus(date, 5),
                            promise_status="open"),
            # Public lines: a big one about the host, one about the guest, a small one, an old one.
            GameNarrativeLogDB(world_id=world_id, game_date=day2, tick=tick + 2, event_type="title_change",
                               description="Host Wrestling crowned a new champion.",
                               involved_entities=[host_fed, host_star.wrestler_id], importance=9),
            GameNarrativeLogDB(world_id=world_id, game_date=day2, tick=tick + 2, event_type="match",
                               description="A guest star made headlines.",
                               involved_entities=[mine_in_log.wrestler_id], importance=9),
            GameNarrativeLogDB(world_id=world_id, game_date=day2, tick=tick + 2, event_type="promo",
                               description="Someone cut a forgettable promo.",
                               involved_entities=[host_fed], importance=3),
            GameNarrativeLogDB(world_id=world_id, game_date=date, tick=tick, event_type="title_change",
                               description="Old news from before they left.",
                               involved_entities=[host_fed], importance=10),
        ])
        walked_id, asking_id, free_id = walked.wrestler_id, asking.wrestler_id, free_agent.id
        names = {w.id: w.name for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_([walked_id, asking_id, free_id])))}

    digest = _digest(as_user, GUEST, world_id)
    assert digest["days_away"] == 3
    assert (digest["since_date"], digest["until_date"]) == (date, _plus(date, 3))
    sections = digest["sections"]
    assert sections["results"]["lines"] == [f"Guest Weekly on {day2}, 3.4 stars, 4,200 fans."]
    assert sections["lost"]["lines"] == [
        f"{names[walked_id]} turned down a new deal and will leave when the contract ends on "
        f"{_plus(date, 20)}.",
        f"Your offer to {names[free_id]} ($1,800 a week): they ran out on it.",
    ]
    assert sections["waiting"]["lines"] == [
        f"{names[asking_id]} answered your offer. Their contract ends on {_plus(date, 25)}.",
        "1 Locker Room request waiting for your answer.",
    ]
    assert sections["rivals"]["lines"] == ["Host Wrestling crowned a new champion."]
    everything = str(digest)
    for secret in ("Host Secret Show", "9999", "title_shot", "Hold you to it", "forgettable", "Old news"):
        assert secret not in everything
    assert digest["opener"] == (
        "3 days went by while you were away. 1 show of yours ran and 2 things need you."
    )
    assert digest["written_by_ai"] is False


async def test_the_host_sees_their_own_promise_coming_due(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, HOST, world_id)
    _, date = await _skip_days(sessions, world_id, 2)
    async with sessions.begin() as db:
        host_fed = (await _player(db, world_id, HOST)).federation_id
        star, = await _roster(db, host_fed, 1)
        db.add(BackstageTalkDB(world_id=world_id, federation_id=host_fed, wrestler_id=star.wrestler_id,
                               talk_date=date, approach="promise_title_shot", reply="Hold you to it.",
                               outcome="promised", promise_kind="title_shot", promise_deadline=_plus(date, 6),
                               promise_status="open"))
        name = (await db.get(GameWrestlerDB, star.wrestler_id)).name

    waiting = _digest(as_user, HOST, world_id)["sections"]["waiting"]["lines"]
    assert f"You promised {name} a title shot by {_plus(date, 6)}." in waiting


async def test_a_wrestler_player_sees_their_matches_and_offers(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, guest="wrestler")
    _digest(as_user, WRESTLER, world_id)
    tick, date = await _skip_days(sessions, world_id, 2)
    day1 = _plus(date, 1)
    async with sessions.begin() as db:
        me = (await _player(db, world_id, WRESTLER)).wrestler_id
        host_fed = (await _player(db, world_id, HOST)).federation_id
        rival, = await _roster(db, host_fed, 1)
        show = ShowDB(world_id=world_id, federation_id=host_fed, name="Host Weekly", game_date=day1,
                      is_completed=True)
        match = MatchDB(world_id=world_id, is_completed=True, winner_id=rival.wrestler_id)
        db.add_all([show, match])
        await db.flush()
        db.add_all([
            ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=match.id),
            MatchParticipantDB(match_id=match.id, wrestler_id=me, role="competitor"),
            MatchParticipantDB(match_id=match.id, wrestler_id=rival.wrestler_id, role="competitor", is_winner=True),
            TalentOfferDB(world_id=world_id, federation_id=host_fed, wrestler_id=me, salary_offered=1200,
                          status="pending", offered_date=day1, expires_date=_plus(date, 9)),
        ])
        rival_name = (await db.get(GameWrestlerDB, rival.wrestler_id)).name

    digest = _digest(as_user, WRESTLER, world_id)
    assert digest["sections"]["results"]["lines"] == [f"Lost to {rival_name} at Host Weekly on {day1}."]
    assert digest["sections"]["waiting"]["lines"] == [
        f"Host Wrestling offered you $1,200 a week, open until {_plus(date, 9)}."
    ]
    assert digest["sections"]["lost"]["lines"] == []


async def _tag_match_digest(api, player_won):
    as_user, sessions = api
    world_id = _shared_world(as_user, guest="wrestler")
    _digest(as_user, WRESTLER, world_id)
    _, date = await _skip_days(sessions, world_id, 2)
    day1 = _plus(date, 1)
    async with sessions.begin() as db:
        me = (await _player(db, world_id, WRESTLER)).wrestler_id
        host_fed = (await _player(db, world_id, HOST)).federation_id
        partner, first_rival, second_rival = [
            GameWrestlerDB(world_id=world_id, name=name)
            for name in ("Golden Bull", "Red Falcon", "Blue Wolf")
        ]
        db.add_all([partner, first_rival, second_rival])
        await db.flush()
        winning_team = 0 if player_won else 1
        finisher = partner if player_won else first_rival
        show = ShowDB(world_id=world_id, federation_id=host_fed, name="Host Weekly", game_date=day1,
                      is_completed=True)
        match = MatchDB(world_id=world_id, match_type="tag_team", is_completed=True, winner_id=finisher.id)
        db.add_all([show, match])
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=match.id))
        db.add_all([
            MatchParticipantDB(match_id=match.id, wrestler_id=wrestler_id, role="competitor",
                               team=team, is_winner=team == winning_team)
            for wrestler_id, team in ((me, 0), (partner.id, 0), (first_rival.id, 1), (second_rival.id, 1))
        ])

    return _digest(as_user, WRESTLER, world_id)["sections"]["results"]["lines"], day1


@pytest.mark.parametrize(("player_won", "verdict"), [(True, "Beat"), (False, "Lost to")], ids=["win", "loss"])
async def test_a_wrestler_player_sees_only_opponents_in_tag_match_results(api, player_won, verdict):
    lines, date = await _tag_match_digest(api, player_won)
    assert lines == [f"{verdict} Red Falcon and Blue Wolf at Host Weekly on {date}."]


def test_your_own_advance_counts_as_seen_but_not_for_the_others(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, HOST, world_id)
    _digest(as_user, GUEST, world_id)

    response = as_user(HOST).post(f"/game/worlds/{world_id}/tick?days=2")
    assert response.status_code == 200, response.text

    assert _digest(as_user, HOST, world_id)["days_away"] == 0
    assert _digest(as_user, GUEST, world_id)["days_away"] == 2


def test_a_background_advance_counts_as_seen_for_whoever_started_it(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, HOST, world_id)
    _digest(as_user, GUEST, world_id)

    response = as_user(HOST).post(f"/game/worlds/{world_id}/advance", json={"days": 2})
    assert response.status_code == 202, response.text
    job = advance_jobs.current(world_id)
    assert job.finished.wait(60)
    assert job.status == "done"

    assert _digest(as_user, HOST, world_id)["days_away"] == 0
    assert _digest(as_user, GUEST, world_id)["days_away"] == 2


async def test_got_it_clears_the_digest(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, GUEST, world_id)
    await _skip_days(sessions, world_id, 4)
    assert _digest(as_user, GUEST, world_id)["days_away"] == 4

    response = as_user(GUEST).post(f"/game/worlds/{world_id}/digest/seen")
    assert response.status_code == 204, response.text
    assert _digest(as_user, GUEST, world_id)["days_away"] == 0


async def test_a_rewind_past_the_marker_starts_it_again(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    await _skip_days(sessions, world_id, 5)
    _digest(as_user, GUEST, world_id)
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        world.current_tick -= 3

    digest = _digest(as_user, GUEST, world_id)
    assert digest["days_away"] == 0
    async with sessions() as db:
        assert (await _player(db, world_id, GUEST)).last_seen_tick == (await db.get(WorldDB, world_id)).current_tick


async def test_ai_writes_the_opener_once_and_it_is_kept(api, monkeypatch):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, GUEST, world_id)
    await _skip_days(sessions, world_id, 2)
    calls = []

    def fake_llm(system, user, fallback, **kwargs):
        calls.append((user, kwargs["feature"]))
        return "Two quiet days. Nothing needs you yet."

    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "away_digest")
    monkeypatch.setattr(character_agent, "_llm_call", fake_llm)

    first = _digest(as_user, GUEST, world_id)
    second = _digest(as_user, GUEST, world_id)
    assert first["opener"] == second["opener"] == "Two quiet days. Nothing needs you yet."
    assert first["written_by_ai"] is True
    assert len(calls) == 1 and calls[0][1] == "away_digest"
    assert "2 game days passed" in calls[0][0]
    assert "away_digest" in llm_policy.KEY_MOMENT_FEATURES


async def test_with_ai_off_a_template_writes_the_opener(api, monkeypatch):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    _digest(as_user, GUEST, world_id)
    await _skip_days(sessions, world_id, 1)
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: False)

    digest = _digest(as_user, GUEST, world_id)
    assert digest["opener"].startswith("1 day went by while you were away.")
    assert digest["written_by_ai"] is False


def test_only_players_get_a_digest(api):
    as_user, _ = api
    world_id = _shared_world(as_user)
    assert as_user(OUTSIDER).get(f"/game/worlds/{world_id}/digest").status_code == 404
    assert as_user(OUTSIDER).post(f"/game/worlds/{world_id}/digest/seen").status_code == 404
