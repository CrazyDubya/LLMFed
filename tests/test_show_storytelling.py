"""Shared show storytelling serialization and spoiler protection tests."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import (
    feud_story, intent_service, live_show_service as live, show_page_service as pages, show_service,
    show_storytelling,
)
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import Base, GameFederationDB, MatchDB, StorylineDB, StorylineParticipantDB


def _quiet(*_args, **_kwargs):
    return None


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
def world(db):
    w = create_world(db, "Storytelling", world_config={"seed": 42, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=w.id).order_by(GameFederationDB.id).all()
    fed = next(f for f in feds if len(intent_service.roster(db, w.id, f.id)) >= 6)
    return w, fed, intent_service.roster(db, w.id, fed.id)


def _book_two_matches(db, w, fed, roster, *, show_type="weekly", name="Story Night"):
    show = show_service.create_show(
        db, w.id, fed.id, name, show_type=show_type, game_date=w.current_game_date,
    )
    seg1 = show_service.book_match(db, show.id, w.id, [roster[0].id, roster[1].id], planned_winner_id=roster[0].id)
    seg2 = show_service.book_match(db, show.id, w.id, [roster[2].id, roster[3].id], planned_winner_id=roster[2].id)
    db.flush()
    return show, seg1, seg2


def test_serializer_enforces_spoiler_protection_on_unplayed_show_and_segments(db, world):
    w, fed, roster = world
    show, seg1, _seg2 = _book_two_matches(db, w, fed, roster, show_type="weekly")
    match1 = db.get(MatchDB, seg1.match_id)

    # Seed storytelling fields even though the show and match haven't completed.
    seg1.crowd_reaction = "pop"
    match1.notes = {
        "story": {"beats": ["shine", "heat"], "finish_fit": "clean", "rating_change": 0.25},
        "order": {"kind": "war_games", "entries": [{"id": roster[0].id, "name": roster[0].name, "minute": 0}]},
    }
    show.quarter_hours = [{"segment_id": seg1.id, "minute": 15, "label": "Opener", "viewers": 1200000, "delta": 50000}]
    show.audience_impact = {"house_show": True, "region": "Midwest", "rust_shaken_off": [], "pairings": []}
    db.flush()

    assert show_storytelling.segment_storytelling(seg1, match1, completed=False) == {}
    assert show_storytelling.match_storytelling(match1, completed=False) == {}
    assert show_storytelling.match_storytelling(match1, completed=True) == {}  # match.is_completed is still False

    show_data = show_storytelling.show_storytelling(db, show)
    assert show_data["quarter_hours"] is None
    assert show_data["house_report"] is None
    assert show_data["hype"] == []


def test_serializer_returns_all_fields_for_completed_show_and_match(db, world):
    w, fed, roster = world
    show, seg1, _seg2 = _book_two_matches(db, w, fed, roster, show_type="house_show", name="House Tour")
    match1 = db.get(MatchDB, seg1.match_id)

    seg1.crowd_reaction = "rejected"
    match1.is_completed = True
    match1.match_rating = 4.2
    match1.crowd_heat = 82
    match1.finish_type = "pinfall"
    match1.notes = {
        "story": {"beats": ["shine", "comeback"], "finish_fit": "payoff", "rating_change": 0.3},
        "order": {
            "kind": "elimination_chamber",
            "entries": [{"id": roster[0].id, "name": roster[0].name, "minute": 0}],
            "eliminations": [{
                "id": roster[1].id, "name": roster[1].name, "by_id": roster[0].id,
                "by_name": roster[0].name, "minute": 12, "how": "pinfall",
            }],
        },
    }
    show.is_completed = True
    show.quarter_hours = [{"segment_id": seg1.id, "minute": 15, "label": "Opener", "viewers": 1200000, "delta": 50000}]
    show.audience_impact = {
        "house_show": True,
        "region": "Northeast",
        "rust_shaken_off": [roster[0].name],
        "pairings": [{
            "match_id": match1.id,
            "wrestler_ids": [roster[0].id, roster[1].id],
            "wrestlers": [roster[0].name, roster[1].name],
            "rating": 4.2,
            "verdict": "worth a TV slot",
        }],
        "private_gate": 99999,
    }
    db.flush()

    seg_data = show_storytelling.segment_storytelling(
        seg1, match1, completed=True, winner_name=roster[0].name, fan_mix={"smark": 5000},
    )
    assert seg_data["crowd_reaction"] == "rejected"
    assert seg_data["story"]["beats"] == ["shine", "comeback"]
    assert seg_data["order"]["kind"] == "elimination_chamber"
    assert seg_data["chant"] == {
        "match_id": match1.id,
        "crowd_heat": 82,
        "rating": 4.2,
        "finish_type": "pinfall",
        "is_title_match": False,
        "stipulation": None,
        "winner_name": roster[0].name,
        "fan_mix": {"smark": 5000},
    }

    show_data = show_storytelling.show_storytelling(db, show)
    assert show_data["quarter_hours"] == show.quarter_hours
    assert show_data["house_report"] == {
        "region": "Northeast",
        "rust_shaken_off": [roster[0].name],
        "pairings": show.audience_impact["pairings"],
    }
    assert "private_gate" not in show_data["house_report"]


def test_live_show_view_exposes_storytelling_only_after_segments_and_show_complete(db, world):
    w, fed, roster = world
    show, seg1, seg2 = _book_two_matches(db, w, fed, roster, show_type="weekly")
    match1 = db.get(MatchDB, seg1.match_id)
    match2 = db.get(MatchDB, seg2.match_id)

    # Start live show: nothing has run yet.
    view = live.start(db, w, show)
    assert view["quarter_hours"] is None
    assert view["house_report"] is None
    for row in view["segments"]:
        assert "crowd_reaction" not in row
        assert "story" not in row
        assert "order" not in row
        assert "chant" not in row

    # Step 1: first match completes, second match still waiting.
    view = live.step(db, w, show, _quiet)
    db.flush()
    # Attach explicit order metadata on match1 to verify propagation.
    match1.notes = {
        **(match1.notes or {}),
        "order": {"kind": "war_games", "entries": [{"id": roster[0].id, "name": roster[0].name, "minute": 0}]},
    }
    match2.notes = {
        "story": {"beats": ["shine"], "finish_fit": "clean", "rating_change": 0.1},
        "order": {"kind": "war_games", "entries": [{"id": roster[2].id, "name": roster[2].name, "minute": 0}]},
    }
    db.flush()

    view = live.view(db, show)
    done_row, next_row = view["segments"]
    assert done_row["status"] == "done"
    assert done_row["crowd_reaction"] == done_row["crowd"]
    assert "story" in done_row
    assert done_row["order"]["kind"] == "war_games"
    assert done_row["chant"]["match_id"] == match1.id
    assert next_row["status"] == "next"
    assert "crowd_reaction" not in next_row
    assert "story" not in next_row
    assert "order" not in next_row
    assert "chant" not in next_row
    assert view["quarter_hours"] is None
    assert view["house_report"] is None

    # Step 2: show finishes -> quarter_hours now populated for weekly TV show.
    view = live.step(db, w, show, _quiet)
    assert view["status"] == "finished"
    assert view["quarter_hours"] is not None and len(view["quarter_hours"]) >= 1
    assert all("crowd_reaction" in s and "story" in s and "order" in s and "chant" in s for s in view["segments"])


def test_live_show_house_show_exposes_house_report_when_finished(db, world):
    w, fed, roster = world
    show, _seg1, _seg2 = _book_two_matches(db, w, fed, roster, show_type="house_show", name="Live House")
    view = live.start(db, w, show)
    assert view["house_report"] is None
    while view["status"] == "live":
        view = live.step(db, w, show, _quiet)
    assert view["status"] == "finished"
    assert view["house_report"] is not None
    assert "pairings" in view["house_report"]


def test_show_page_exposes_hype_before_ppv_and_full_storytelling_after(db, world):
    w, fed, roster = world
    show, seg1, _seg2 = _book_two_matches(db, w, fed, roster, show_type="ppv", name="Grand Slam")

    feud = StorylineDB(
        world_id=w.id, federation_id=fed.id, name="Rivalry of the Year",
        status="active", heat=85, storyline_type="feud",
    )
    db.add(feud)
    db.flush()
    db.add(StorylineParticipantDB(storyline_id=feud.id, wrestler_id=roster[0].id, role="protagonist"))
    db.add(StorylineParticipantDB(storyline_id=feud.id, wrestler_id=roster[1].id, role="antagonist"))
    db.flush()
    feud_story.write_package(db, feud, show)
    db.flush()

    # Upcoming PPV: hype package is visible, spoilers are omitted.
    upcoming = pages.show_page(db, show)
    assert upcoming["status"] == "upcoming"
    assert len(upcoming["hype"]) == 1
    assert upcoming["hype"][0]["storyline_id"] == feud.id
    assert upcoming["quarter_hours"] is None
    assert upcoming["house_report"] is None
    for row in upcoming["segments"]:
        assert "crowd_reaction" not in row
        assert "story" not in row
        assert "order" not in row
        assert "chant" not in row

    # After simulation: full storytelling fields are present.
    simulate_show(db, show, w, _quiet)
    match1 = db.get(MatchDB, seg1.match_id)
    match1.notes = {
        **(match1.notes or {}),
        "order": {"kind": "war_games", "entries": [{"id": roster[0].id, "name": roster[0].name, "minute": 0}]},
    }
    db.flush()

    completed = pages.show_page(db, show)
    assert completed["status"] == "completed"
    assert len(completed["hype"]) == 1
    assert all("crowd_reaction" in s and "story" in s and "order" in s and "chant" in s for s in completed["segments"])
    assert completed["segments"][0]["order"]["kind"] == "war_games"
    assert completed["segments"][0]["chant"]["match_id"] == match1.id


def test_show_page_exposes_quarter_hours_for_tv_and_house_report_for_house_show(db, world):
    w, fed, roster = world
    tv_show, _, _ = _book_two_matches(db, w, fed, roster, show_type="weekly", name="TV Night")
    simulate_show(db, tv_show, w, _quiet)
    db.flush()
    tv_page = pages.show_page(db, tv_show)
    assert tv_page["quarter_hours"] is not None and len(tv_page["quarter_hours"]) >= 1
    assert tv_page["house_report"] is None

    house_show, _, _ = _book_two_matches(db, w, fed, roster, show_type="house_show", name="House Night")
    simulate_show(db, house_show, w, _quiet)
    db.flush()
    house_page = pages.show_page(db, house_show)
    assert house_page["house_report"] is not None
    assert "pairings" in house_page["house_report"]
