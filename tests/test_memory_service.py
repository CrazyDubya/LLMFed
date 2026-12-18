"""Character memory: monthly and yearly compaction, templates and the LLM path."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import intent_service, llm_policy, memory_service
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base,
    ChampionshipDB,
    ChampionshipHistoryDB,
    GameFederationDB,
    GameNarrativeLogDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    WrestlerHistoryDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB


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


@pytest.fixture
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


async def _world(db):
    world = await create_world(db, "Memory Lane", world_config={"seed": 11})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    wrestlers = sorted(await intent_service.roster(db, world.id, fed.id), key=lambda w: w.name)[:3]
    title = ChampionshipDB(world_id=world.id, federation_id=fed.id, name="Memory Lane Heavyweight Championship")
    db.add(title)
    await db.commit()
    return world, fed, wrestlers, title


async def _match(db, world, day, a, b, winner, *, rating=3.0, title=None, finish="pinfall"):
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    show = ShowDB(world_id=world.id, federation_id=fed.id, name=f"Show {day}", game_date=day,
                  is_completed=True)
    db.add(show)
    match = MatchDB(
        world_id=world.id, is_completed=True, match_rating=rating,
        finish_type=finish, winner_id=winner.id if winner else None,
        is_title_match=title is not None, championship_id=title.id if title else None,
    )
    db.add(match)
    await db.flush()
    db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=match.id))
    for w in (a, b):
        db.add(MatchParticipantDB(match_id=match.id, wrestler_id=w.id, role="competitor",
                                  is_winner=winner is not None and w.id == winner.id))
    await db.flush()
    return match


async def _march(db, world, wrestlers, title):
    a, b, c = wrestlers
    await _match(db, world, "2027-03-02", a, b, a, rating=4.4)
    await _match(db, world, "2027-03-09", a, b, a, rating=3.1)
    await _match(db, world, "2027-03-16", a, c, None, rating=2.0, finish="draw")
    await _match(db, world, "2027-03-23", a, b, b, rating=3.0, title=title)
    await _match(db, world, "2027-04-02", a, c, c)  # April: not part of March
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=b.id,
                                 reign_start="2027-03-23", how_won="pinfall"))
    db.add(GameNarrativeLogDB(world_id=world.id, game_date="2027-03-10", tick=1, event_type="betrayal",
                              description=f"{b.name} turned on {a.name} after the bell.",
                              involved_entities=[a.id, b.id], importance=8))
    db.add(GameNarrativeLogDB(world_id=world.id, game_date="2027-03-11", tick=2, event_type="promo",
                              description="A forgettable promo.", involved_entities=[a.id], importance=3))
    db.add(WrestlerHistoryDB(wrestler_id=c.id, game_date="2027-03-20", event_type="goal_completed",
                             description="Main evented a show"))
    await db.commit()


async def test_month_facts_cover_only_that_month(db):
    world, _fed, wrestlers, title = await _world(db)
    a, b, c = wrestlers
    await _march(db, world, wrestlers, title)
    facts = await memory_service.gather_facts(db, world.id, "2027-03-01", "2027-03-31", MEMORY_TIER_MONTH)

    assert facts[a.id]["record"] == {"wins": 2, "losses": 1, "draws": 1}
    assert facts[a.id]["matches"] == 4
    assert facts[a.id]["opponents"][0]["name"] == b.name
    assert facts[a.id]["opponents"][0] == {"id": b.id, "name": b.name, "matches": 3, "wins": 2, "losses": 1}
    assert facts[a.id]["best_match"]["rating"] == 4.4
    assert facts[a.id]["notable"] == [f"{b.name} turned on {a.name} after the bell."]
    assert facts[b.id]["titles_won"][0]["name"] == title.name
    assert facts[b.id]["title_defenses"] == 0  # The win, not a defense
    assert facts[c.id]["goals"] == ["Main evented a show"]


async def test_template_summary_is_second_person_and_uses_only_the_facts(db):
    world, _fed, wrestlers, title = await _world(db)
    a, b, _c = wrestlers
    await _march(db, world, wrestlers, title)
    facts = await memory_service.gather_facts(db, world.id, "2027-03-01", "2027-03-31", MEMORY_TIER_MONTH)

    text = memory_service.template_summary(facts[a.id], MEMORY_TIER_MONTH, "2027-03-01")
    assert text.startswith("In March 2027 you went 2-1 with 1 draw in 4 matches.")
    assert f"You got the better of {b.name}, 2-1." in text
    assert f"4.4 stars against {b.name}" in text
    assert "turned on" in text
    assert len(text) <= memory_service.MAX_SUMMARY_CHARS

    champ = memory_service.template_summary(facts[b.id], MEMORY_TIER_MONTH, "2027-03-01")
    assert f"You won the {title.name}." in champ


async def test_month_compaction_runs_once_per_period(db, llm_off):
    world, _fed, wrestlers, title = await _world(db)
    await _march(db, world, wrestlers, title)

    first = await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    assert {m.wrestler_id for m in first} == {w.id for w in wrestlers}
    assert all(m.source == "template" and m.period_end == "2027-03-31" for m in first)

    again = await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    assert again == []
    assert (await db.scalar(select(func.count()).select_from(WrestlerMemoryDB).filter_by(world_id=world.id, tier=MEMORY_TIER_MONTH)) or 0) == 3


async def test_a_wrestler_who_appears_later_is_added_without_touching_the_others(db, llm_off):
    world, _fed, wrestlers, title = await _world(db)
    a, b, c = wrestlers
    await _match(db, world, "2027-03-02", a, b, a)
    await db.commit()
    await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    await _match(db, world, "2027-03-30", c, b, c)  # A late-arriving result for March
    await db.commit()
    added = await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-02")
    assert [m.wrestler_id for m in added] == [c.id]


async def test_due_only_on_the_first_and_year_on_january_first(db, llm_off):
    world, _fed, wrestlers, title = await _world(db)
    a, b, _c = wrestlers
    await _match(db, world, "2027-12-05", a, b, a)
    await _match(db, world, "2027-06-05", a, b, b)
    await db.commit()

    assert await memory_service.compact_due(db, world.id, "2027-12-31") == {"months": 0, "years": 0, "federations": 0}
    counts = await memory_service.compact_due(db, world.id, "2028-01-01")
    assert (counts["months"], counts["years"]) == (2, 2)
    assert counts["federations"] == (await db.scalar(select(func.count()).select_from(GameFederationDB).filter_by(world_id=world.id, is_active=True)) or 0)

    year = (await db.scalars(select(WrestlerMemoryDB).filter_by(wrestler_id=a.id, tier=MEMORY_TIER_YEAR))).one()
    assert (year.period_start, year.period_end) == ("2027-01-01", "2027-12-31")
    assert year.salient["record"] == {"wins": 1, "losses": 1, "draws": 0}
    assert year.summary.startswith("In 2027 you went 1-1 in 2 matches.")

    dec = (await db.scalars(select(WrestlerMemoryDB).filter_by(wrestler_id=a.id, tier=MEMORY_TIER_MONTH))).one()
    assert dec.period_start == "2027-12-01"


def test_month_boundaries_handle_february_and_leap_years():
    assert memory_service.month_bounds(2028, 2) == ("2028-02-01", "2028-02-29")
    assert memory_service.month_bounds(2027, 2) == ("2027-02-01", "2027-02-28")
    assert memory_service.previous_month("2028-03-01") == (2028, 2)
    assert memory_service.previous_month("2028-01-01") == (2027, 12)


async def test_ticker_remembers_last_month_on_the_first(db, llm_off):
    world, _fed, wrestlers, title = await _world(db)
    a, b, _c = wrestlers
    world.current_game_date = "2027-03-31"
    await _match(db, world, "2027-03-15", a, b, a)
    await db.commit()

    await WorldTicker(db, world.id).tick(1)
    assert (await db.scalar(select(func.count()).select_from(WrestlerMemoryDB).filter_by(world_id=world.id, wrestler_id=a.id, period_start="2027-03-01")) or 0) == 1


def test_parser_keeps_only_numbered_usable_lines():
    reply = "\n".join([
        "1 | You took two of three from your rival and left with the belt.",
        "2 | short",
        "7 | Out of range, so this one is dropped entirely.",
        "nonsense line",
        "3. | You spent the month on the shelf and hated every minute of it.",
        "1 | A second answer for the first wrestler is ignored.",
    ])
    assert memory_service.parse_llm_summaries(reply, 3) == {
        1: "You took two of three from your rival and left with the belt.",
        3: "You spent the month on the shelf and hated every minute of it.",
    }


async def test_llm_summarises_in_one_batch_from_the_period_facts_only(db, monkeypatch, fake_llm):
    world, _fed, wrestlers, title = await _world(db)
    a, b, c = wrestlers
    await _march(db, world, wrestlers, title)
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "full"})
    order = sorted(w.id for w in wrestlers)
    fake_llm.queue("\n".join(
        f"{n} | You remember March as the month everything changed for you." for n in (1, 2)
    ))

    async with llm_policy.world_scope(db, world):
        rows = await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")

    assert len(fake_llm.calls) == 1
    prompt = fake_llm.calls[0][-1].content
    assert "Period: March 2027." in prompt
    assert "2027-04-02" not in prompt  # April's match is not part of March
    by_id = {r.wrestler_id: r for r in rows}
    assert by_id[order[0]].source == "llm" and by_id[order[1]].source == "llm"
    assert by_id[order[2]].source == "template"  # The reply skipped the third


async def test_world_with_memory_llm_off_uses_templates(db, monkeypatch, fake_llm):
    world, _fed, wrestlers, title = await _world(db)
    await _march(db, world, wrestlers, title)
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "key_moments"})  # memory is a full-mode feature
    async with llm_policy.world_scope(db, world):
        rows = await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    assert fake_llm.calls == []
    assert {r.source for r in rows} == {"template"}


async def test_memories_survive_a_branch(db, llm_off):
    world, _fed, wrestlers, title = await _world(db)
    await _march(db, world, wrestlers, title)
    await memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    await db.commit()

    data = (await create_snapshot(db, world_id=world.id))["data"]
    branch = await restore_snapshot(db, data, create_new_world=True)
    await db.commit()

    new_id = branch["world_id"]
    copied = list((await db.scalars(select(WrestlerMemoryDB).filter_by(world_id=new_id))).all())
    assert len(copied) == 3
    new_wrestlers = {w.id for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=new_id))}
    assert {m.wrestler_id for m in copied} <= new_wrestlers
    assert await memory_service.compact_month(db, new_id, 2027, 3, "2027-04-01") == []


async def test_year_end_tick_runs_and_the_new_year_brings_year_memories(db, llm_off):
    """Dec 31 used to fail on a match date that matches don't have."""
    world, _fed, wrestlers, title = await _world(db)
    a, b, _c = wrestlers
    world.current_game_date = "2027-12-30"
    await _match(db, world, "2027-12-05", a, b, a, rating=4.8)
    await db.commit()

    result = await WorldTicker(db, world.id).tick(2)
    events = [e for day in result["day_results"] for e in day["events"]]
    # Shows on Dec 30 and 31 run too, so the best match need not be ours.
    assert any(e.startswith("AWARD: Match of the Year: ") for e in events)
    assert any(e.startswith("AWARD: Most Dominant: ") for e in events)
    assert (await db.scalar(select(func.count()).select_from(WrestlerMemoryDB).filter_by(wrestler_id=a.id, tier=MEMORY_TIER_YEAR, period_start="2027-01-01")) or 0) == 1
