"""Wrestler intents: agency actions become requests for the booker, with caps and expiry."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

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
async def world(db):
    made = await create_world(db, "Intents", world_config={"seed": 7})
    await db.commit()
    return made


async def _fed_with_title(db, world):
    for fed in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id)):
        has_title = (await db.scalar(select(func.count()).select_from(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True, is_tag_team=False)) or 0)
        if has_title and len(await intent_service.roster(db, world.id, fed.id)) >= 6:
            return fed
    pytest.skip("generated world has no federation with a singles title and a roster")


async def _roster(db, world, fed):
    return await intent_service.roster(db, world.id, fed.id)


def test_action_map_covers_requests_and_skips_flavor():
    assert intent_service.INTENT_MAP["demand_title_shot"] == "title_shot"
    assert intent_service.INTENT_MAP["form_alliance"] == "alliance_proposal"
    for flavor in ("cut_promo", "train_and_improve", "social_media_tirade", "mentor_young_talent"):
        assert flavor not in intent_service.INTENT_MAP
    assert set(intent_service.INTENT_MAP.values()) <= set(intent_service.INTENT_TYPES)


async def test_flavor_action_makes_no_request(db, world):
    fed = await _fed_with_title(db, world)
    wrestler = (await _roster(db, world, fed))[0]
    assert await intent_service.intent_from_action(db, world.id, wrestler, "cut_promo", DATE) is None
    assert (await db.scalar(select(func.count()).select_from(WrestlerIntentDB)) or 0) == 0


async def test_title_shot_targets_a_title_the_wrestler_does_not_hold(db, world):
    fed = await _fed_with_title(db, world)
    wrestler = await anext(w for w in await _roster(db, world, fed) if not (await db.scalar(select(func.count()).select_from(ChampionshipDB).filter_by(current_holder_id=w.id)) or 0))
    intent = await intent_service.intent_from_action(db, world.id, wrestler, "demand_title_shot", DATE,
                                               reasoning="I am owed this")
    assert intent is not None
    assert intent.intent_type == "title_shot"
    assert intent.status == "pending"
    assert intent.source == "agent"
    assert intent.federation_id == fed.id
    title = await db.get(ChampionshipDB, intent.championship_id)
    assert title.federation_id == fed.id and title.current_holder_id != wrestler.id
    assert intent.payload == {"action": "demand_title_shot", "reasoning": "I am owed this"}


async def test_challenge_above_targets_a_more_popular_rosterman(db, world):
    fed = await _fed_with_title(db, world)
    wrestlers = sorted(await _roster(db, world, fed), key=lambda w: w.popularity)
    low = wrestlers[0]
    intent = await intent_service.intent_from_action(db, world.id, low, "challenge_someone_above", DATE)
    target = await db.get(GameWrestlerDB, intent.target_wrestler_id)
    assert intent.intent_type == "challenge"
    assert target.popularity > low.popularity


async def test_feud_and_alliance_pick_by_alignment(db, world):
    fed = await _fed_with_title(db, world)
    wrestlers = await _roster(db, world, fed)
    wrestlers[1].alignment = "heel" if wrestlers[0].alignment == "face" else "face"
    await db.flush()
    first = wrestlers[0]
    feud = await intent_service.intent_from_action(db, world.id, first, "call_out_specific_rival", DATE)
    assert feud.intent_type == "feud_proposal"
    assert (await db.get(GameWrestlerDB, feud.target_wrestler_id)).alignment != first.alignment

    second = next(w for w in wrestlers[2:] if any(
        o.alignment == w.alignment and o.id != w.id for o in wrestlers))
    ally = await intent_service.intent_from_action(db, world.id, second, "form_alliance", DATE)
    assert ally.intent_type == "alliance_proposal"
    assert (await db.get(GameWrestlerDB, ally.target_wrestler_id)).alignment == second.alignment


async def test_stipulation_challenge_needs_a_rival_on_the_roster(db, world):
    fed = await _fed_with_title(db, world)
    a, b = (await _roster(db, world, fed))[:2]
    assert await intent_service.intent_from_action(db, world.id, a, "demand_stipulation_match", DATE) is None
    intent = await intent_service.intent_from_action(db, world.id, a, "demand_stipulation_match", DATE,
                                               rival_id=b.id)
    assert intent.target_wrestler_id == b.id
    assert intent.payload["stipulation"] in intent_service.DEFAULT_STIPULATIONS


async def test_one_open_request_per_wrestler(db, world):
    fed = await _fed_with_title(db, world)
    wrestler = (await _roster(db, world, fed))[0]
    first = await intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE)
    assert first is not None
    assert await intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is None
    first.status = "denied"
    await db.flush()
    assert await intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is not None


async def test_weekly_cap_per_federation(db, world):
    fed = await _fed_with_title(db, world)
    wrestlers = await _roster(db, world, fed)
    made = [await intent_service.create_intent(db, world.id, w.id, "match_request", DATE) for w in wrestlers]
    assert sum(1 for i in made if i is not None) == INTENT_MAX_PER_FED_PER_WEEK
    # A week later the window has moved on.
    spare = next(w for w, i in zip(wrestlers, made) if i is None)
    assert await intent_service.create_intent(db, world.id, spare.id, "match_request", "2026-03-09") is not None


async def test_create_intent_validates(db, world):
    fed = await _fed_with_title(db, world)
    a, b = (await _roster(db, world, fed))[:2]
    with pytest.raises(ValueError):
        await intent_service.create_intent(db, world.id, a.id, "bribe_the_ref", DATE)
    with pytest.raises(ValueError):
        await intent_service.create_intent(db, world.id, a.id, "challenge", DATE)
    with pytest.raises(ValueError):
        await intent_service.create_intent(db, world.id, a.id, "challenge", DATE, target_wrestler_id=a.id)
    with pytest.raises(ValueError):
        await intent_service.create_intent(db, world.id, a.id, "match_request", DATE, source="ref")


async def test_no_contract_no_request(db, world):
    fed = await _fed_with_title(db, world)
    wrestler = (await _roster(db, world, fed))[0]
    (await db.execute(update(ContractDB).filter_by(wrestler_id=wrestler.id).values({"status": "expired"}))).rowcount
    await db.flush()
    assert await intent_service.create_intent(db, world.id, wrestler.id, "match_request", DATE) is None


async def test_pending_requests_expire(db, world):
    fed = await _fed_with_title(db, world)
    a, b = (await _roster(db, world, fed))[:2]
    old = await intent_service.create_intent(db, world.id, a.id, "match_request", "2026-03-01")
    granted = await intent_service.create_intent(db, world.id, b.id, "match_request", "2026-03-01")
    granted.status = "granted"
    await db.flush()
    day_before = f"2026-03-{1 + INTENT_EXPIRY_DAYS - 1:02d}"
    assert await intent_service.expire_intents(db, world.id, day_before) == []
    expiry_day = f"2026-03-{1 + INTENT_EXPIRY_DAYS:02d}"
    assert await intent_service.expire_intents(db, world.id, expiry_day) == [old]
    assert old.status == "expired" and old.resolved_date == expiry_day
    assert granted.status == "granted"


async def test_agency_tick_turns_requests_into_intents(db, world, monkeypatch):
    fed = await _fed_with_title(db, world)
    wrestler = (await _roster(db, world, fed))[0]
    wrestler.popularity = 80
    await db.execute(
        update(GameWrestlerDB)
        .where(GameWrestlerDB.id != wrestler.id, GameWrestlerDB.world_id == world.id)
        .values(popularity=10)
        .execution_options(synchronize_session=False)
    )
    await db.flush()
    monkeypatch.setattr("game_service.character_agent.random.random", lambda: 0.0)

    async def _fake_decide(*a, **k):
        return {"action": "demand_title_shot", "reasoning": "It's my time"}

    monkeypatch.setattr(
        "game_service.character_agent._character_decide",
        _fake_decide,
    )
    events = await tick_character_agency(db, world.id, DATE)
    assert len(events) == 1 and events[0].endswith("(asked the booker)")
    intent = (await db.scalars(select(WrestlerIntentDB))).one()
    assert intent.wrestler_id == wrestler.id and intent.intent_type == "title_shot"


async def test_branch_round_trip_keeps_intents(db, world):
    fed = await _fed_with_title(db, world)
    a, b = (await _roster(db, world, fed))[:2]
    await intent_service.create_intent(db, world.id, a.id, "challenge", DATE, target_wrestler_id=b.id,
                                 payload={"stipulation": "cage"})
    await db.commit()
    snapshot = (await create_snapshot(db, world.id))["data"]
    branch_id = (await restore_snapshot(db, snapshot))["world_id"]
    await db.commit()
    copied = (await db.scalars(select(WrestlerIntentDB).filter_by(world_id=branch_id))).one()
    original = (await db.scalars(select(WrestlerIntentDB).filter_by(world_id=world.id))).one()
    assert copied.id != original.id
    assert copied.wrestler_id not in (a.id, b.id)
    assert (await db.get(GameWrestlerDB, copied.wrestler_id)).name == a.name
    assert (await db.get(GameWrestlerDB, copied.target_wrestler_id)).name == b.name
    assert (await db.get(GameFederationDB, copied.federation_id)).world_id == branch_id
    assert copied.payload == {"stipulation": "cage"}
