"""Injuries with weight: a body part, a severity, and the promoter's call."""

import random

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import injuries
from game_service.wrestler_lifecycle_service import recover_injury
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
    StorylineDB, UserDB, WorldDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _world(db):
    world = WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=5)
    fed = GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=1000, is_active=True)
    ace = GameWrestlerDB(id="ace", world_id="w1", name="Ace", popularity=50, morale=70, condition=90)
    brute = GameWrestlerDB(id="brute", world_id="w1", name="Brute", popularity=50, morale=70, condition=90)
    db.add_all([world, fed, ace, brute])
    db.flush()
    return world, ace, brute


class Log(list):
    def __call__(self, kind, text, involved=None, importance=5):
        self.append((kind, text))


def _match_on(db, wrestler, game_date):
    show = ShowDB(world_id="w1", federation_id="f1", name="Mayhem", show_type="weekly", game_date=game_date)
    match = MatchDB(world_id="w1", is_completed=True)
    db.add_all([show, match])
    db.flush()
    db.add_all([ShowSegmentDB(show_id=show.id, match_id=match.id, position=1, segment_type="match"),
                MatchParticipantDB(match_id=match.id, wrestler_id=wrestler.id, role="competitor")])
    db.flush()


# -- the rules ----------------------------------------------------------------

def test_severity_follows_time_out():
    assert [injuries.severity_for(w) for w in (1, 3, 4, 8, 9, 26)] == [
        "minor", "minor", "moderate", "moderate", "severe", "severe"]


def test_most_match_injuries_are_knocks_and_a_few_cost_a_season():
    dice = random.Random(4)
    weeks = [injuries.weeks_out(dice.random) for _ in range(4000)]
    share = {s: sum(injuries.severity_for(w) == s for w in weeks) / len(weeks) for s in injuries.SEVERITIES}
    assert 0.6 < share["minor"] < 0.7 and 0.2 < share["moderate"] < 0.3 and 0.07 < share["severe"] < 0.13
    assert (min(weeks), max(weeks)) == (1, 16) and 3.7 < sum(weeks) / len(weeks) < 4.4
    assert injuries.weeks_out(lambda: 1.0) == 16


def test_working_worn_down_raises_the_risk():
    assert injuries.condition_risk(100) == injuries.condition_risk(70) == 1.0
    assert injuries.condition_risk(50) == pytest.approx(1.5)
    assert injuries.condition_risk(30) == injuries.condition_risk(5) == 2.0
    assert injuries.condition_risk(None) == 1.0


def test_the_body_part_follows_the_offense_taken():
    assert injuries.body_part(["aerial", "aerial", "power"], rand=lambda: 0.0) == "knee"
    assert injuries.body_part(["aerial", "aerial", "power"], rand=lambda: 0.99) == "ankle"
    assert injuries.body_part(["brawling"], rand=lambda: 0.0) == "head"
    assert injuries.body_part([], rand=lambda: 0.0) in injuries.BODY_PARTS
    assert injuries.body_part(["unknown"], rand=lambda: 0.0) in injuries.BODY_PARTS


def test_an_injury_has_a_part_a_severity_and_a_return_date(db):
    _, ace, _ = _world(db)
    injury = injuries.injure(ace, "2026-03-01", 6, cause="match", part="knee")
    assert ace.is_injured and ace.injury_return_date == "2026-04-12"
    assert injury == {"body_part": "knee", "severity": "moderate", "weeks": 6, "since": "2026-03-01",
                      "cause": "match", "plan": "rest"}
    assert injuries.describe(injury) == "moderate knee injury"


# -- the promoter's call --------------------------------------------------------

def test_rushing_back_works_hurt_at_reduced_condition(db):
    world, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 6, cause="match", part="knee")
    log = Log()
    injury = injuries.rush_back(db, world, ace, log)
    assert not ace.is_injured and ace.injury_return_date is None
    assert ace.condition == injuries.RUSH_CONDITION_CAP
    assert injury["plan"] == "rush" and injury["heals_on"] == "2026-04-12"
    assert log[0][0] == "injury_rushed"
    with pytest.raises(ValueError):
        injuries.rush_back(db, world, ace, log)


def test_resting_a_rushed_wrestler_puts_them_back_out(db):
    world, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 6, cause="match", part="knee")
    injuries.rush_back(db, world, ace, Log())
    injury = injuries.rest(world, ace, Log())
    assert ace.is_injured and ace.injury_return_date == "2026-04-12"
    assert injury["plan"] == "rest" and "heals_on" not in injury


def test_writing_off_tv_starts_a_feud_and_the_return_gets_a_pop(db):
    world, ace, brute = _world(db)
    injuries.injure(ace, "2026-03-01", 4, cause="match", part="ribs")
    log = Log()
    injuries.write_off(db, world, ace, "f1", brute, log)
    assert ace.is_injured and ace.injury["plan"] == "written_off" and ace.injury["blamed_id"] == "brute"
    feud = db.query(StorylineDB).one()
    assert feud.storyline_type == "feud"
    assert log[0] == ("injury_written_off", "Brute took out Ace. They'll be back for revenge.")
    with pytest.raises(ValueError):
        injuries.rush_back(db, world, ace, log)

    assert recover_injury(ace, "2026-03-29")
    assert ace.injury is None and not ace.is_injured
    assert ace.popularity == 50 + injuries.RETURN_POP


def test_you_cant_blame_the_injured_wrestler_or_handle_the_healthy(db):
    world, ace, brute = _world(db)
    with pytest.raises(ValueError):
        injuries.rush_back(db, world, brute, Log())
    injuries.injure(ace, "2026-03-01", 4, cause="match")
    with pytest.raises(ValueError):
        injuries.write_off(db, world, ace, "f1", ace, Log())


def test_a_plain_recovery_clears_the_injury_without_a_pop(db):
    _, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 2, cause="training")
    assert recover_injury(ace, "2026-03-15")
    assert ace.injury is None and ace.popularity == 50


# -- each day -----------------------------------------------------------------

def test_working_hurt_can_make_it_worse(db, monkeypatch):
    world, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 6, cause="match", part="knee")
    injuries.rush_back(db, world, ace, Log())
    _match_on(db, ace, "2026-03-07")
    monkeypatch.setattr(injuries, "_roll", lambda world, label: 0.0)
    log = Log()
    events = injuries.tick(db, world, "2026-03-07", log)
    assert events == ["Ace aggravated an injury"]
    assert ace.is_injured and ace.injury["severity"] == "severe" and ace.injury["plan"] == "rest"
    assert ace.injury_return_date == "2026-05-24"  # six more weeks past 2026-04-12
    assert "worse" in log[0][1]


def test_working_hurt_and_getting_away_with_it(db, monkeypatch):
    world, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 6, cause="match", part="knee")
    injuries.rush_back(db, world, ace, Log())
    _match_on(db, ace, "2026-03-07")
    monkeypatch.setattr(injuries, "_roll", lambda world, label: 0.99)
    assert injuries.tick(db, world, "2026-03-07", Log()) == []
    assert not ace.is_injured and ace.injury["rushed_matches"] == 1


def test_a_day_off_risks_nothing_and_a_healed_rush_ends(db, monkeypatch):
    world, ace, _ = _world(db)
    injuries.injure(ace, "2026-03-01", 2, cause="match", part="knee")
    injuries.rush_back(db, world, ace, Log())
    monkeypatch.setattr(injuries, "_roll", lambda world, label: 0.0)
    assert injuries.tick(db, world, "2026-03-07", Log()) == []
    assert ace.injury["rushed_matches"] == 0
    injuries.tick(db, world, "2026-03-15", Log())
    assert ace.injury is None and not ace.is_injured


def test_the_rush_roll_is_seeded(db):
    world, _, _ = _world(db)
    world.world_config = {"seed": 7}
    assert injuries._roll(world, "x") == injuries._roll(world, "x")


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "injuries.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        for uid in ("u-host", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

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
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_the_promoter_decides_and_outsiders_cant(api):
    from game_service import intent_service
    client, tokens, sessions = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Hurt", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    with sessions() as db:
        world = db.get(WorldDB, wid)
        fed = db.query(GameFederationDB).filter_by(world_id=wid, is_npc=False).one()
        signed = db.query(ContractDB).filter_by(world_id=wid, status="active").order_by(ContractDB.id).limit(2).all()
        for c in signed:
            c.federation_id = fed.id
        db.flush()
        hurt, healthy = (db.get(GameWrestlerDB, c.wrestler_id) for c in signed)
        assert intent_service.active_federation_id(db, wid, hurt.id) == fed.id
        hurt.is_injured, hurt.injury_return_date, hurt.injury = False, None, None
        injuries.injure(hurt, world.current_game_date, 6, cause="match", part="knee")
        healthy.is_injured, healthy.injury_return_date, healthy.injury = False, None, None
        db.commit()
        fid, hurt_id, healthy_id = fed.id, hurt.id, healthy.id

    url = f"/game/federations/{fid}/injuries/{hurt_id}"
    assert client.post(url, headers=tokens["out"], json={"plan": "rush"}).status_code in (403, 404)
    assert client.post(f"/game/federations/{fid}/injuries/{healthy_id}", headers=tokens["host"],
                       json={"plan": "rush"}).status_code == 409
    assert client.post(f"/game/federations/{fid}/injuries/nobody", headers=tokens["host"],
                       json={"plan": "rush"}).status_code == 404

    r = client.post(url, headers=tokens["host"], json={"plan": "rush"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["injury"]["plan"] == "rush" and body["summary"] == "moderate knee injury"
    assert body["is_injured"] is False and body["condition"] <= injuries.RUSH_CONDITION_CAP

    r = client.post(url, headers=tokens["host"], json={"plan": "rest"})
    assert r.status_code == 200 and r.json()["is_injured"] is True

    roster = client.get(f"/game/federations/{fid}/roster", headers=tokens["host"])
    assert roster.status_code == 200, roster.text
    row = next(w for w in roster.json() if w["id"] == hurt_id)
    assert row["injury"]["body_part"] == "knee" and row["injury"]["severity"] == "moderate"
