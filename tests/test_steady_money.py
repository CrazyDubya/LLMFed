"""Money, prestige and rosters that hold steady over years instead of running away."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import ai_roster_service as rosters
from game_service import finance_service, viewership_service as vs
from game_service.world_service import create_world, stage_player
from game_service.world_ticker import STAGING_PRESTIGE, STAGING_SHARE, WorldTicker
from models.game_models import Base, ContractDB, GameFederationDB, GameWrestlerDB, ShowDB, TalentOfferDB, UserDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        yield session
    engine.dispose()


def _quiet(*_a, **_k):
    return None


def _world(db):
    world = create_world(db, "Steady", world_config={"seed": 5})
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    return world, feds


def _roster(db, fed):
    db.flush()
    return db.query(ContractDB).filter_by(federation_id=fed.id, status="active").all()


def test_ppv_buys_follow_the_size_of_the_name():
    def buys(prestige):
        fed = GameFederationDB(id="f", world_id="w", name="F", prestige=prestige, momentum=50)
        show = ShowDB(id="s", world_id="w", federation_id="f", name="S", show_type="ppv")
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with sessionmaker(bind=engine)() as session:
            return vs.ppv_buys_before_noise(session, show, fed, 50.0)

    assert buys(20) < 1_000 < buys(50) < 5_000 < 9_000 < buys(100) < 16_000


def test_short_ai_promotions_sign_whom_they_can_afford(db):
    world, feds = _world(db)
    for fed in feds:
        fed.budget, fed.prestige = 5_000_000.0, 60
    for c in db.query(ContractDB).filter_by(world_id=world.id).all()[::2]:
        c.status = "expired"
    db.flush()
    before = {f.id: len(_roster(db, f)) for f in feds}
    lines = rosters.weekly(db, world, world.current_game_date, _quiet)
    after = {f.id: len(_roster(db, f)) for f in feds}
    assert len(lines) == sum(after.values()) - sum(before.values()) > 0
    assert all(after[f] - before[f] in (0, 1) for f in after)
    assert {after[f.id] for f in feds if before[f.id] < rosters.target(f)} != set(before.values())
    # Nobody signs twice, and a poor promotion signs nobody.
    signed = [c.wrestler_id for c in db.query(ContractDB).filter_by(world_id=world.id, status="active")]
    assert len(signed) == len(set(signed))
    for fed in feds:
        fed.budget = 1_000.0
    assert rosters.weekly(db, world, world.current_game_date, _quiet) == []


def test_it_leaves_a_market_for_players(db):
    world, feds = _world(db)
    db.query(ContractDB).filter_by(world_id=world.id).update({"status": "expired"})
    for fed in feds:
        fed.budget, fed.prestige = 50_000_000.0, 100
    db.add(UserDB(id="u", email="u@example.com", username="u", password_hash="x"))
    db.flush()
    world.max_players = 2
    stage_player(db, "u", world.id, "promoter", federation_name="Mine")
    db.flush()
    free = db.query(GameWrestlerDB).filter_by(world_id=world.id, is_active=True).order_by(
        GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all()
    wanted = free[5]
    db.add(TalentOfferDB(world_id=world.id, federation_id=feds[0].id, wrestler_id=wanted.id, status="pending", offered_date=world.current_game_date))
    for _ in range(80):
        rosters.weekly(db, world, world.current_game_date, _quiet)
    signed = {c.wrestler_id for c in db.query(ContractDB).filter_by(world_id=world.id, status="active")}
    assert wanted.id not in signed and not signed & {w.id for w in free[:rosters.STARS_FOR_PLAYERS]}
    assert len(free) - len(signed) >= rosters.LEAVE_FREE
    mine = db.query(GameFederationDB).filter_by(name="Mine").one()
    assert _roster(db, mine) == []


def test_a_hopeless_ai_promotion_gets_new_owners_and_a_players_does_not(db):
    world, feds = _world(db)
    db.add(UserDB(id="u", email="u@example.com", username="u", password_hash="x"))
    world.max_players = 2
    db.flush()
    stage_player(db, "u", world.id, "promoter", federation_name="Mine")
    mine = db.query(GameFederationDB).filter_by(name="Mine").one()
    mine.budget = feds[0].budget = -900_000.0
    feds[0].prestige = 0
    db.flush()
    heard = []
    rosters.weekly(db, world, world.current_game_date, lambda kind, text, ids, **k: heard.append(text))
    assert feds[0].budget == rosters.FRESH_START and feds[0].prestige == rosters.FRESH_PRESTIGE
    assert any("new owners" in text for text in heard)
    assert mine.budget == -900_000.0


def test_a_broke_promotion_with_nobody_left_gets_new_owners(db):
    world, feds = _world(db)
    empty, staffed = feds[0], feds[1]
    for contract in _roster(db, empty):
        contract.status = "expired"
    empty.budget = staffed.budget = -1_000.0
    db.commit()
    assert len(_roster(db, staffed)) >= rosters.SKELETON

    rosters.weekly(db, world, world.current_game_date, _quiet)

    assert empty.budget == rosters.FRESH_START
    assert staffed.budget == -1_000.0


def test_bigger_shows_cost_more_of_their_gate(db, monkeypatch):
    world, feds = _world(db)
    world.current_game_date = "2026-01-18"
    from game_service import world_ticker
    monkeypatch.setattr(world_ticker.random, "uniform", lambda a, b: 5_000.0)
    for fed, prestige in ((feds[0], 20), (feds[1], 100)):
        fed.prestige = prestige
        db.add(ShowDB(world_id=world.id, federation_id=fed.id, name="S", show_type="weekly", game_date="2026-01-15",
                      is_completed=True, gate_revenue=100_000.0))
    db.flush()
    assert finance_service.week_gates(db, feds[0].id, "2026-01-18") == 100_000.0
    WorldTicker(db, world.id)._economy_tick()
    db.flush()
    from models.game_models import FinanceWeekDB
    ops = [-db.query(FinanceWeekDB).filter_by(federation_id=f.id).one().lines["operations"] for f in feds[:2]]
    assert ops == [pytest.approx(5_000 + 100_000 * (STAGING_SHARE + STAGING_PRESTIGE * share)) for share in (0.04, 1.0)]


def test_money_lifts_a_small_name_and_a_great_one_fades(db):
    world, feds = _world(db)
    world.current_game_date = "2026-01-18"
    small, great = feds[0], feds[1]
    small.prestige, great.prestige = 40, 100
    ticker = WorldTicker(db, world.id)
    random.seed(3)
    for _ in range(60):
        small.budget = great.budget = 9_000_000.0
        ticker._economy_tick()
    assert small.prestige == 60 and great.prestige < 90


@pytest.mark.parametrize("prestige, rating, moves", [(50, 4.1, 1), (100, 4.1, 0), (90, 4.6, 1), (50, 2.5, 0), (100, 2.5, -1)])
def test_a_big_name_is_held_to_more(db, prestige, rating, moves):
    fed = GameFederationDB(id="f", world_id="w", name="F", prestige=prestige)
    show = ShowDB(id="s", world_id="w", federation_id="f", name="S", overall_rating=rating, attendance=950, capacity=1000)
    vs.update_federation_fanbase(db, fed, show)
    assert fed.prestige == max(1, min(100, prestige + moves))
