"""The creative plan for player federations: drafting, roster sync, edits, drift and title shots."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import creative_plan_service as plan_service
from game_service import intent_service
from game_service.lifecycle_constants import VISION_MIN_ROSTER
from game_service.world_service import _create_player_federation, create_world
from models.game_models import (
    Base,
    BookingVisionDB,
    ChampionshipDB,
    ContractDB,
    GameWrestlerDB,
    PPVEventDB,
    WrestlerPushDB,
)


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
    made = create_world(db, "Creative", world_config={"seed": 3, "intergender": True})
    db.commit()
    return made


@pytest.fixture
def fed(db, world):
    return _create_player_federation(db, world.id, {"federation_name": "Summit Wrestling"})


def _sign(db, world, fed, name, popularity=50):
    w = GameWrestlerDB(world_id=world.id, name=name, popularity=popularity, age=30)
    db.add(w)
    db.flush()
    db.add(ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id,
                      start_date=world.current_game_date))
    db.flush()
    return w


def _full_roster(db, world, fed):
    signed = [_sign(db, world, fed, f"Worker {i}", popularity=80 - 10 * i) for i in range(VISION_MIN_ROSTER)]
    plan_service.sync_player_vision(db, fed, world.current_game_date)
    return signed, plan_service.get_vision(db, fed.id)


def _tier_of(vision, wid):
    return next((t for t, ids in vision.push_tiers.items() if wid in ids), None)


def test_new_player_federation_gets_an_empty_suggested_plan(db, world, fed):
    vision = plan_service.get_vision(db, fed.id)
    assert vision is not None and vision.identity
    assert not any(vision.push_tiers.values())
    assert vision.adaptation_log[-1]["reason"] == "drafted"


def test_plan_fills_in_once_the_roster_is_big_enough_and_push_rows_follow(db, world, fed):
    first = _sign(db, world, fed, "Early Bird")
    assert plan_service.sync_player_vision(db, fed, world.current_game_date) == []
    assert not any(plan_service.get_vision(db, fed.id).push_tiers.values())

    for i in range(VISION_MIN_ROSTER - 1):
        _sign(db, world, fed, f"Signing {i}")
    lines = plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert lines and "suggested creative plan" in lines[0]
    vision = plan_service.get_vision(db, fed.id)
    assert _tier_of(vision, first.id) is not None
    pushes = db.query(WrestlerPushDB).filter_by(federation_id=fed.id).count()
    assert pushes == VISION_MIN_ROSTER
    assert db.query(BookingVisionDB).filter_by(federation_id=fed.id).count() == 1


def test_drafting_does_not_move_the_world_random_sequence(db, world, fed):
    for i in range(VISION_MIN_ROSTER):
        _sign(db, world, fed, f"Signing {i}")
    random.seed(99)
    expected = [random.random() for _ in range(3)]
    random.seed(99)
    plan_service.draft_vision(db, fed, world.current_game_date, reason="test")
    assert [random.random() for _ in range(3)] == expected


def test_later_signings_are_penciled_in_and_departures_dropped(db, world, fed):
    signed, vision = _full_roster(db, world, fed)
    rookie = _sign(db, world, fed, "Rookie")
    plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert _tier_of(vision, rookie.id) == "midcard"
    assert db.query(WrestlerPushDB).filter_by(federation_id=fed.id, wrestler_id=rookie.id).one().push_tier == "midcard"
    assert "Rookie penciled in" in vision.adaptation_log[-1]["change"]

    db.query(ContractDB).filter_by(wrestler_id=signed[0].id).update({"status": "released"})
    plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert _tier_of(vision, signed[0].id) is None


def test_moving_a_wrestler_up_syncs_the_push_row_and_logs_it(db, world, fed):
    signed, vision = _full_roster(db, world, fed)
    low = signed[-1]
    plan_service.update_vision(db, fed, vision, {"tiers": {low.id: "main_event"}}, world.current_game_date)
    assert _tier_of(vision, low.id) == "main_event"
    push = db.query(WrestlerPushDB).filter_by(federation_id=fed.id, wrestler_id=low.id).one()
    assert push.push_tier == "main_event" and push.direction == "rising" and push.protected
    assert vision.adaptation_log[-1]["reason"] == "promoter"
    assert sum(ids.count(low.id) for ids in vision.push_tiers.values()) == 1


@pytest.mark.parametrize("bad, message", [
    ({"tiers": {"nobody": "midcard"}}, "isn't on your roster"),
    ({"tiers": {"SELF": "legend"}}, "unknown tier"),
    ({"title_pipelines": {"TITLE": {"next_challengers": ["HOLDER"]}}}, "can't challenge for their own"),
    ({"title_pipelines": {"TITLE": {"next_challengers": ["A", "B", "C", "D"]}}}, "up to 3"),
    ({"title_pipelines": {"elsewhere": {"next_challengers": []}}}, "isn't one of your active titles"),
    ({"planned_storylines": [{"wrestler_ids": ["A"], "type": "feud"}]}, "two to four"),
    ({"planned_storylines": [{"wrestler_ids": ["A", "B"], "target_ppv_id": "old"}]}, "upcoming PPVs"),
    ({"trajectories": {"A": {"status": "chiseled"}}}, "penciled or ink"),
    ({"planned_storylines": [{"wrestler_ids": ["A", "B"], "status": "chiseled"}]}, "penciled, ink"),
])
def test_bad_edits_are_refused_and_change_nothing(db, world, fed, bad, message):
    signed, vision = _full_roster(db, world, fed)
    title = db.query(ChampionshipDB).filter_by(federation_id=fed.id, division="open").one()
    title.current_holder_id = signed[0].id
    db.add(PPVEventDB(id="old", world_id=world.id, federation_id=fed.id, name="Gone", scheduled_date="2000-01-01"))
    db.flush()
    ids = {"SELF": signed[1].id, "HOLDER": signed[0].id, "TITLE": title.id,
           "A": signed[1].id, "B": signed[2].id, "C": signed[3].id, "D": signed[0].id}

    def fill(value):
        if isinstance(value, dict):
            return {ids.get(k, k): fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [fill(v) for v in value]
        return ids.get(value, value)

    before = {t: list(v) for t, v in vision.push_tiers.items()}
    changes = {"tiers": {signed[-1].id: "main_event"}, **fill(bad)} if "tiers" not in bad else fill(bad)
    with pytest.raises(ValueError, match=message):
        plan_service.update_vision(db, fed, vision, changes, world.current_game_date)
    assert vision.push_tiers == before


def test_pipelines_storylines_and_trajectories_are_saved(db, world, fed):
    signed, vision = _full_roster(db, world, fed)
    title = db.query(ChampionshipDB).filter_by(federation_id=fed.id, division="open").one()
    db.add(PPVEventDB(id="ppv", world_id=world.id, federation_id=fed.id, name="Summit Slam",
                      scheduled_date="2099-01-01"))
    db.flush()
    plan_service.update_vision(db, fed, vision, {
        "identity": "  The workrate company ",
        "title_pipelines": {title.id: {"next_challengers": [signed[2].id, signed[1].id], "planned_reign_weeks": 12}},
        "planned_storylines": [{"wrestler_ids": [signed[0].id, signed[3].id], "type": "feud",
                                "target_ppv_id": "ppv", "notes": "Build to the big one"}],
        "trajectories": {signed[3].id: {"direction": "rising", "target_tier": "upper_midcard", "status": "ink"}},
    }, world.current_game_date)
    plan = plan_service.serialize(db, fed, vision, world.current_game_date)
    assert plan["identity"] == "The workrate company"
    pipeline = next(p for p in plan["title_pipelines"] if p["championship_id"] == title.id)
    assert [c["name"] for c in pipeline["next_challengers"]] == [signed[2].name, signed[1].name]
    assert pipeline["planned_reign_weeks"] == 12
    assert plan["planned_storylines"][0]["target_ppv_name"] == "Summit Slam"
    assert any(t["wrestler_id"] == signed[3].id and t["status"] == "ink" for t in plan["trajectories"])


def test_adapted_storyline_statuses_can_be_sent_back(db, world, fed):
    """Injury and departure adaptation marks plans delayed or cancelled; a later edit must not reject them."""
    signed, vision = _full_roster(db, world, fed)
    plan_service.update_vision(db, fed, vision, {"planned_storylines": [
        {"wrestler_ids": [signed[0].id, signed[1].id], "status": "delayed"},
        {"wrestler_ids": [signed[2].id, signed[3].id], "status": "cancelled"},
    ]}, world.current_game_date)
    assert [p["status"] for p in vision.planned_storylines] == ["delayed", "cancelled"]


def test_drift_warnings_name_hot_and_cold_acts(db, world, fed):
    signed, vision = _full_roster(db, world, fed)
    plan_service.update_vision(db, fed, vision, {"tiers": {signed[0].id: "jobber", signed[-1].id: "main_event"}},
                               world.current_game_date)
    signed[0].popularity, signed[-1].popularity = 80, 40
    warnings = {w["wrestler_id"]: w for w in plan_service.serialize(
        db, fed, vision, world.current_game_date)["drift_warnings"]}
    assert warnings[signed[0].id]["kind"] == "hot"
    cold = warnings[signed[-1].id]
    assert cold["kind"] == "cold" and "30 below what that tier expects (70)" in cold["message"]


def test_granted_title_shot_moves_the_wrestler_to_the_front_of_the_line(db, world, fed):
    signed, vision = _full_roster(db, world, fed)
    title = db.query(ChampionshipDB).filter_by(federation_id=fed.id, division="open").one()
    title.current_holder_id = signed[0].id
    plan_service.update_vision(db, fed, vision, {"title_pipelines": {
        title.id: {"next_challengers": [signed[1].id, signed[2].id, signed[3].id]}}}, world.current_game_date)
    rookie = _sign(db, world, fed, "Rookie")
    intent = intent_service.create_intent(db, world.id, rookie.id, "title_shot", world.current_game_date,
                                          federation_id=fed.id, championship_id=title.id, enforce_caps=False)
    intent_service.resolve_intent(db, intent, "grant", world.current_game_date)
    assert vision.title_pipelines[title.id]["next_challengers"] == [rookie.id, signed[1].id, signed[2].id]


def test_rivals_see_only_identity_and_goal(db, world, fed):
    shown = plan_service.public_identity(db, fed)
    assert set(shown) == {"federation_id", "name", "identity", "long_term_goal"}
