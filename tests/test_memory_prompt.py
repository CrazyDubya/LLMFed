"""The memory part of a wrestler's character prompt."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import memory_prompt, memory_service
from game_service.character_prompts import build_character_system_prompt
from models.game_models import (
    Base,
    CareerHighlightDB,
    GameWrestlerDB,
    WrestlerHistoryDB,
    WrestlerRelationshipDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB
from tests.test_memory_service import _match, _world


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


def _rel(db, world, a, b, **kw):
    db.add(WrestlerRelationshipDB(world_id=world.id, wrestler1_id=a.id, wrestler2_id=b.id, **kw))
    db.flush()


def _memory(db, world, w, tier, start, end, summary):
    db.add(WrestlerMemoryDB(world_id=world.id, wrestler_id=w.id, tier=tier, period_start=start,
                            period_end=end, summary=summary, salient={}, created_date=end))
    db.flush()


def _text(db, w):
    return " ".join(memory_prompt.memory_parts(db, w))


def test_sections_come_in_order(db):
    world, _fed, (a, b, c), _title = _world(db)
    world.current_game_date = "2028-04-20"
    db.add(CareerHighlightDB(wrestler_id=a.id, highlight_type="5_star_classic",
                             description="Went 60 minutes in the main event", game_date="2026-05-01",
                             significance=9))
    _rel(db, world, a, b, rivalry_heat=75)
    _memory(db, world, a, MEMORY_TIER_YEAR, "2027-01-01", "2027-12-31", "In 2027 you went 20-10 in 30 matches.")
    _memory(db, world, a, MEMORY_TIER_MONTH, "2028-03-01", "2028-03-31", "In March 2028 you went 3-1 in 4 matches.")
    _match(db, world, "2028-04-10", a, c, a, title=None)
    db.add(WrestlerHistoryDB(wrestler_id=a.id, game_date="2028-04-12", event_type="goal_completed",
                             description="Headlined a pay-per-view"))
    db.commit()

    text = _text(db, a)
    order = ["YOUR DEFINING MOMENTS:", "PEOPLE YOU REMEMBER:", "YEARS GONE BY:",
             "LAST MONTH YOU REMEMBER (March 2028):", "THE LAST FOUR WEEKS"]
    positions = [text.index(h) for h in order]
    assert positions == sorted(positions)
    assert "5 star classic: Went 60 minutes in the main event" in text
    assert f"{b.name}: a bitter rival (heat 75/100)." in text
    assert "- 2027: In 2027 you went 20-10 in 30 matches." in text
    assert f"2028-04-10: you beat {c.name}." in text
    assert "Achievement unlocked: Headlined a pay-per-view" in text


def test_people_carry_the_record_against_them_and_cap_at_five(db):
    world, fed, (a, b, c), _title = _world(db)
    world.current_game_date = "2027-06-01"
    _match(db, world, "2027-03-02", a, b, a)
    _match(db, world, "2027-03-09", a, b, b)
    _match(db, world, "2027-03-16", a, b, a)
    _match(db, world, "2027-03-23", a, c, a)  # Only once: not enough to remember on its own
    others = (db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id,
                                              GameWrestlerDB.id.notin_([a.id, b.id, c.id]))
              .order_by(GameWrestlerDB.id).limit(6).all())
    for heat, other in zip((31, 32, 33, 34, 40, 41), others):
        _rel(db, world, other, a, rivalry_heat=heat)
    _rel(db, world, a, b, rivalry_heat=35)
    db.commit()

    parts = memory_prompt.memory_parts(db, a)
    start = parts.index("PEOPLE YOU REMEMBER:")
    people = [p for p in parts[start + 1:] if p.startswith("- ")][:6]
    assert people[0] == f"- {b.name}: a rival (heat 35/100); you're 2-1 against them in 3 matches."
    text = " ".join(parts)
    assert text.count("(heat ") == 5
    assert f"{c.name}:" not in text  # One match and no relationship
    assert f"{others[0].name}:" not in text  # The least important two are left out
    assert f"{others[1].name}:" not in text


def test_trust_and_backstage_ties_are_put_plainly(db):
    world, _fed, (a, b, c), _title = _world(db)
    _rel(db, world, a, b, trust_level=10)
    _rel(db, world, c, a, trust_level=90, real_relationship="friends", kayfabe_alignment="tag_partners")
    db.commit()
    text = _text(db, a)
    assert f"{b.name}: you deeply distrust them; something happened between you." in text
    assert f"{c.name}: your tag partner; a true friend in this business." in text


def test_only_the_last_four_weeks_are_shown_in_detail(db):
    world, _fed, (a, b, _c), _title = _world(db)
    world.current_game_date = "2027-05-30"
    _match(db, world, "2027-04-20", a, b, b)  # 40 days ago
    _match(db, world, "2027-05-20", a, b, a, title=_title)
    db.commit()
    text = _text(db, a)
    assert f"2027-05-20: you beat {b.name} in a title match." in text
    assert "2027-04-20" not in text


def test_long_careers_stay_within_the_budget_and_keep_the_newest(db):
    world, _fed, (a, b, _c), _title = _world(db)
    world.current_game_date = "2040-02-10"
    long = "You went " + "on and on about it " * 12 + "."
    for year in range(2030, 2040):
        _memory(db, world, a, MEMORY_TIER_YEAR, f"{year}-01-01", f"{year}-12-31", f"In {year} {long}")
    _memory(db, world, a, MEMORY_TIER_MONTH, "2040-01-01", "2040-01-31", "In January 2040 " + long)
    for day in range(11, 30):
        _match(db, world, f"2040-01-{day:02d}", a, b, a)
    db.commit()

    parts = memory_prompt.memory_parts(db, a)
    text = " ".join(parts)
    assert memory_prompt.approx_tokens(text) <= memory_prompt.TOKEN_BUDGET
    assert "- 2039:" in text  # Newest year kept
    assert "- 2030:" not in text  # Oldest year dropped first
    assert "LAST MONTH YOU REMEMBER (January 2040):" in text


def test_character_prompt_uses_the_memory_section(db):
    world, _fed, (a, b, _c), _title = _world(db)
    _memory(db, world, a, MEMORY_TIER_YEAR, "2027-01-01", "2027-12-31", "In 2027 you went 20-10 in 30 matches.")
    _rel(db, world, a, b, rivalry_heat=50)
    db.commit()
    prompt = build_character_system_prompt(db, a.id)
    assert "YEARS GONE BY: - 2027: In 2027 you went 20-10 in 30 matches." in prompt
    assert f"{b.name}: a rival (heat 50/100)." in prompt
    assert prompt.endswith("Keep responses concise (2-4 sentences unless asked for more).")


def test_compacted_memories_flow_into_the_prompt(db, llm_off):
    world, _fed, (a, b, _c), _title = _world(db)
    world.current_game_date = "2027-04-15"
    _match(db, world, "2027-03-02", a, b, a, rating=4.4)
    _match(db, world, "2027-03-09", a, b, a)
    db.commit()
    memory_service.compact_month(db, world.id, 2027, 3, "2027-04-01")
    db.commit()
    text = _text(db, a)
    assert "LAST MONTH YOU REMEMBER (March 2027): - In March 2027 you went 2-0 in 2 matches." in text
