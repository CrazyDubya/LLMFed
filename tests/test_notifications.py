"""Alerts: the bell inbox, alert settings, the game events that write alerts, and browser push."""

from datetime import datetime, timedelta, timezone
import socket
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import contract_renewal_service as renewals
from game_service import intent_service, league_clock, notification_service
from game_service import promoter_deal_service as deals
from models.core_models import PlayerDB, UserDB, WorldDB
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB
from models.notification_models import NotificationDB, PushSubscriptionDB

TODAY = "2026-04-01"


def _feed():
    return SimpleNamespace(log=lambda *a, **k: None, private_event=lambda *a, **k: None)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="Alerts", current_game_date=TODAY))
    for fid, npc in (("home", False), ("away", False), ("ai", True)):
        session.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                     budget=500_000, prestige=80 if npc else 50))
    session.flush()
    for user, fid in (("u-home", "home"), ("u-away", "away")):
        session.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        session.flush()
        session.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _wrestler(db, wid, fed, *, popularity=60, ends="2027-01-01", npc=True):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=popularity, is_npc=npc))
    db.flush()
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=3000, start_date="2025-05-01", end_date=ends))
    db.flush()


def _alerts(db, user_id, kind=None):
    query = db.query(NotificationDB).filter_by(user_id=user_id)
    if kind:
        query = query.filter_by(kind=kind)
    return query.order_by(NotificationDB.created_at).all()


# ---------------------------------------------------------------------------
# Writing alerts
# ---------------------------------------------------------------------------

def test_an_alert_lands_in_the_inbox_once_per_key(db):
    first = notification_service.notify(db, "u-home", "deal", "Away proposed a loan", key="deal:1")
    again = notification_service.notify(db, "u-home", "deal", "Away proposed a loan", key="deal:1")
    assert first is not None and again is None
    box = notification_service.inbox(db, "u-home")
    assert box["unread"] == 1 and box["items"][0]["title"] == "Away proposed a loan"
    assert notification_service.inbox(db, "u-away")["unread"] == 0


def test_unknown_kinds_are_refused(db):
    with pytest.raises(ValueError):
        notification_service.notify(db, "u-home", "spam", "Hello")
    with pytest.raises(ValueError):
        notification_service.set_prefs(db, "u-home", {"spam": True})


def test_a_kind_switched_off_writes_nothing(db):
    kinds = notification_service.set_prefs(db, "u-home", {"offer": False})
    assert kinds["offer"] is False and kinds["deal"] is True
    assert notification_service.notify(db, "u-home", "offer", "A rival made Ace an offer") is None
    assert notification_service.notify(db, "u-home", "deal", "Away proposed a loan") is not None


def test_mark_read_clears_some_or_all(db):
    a = notification_service.notify(db, "u-home", "deal", "One")
    notification_service.notify(db, "u-home", "deal", "Two")
    notification_service.notify(db, "u-away", "deal", "Theirs")
    assert notification_service.mark_read(db, "u-home", [a.id]) == 1
    assert notification_service.inbox(db, "u-home")["unread"] == 1
    assert notification_service.mark_read(db, "u-home", [a.id]) == 0
    assert notification_service.mark_read(db, "u-home") == 1
    assert notification_service.inbox(db, "u-away")["unread"] == 1


def test_players_hear_about_their_own_side_only(db):
    _wrestler(db, "ace", "ai")
    db.add(UserDB(id="u-ace", username="ace", email="ace@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-ace", world_id="w", player_type="wrestler", wrestler_id="ace"))
    db.flush()
    notification_service.notify_players(db, "w", "deal", "For home and ai", federation_ids=["home", "ai"], key="k")
    notification_service.notify_players(db, "w", "answer", "For ace", wrestler_ids=["ace"], key="k2")
    assert [n.title for n in _alerts(db, "u-home")] == ["For home and ai"]
    assert _alerts(db, "u-away") == []
    assert [n.title for n in _alerts(db, "u-ace")] == ["For ace"]


def test_a_failing_alert_never_breaks_the_game_step(db):
    def boom(*a, **k):
        raise RuntimeError("database hiccup")
    assert notification_service.safely(boom, db) is None


# ---------------------------------------------------------------------------
# Game events that write alerts
# ---------------------------------------------------------------------------

def test_a_proposed_deal_alerts_the_other_promoter(db):
    _wrestler(db, "ace", "away")
    deals.propose_loan(db, db.get(WorldDB, "w"), "home", "away", "ace", 3, fee=5000)
    alert, = _alerts(db, "u-away", "deal")
    assert alert.link == notification_service.TALENT
    assert _alerts(db, "u-home", "deal") == []


def test_a_rival_bid_alerts_the_promoter(db):
    _wrestler(db, "star", "home", popularity=80, ends="2026-05-01")
    for date in (TODAY, "2026-04-20", "2026-04-25"):
        renewals.process_renewals(db, db.get(WorldDB, "w"), date, _feed().log, _feed().private_event)
        db.flush()
    offers = [n for n in _alerts(db, "u-home", "offer") if n.title.startswith("A rival made")]
    assert len(offers) == 1 and "Star" in offers[0].title


def test_a_locker_room_request_alerts_the_booker_once_a_day(db):
    _wrestler(db, "ace", "home")
    _wrestler(db, "bee", "home")
    for wid in ("ace", "bee"):
        intent_service.create_intent(db, "w", wid, "match_request", TODAY, federation_id="home",
                                     source="agent", enforce_caps=False)
    alert, = _alerts(db, "u-home", "request")
    assert alert.link == notification_service.LOCKER_ROOM
    _wrestler(db, "cee", "ai")
    intent_service.create_intent(db, "w", "cee", "match_request", TODAY, federation_id="ai",
                                 source="agent", enforce_caps=False)
    assert _alerts(db, "u-away") == []


def test_the_wrestler_player_hears_the_bookers_answer(db):
    _wrestler(db, "ace", "home", npc=False)
    db.add(UserDB(id="u-ace", username="ace", email="ace@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-ace", world_id="w", player_type="wrestler", wrestler_id="ace"))
    db.flush()
    intent = intent_service.create_intent(db, "w", "ace", "match_request", TODAY, federation_id="home",
                                          source="player", enforce_caps=False)
    intent_service.resolve_intent(db, intent, "deny", "2026-04-02", note="Not this week")
    alert, = _alerts(db, "u-ace", "answer")
    assert alert.link == notification_service.WRESTLER


# ---------------------------------------------------------------------------
# The league clock
# ---------------------------------------------------------------------------

def _clock_on(db, every_hours=24, next_in=timedelta(hours=1)):
    world = db.get(WorldDB, "w")
    world.is_multiplayer = True
    league_clock.configure(world, on=True, every_hours=every_hours)
    now = datetime.now(timezone.utc)
    world.world_config = {**(world.world_config or {}), "league_clock": {
        **world.world_config["league_clock"], "next_at": (now + next_in).isoformat()}}
    db.flush()
    return now


def test_promoters_who_are_not_ready_get_a_reminder_before_the_deadline(db):
    now = _clock_on(db, next_in=timedelta(hours=1))
    assert notification_service.deadline_reminders(db, now) == 2
    assert notification_service.deadline_reminders(db, now) == 0  # once per deadline
    alert, = _alerts(db, "u-home", "deadline")
    assert alert.link == notification_service.WORLD


def test_no_reminder_while_the_deadline_is_far_off_or_the_clock_is_off(db):
    now = _clock_on(db, next_in=timedelta(hours=5))
    assert notification_service.deadline_reminders(db, now) == 0
    world = db.get(WorldDB, "w")
    league_clock.configure(world, on=False)
    db.flush()
    assert notification_service.deadline_reminders(db, now + timedelta(hours=4, minutes=30)) == 0


def test_a_short_clock_reminds_at_half_time(db):
    now = _clock_on(db, every_hours=2, next_in=timedelta(minutes=90))
    assert notification_service.deadline_reminders(db, now) == 0
    assert notification_service.deadline_reminders(db, now + timedelta(minutes=31)) == 2


def test_autopilot_tells_each_promoter_what_it_did(db):
    world = db.get(WorldDB, "w")
    notification_service.autopilot_covered(db, world, {"home": ["Booked Home Weekly", "Granted a match"],
                                                       "ai": ["ignored"]})
    alert, = _alerts(db, "u-home", "autopilot")
    assert "Booked Home Weekly" in alert.body
    assert _alerts(db, "u-away") == []


# ---------------------------------------------------------------------------
# Browser push
# ---------------------------------------------------------------------------

class Sent:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def __call__(self, subscription_info, data, vapid_private_key, vapid_claims, ttl=None):
        self.calls.append((subscription_info["endpoint"], data))
        if self.fail:
            raise self.fail


def _fake_addrinfo(*ips):
    """Build socket.getaddrinfo-compatible tuples for the given IP strings."""
    results = []
    for ip in ips:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sockaddr = (ip, 443, 0, 0) if family == socket.AF_INET6 else (ip, 443)
        results.append((family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr))
    return results


def _mock_dns(monkeypatch, mapping):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host in mapping:
            target = mapping[host]
            if isinstance(target, Exception):
                raise target
            return _fake_addrinfo(*target)
        raise socket.gaierror(f"unmocked host: {host}")

    monkeypatch.setattr(notification_service.socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def push(monkeypatch):
    monkeypatch.setenv("LLMFED_VAPID_PUBLIC_KEY", "pub")
    monkeypatch.setenv("LLMFED_VAPID_PRIVATE_KEY", "priv")
    monkeypatch.delenv("LLMFED_PUSH_ALLOWED_HOST_SUFFIXES", raising=False)
    sender = Sent()
    monkeypatch.setattr(notification_service, "_sender", lambda: sender)
    _mock_dns(monkeypatch, {"push.example": ["93.184.216.34"]})
    return sender


def test_push_sends_new_alerts_once(db, push):
    notification_service.subscribe(db, "u-home", "https://push.example/1", "key", "auth")
    notification_service.notify(db, "u-home", "deal", "Away proposed a loan")
    notification_service.notify(db, "u-away", "deal", "No subscription")
    counts = notification_service.deliver_pending(db)
    assert counts.get("sent") == 1 and counts.get("none") == 1
    assert push.calls[0][0] == "https://push.example/1" and "Away proposed a loan" in push.calls[0][1]
    notification_service.deliver_pending(db)
    assert len(push.calls) == 1


def test_a_gone_subscription_is_removed(db, push):
    push.fail = Exception("gone")
    push.fail.response = SimpleNamespace(status_code=410)
    notification_service.subscribe(db, "u-home", "https://push.example/1", "key", "auth")
    notification_service.notify(db, "u-home", "deal", "Away proposed a loan")
    notification_service.deliver_pending(db)
    assert db.query(PushSubscriptionDB).count() == 0


def test_without_keys_push_is_off_and_alerts_stay_in_the_inbox(db, monkeypatch):
    monkeypatch.delenv("LLMFED_VAPID_PUBLIC_KEY", raising=False)
    notification_service.notify(db, "u-home", "deal", "Away proposed a loan")
    assert notification_service.push_ready() is False
    assert notification_service.deliver_pending(db).get("off") == 1
    assert notification_service.inbox(db, "u-home")["unread"] == 1


def test_subscriptions_must_be_https(db, push):
    with pytest.raises(ValueError):
        notification_service.subscribe(db, "u-home", "http://push.example/1", "key", "auth")


@pytest.mark.parametrize("endpoint", [
    "https://127.0.0.1/internal",
    "https://127.0.0.1:8443/internal-ssrf-canary",
    "https://[::1]/internal",
    "https://localhost/internal",
    "https://169.254.169.254/latest/meta-data/",
    "https://[fe80::1]/internal",
    "https://10.0.0.1/internal",
    "https://172.16.0.1/internal",
    "https://192.168.1.1/internal",
    "https://[fc00::1]/internal",
    "https://[::ffff:127.0.0.1]/internal",
    "https://0.0.0.0/internal",
    "https://224.0.0.1/internal",
    "https://push.example:8443/1",
    "https://push.example:80/1",
    "https://push.example:99999/1",
    "https://user:pass@push.example/1",
    "https://user@push.example/1",
    "https://@push.example/1",
    "https:///no-host",
    "ftp://push.example/1",
    "https://unresolvable.invalid/1",
    "https://mixed.example/1",
])
def test_subscribe_rejects_unsafe_push_endpoints(db, push, monkeypatch, endpoint):
    _mock_dns(monkeypatch, {
        "push.example": ["93.184.216.34"],
        "localhost": ["127.0.0.1", "::1"],
        "unresolvable.invalid": socket.gaierror("Name or service not known"),
        "mixed.example": ["93.184.216.34", "10.0.0.5"],
    })
    with pytest.raises(ValueError):
        notification_service.subscribe(db, "u-home", endpoint, "key", "auth")
    assert db.query(PushSubscriptionDB).count() == 0


def test_subscribe_allows_explicit_port_443(db, push):
    row = notification_service.subscribe(db, "u-home", "https://push.example:443/1", "key", "auth")
    assert row.endpoint == "https://push.example:443/1"


def test_deliver_pending_blocks_stored_unsafe_and_rebound_endpoints(db, push, monkeypatch):
    # Pre-existing unsafe subscription stored directly in the DB
    db.add(PushSubscriptionDB(
        user_id="u-home",
        endpoint="https://127.0.0.1:8443/internal-ssrf-canary",
        p256dh="dummy-p256dh-key",
        auth="dummy-auth-key",
    ))
    db.flush()
    notification_service.notify(db, "u-home", "deal", "Unsafe stored endpoint")
    counts = notification_service.deliver_pending(db)
    assert counts["failed"] == 1 and counts["sent"] == 0
    assert push.calls == []

    # DNS rebinding: resolves to public IP at subscribe time, private IP at delivery time
    notification_service.subscribe(db, "u-away", "https://push.example/rebind", "key", "auth")
    _mock_dns(monkeypatch, {"push.example": ["127.0.0.1"]})
    notification_service.notify(db, "u-away", "deal", "Rebound endpoint")
    counts = notification_service.deliver_pending(db)
    assert counts["failed"] == 1 and counts["sent"] == 0
    assert push.calls == []

    # DNS failure at delivery time also fails cleanly without calling send
    _mock_dns(monkeypatch, {"push.example": socket.gaierror("temporary failure")})
    notification_service.notify(db, "u-away", "offer", "DNS failure")
    counts = notification_service.deliver_pending(db)
    assert counts["failed"] == 1 and counts["sent"] == 0
    assert push.calls == []


def test_optional_push_host_suffix_allowlist(db, push, monkeypatch):
    _mock_dns(monkeypatch, {
        "fcm.googleapis.com": ["142.250.190.74"],
        "updates.push.services.mozilla.com": ["34.117.65.55"],
        "evilfcm.googleapis.com": ["93.184.216.34"],
        "push.example": ["93.184.216.34"],
    })
    monkeypatch.setenv("LLMFED_PUSH_ALLOWED_HOST_SUFFIXES", "default")
    notification_service.subscribe(db, "u-home", "https://fcm.googleapis.com/fcm/send/abc", "key", "auth")
    notification_service.subscribe(db, "u-home", "https://updates.push.services.mozilla.com/wpush/v2/abc", "key", "auth")
    with pytest.raises(ValueError):
        notification_service.subscribe(db, "u-home", "https://push.example/1", "key", "auth")
    with pytest.raises(ValueError):
        notification_service.subscribe(db, "u-home", "https://evilfcm.googleapis.com/1", "key", "auth")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    monkeypatch.setenv("LLMFED_NOTIFY", "off")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as session:
        for uid in ("u-home", "u-away"):
            session.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as session:
            yield session

    who = {"id": "u-home"}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        engine.dispose()


def test_inbox_and_mark_read_routes(api):
    as_user, sessions = api
    with sessions.begin() as session:
        notification_service.notify(session, "u-home", "deal", "One")
        notification_service.notify(session, "u-home", "offer", "Two")
    box = as_user("u-home").get("/game/notifications").json()
    assert box["unread"] == 2 and {i["title"] for i in box["items"]} == {"One", "Two"}
    assert as_user("u-away").get("/game/notifications").json()["unread"] == 0
    first = box["items"][0]["id"]
    assert as_user("u-away").post("/game/notifications/read", json={"ids": [first]}).json()["marked"] == 0
    assert as_user("u-home").post("/game/notifications/read", json={"ids": [first]}).json()["marked"] == 1
    assert as_user("u-home").post("/game/notifications/read", json={}).json()["marked"] == 1
    assert as_user("u-home").get("/game/notifications").json()["unread"] == 0


def test_prefs_routes(api):
    as_user, _ = api
    prefs = as_user("u-home").get("/game/notifications/prefs").json()
    assert all(prefs["kinds"].values()) and set(prefs["kinds"]) == set(prefs["descriptions"])
    changed = as_user("u-home").put("/game/notifications/prefs", json={"kinds": {"request": False}}).json()
    assert changed["kinds"]["request"] is False
    assert as_user("u-home").put("/game/notifications/prefs", json={"kinds": {"spam": True}}).status_code == 400


def test_push_routes(api, monkeypatch):
    as_user, _ = api
    monkeypatch.delenv("LLMFED_VAPID_PUBLIC_KEY", raising=False)
    assert as_user("u-home").get("/game/notifications/push-key").json() == {
        "enabled": False, "public_key": None, "subscriptions": 0}
    sub = {"endpoint": "https://push.example/1", "p256dh": "key", "auth": "auth"}
    assert as_user("u-home").post("/game/notifications/push-subscriptions", json=sub).status_code == 409

    monkeypatch.setenv("LLMFED_VAPID_PUBLIC_KEY", "pub")
    monkeypatch.setenv("LLMFED_VAPID_PRIVATE_KEY", "priv")
    monkeypatch.delenv("LLMFED_PUSH_ALLOWED_HOST_SUFFIXES", raising=False)
    sender = Sent()
    monkeypatch.setattr(notification_service, "_sender", lambda: sender)
    _mock_dns(monkeypatch, {
        "push.example": ["93.184.216.34"],
        "localhost": ["127.0.0.1"],
    })
    added = as_user("u-home").post("/game/notifications/push-subscriptions", json=sub).json()
    assert added == {"enabled": True, "public_key": "pub", "subscriptions": 1}
    bad = as_user("u-home").post("/game/notifications/push-subscriptions",
                                 json={**sub, "endpoint": "http://push.example/2"})
    assert bad.status_code == 400
    for unsafe_endpoint in (
        "https://127.0.0.1:8443/internal-ssrf-canary",
        "https://[::1]/internal",
        "https://localhost/internal",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/internal",
        "https://push.example:8443/1",
        "https://user:pass@push.example/1",
    ):
        resp = as_user("u-home").post(
            "/game/notifications/push-subscriptions",
            json={"endpoint": unsafe_endpoint, "p256dh": "dummy-p256dh-key", "auth": "dummy-auth-key"},
        )
        assert resp.status_code == 400, f"expected 400 for {unsafe_endpoint}"
    assert sender.calls == []
    gone = as_user("u-home").request("DELETE", "/game/notifications/push-subscriptions",
                                     json={"endpoint": sub["endpoint"]}).json()
    assert gone["subscriptions"] == 0


def test_snapshots_leave_alerts_out():
    from game_service.snapshot_service import _model_classes_by_table

    tables = _model_classes_by_table()
    assert not {"notifications", "push_subscriptions", "notification_prefs"} & set(tables)
