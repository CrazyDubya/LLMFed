"""Feud story pages and "previously on" packages before a pay-per-view."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service import feud_story, llm_policy
from models.db_models import Base
from models.game_models import (
    GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PromoDB, ShowDB,
    ShowSegmentDB, StorylineDB, StorylineParticipantDB, WorldDB,
)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    await session.close()


async def _world(db):
    db.add(WorldDB(id="w1", name="W", current_game_date="2026-02-01", current_tick=3))
    db.add(GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=False,
                            prestige=50, budget=1000, is_active=True))
    ace = GameWrestlerDB(id="ace", world_id="w1", name="Ace")
    brute = GameWrestlerDB(id="brute", world_id="w1", name="Brute")
    db.add_all([ace, brute])
    sl = StorylineDB(id="sl1", world_id="w1", federation_id="f1", name="Bad Blood", storyline_type="feud",
                     status="active", heat=70, start_date="2026-01-01", description="Brute jumped Ace from behind.")
    db.add(sl)
    await db.flush()
    db.add_all([StorylineParticipantDB(storyline_id="sl1", wrestler_id="brute", role="antagonist"),
                StorylineParticipantDB(storyline_id="sl1", wrestler_id="ace", role="protagonist")])
    await db.flush()
    return sl, ace, brute


async def _match(db, show_id, game_date, winner, *, rating=3.0, ppv=False, completed=True, name=None):
    show = await db.get(ShowDB, show_id) or ShowDB(
        id=show_id, world_id="w1", federation_id="f1", name=name or show_id.title(),
        show_type="ppv" if ppv else "weekly", game_date=game_date, is_completed=completed)
    db.add(show)
    match = MatchDB(world_id="w1", winner_id=winner, match_rating=rating, is_completed=completed)
    db.add(match)
    await db.flush()
    db.add_all([MatchParticipantDB(match_id=match.id, wrestler_id="ace", is_winner=winner == "ace"),
                MatchParticipantDB(match_id=match.id, wrestler_id="brute", is_winner=winner == "brute"),
                ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=match.id)])
    await db.flush()
    return show, match


async def _history(db):
    await _match(db, "mayhem1", "2026-01-08", "ace", rating=3.5)
    await _match(db, "mayhem2", "2026-01-15", "brute", rating=2.75)
    await _match(db, "mayhem3", "2026-01-22", "ace")
    db.add(PromoDB(world_id="w1", wrestler_id="brute", target_wrestler_id="ace", content="...",
                   game_date="2026-01-10", quality_rating=3.2))
    db.add(GameNarrativeLogDB(world_id="w1", game_date="2026-01-12", tick=1, event_type="angle_attack",
                              description="Angle: Brute attacks Ace", involved_entities=["brute", "ace", "sl1"]))
    db.add(GameNarrativeLogDB(world_id="w1", game_date="2026-01-12", tick=1, event_type="angle_attack",
                              description="Someone else's angle", involved_entities=["x", "y"]))
    # Before the feud started: not part of it.
    db.add(PromoDB(world_id="w1", wrestler_id="ace", target_wrestler_id="brute", content="...",
                   game_date="2025-12-01"))
    await db.flush()


async def test_beats_tell_the_feud_in_order(db):
    sl, ace, brute = await _world(db)
    await _history(db)
    beats = await feud_story.beats(db, sl)
    assert [b["kind"] for b in beats] == ["start", "match", "promo", "angle", "match", "match"]
    assert beats[0]["text"] == "Brute jumped Ace from behind."
    assert beats[1]["text"] == "Match at Mayhem1: Ace won." and beats[1]["rating"] == 3.5
    assert beats[2]["text"] == "Brute cut a promo on Ace."
    assert beats[3]["text"] == "Angle: Brute attacks Ace"
    assert feud_story.record(beats, [ace, brute]) == {"ace": 2, "brute": 1, "no_winner": 0}


async def test_story_puts_the_protagonist_first_and_hides_internal_fields(db):
    sl, _, _ = await _world(db)
    await _history(db)
    page = await feud_story.story(db, sl)
    assert [s["name"] for s in page["sides"]] == ["Ace", "Brute"]
    assert page["record"]["ace"] == 2
    assert all("winner_id" not in b for b in page["beats"])
    assert page["packages"] == []


async def test_resolved_feud_ends_with_its_resolution(db):
    sl, _, _ = await _world(db)
    sl.status, sl.end_date, sl.planned_blowoff = "resolved", "2026-01-30", "Ace beat Brute to end it"
    beats = await feud_story.beats(db, sl)
    assert beats[-1] == {"date": "2026-01-30", "kind": "end", "text": "Ace beat Brute to end it"}


async def test_package_is_written_from_a_template_when_ai_is_off(db):
    sl, _, _ = await _world(db)
    await _history(db)
    ppv, _ = await _match(db, "clash", "2026-02-03", None, ppv=True, completed=False, name="Clash")
    assert await feud_story.feuds_on_card(db, ppv) == [sl]
    world = await db.get(WorldDB, "w1")
    with llm_policy.offline():
        lines = await feud_story.tick(db, world, "2026-02-01")
    assert lines == ["[HYPE] FED Clash: 'previously on' package for Bad Blood is ready."]
    pkg = sl.ai_notes["packages"]["clash"]
    assert pkg["source"] == "template" and pkg["date"] == "2026-02-03"
    assert pkg["text"].startswith("Previously, on the road to Clash: Ace and Brute.")
    assert "Ace leads Brute 2 to 1." in pkg["text"]
    # Written once.
    with llm_policy.offline():
        assert await feud_story.tick(db, world, "2026-02-02") == []
    assert await feud_story.packages_for(db, ppv) == [
        {"storyline_id": "sl1", "name": "Bad Blood", "text": pkg["text"], "source": "template"}]


async def test_package_uses_the_ai_when_it_keeps_both_names(db, monkeypatch):
    from game_service import character_agent
    sl, _, _ = await _world(db)
    await _history(db)
    ppv, _ = await _match(db, "clash", "2026-02-03", None, ppv=True, completed=False, name="Clash")
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "hype_package")
    replies = iter(["Ace and Brute. One more time. At Clash, it ends.", "Brute wants blood."])
    monkeypatch.setattr(character_agent, "_llm_call", lambda *a, **k: next(replies))
    pkg = await feud_story.write_package(db, sl, ppv)
    assert pkg["source"] == "llm" and pkg["text"].startswith("Ace and Brute")

    sl.ai_notes = {}
    pkg = await feud_story.write_package(db, sl, ppv)  # second reply drops Ace's name: template instead
    assert pkg["source"] == "template"


async def test_no_package_far_ahead_or_when_switched_off(db):
    sl, _, _ = await _world(db)
    await _match(db, "far", "2026-03-01", None, ppv=True, completed=False)
    world = await db.get(WorldDB, "w1")
    with llm_policy.offline():
        assert await feud_story.tick(db, world, "2026-02-01") == []
    await _match(db, "near", "2026-02-02", None, ppv=True, completed=False)
    world.world_config = {"hype_packages": False}
    with llm_policy.offline():
        assert await feud_story.tick(db, world, "2026-02-01") == []
    assert not (sl.ai_notes or {}).get("packages")


def test_hype_package_is_a_key_moment_feature():
    assert "hype_package" in llm_policy.KEY_MOMENT_FEATURES


# -- through the API ----------------------------------------------------------------------

async def test_story_route_and_card_show_the_package(booking_client):  # noqa: F811
    b = booking_client
    a_id, t_id = b.wrestler_ids
    async with b.sessions.begin() as s:
        sl = StorylineDB(world_id=b.world_id, federation_id=b.federation_id, name="Grudge", storyline_type="feud",
                         status="active", heat=60, start_date="2026-01-01")
        s.add(sl)
        await s.flush()
        s.add_all([StorylineParticipantDB(storyline_id=sl.id, wrestler_id=a_id, role="protagonist"),
                   StorylineParticipantDB(storyline_id=sl.id, wrestler_id=t_id, role="antagonist")])
        show = await s.get(ShowDB, b.show_id)
        show.show_type = "ppv"
        sl.ai_notes = {"packages": {b.show_id: {"show_name": show.name, "date": show.game_date,
                                                "text": "Previously...", "source": "template"}}}
        storyline_id = sl.id
    story = b.client.get(f"/game/storylines/{storyline_id}/story")
    assert story.status_code == 200, story.text
    body = story.json()
    assert body["name"] == "Grudge" and [s["wrestler_id"] for s in body["sides"]] == [a_id, t_id]
    assert body["packages"][0]["text"] == "Previously..."
    card = b.client.get(f"/game/shows/{b.show_id}/card").json()
    assert card["hype"] == [{"storyline_id": storyline_id, "name": "Grudge", "text": "Previously...",
                             "source": "template"}]
    assert b.client.get("/game/storylines/nope/story").status_code == 404
