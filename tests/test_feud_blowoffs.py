"""Feuds end on a match: blowoffs settle storylines and pay off the winner."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.db_models import Base
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, StorylineDB, StorylineParticipantDB,
    WrestlerRelationshipDB, GameNarrativeLogDB, ChampionshipDB,
)
from game_service import storyline_service as svc


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _setup(db, *, show_type="weekly", status="climax", heat=82, stype="feud",
           rating=3.5, stipulation=None, segments=2, main_event=True, rivalry=60):
    world = WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=5)
    fed = GameFederationDB(world_id="w1", name="Fed", short_name="FED", is_npc=True,
                           prestige=50, budget=1000, is_active=True)
    db.add_all([world, fed])
    db.flush()
    a = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name="Ace", popularity=50, morale=70)
    b = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name="Brute", popularity=50, morale=70)
    db.add_all([a, b])
    db.flush()
    sl = StorylineDB(world_id="w1", federation_id=fed.id, name="Bad Blood",
                     storyline_type=stype, status=status, heat=heat)
    db.add(sl)
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id=sl.id, wrestler_id=a.id, role="protagonist"),
                StorylineParticipantDB(storyline_id=sl.id, wrestler_id=b.id, role="antagonist")])
    db.add(WrestlerRelationshipDB(world_id="w1", wrestler1_id=a.id, wrestler2_id=b.id,
                                  rivalry_heat=rivalry))
    show = ShowDB(world_id="w1", federation_id=fed.id, name="Mayhem", show_type=show_type,
                  game_date="2026-03-01")
    db.add(show)
    db.flush()
    match = MatchDB(world_id="w1", winner_id=a.id, match_rating=rating, is_completed=True,
                    stipulation=stipulation)
    db.add(match)
    db.flush()
    position = segments if main_event else 1
    for pos in range(1, segments + 1):
        if pos == position:
            db.add(ShowSegmentDB(show_id=show.id, match_id=match.id, position=pos, segment_type="match"))
        else:
            other = MatchDB(world_id="w1", is_completed=True)
            db.add(other)
            db.flush()
            db.add(ShowSegmentDB(show_id=show.id, match_id=other.id, position=pos, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=match.id, wrestler_id=a.id, role="competitor", is_winner=True),
                MatchParticipantDB(match_id=match.id, wrestler_id=b.id, role="competitor", is_winner=False)])
    db.flush()
    return sl, match, a, b


def test_climax_main_event_ends_the_feud_and_pays_the_winner(db):
    sl, match, ace, brute = _setup(db)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    db.refresh(sl)
    assert sl.status == "resolved"
    assert sl.end_date == "2026-03-01"
    assert sl.planned_blowoff == "Ace beat Brute to end it at Mayhem"
    assert ace.popularity == 58 and ace.morale == 78
    assert brute.popularity == 47 and brute.morale == 65
    rel = db.query(WrestlerRelationshipDB).one()
    assert rel.rivalry_heat == 30
    log = db.query(GameNarrativeLogDB).filter_by(event_type="storyline_blowoff").one()
    assert log.importance == 8


def test_great_match_protects_the_loser(db):
    sl, match, ace, brute = _setup(db, rating=4.25)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert brute.popularity == 50 and brute.morale == 70
    assert sl.ai_notes["blowoff"]["loser_protected"] is True


def test_climax_feud_on_a_midcard_tv_match_keeps_building(db):
    sl, match, *_ = _setup(db, main_event=False, heat=81)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status == "climax"
    assert sl.heat > 81


def test_stipulation_match_ends_a_climax_feud_anywhere_on_the_card(db):
    sl, match, *_ = _setup(db, main_event=False, stipulation="Steel Cage")
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status == "resolved"


def test_title_match_label_alone_is_not_a_stipulation(db):
    sl, match, *_ = _setup(db, main_event=False, stipulation="Title Match")
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status == "climax"


def test_hot_active_feud_ends_at_a_ppv(db):
    sl, match, *_ = _setup(db, show_type="ppv", status="active", heat=70, main_event=False)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status == "resolved"


def test_lukewarm_active_feud_survives_a_ppv(db):
    sl, match, *_ = _setup(db, show_type="ppv", status="active", heat=60, main_event=False)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status == "active"


def test_alliances_are_never_settled_by_a_match(db):
    sl, match, *_ = _setup(db, stype="alliance")
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.status != "resolved"


def test_championship_chase_names_the_title_change(db):
    sl, match, ace, brute = _setup(db, stype="championship_chase")
    title = ChampionshipDB(world_id="w1", federation_id=sl.federation_id, name="World Title",
                           current_holder_id=ace.id)
    db.add(title)
    db.flush()
    match.is_title_match = True
    match.championship_id = title.id
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    assert sl.planned_blowoff.startswith("Ace won the title from Brute")


def test_legacy_title_chase_qualifies_for_blowoff_and_title_copy(db):
    sl, match, ace, brute = _setup(db, stype="title_chase")
    title = ChampionshipDB(world_id="w1", federation_id=sl.federation_id, name="World Title",
                           current_holder_id=ace.id)
    db.add(title)
    db.flush()
    match.is_title_match = True
    match.championship_id = title.id
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    db.refresh(sl)
    assert sl.status == "resolved"
    assert sl.end_date == "2026-03-01"
    assert sl.planned_blowoff.startswith("Ace won the title from Brute")


def test_resolved_storyline_shows_its_ending_in_the_api(db):
    from api_gateway.routes.storyline_routes import _storyline_response
    sl, match, *_ = _setup(db)
    svc.check_match_storyline_triggers(db, match, "2026-03-01")
    body = _storyline_response(sl, [])
    assert body.resolution == "Ace beat Brute to end it at Mayhem"
    assert body.end_date == "2026-03-01"
    assert body.blowoff["winner_popularity"] == 8
