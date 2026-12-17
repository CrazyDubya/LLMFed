"""Title prestige moves with how a belt is defended, changed hands and left alone."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.db_models import Base
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, ChampionshipDB, ChampionshipHistoryDB,
)
from core_engine.match_aftermath import process_match_aftermath
from game_service import title_prestige


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _world(db):
    db.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=5))
    fed = GameFederationDB(world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=1000, is_active=True)
    db.add(fed)
    db.flush()
    return fed


def _wrestler(db, name, popularity=50):
    w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name,
                       popularity=popularity, morale=70, win_streak=0)
    db.add(w)
    db.flush()
    return w


def _title_match(db, fed, champ, challenger, winner, *, rating, reign_start="2026-01-01",
                 show_type="weekly", prestige=50):
    title = ChampionshipDB(world_id="w1", federation_id=fed.id, name="World Title",
                           prestige=prestige, current_holder_id=champ.id,
                           current_reign_start=reign_start)
    db.add(title)
    db.flush()
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=champ.id,
                                 reign_start=reign_start, defenses=0))
    show = ShowDB(world_id="w1", federation_id=fed.id, name="Show", show_type=show_type,
                  game_date="2026-03-01")
    db.add(show)
    db.flush()
    match = MatchDB(world_id="w1", winner_id=winner.id, match_rating=rating, is_completed=True,
                    is_title_match=True, championship_id=title.id, finish_type="pinfall")
    db.add(match)
    db.flush()
    db.add(ShowSegmentDB(show_id=show.id, match_id=match.id, position=1, segment_type="match"))
    db.add_all([
        MatchParticipantDB(match_id=match.id, wrestler_id=champ.id, role="competitor",
                           is_winner=winner.id == champ.id),
        MatchParticipantDB(match_id=match.id, wrestler_id=challenger.id, role="competitor",
                           is_winner=winner.id == challenger.id),
    ])
    db.flush()
    return title, match


def test_great_defense_raises_prestige(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ"), _wrestler(db, "Chal")
    title, match = _title_match(db, fed, champ, chal, champ, rating=4.2)
    process_match_aftermath(db, match, "2026-03-01")
    assert title.prestige == 53
    assert match.notes["title_prestige"] == {"championship_id": title.id, "change": 3, "prestige": 53}


def test_ppv_main_event_defense_by_a_star_counts_more(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ", popularity=80), _wrestler(db, "Chal")
    title, match = _title_match(db, fed, champ, chal, champ, rating=4.2, show_type="ppv")
    process_match_aftermath(db, match, "2026-03-01")
    assert title.prestige == 55


def test_poor_defense_costs_prestige(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ"), _wrestler(db, "Chal")
    title, match = _title_match(db, fed, champ, chal, champ, rating=2.0)
    process_match_aftermath(db, match, "2026-03-01")
    assert title.prestige == 48


def test_hot_potato_change_costs_prestige(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ"), _wrestler(db, "Chal", popularity=70)
    title, match = _title_match(db, fed, champ, chal, chal, rating=4.0, reign_start="2026-02-25")
    process_match_aftermath(db, match, "2026-03-01")
    assert title.prestige == 46


def test_good_change_to_a_popular_wrestler_lifts_the_belt(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ"), _wrestler(db, "Chal", popularity=70)
    title, match = _title_match(db, fed, champ, chal, chal, rating=3.8)
    process_match_aftermath(db, match, "2026-03-01")
    assert title.prestige == 52
    assert title.current_holder_id == chal.id


def test_winning_a_prestigious_belt_is_worth_more_popularity(db):
    fed = _world(db)
    champ, chal = _wrestler(db, "Champ"), _wrestler(db, "Chal", popularity=40)
    title, match = _title_match(db, fed, champ, chal, chal, rating=3.0, prestige=90)
    process_match_aftermath(db, match, "2026-03-01")
    # base title win is +10; a 90-prestige belt makes it +14 (plus the ordinary match bonus)
    assert title_prestige.win_popularity(90, 10) == 14
    assert title_prestige.win_popularity(20, 10) == 7
    assert chal.popularity >= 54


def test_prestige_stays_in_bounds():
    class T:
        prestige = 99
    t = T()
    assert title_prestige.apply(t, 5) == 1 and t.prestige == 100
    t.prestige = 11
    assert title_prestige.apply(t, -5) == -1 and t.prestige == 10


def test_rating_bonus_scales_with_prestige():
    assert title_prestige.rating_bonus(50, 0.3) == 0.3
    assert title_prestige.rating_bonus(100, 0.3) == 0.45
    assert title_prestige.rating_bonus(10, 0.3) == 0.18


def test_undefended_and_vacant_belts_drift_down(db):
    fed = _world(db)
    champ = _wrestler(db, "Champ")
    stale = ChampionshipDB(world_id="w1", federation_id=fed.id, name="Stale", prestige=60,
                           current_holder_id=champ.id, current_reign_start="2026-01-01")
    fresh = ChampionshipDB(world_id="w1", federation_id=fed.id, name="Fresh", prestige=60,
                           current_holder_id=champ.id, current_reign_start="2026-02-20")
    vacant = ChampionshipDB(world_id="w1", federation_id=fed.id, name="Vacant", prestige=60)
    db.add_all([stale, fresh, vacant])
    db.flush()
    changed = title_prestige.weekly_drift(db, "w1", "2026-03-01")
    assert {t.name for t, _ in changed} == {"Stale", "Vacant"}
    assert (stale.prestige, fresh.prestige, vacant.prestige) == (59, 60, 59)


def test_title_response_has_a_word_for_prestige():
    from models.game_schemas import ChampionshipResponse
    body = ChampionshipResponse(id="t", world_id="w", federation_id="f", name="T", prestige=88,
                                weight_class=None, is_tag_team=False, current_holder_id=None,
                                defenses=0, is_active=True)
    assert body.prestige_label == "legendary"
