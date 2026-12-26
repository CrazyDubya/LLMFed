"""Starter rosters: every promoter in a shared world begins with eight evenly matched wrestlers."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import seat_roster_service as seats
from game_service.show_service import create_show
from game_service.world_service import create_player, create_world, get_free_agents, get_roster
from game_service.world_ticker import WorldTicker
from models.core_models import UserDB
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB

PLAYERS = ("a", "b", "c", "d", "e")


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        session.add_all([UserDB(id=u, username=u, email=f"{u}@example.test", password_hash="x") for u in PLAYERS])
        session.commit()
        yield session
    engine.dispose()


def _world(db, on=True, shared=True, seed=7):
    config = {"seed": seed, **({"starter_rosters": True} if on else {})}
    return create_world(db, "Five Seats", is_multiplayer=shared, max_players=5 if shared else 1, world_config=config,
                        host_user_id="a")


def _join(db, world, who):
    return create_player(db, who, world.id, "promoter", federation_name=f"{who.upper()} Wrestling").federation_id


def test_five_promoters_start_level(db):
    world = _world(db)
    before = len(get_free_agents(db, world.id))
    rosters = [get_roster(db, _join(db, world, who)) for who in PLAYERS]
    ladder = sorted(pop for _, pop in seats.LADDER)
    for roster in rosters:
        assert sorted(w.popularity for w in roster) == ladder
        assert sum(w.gender == "female" for w in roster) == 3
        assert all(18 <= w.age <= seats.MAX_AGE for w in roster)
    names = [w.name for roster in rosters for w in roster]
    assert len(set(names)) == len(names) == 40
    assert len(get_free_agents(db, world.id)) == before + 5 * seats.FREE_AGENTS_PER_SEAT


def test_deals_fit_the_league_and_dont_end_together(db):
    world = _world(db)
    fed = _join(db, world, "a")
    contracts = db.query(ContractDB).filter_by(federation_id=fed, status="active").all()
    assert sum(c.salary_weekly for c in contracts) == sum(p for _, p in seats.LADDER) * seats.SALARY_PER_POINT
    assert len({c.end_date for c in contracts}) > 3


def test_a_seat_is_dealt_from_the_seed(db):
    first, second = _world(db), _world(db)
    a = [w.name for w in get_roster(db, _join(db, first, "a"))]
    b = [w.name for w in get_roster(db, _join(db, second, "a"))]
    assert sorted(a) == sorted(b)


@pytest.mark.parametrize("on,shared", [(False, True), (True, False)])
def test_only_a_shared_world_that_asked(db, on, shared):
    world = _world(db, on=on, shared=shared)
    assert seats.enabled(world) is False
    assert get_roster(db, _join(db, world, "a")) == []


def test_someone_joining_later_gets_the_same_start(db):
    world = _world(db)
    _join(db, world, "a")
    WorldTicker(db, world.id).tick(10)
    db.commit()
    assert len(get_roster(db, _join(db, world, "b"))) == len(seats.LADDER)


def test_a_first_show_can_run(db):
    from game_service import card_draft_service

    world = _world(db)
    fed = _join(db, world, "a")
    show = create_show(db, world.id, fed, "Opening Night", game_date="2026-01-03")
    db.commit()
    proposal = card_draft_service.draft(db, show)
    assert len(proposal["segments"]) >= 3
    assert db.get(GameFederationDB, fed).budget == 50000.0
