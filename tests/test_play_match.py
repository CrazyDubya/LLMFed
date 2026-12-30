"""Play your own match: a wrestler player calls five beats of their next match, and the show uses them."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, live_show_service, show_service
from game_service import play_match_service as play
from game_service import show_simulation_service as sim
from game_service.world_service import create_world
from models.game_models import (
    Base, GameFederationDB, GameNarrativeLogDB, MatchDB, PlayedMatchDB, PlayerDB, UserDB, WrestlerStatsDB,
)


def _seed(db, seed=17, match_type="singles"):
    world = create_world(db, "Play", world_config={"seed": seed, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    home = next(f for f in feds if len(intent_service.roster(db, world.id, f.id)) >= 4)
    roster = intent_service.roster(db, world.id, home.id)
    star, foe = roster[0], roster[1]
    for uid in ("u-star", "u-other", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-star", world_id=world.id, player_type="wrestler", wrestler_id=star.id))
    db.add(PlayerDB(user_id="u-other", world_id=world.id, player_type="wrestler", wrestler_id=roster[2].id))
    show = show_service.create_show(db, world.id, home.id, "Friday Fight", game_date=world.current_game_date)
    entries = {
        "tag_team": [star, roster[2], roster[3], foe],
        "handicap": [foe, star, roster[2]],
    }.get(match_type, [star, foe])
    seg = show_service.book_match(db, show.id, world.id, [w.id for w in entries], match_type)
    db.flush()
    match = db.get(MatchDB, seg.match_id)
    return world, home, show, match, star, foe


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


def _stats(db, wrestler, **values):
    row = db.query(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id).first()
    for k, v in values.items():
        setattr(row, k, v)
    db.flush()


def test_the_next_match_shows_the_first_beat_with_odds(db):
    world, _fed, show, match, star, foe = _seed(db)
    _stats(db, star, technical=90)
    _stats(db, foe, technical=40)
    v = play.view(db, world, star.id)
    assert v["match"]["id"] == match.id and v["match"]["show"] == "Friday Fight"
    assert v["match"]["opponents"] == [foe.name]
    assert v["next"]["key"] == "opening" and not v["done"] and v["beats"] == []
    calls = {c["key"]: c for c in v["next"]["calls"]}
    assert calls["lock_up"]["chance"] == 90  # capped
    assert calls["feel_out"]["chance"] is None  # a safe call isn't rolled


@pytest.mark.parametrize("match_type,legacy", [("tag_team", False), ("tag_team", True), ("handicap", False)],
                         ids=["tag", "legacy-tag", "handicap"])
def test_calls_use_opponents_not_teammates(db, monkeypatch, match_type, legacy):
    world, fed, _show, match, star, foe = _seed(db, match_type=match_type)
    _, _, partner, other_foe = intent_service.roster(db, world.id, fed.id)[:4]
    partner.popularity, foe.popularity, other_foe.popularity = 100, 60, 40
    if legacy:
        for position, participant in enumerate(match.participants):
            participant.team = position
    _stats(db, star, stamina=50)
    _stats(db, partner, power=100)
    _stats(db, foe, power=10)
    monkeypatch.setattr(play.rng, "isolated_roll", lambda *args: 0.5)

    play.call(db, world, star.id, match.id, "feel_out")
    state = play.view(db, world, star.id)
    opponents = [other_foe.name, foe.name] if match_type == "tag_team" else [foe.name]
    assert state["match"]["opponents"] == opponents
    assert state["next"]["text"] == f"{foe.name} cuts you off and takes control."
    assert next(c for c in state["next"]["calls"] if c["key"] == "fight_back")["chance"] == 90
    beat = play.call(db, world, star.id, match.id, "fight_back").beats[-1]
    assert beat["success"] is True
    assert beat["line"] == f"It works, and {foe.name} is reeling."


def test_five_calls_and_no_take_backs(db):
    world, _fed, _show, match, star, foe = _seed(db)
    with pytest.raises(ValueError, match="isn't a call"):
        play.call(db, world, star.id, match.id, "kick_out")
    with pytest.raises(ValueError, match="isn't yours"):
        play.call(db, world, foe.id, "nope", "lock_up")
    for key in ("feel_out", "sell", "rally", "grab_rope", "finisher"):
        row = play.call(db, world, star.id, match.id, key)
    assert [b["call"] for b in row.beats] == ["feel_out", "sell", "rally", "grab_rope", "finisher"]
    assert row.beats[0]["success"] is None and row.beats[0]["edge"] == 0
    assert row.beats[3]["edge"] == -1  # a foot on the rope always costs a little
    assert row.edge == sum(b["edge"] for b in row.beats) and row.crowd == sum(b["crowd"] for b in row.beats)
    v = play.view(db, world, star.id)
    assert v["done"] and v["next"] is None and len(v["beats"]) == 5
    assert v["momentum"] == play.momentum_boost(row.edge)
    with pytest.raises(ValueError, match="every beat"):
        play.call(db, world, star.id, match.id, "finisher")


def test_the_finisher_call_names_the_wrestlers_finisher(db):
    world, _fed, _show, match, star, _foe = _seed(db)
    star.finisher_name = "Doomsday Drop"
    for key in ("feel_out", "sell", "rally", "grab_rope"):
        play.call(db, world, star.id, match.id, key)
    labels = [c["label"] for c in play.view(db, world, star.id)["next"]["calls"]]
    assert "Go for Doomsday Drop" in labels


def test_the_same_calls_replay_the_same_way():
    def run():
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        world, _fed, _show, match, star, _foe = _seed(session, seed=99)
        for key in ("brawl", "fight_back", "high_risk", "kick_out", "counter"):
            row = play.call(session, world, star.id, match.id, key)
        out = [(b["success"], b["edge"], b["crowd"]) for b in row.beats]
        session.close()
        engine.dispose()
        return out

    assert run() == run()


def test_edge_and_crowd_are_capped():
    assert play.momentum_boost(20) == 30 and play.momentum_boost(-20) == -30 and play.momentum_boost(2) == 6
    assert play.rating_swing(30) == 0.5 and play.rating_swing(-30) == -0.3 and play.rating_swing(2) == 0.1


def test_the_show_uses_the_calls_once(db):
    world, _fed, show, match, star, _foe = _seed(db)
    for key in ("feel_out", "sell", "rally"):
        play.call(db, world, star.id, match.id, key)
    row = db.query(PlayedMatchDB).one()
    assert play.boosts(db, match) == {star.id: play.momentum_boost(row.edge)}
    result = sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))
    db.flush()
    assert row.used and play.boosts(db, match) == {}
    assert any("called their own match (3 of 5 beats" in e for e in result.get("events", []))
    assert db.query(GameNarrativeLogDB).filter_by(event_type="called_match").count() == 1
    assert play.view(db, world, star.id)["match"] is None  # nothing left to play


def test_a_rating_moves_with_the_crowd(db):
    world, _fed, _show, match, star, _foe = _seed(db)
    for key in ("feel_out", "sell"):
        play.call(db, world, star.id, match.id, key)
    row = db.query(PlayedMatchDB).one()
    rating, lines = play.settle(db, match, 3.0)
    assert rating == round(3.0 + play.rating_swing(row.crowd), 2)
    assert lines[0][1] == star.id and row.used


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    monkeypatch.setenv("LLMFED_NOTIFY", "off")
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    db_path = tmp_path / "play.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        w, _fed, _show, match, star, _foe = _seed(db)
        ids = {"world": w.id, "star": star.id, "match": match.id}
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("star", "other", "out")}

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


def test_routes_are_the_wrestlers_own(api):
    client, tokens, ids = api
    url = f"/game/worlds/{ids['world']}/career/{ids['star']}/match"
    for who in ("other", "out"):
        assert client.get(url, headers=tokens[who]).status_code == 404
        assert client.post(url, headers=tokens[who], json={"match_id": ids["match"], "call": "lock_up"}).status_code == 404
    r = client.get(url, headers=tokens["star"])
    assert r.status_code == 200 and r.json()["next"]["key"] == "opening"
    r = client.post(url, headers=tokens["star"], json={"match_id": ids["match"], "call": "feel_out"})
    assert r.status_code == 200, r.text
    assert r.json()["beats"][0]["call"] == "feel_out" and r.json()["next"]["key"] == "heat"
    r = client.post(url, headers=tokens["star"], json={"match_id": ids["match"], "call": "feel_out"})
    assert r.status_code == 409 and "isn't a call" in r.text
