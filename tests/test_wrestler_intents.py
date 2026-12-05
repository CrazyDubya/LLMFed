"""Wrestler intents: agency actions become requests for the booker, with caps and expiry."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import intent_service
from game_service.character_agent import tick_character_agency
from game_service.lifecycle_constants import (
    INTENT_EXPIRY_DAYS,
    INTENT_MAX_PER_FED_PER_WEEK,
)
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.world_service import create_world
from models.game_models import (
    Base,
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    WrestlerIntentDB,
)

DATE = "2026-03-02"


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
    made = create_world(db, "Intents", world_config={"seed": 7})
    db.commit()
    return made


def _fed_with_title(db, world):
    for fed in db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id):
        has_title = db.query(ChampionshipDB).filter_by(
            federation_id=fed.id, is_active=True, is_tag_team=False,
        ).count()
        if has_title and len(intent_service.roster(db, world.id, fed.id)) >= 6:
            return fed
    pytest.skip("generated world has no federation with a singles title and a roster")


def _roster(db, world, fed):
    return intent_service.roster(db, world.id, fed.id)


def test_action_map_covers_requests_and_skips_flavor():
    assert intent_service.INTENT_MAP["demand_title_shot"] == "title_shot"
    assert intent_service.INTENT_MAP["form_alliance"] == "alliance_proposal"
    for flavor in ("cut_promo", "train_and_improve", "social_media_tirade", "mentor_young_talent"):
        assert flavor not in intent_service.INTENT_MAP
    assert set(intent_service.INTENT_MAP.values()) <= set(intent_service.INTENT_TYPES)


def test_flavor_action_makes_no_request(db, world):
    fed = _fed_with_title(db, world)
    wrestler = _roster(db, world, fed)[0]
    assert intent_service.intent_from_action(db, world.id, wrestler, "cut_promo", DATE) is None
    assert db.query(WrestlerIntentDB).count() == 0


def test_title_shot_targets_a_title_the_wrestler_does_not_hold(db, world):
    fed = _fed_with_title(db, world)
    wrestler = next(w for w in _roster(db, world, fed) if not db.query(ChampionshipDB).filter_by(
        current_holder_id=w.id).count())
    intent = intent_service.intent_from_action(db, world.id, wrestler, "demand_title_shot", DATE,
                                               reasoning="I am owed this")
    assert intent is not None
    assert intent.intent_type == "title_shot"
    assert intent.status == "pending"
    assert intent.source == "agent"
    assert intent.federation_id == fed.id
    title = db.get(ChampionshipDB, intent.championship_id)
    assert title.federation_id == fed.id and title.current_holder_id != wrestler.id
    assert intent.payload == {"action": "demand_title_shot", "reasoning": "I am owed this"}


def test_challenge_above_targets_a_more_popular_rosterman(db, world):
    fed = _fed_with_title(db, world)
    wrestlers = sorted(_roster(db, world, fed), key=lambda w: w.popularity)
    low = wrestlers[0]
    intent = intent_service.intent_from_action(db, world.id, low, "challenge_someone_above", DATE)
    target = db.get(GameWrestlerDB, intent.target_wrestler_id)
    assert intent.intent_type == "challenge"
    assert target.popularity > low.popularity


def test_feud_and_alliance_pick_by_alignment(db, world):
    fed = _fed_with_title(db, world)
    wrestlers = _roster(db, world, fed)
    wrestlers[1].alignment = "heel" if wrestlers[0].alignment == "face" else "face"
    db.flush()
    first = wrestlers[0]
    feud = intent_service.intent_from_action(db, world.id, first, "call_out_specific_rival", DATE)
    assert feud.intent_type == "feud_proposal"
    assert db.get(GameWrestlerDB, feud.target_wrestler_id).alignment != first.alignment

    second = next(w for w in wrestlers[2:] if any(
        o.alignment == w.alignment and o.id != w.id for o in wrestlers))
    ally = intent_service.intent_from_action(db, world.id, second, "form_alliance", DATE)
    assert ally.intent_type == "alliance_proposal"
    assert db.get(GameWrestlerDB, ally.target_wrestler_id).alignment == second.alignment


def test_stipulation_challenge_needs_a_rival_on_the_roster(db, world):
    fed = _fed_with_title(db, world)
    a, b = _roster(db, world, fed)[:2]
    assert intent_service.intent_from_action(db, world.id, a, "demand_stipulation_match", DATE) is None
    intent = intent_service.intent_from_action(db, world.id, a, "demand_stipulation_match", DATE,
                                               rival_id=b.id)
    assert intent.target_wrestler_id == b.id
    assert intent.payload["stipulation"] in intent_service.DEFAULT_STIPULATIONS


def test_one_open_request_per_wrestler(db, world):
    fed = _fed_with_title(db, world)
    wrestler = _roster(db, world, fed)[0]
    first = intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE)
    assert first is not None
    assert intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is None
    first.status = "denied"
    db.flush()
    assert intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is not None


def test_weekly_cap_per_federation(db, world):
    fed = _fed_with_title(db, world)
    wrestlers = _roster(db, world, fed)
    made = [intent_service.create_intent(db, world.id, w.id, "match_request", DATE) for w in wrestlers]
    assert sum(1 for i in made if i is not None) == INTENT_MAX_PER_FED_PER_WEEK
    # A week later the window has moved on.
    spare = next(w for w, i in zip(wrestlers, made) if i is None)
    assert intent_service.create_intent(db, world.id, spare.id, "match_request", "2026-03-09") is not None


def test_create_intent_validates(db, world):
    fed = _fed_with_title(db, world)
    a, b = _roster(db, world, fed)[:2]
    with pytest.raises(ValueError):
        intent_service.create_intent(db, world.id, a.id, "bribe_the_ref", DATE)
    with pytest.raises(ValueError):
        intent_service.create_intent(db, world.id, a.id, "challenge", DATE)
    with pytest.raises(ValueError):
        intent_service.create_intent(db, world.id, a.id, "challenge", DATE, target_wrestler_id=a.id)
    with pytest.raises(ValueError):
        intent_service.create_intent(db, world.id, a.id, "match_request", DATE, source="ref")


def test_no_contract_no_request(db, world):
    fed = _fed_with_title(db, world)
    wrestler = _roster(db, world, fed)[0]
    db.query(ContractDB).filter_by(wrestler_id=wrestler.id).update({"status": "expired"})
    db.flush()
    assert intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is None


def test_pending_requests_expire(db, world):
    fed = _fed_with_title(db, world)
    a, b = _roster(db, world, fed)[:2]
    old = intent_service.create_intent(db, world.id, a.id, "match_request", "2026-03-01")
    granted = intent_service.create_intent(db, world.id, b.id, "match_request", "2026-03-01")
    granted.status = "granted"
    db.flush()
    day_before = f"2026-03-{1 + INTENT_EXPIRY_DAYS - 1:02d}"
    assert intent_service.expire_intents(db, world.id, day_before) == []
    expiry_day = f"2026-03-{1 + INTENT_EXPIRY_DAYS:02d}"
    assert intent_service.expire_intents(db, world.id, expiry_day) == [old]
    assert old.status == "expired" and old.resolved_date == expiry_day
    assert granted.status == "granted"


def test_agency_tick_turns_requests_into_intents(db, world, monkeypatch):
    fed = _fed_with_title(db, world)
    wrestler = _roster(db, world, fed)[0]
    wrestler.popularity = 80
    others = db.query(GameWrestlerDB).filter(GameWrestlerDB.id != wrestler.id,
                                             GameWrestlerDB.world_id == world.id)
    others.update({"popularity": 10}, synchronize_session=False)
    db.flush()
    monkeypatch.setattr("game_service.character_agent.random.random", lambda: 0.0)
    monkeypatch.setattr(
        "game_service.character_agent._character_decide",
        lambda *a, **k: {"action": "demand_title_shot", "reasoning": "It's my time"},
    )
    events = tick_character_agency(db, world.id, DATE)
    assert len(events) == 1 and events[0].endswith("(asked the booker)")
    intent = db.query(WrestlerIntentDB).one()
    assert intent.wrestler_id == wrestler.id and intent.intent_type == "title_shot"


def test_branch_round_trip_keeps_intents(db, world):
    fed = _fed_with_title(db, world)
    a, b = _roster(db, world, fed)[:2]
    intent_service.create_intent(db, world.id, a.id, "challenge", DATE, target_wrestler_id=b.id,
                                 payload={"stipulation": "cage"})
    db.commit()
    snapshot = create_snapshot(db, world.id)["data"]
    branch_id = restore_snapshot(db, snapshot)["world_id"]
    db.commit()
    copied = db.query(WrestlerIntentDB).filter_by(world_id=branch_id).one()
    original = db.query(WrestlerIntentDB).filter_by(world_id=world.id).one()
    assert copied.id != original.id
    assert copied.wrestler_id not in (a.id, b.id)
    assert db.get(GameWrestlerDB, copied.wrestler_id).name == a.name
    assert db.get(GameWrestlerDB, copied.target_wrestler_id).name == b.name
    assert db.get(GameFederationDB, copied.federation_id).world_id == branch_id
    assert copied.payload == {"stipulation": "cage"}
