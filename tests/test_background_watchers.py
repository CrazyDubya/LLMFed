"""The two background steps that run inside the API: the league clock and alerts."""

import asyncio
import pytest

from game_service import auto_scheduler
from game_service import background_worker
from game_service import chat_channel_service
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


def _fast(monkeypatch, *, max_sleeps: int = 3):
    """Make the shared worker's sleep return at once, a few times, then stop the loop."""
    calls = {"n": 0, "intervals": []}
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        calls["n"] += 1
        calls["intervals"].append(seconds)
        if calls["n"] > max_sleeps:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(background_worker.asyncio, "sleep", sleep)
    return calls


def test_clock_loop_publishes_each_world_that_moved_and_survives_a_failure(monkeypatch):
    published = []
    results = iter([RuntimeError("database away"), {"w1": {"day_results": []}}, {}])

    def check_once():
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    async def publish_tick(world_id, result, *, auto):
        published.append((world_id, auto))

    monkeypatch.setattr(clock, "_check_once", check_once)
    from api_gateway import websocket_hub
    monkeypatch.setattr(websocket_hub, "publish_tick", publish_tick)
    _fast(monkeypatch)
    asyncio.run(clock.worker.run_loop())
    assert published == [("w1", True)]


def test_alert_loop_keeps_going_after_a_failure(monkeypatch):
    runs = []

    def run_once():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("push service down")
        return {"reminders": 0}

    monkeypatch.setattr(alerts, "run_once", run_once)
    _fast(monkeypatch)
    asyncio.run(alerts.worker.run_loop())
    assert len(runs) == 3


def test_alert_step_writes_reminders_then_sends_push(monkeypatch):
    import agent_service.database as database
    from game_service import notification_service

    order = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def commit(self):
            order.append("commit")

    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(notification_service, "deadline_reminders", lambda db: order.append("remind") or 2)
    monkeypatch.setattr(notification_service, "deliver_pending",
                        lambda db: order.append("push") or {"sent": 1, "none": 0, "off": 0, "failed": 0})
    monkeypatch.setattr(chat_channel_service, "deliver_pending", lambda db: order.append("chat") or 1)
    assert alerts.run_once() == {"reminders": 2, "sent": 1, "none": 0, "off": 0, "failed": 0, "chats": 1}
    assert order == ["remind", "commit", "push", "commit", "chat", "commit"]


def test_clock_check_runs_due_worlds_in_its_own_session(monkeypatch):
    import agent_service.database as database
    from game_service import league_clock

    class Session:
        def __enter__(self):
            return "db"

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(league_clock, "run_due", lambda db: {"seen": db})
    assert clock._check_once() == {"seen": "db"}


@pytest.mark.parametrize("module,switch,_poll", WATCHERS)
def test_start_runs_one_task_and_stop_ends_it(monkeypatch, module, switch, _poll):
    monkeypatch.setenv(switch, "on")
    started = []

    async def loop():
        started.append(1)
        await asyncio.Event().wait()

    monkeypatch.setattr(module.worker, "run_loop", loop)

    async def scenario():
        module.start()
        module.start()  # a second start while running does nothing
        await asyncio.sleep(0)
        assert module.worker.is_running
        assert module.worker._task is not None and not module.worker._task.done()
        await module.stop()
        assert not module.worker.is_running
        assert module.worker._task is None
        await module.stop()  # stopping twice is fine

    asyncio.run(scenario())
    assert started == [1]


@pytest.mark.parametrize("module,switch,_poll", WATCHERS)
def test_start_does_nothing_when_switched_off(monkeypatch, module, switch, _poll):
    monkeypatch.setenv(switch, "off")

    async def scenario():
        module.start()
        assert not module.worker.is_running
        assert module.worker._task is None

    asyncio.run(scenario())


def test_startup_registry_starts_and_stops_registered_workers(monkeypatch):
    registry = background_worker.WorkerRegistry()
    events = []

    async def make_step():
        events.append("step")

    w1 = registry.register(background_worker.PollingWorker("w1", make_step, interval=10.0))
    w2 = registry.register(background_worker.PollingWorker("w2", make_step, interval=10.0, enabled_check=lambda: False))
    registry.register(w1)  # idempotent registration
    assert registry.workers == (w1, w2)

    async def scenario():
        registry.start_all()
        await asyncio.sleep(0)
        assert w1.is_running
        assert not w2.is_running
        await registry.stop_all()
        assert not w1.is_running
        assert not w2.is_running

    asyncio.run(scenario())
    assert clock.worker in background_worker.startup_workers.workers
    assert alerts.worker in background_worker.startup_workers.workers


def test_auto_scheduler_runs_first_tick_before_sleeping_and_records_errors(monkeypatch):
    scheduler = auto_scheduler.AutoScheduler()
    order = []
    ticks = {"n": 0}

    async def tick_all():
        ticks["n"] += 1
        order.append("tick")
        if ticks["n"] == 2:
            raise RuntimeError("boom")

    real_sleep = asyncio.sleep
    sleeps = {"n": 0}

    async def sleep(seconds):
        order.append(f"sleep:{seconds}")
        sleeps["n"] += 1
        if sleeps["n"] >= 2:
            raise asyncio.CancelledError
        await real_sleep(0)

    monkeypatch.setattr(scheduler, "_tick_all_worlds", tick_all)
    monkeypatch.setattr(background_worker.asyncio, "sleep", sleep)
    scheduler.set_interval(2.0)  # clamped to 10.0s floor
    assert scheduler.status()["interval_seconds"] == 10.0

    asyncio.run(scheduler._worker.run_loop())
    assert order == ["tick", "sleep:10.0", "tick", "sleep:10.0"]
    status = scheduler.status()
    assert status["ticks_completed"] == 1
    assert status["last_tick_at"] is not None
    assert len(status["recent_errors"]) == 1
    assert "boom" in status["recent_errors"][0]
