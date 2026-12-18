"""Salary calculator: weights, morale discounts, noise, bounds and the budget cap."""

from sqlalchemy.ext.asyncio import create_async_engine
import random

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import salary_calculator as sc
from game_service.world_service import create_world
from models.game_models import Base, GameFederationDB, GameWrestlerDB, WrestlerStatsDB


def salary(**kw):
    return sc.calculate_salary(**{"popularity": 50, "noise": False, **kw})


def test_a_middling_wrestler_lands_in_the_middle_of_the_range():
    # base = 50*.4 + 50*.2 + 50*.2 + 50*.1 = 45 -> 500 + .45 * 24,500
    assert salary() == int(500 + 0.45 * 24_500)


@pytest.mark.parametrize("field,low,high", [
    ("popularity", 20, 80), ("charisma", 20, 80), ("avg_ring_skill", 20.0, 80.0), ("win_rate", 0.2, 0.8),
    ("experience_weeks", 0, 260),
])
def test_each_factor_pays_more_as_it_rises(field, low, high):
    assert salary(**{field: high}) > salary(**{field: low})


def test_popularity_counts_twice_as_much_as_charisma():
    assert salary(popularity=60) - salary() == pytest.approx(2 * (salary(charisma=60) - salary()), abs=2)


def test_experience_stops_counting_after_ten_years():
    assert salary(experience_weeks=52 * 10) == salary(experience_weeks=52 * 30)


def test_unhappy_wrestlers_take_less():
    full = salary(morale=50)
    assert abs(salary(morale=49) - full * 0.9) <= 1
    assert abs(salary(morale=29) - full * 0.8) <= 1
    assert salary(morale=90) == full


def test_salaries_stay_inside_the_bounds():
    assert sc.calculate_salary(0, 0, 0, 0.0, 0, morale=0, noise=False) == sc.MIN_SALARY
    assert sc.calculate_salary(100, 100, 100.0, 1.0, 52 * 20, morale=100, noise=False) <= sc.MAX_SALARY


def test_noise_moves_the_salary_by_at_most_eight_percent():
    plain = salary()
    random.seed(4)
    for _ in range(200):
        noisy = sc.calculate_salary(50)
        assert plain * 0.92 - 1 <= noisy <= plain * 1.08 + 1


def test_no_contract_is_more_than_five_percent_of_the_budget():
    assert salary(popularity=90, federation_budget=100_000) == 5_000
    # A tiny budget can't push a contract under the minimum.
    assert salary(popularity=90, federation_budget=1_000) == sc.MIN_SALARY
    # No budget, or an empty one, means no cap.
    assert salary(popularity=90, federation_budget=0) == salary(popularity=90)
    assert salary(popularity=90, federation_budget=None) == salary(popularity=90)


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def test_from_db_reads_stats_streak_and_budget(db, monkeypatch):
    monkeypatch.setattr(random, "uniform", lambda a, b: 1.0)
    world = await create_world(db, "Pay", world_config={"seed": 3})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
    wrestler = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))).first()
    wrestler.popularity, wrestler.morale, wrestler.win_streak = 70, 60, 4
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id))).first()
    stats.power, stats.speed, stats.technical, stats.psychology, stats.charisma = 80, 60, 70, 90, 65
    fed.budget = 10_000_000
    await db.flush()
    expected = sc.calculate_salary(70, 65, 75.0, 0.7, 0, 60, federation_budget=10_000_000)
    assert await sc.calculate_salary_from_db(db, wrestler.id, fed.id) == expected

    fed.budget = 50_000
    assert await sc.calculate_salary_from_db(db, wrestler.id, fed.id) == 2_500


async def test_from_db_takes_zero_morale_and_popularity_at_face_value(db, monkeypatch):
    monkeypatch.setattr(random, "uniform", lambda a, b: 1.0)
    world = await create_world(db, "Pay", world_config={"seed": 3})
    wrestler = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))).first()
    wrestler.morale = 50
    wrestler.popularity = 40
    await db.flush()
    content = await sc.calculate_salary_from_db(db, wrestler.id)
    wrestler.morale = 0
    assert await sc.calculate_salary_from_db(db, wrestler.id) < content
    wrestler.morale, wrestler.popularity = 50, 0
    assert await sc.calculate_salary_from_db(db, wrestler.id) < content


async def test_from_db_with_an_unknown_wrestler_offers_the_minimum(db):
    assert await sc.calculate_salary_from_db(db, "nobody") == sc.MIN_SALARY
