"""The LLM booker picks winners and finishes for storyline and title matches."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import character_agent, intent_service, llm_policy, show_service
from game_service.world_service import create_world
from models.game_models import (
    Base,
    ChampionshipDB,
    GameFederationDB,
    MatchDB,
    ShowSegmentDB,
)

DATE = "2026-03-02"


def _w(wid, name, is_npc=True):
    return SimpleNamespace(id=wid, name=name, is_npc=is_npc)


SHOW = SimpleNamespace(federation_id="fed", show_type="weekly")
ATLAS, BLAKE = _w("a", "Atlas Stone"), _w("b", "Blake Mercer")
BELT = SimpleNamespace(name="World Title", current_holder_id="a")
STORY = SimpleNamespace(name="Bad Blood", storyline_type="feud", status="climax", heat=80)


@pytest.fixture
def llm_on(monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    return fake_llm


def test_off_by_default_keeps_the_pick_and_calls_nothing(monkeypatch, fake_llm):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    assert show_service._booker_finish(None, SHOW, [ATLAS, BLAKE], ATLAS, "pinfall", championship=BELT) == (
        ATLAS, "pinfall", None)
    assert fake_llm.calls == []


def test_llm_overrules_winner_and_title_matches_end_clean(llm_on):
    llm_on.queue("WINNER: Blake Mercer\nFINISH: dq\nREASONING: The challenger's moment has come.")
    winner, finish, reasoning = show_service._booker_finish(
        None, SHOW, [ATLAS, BLAKE], ATLAS, "pinfall", championship=BELT)
    assert winner is BLAKE
    assert finish == "pinfall"  # A DQ can't change the title, so title matches end clean
    assert reasoning == "The challenger's moment has come."
    prompt = llm_on.calls[0][-1].content
    assert "World Title" in prompt and "Atlas Stone is the champion" in prompt


def test_storyline_match_takes_the_finish_and_gimmick_finish_is_kept(llm_on):
    llm_on.queue("WINNER: Atlas Stone\nFINISH: countout\nREASONING: Keep the feud going.")
    assert show_service._booker_finish(None, SHOW, [ATLAS, BLAKE], BLAKE, "pinfall", storyline=STORY) == (
        ATLAS, "count_out", "Keep the feud going.")
    assert "Bad Blood" in llm_on.calls[0][-1].content

    llm_on.queue("WINNER: Atlas Stone\nFINISH: submission\nREASONING: Ladder win.")
    assert show_service._booker_finish(
        None, SHOW, [ATLAS, BLAKE], BLAKE, "stipulation", storyline=STORY, keep_finish=True,
    )[:2] == (ATLAS, "stipulation")


def test_unknown_winner_keeps_the_rule_based_pick(llm_on):
    llm_on.queue("WINNER: Someone Else\nFINISH: submission\nREASONING: Chaos.")
    winner, finish, _ = show_service._booker_finish(None, SHOW, [ATLAS, BLAKE], ATLAS, "pinfall", storyline=STORY)
    assert winner is ATLAS and finish == "submission"


@pytest.mark.parametrize("pair", [
    [ATLAS, _w("p", "Player One", is_npc=False)],  # A player's result is never the LLM's call
    [_w("k", "Kai"), _w("ks", "Kai Storm")],        # Names the reply can't tell apart
    [ATLAS, BLAKE, _w("c", "Cole Vance")],          # Singles only
])
def test_skips_players_ambiguous_names_and_multi_person_matches(llm_on, pair):
    assert show_service._booker_finish(None, SHOW, pair, pair[0], "pinfall", storyline=STORY) == (
        pair[0], "pinfall", None)
    assert llm_on.calls == []


def test_failed_llm_call_keeps_the_pick(llm_on):
    llm_on.fail_with = RuntimeError("down")
    assert show_service._booker_finish(None, SHOW, [ATLAS, BLAKE], BLAKE, "pinfall", championship=BELT) == (
        BLAKE, "pinfall", None)


def test_booker_decide_finish_without_llm_uses_the_given_winner(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    decision = character_agent.booker_decide_finish(None, "fed", "A", "B", fallback_winner="B")
    assert decision["winner"] == "B" and decision["decided_by"] == "fallback"


# -- Through the NPC card builder ------------------------------------------------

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


def _title_shot_card(db, mode):
    world = create_world(db, "Finishes", world_config={"seed": 5, "intergender": True})
    db.commit()
    for fed in db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id):
        title = db.query(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True, is_tag_team=False).first()
        roster = intent_service.roster(db, world.id, fed.id)
        if title and len(roster) >= 4:
            break
    else:
        pytest.skip("generated world has no federation with a singles title and four wrestlers")
    title.current_holder_id = roster[-1].id
    challenger = roster[0]
    intent = intent_service.create_intent(db, world.id, challenger.id, "title_shot", DATE, championship_id=title.id)
    intent_service.resolve_intent(db, intent, "grant", DATE)
    llm_policy.set_settings(world, {"mode": mode})
    show = show_service.create_show(db, world.id, fed.id, "Weekly TV", game_date=world.current_game_date)
    db.flush()
    with llm_policy.world_scope(db, world):
        show_service.npc_book_card(db, show)
    seg = db.query(ShowSegmentDB).join(MatchDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show.id, MatchDB.championship_id == title.id).one()
    return seg, db.get(MatchDB, seg.match_id), {challenger.id, title.current_holder_id}


def test_card_builder_asks_the_booker_for_a_title_shot_when_the_world_allows_it(db, llm_on):
    for _ in range(6):  # Storyline matches on the same card ask too
        llm_on.queue("WINNER: nobody\nFINISH: dq\nREASONING: Make the challenger earn it.")
    seg, match, pair = _title_shot_card(db, "key_moments")
    assert seg.notes == "Booker: Make the challenger earn it."
    assert match.winner_id in pair
    assert any("Title match" in call[-1].content for call in llm_on.calls)


def test_card_builder_leaves_finishes_alone_when_the_world_has_the_llm_off(db, llm_on):
    seg, match, _ = _title_shot_card(db, "off")
    assert seg.notes is None
    assert llm_on.calls == []
