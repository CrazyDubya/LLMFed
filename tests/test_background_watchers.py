"""The two background steps that run inside the API: the league clock and alerts."""

import asyncio
import pytest

from game_service import league_clock_watcher as clock
from game_service import notification_watcher as alerts

WATCHERS = [(clock, "LLMFED_LEAGUE_CLOCK", "LLMFED_LEAGUE_CLOCK_POLL"), (alerts, "LLMFED_NOTIFY", "LLMFED_NOTIFY_POLL")]


@pytest.mark.parametrize("module,switch,_poll", WATCHERS)
@pytest.mark.parametrize("value,on", [(None, True), ("on", True), ("OFF", False), ("0", False),
                                      ("false", False), ("no", False), ("yes", True)])
def test_switch(monkeypatch, module, switch, _poll, value, on):
    if value is None:
        monkeypatch.delenv(switch, raising=False)
    else:
        monkeypatch.setenv(switch, value)
    assert module.enabled() is on


@pytest.mark.parametrize("module,_switch,poll", WATCHERS)
@pytest.mark.parametrize("value,seconds", [(None, 60.0), ("30", 30.0), ("2", 10.0), ("soon", 60.0)])
def test_poll_interval_has_a_floor_and_a_default(monkeypatch, module, _switch, poll, value, seconds):
    if value is None:
        monkeypatch.delenv(poll, raising=False)
    else:
        monkeypatch.setenv(poll, value)
    assert module._poll_seconds() == seconds


def _fast(monkeypatch, module):
    """Make the loop's sleep return at once, a few times, then stop the loop."""
    calls = {"n": 0}
    real_sleep = asyncio.sleep

    async def sleep(_seconds):
        calls["n"] += 1
        if calls["n"] > 3:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(module.asyncio, "sleep", sleep)
    return calls


def test_clock_loop_publishes_each_world_that_moved_and_survives_a_failure(monkeypatch):
    published = []
    results = iter([RuntimeError("database away"), {"w1": {"day_results": []}}, {}])

    async def check_once():
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    async def publish_tick(world_id, result, *, auto):
        published.append((world_id, auto))

    monkeypatch.setattr(clock, "_check_once", check_once)
    from api_gateway import websocket_hub
    monkeypatch.setattr(websocket_hub, "publish_tick", publish_tick)
    _fast(monkeypatch, clock)
    asyncio.run(clock._loop())
    assert published == [("w1", True)]


def test_alert_loop_keeps_going_after_a_failure(monkeypatch):
    runs = []

    async def run_once():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("push service down")
        return {"reminders": 0}

    monkeypatch.setattr(alerts, "run_once", run_once)
    _fast(monkeypatch, alerts)
    asyncio.run(alerts._loop())
    assert len(runs) == 3


async def test_alert_step_writes_reminders_then_sends_push(monkeypatch):
    import agent_service.database as database
    from game_service import notification_service

    order = []

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def commit(self):
            order.append("commit")

    async def fake_reminders(db):
        order.append("remind")
        return 2

    async def fake_deliver(db):
        order.append("push")
        return {"sent": 1, "none": 0, "off": 0, "failed": 0}

    monkeypatch.setattr(database, "AsyncSessionLocal", Session)
    monkeypatch.setattr(notification_service, "deadline_reminders", fake_reminders)
    monkeypatch.setattr(notification_service, "deliver_pending", fake_deliver)
    assert await alerts.run_once() == {"reminders": 2, "sent": 1, "none": 0, "off": 0, "failed": 0}
    assert order == ["remind", "commit", "push", "commit"]


async def test_clock_check_runs_due_worlds_in_its_own_session(monkeypatch):
    import agent_service.database as database
    from game_service import league_clock

    class Session:
        async def __aenter__(self):
            return "db"

        async def __aexit__(self, *exc):
            return False

    async def fake_run_due(db):
        return {"seen": db}

    monkeypatch.setattr(database, "AsyncSessionLocal", Session)
    monkeypatch.setattr(league_clock, "run_due", fake_run_due)
    assert await clock._check_once() == {"seen": "db"}


@pytest.mark.parametrize("module,switch,_poll", WATCHERS)
def test_start_runs_one_task_and_stop_ends_it(monkeypatch, module, switch, _poll):
    monkeypatch.setenv(switch, "on")
    started = []

    async def loop():
        started.append(1)
        await asyncio.Event().wait()

    monkeypatch.setattr(module, "_loop", loop)

    async def scenario():
        module.start()
        module.start()  # a second start while running does nothing
        await asyncio.sleep(0)
        assert module._task is not None and not module._task.done()
        await module.stop()
        assert module._task is None
        await module.stop()  # stopping twice is fine

    asyncio.run(scenario())
    assert started == [1]


@pytest.mark.parametrize("module,switch,_poll", WATCHERS)
def test_start_does_nothing_when_switched_off(monkeypatch, module, switch, _poll):
    monkeypatch.setenv(switch, "off")

    async def scenario():
        module.start()
        assert module._task is None

    asyncio.run(scenario())
