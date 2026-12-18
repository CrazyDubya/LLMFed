"""League clock settings and the background run, without the API."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service import league_clock
from models.core_models import WorldDB
from models.db_models import Base

NOW = datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc)


def _world(config=None, shared=True, **extra):
    return WorldDB(id=extra.pop("id", "w"), name="League", current_game_date="2026-03-02",
                   is_multiplayer=shared, world_config=config or {}, **extra)


@pytest.mark.parametrize("value,expected", [
    (None, None), (12, None), ("not a time", None),
    ("2026-03-02T12:00:00", NOW), ("2026-03-02T12:00:00+00:00", NOW),
])
def test_deadline_parsing(value, expected):
    assert league_clock._parse(value) == expected


def test_bad_stored_settings_fall_back_to_defaults():
    world = _world({league_clock.KEY: {"on": True, "every_hours": 999, "days": "seven", "next_at": "soon"}})
    current = league_clock.settings(world)
    assert current == {"on": True, "every_hours": league_clock.DEFAULT_EVERY_HOURS,
                       "days": league_clock.DEFAULT_DAYS, "next_at": None}
    assert league_clock.settings(_world({league_clock.KEY: "garbage"}))["on"] is False


def test_a_solo_world_never_runs_the_clock():
    world = _world({league_clock.KEY: {"on": True}}, shared=False)
    assert league_clock.is_on(world) is False
    assert league_clock.due(world, NOW) is False
    with pytest.raises(ValueError, match="shared worlds"):
        league_clock.configure(world, on=True)


@pytest.mark.parametrize("kw,message", [
    ({"every_hours": 0}, "every_hours"), ({"every_hours": 169}, "every_hours"),
    ({"days": 0}, "days"), ({"days": 31}, "days"),
])
def test_configure_refuses_out_of_range_values(kw, message):
    with pytest.raises(ValueError, match=message):
        league_clock.configure(_world(), on=True, **kw)


def test_configure_sets_the_next_deadline_from_now_and_off_clears_it():
    world = _world()
    on = league_clock.configure(world, on=True, every_hours=6, days=3, now=NOW)
    assert on["next_at"] == (NOW + timedelta(hours=6)).isoformat()
    assert not league_clock.due(world, NOW + timedelta(hours=5, minutes=59))
    assert league_clock.due(world, NOW + timedelta(hours=6))
    off = league_clock.configure(world, on=False, now=NOW)
    assert off["on"] is False and off["next_at"] is None
    assert league_clock.due(world, NOW + timedelta(days=30)) is False


def test_on_with_no_deadline_on_record_is_due_at_once():
    assert league_clock.due(_world({league_clock.KEY: {"on": True}}), NOW)


async def test_one_failing_world_does_not_stop_the_others(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    db = async_sessionmaker(bind=engine, expire_on_commit=False)()
    due_config = {league_clock.KEY: {"on": True, "next_at": (NOW - timedelta(hours=1)).isoformat()}}
    db.add_all([_world(due_config, id="bad"), _world(due_config, id="good"),
                _world({league_clock.KEY: {"on": True, "next_at": (NOW + timedelta(hours=1)).isoformat()}},
                       id="later"),
                _world(due_config, id="solo", shared=False)])
    await db.commit()
    ran = []

    async def run_locked(_db, world, now=None):
        ran.append(world.id)
        if world.id == "bad":
            raise RuntimeError("tick failed")
        return {"day_results": []} if world.id == "good" else None

    monkeypatch.setattr(league_clock, "run_locked", run_locked)
    assert await league_clock.run_due(db, NOW) == {"good": {"day_results": []}}
    assert sorted(ran) == ["bad", "good"]
    await db.close()
    await engine.dispose()


async def test_a_world_busy_with_a_background_advance_waits(monkeypatch):
    from game_service import advance_jobs

    world = _world({league_clock.KEY: {"on": True}})

    class FakeDb:
        def refresh(self, _world):
            pass

    monkeypatch.setattr(advance_jobs, "is_busy", lambda world_id: True)
    monkeypatch.setattr(league_clock, "run_deadline", lambda *a, **k: pytest.fail("should wait"))
    assert await league_clock.run_locked(FakeDb(), world, NOW) is None
