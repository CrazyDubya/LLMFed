"""A world's group chat: only its host connects one, only what everyone can see goes out, and the address stays secret.

No test here reaches a real chat service: every message goes to a list.
"""

from datetime import datetime, timedelta, timezone

import pytest

from game_service import chat_channel_service as chat
from game_service import league_clock, snapshot_service
from models.game_models import ChatChannelDB, UserDB

DISCORD = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 60
SLACK = "https://hooks.slack.com/services/T0000000/B0000000/" + "b" * 24


@pytest.fixture
def room(small, monkeypatch):
    small.add(UserDB(id="host", username="host", email="host@example.test", password_hash="x"))
    small.world.host_user_id = "host"
    small.fed("war", name="WAR")
    small.wrestler("vic", fed="war")
    small.out, small.status = [], 204
    monkeypatch.setattr(chat, "_post", lambda url, payload: small.out.append((url, payload)) or small.status)
    small.connect = lambda url=DISCORD, kinds=chat.KINDS: chat.connect(small.db, small.world, "host", url, list(kinds))
    small.deliver = lambda **kw: chat.deliver_pending(small.db, **kw)
    return small


def _night(small, sid="tv", rating=3.4):
    return small.show(sid, "war", is_completed=True, overall_rating=rating, attendance=4200)


@pytest.mark.parametrize("url", [
    "http://discord.com/api/webhooks/123456789012345678/" + "a" * 60, "https://discord.com.evil.test/api/webhooks/123456/" + "a" * 60,
    "https://evil.test/?u=https://discord.com/api/webhooks/123456/" + "a" * 60, "https://discord.com/api/webhooks/../../x", "http://127.0.0.1/",
    "https://user@hooks.slack.com/services/T0000000/B0000000/" + "b" * 24, DISCORD + "?wait=true", DISCORD + "\n"])
def test_only_a_discord_or_slack_address(room, url):
    with pytest.raises(ValueError, match="Discord or Slack"):
        chat.service_of(url)


def test_only_the_host(room):
    with pytest.raises(PermissionError):
        chat.connect(room.db, room.world, "someone", DISCORD, ["results"])
    room.connect(SLACK)
    seen = chat.view(room.db, room.world, "someone")
    assert seen == {"host": False, "connected": True, "service": "Slack", "kinds": ["deadlines", "results", "titles"], "stopped": None}


def test_news_goes_out_once(room):
    _night(room, "old")
    room.connect()
    assert room.deliver() == 0 and room.out == []  # what happened before isn't news
    _night(room)
    room.title("belt", "war", holder="vic", since="2026-03-02")
    assert room.deliver() == 1
    url, payload = room.out[0]
    assert url == DISCORD and payload["allowed_mentions"] == {"parse": []}
    assert payload["content"] == "Small, 2026-03-02\nTv (WAR): 3.4 stars, 4,200 fans\nNew champion: Vic won the Belt"
    assert room.deliver() == 0 and len(room.out) == 1


def test_only_what_the_host_picked(room):
    room.connect(kinds=["titles"])
    _night(room)
    assert room.deliver() == 0
    chat.connect(room.db, room.world, "host", None, ["results"])
    assert room.deliver() == 0  # already passed over
    _night(room, "next")
    assert room.deliver() == 1


def test_slack_text_cant_ping_or_link(room):
    room.connect(SLACK)
    _night(room, "<!channel> & co")
    room.deliver()
    assert "&lt;!channel&gt; &amp; Co" in room.out[0][1]["text"].replace("Channel", "channel")


def test_a_failure_is_tried_again_and_then_it_stops(room):
    room.connect()
    _night(room)
    room.status = 500
    for _ in range(chat.FAILURES + 3):
        room.deliver()
    assert len(room.out) == chat.FAILURES
    assert "couldn't be reached 5 times" in chat.view(room.db, room.world, "host")["stopped"]
    room.status = 204
    room.connect()
    assert room.deliver() == 1


def test_a_dead_address_stops_at_once(room):
    room.connect()
    room.status = 404
    assert not chat.try_it(room.db, room.world, "host")
    assert "doesn't work any more" in room.db.get(ChatChannelDB, "w").stopped


def test_a_deadline_once(room, monkeypatch):
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    clock = {"on": True, "next_at": (now + timedelta(minutes=90)).isoformat(), "every_hours": 24, "days": 7}
    monkeypatch.setattr(league_clock, "settings", lambda _w: clock)
    room.connect()
    assert room.deliver(now=now - timedelta(hours=5)) == 0
    assert room.deliver(now=now) == 1 and "moves 7 days in 1 hour" in room.out[0][1]["content"]
    assert room.deliver(now=now) == 0


def test_a_long_absence_is_one_short_message(room):
    room.connect()
    for n in range(40):
        _night(room, f"s{n:02d}")
    room.deliver()
    text = room.out[0][1]["content"]
    assert len(text) < 2000 and text.endswith("and 25 more")
    assert room.deliver() == 0


def test_the_address_stays_out_of_checkpoints_and_replies(small_api, monkeypatch):
    monkeypatch.setattr(chat, "_post", lambda url, payload: 204)
    assert "chat_channels" not in snapshot_service._model_classes_by_table()
    small = small_api.small
    small.fed("war", is_npc=False)
    small.fed("rival", is_npc=False)
    small_api.player("host", fed="war")
    small_api.player("guest", fed="rival")
    small.world.host_user_id = "host"
    small.db.commit()
    small_api.as_user("guest")
    small_api.put("/worlds/w/chat-channel", {"url": DISCORD, "kinds": ["results"]}, status=403)
    small_api.as_user("host")
    small_api.put("/worlds/w/chat-channel", {"url": "https://evil.test/", "kinds": ["results"]}, status=409)
    done = small_api.put("/worlds/w/chat-channel", {"url": DISCORD, "kinds": ["results"]})
    assert done["service"] == "Discord" and "aaaa" not in str(done)
    assert small_api.post("/worlds/w/chat-channel/test")["sent"] is True
    small_api.as_user("guest")
    assert small_api.get("/worlds/w/chat-channel")["connected"]
    small_api.delete("/worlds/w/chat-channel", status=403)
    small_api.as_user("stranger")
    small_api.get("/worlds/w/chat-channel", status=404)
    small_api.as_user("host")
    assert not small_api.delete("/worlds/w/chat-channel")["connected"]
