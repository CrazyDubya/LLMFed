"""AI booker styles: purist, sports entertainment and chaos change the AI's card mix."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import booker_style_service as styles
from game_service import rival_service as rivals
from game_service.show_service import create_show, npc_book_card
from game_service.world_service import create_world
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, ShowSegmentDB, WrestlerStatsDB,
)
from tests.test_rivals import _seed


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


def test_booking_styles_group_into_three_booker_styles():
    assert styles.style_for("workrate") == styles.PURIST
    assert styles.style_for("hardcore") == styles.CHAOS
    for old in ("entertainment", "storyline", None, "default"):
        assert styles.style_for(old) == styles.SPORTS_ENTERTAINMENT
    assert styles.mix("workrate")["midcard_promo"] is False
    assert styles.mix("hardcore")["climax_gimmick_rate"] > styles.mix(None)["climax_gimmick_rate"]
    fed = GameFederationDB(ai_personality={"booking_style": "hardcore"})
    assert styles.describe(fed)["label"] == "Chaos"
    assert styles.describe(GameFederationDB(ai_personality=None))["key"] == styles.SPORTS_ENTERTAINMENT


def _fed_with_roster(db, style, n=10):
    world = create_world(db, f"Styles {style}", world_config={"intergender": True})
    fed = GameFederationDB(world_id=world.id, name=f"{style} Wrestling", ai_personality={"booking_style": style})
    db.add(fed)
    db.flush()
    for i in range(n):
        w = GameWrestlerDB(world_id=world.id, name=f"{style} {i}", popularity=40 + i)
        db.add(w)
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id=w.id))
        db.add(ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id, status="active",
                          start_date="2026-01-01"))
    db.flush()
    return world, fed


def _cards(db, style, shows=8, seed=11):
    world, fed = _fed_with_roster(db, style)
    random.seed(seed)
    matches, promos = [], 0
    for i in range(shows):
        show = create_show(db, world.id, fed.id, f"Week {i}", game_date=f"2026-02-{i + 2:02d}")
        npc_book_card(db, show)
        segs = db.query(ShowSegmentDB).filter_by(show_id=show.id).all()
        promos += sum(1 for s in segs if s.match_id is None)
        matches += [db.get(MatchDB, s.match_id) for s in segs if s.match_id]
    return matches, promos


def test_purist_books_clean_and_skips_the_filler_promo(db):
    matches, promos = _cards(db, "workrate")
    assert promos == 0
    assert not any(m.stipulation for m in matches)
    standard, standard_promos = _cards(db, "entertainment")
    assert standard_promos > 0


def test_chaos_puts_stipulations_and_messy_finishes_on_the_card(db):
    chaos, _ = _cards(db, "hardcore")
    purist, _ = _cards(db, "workrate")
    assert any(m.stipulation for m in chaos)
    messy = ("count_out", "disqualification")
    share = lambda ms: sum(1 for m in ms if m.finish_type in messy) / len(ms)  # noqa: E731
    assert share(chaos) > share(purist)


def test_rivals_show_how_their_ai_books(db):
    world, fed, rival = _seed(db)
    rival.ai_personality = {"booking_style": "workrate"}
    db.flush()
    r = next(r for r in rivals.view(db, world, fed.id)["rivals"] if r["federation_id"] == rival.id)
    assert r["booker_style"]["label"] == "Purist"
