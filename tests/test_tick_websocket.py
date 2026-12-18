"""WebSocket frame contracts for manual and scheduled world ticks."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from api_gateway import websocket_hub
from api_gateway.routes import world_routes
from api_gateway.security import TokenData
from game_service.auto_scheduler import AutoScheduler

WORLD_ID = "tick-world"
FINAL_DATE = "2026-01-06"
FINAL_TICK = 5


@pytest.fixture
def broadcast(monkeypatch):
    broadcaster = AsyncMock()
    monkeypatch.setattr(websocket_hub.manager, "broadcast_to_world", broadcaster)

    async def send_each(world_id, build):
        await broadcaster(world_id, build("promoter", False))

    monkeypatch.setattr(websocket_hub.manager, "send_each", send_each)
    return broadcaster


def tick_result(*days):
    return {
        "world_id": WORLD_ID,
        "new_game_date": FINAL_DATE,
        "new_tick": FINAL_TICK,
        "days_advanced": len(days),
        "day_results": [{"events": events} for events in days],
    }


async def manual_tick(monkeypatch, result, *, advance=None):
    world = SimpleNamespace(current_game_date=FINAL_DATE, current_tick=FINAL_TICK, is_multiplayer=False)
    db = Mock()
    db.scalar = AsyncMock(return_value=0)
    db.commit = AsyncMock()
    ticker = Mock()
    ticker.return_value.tick = AsyncMock(return_value=result, side_effect=advance)
    monkeypatch.setattr(world_routes, "get_player_for_user", AsyncMock())
    monkeypatch.setattr(world_routes, "get_world", AsyncMock(return_value=world))
    monkeypatch.setattr(world_routes.away_digest_service, "mark_seen_for", AsyncMock())
    monkeypatch.setattr(world_routes, "WorldTicker", ticker)
    return await world_routes.api_advance_world(
        WORLD_ID, result["days_advanced"], TokenData(user_id="promoter"), db,
    )


@pytest.mark.asyncio
async def test_manual_tick_runs_blocking_database_work_off_event_loop(monkeypatch, broadcast):
    import asyncio
    result = tick_result([])
    concurrent_ran = False

    async def concurrent_task():
        nonlocal concurrent_ran
        concurrent_ran = True

    async def advance(days):
        await asyncio.sleep(0)
        return result

    task = asyncio.create_task(concurrent_task())
    response = await manual_tick(monkeypatch, result, advance=advance)
    await task
    assert concurrent_ran
    assert response.current_tick == FINAL_TICK


def frames(broadcast):
    assert all(call.args[0] == WORLD_ID for call in broadcast.await_args_list)
    return [call.args[1] for call in broadcast.await_args_list]


@pytest.mark.asyncio
async def test_manual_and_scheduled_ticks_publish_the_same_frames(monkeypatch, broadcast):
    publisher = AsyncMock(wraps=websocket_hub.publish_tick)
    monkeypatch.setattr(websocket_hub, "publish_tick", publisher)
    events = ["Show completed: Saturday Night", "Contract signed"]
    result = tick_result(events)
    await manual_tick(monkeypatch, result)
    manual_frames = frames(broadcast)
    assert manual_frames == [
        {"type": "tick", "world_id": WORLD_ID, "game_date": FINAL_DATE,
         "tick": FINAL_TICK, "events": events, "auto": False},
        {"type": "show_completed", "world_id": WORLD_ID, "description": events[0]},
    ]

    broadcast.reset_mock()
    scheduler = AutoScheduler()
    monkeypatch.setattr(scheduler, "_tick_worlds", AsyncMock(return_value={WORLD_ID: result}))
    await scheduler._tick_all_worlds()
    assert frames(broadcast) == [dict(manual_frames[0], auto=True), manual_frames[1]]
    assert publisher.await_args_list == [call(WORLD_ID, result, auto=False), call(WORLD_ID, result, auto=True)]


@pytest.mark.asyncio
async def test_multi_day_manual_tick_publishes_completions_in_day_order(monkeypatch, broadcast):
    first = "SHOW COMPLETED: Friday Night"
    second = "Show completed: Saturday Night"
    final_events = ["Show canceled: Empty Card", second, "Completed wrestler recovery"]
    response = await manual_tick(monkeypatch, tick_result([first, "Contract signed"], final_events))

    assert frames(broadcast) == [
        {"type": "tick", "world_id": WORLD_ID, "game_date": FINAL_DATE,
         "tick": FINAL_TICK, "events": final_events, "auto": False},
        {"type": "show_completed", "world_id": WORLD_ID, "description": first},
        {"type": "show_completed", "world_id": WORLD_ID, "description": second},
    ]
    assert response.events_today == final_events
