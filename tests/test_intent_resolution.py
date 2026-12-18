"""Booker answers to wrestler requests: NPC scoring, penalties, storylines and booking."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import intent_service, show_service
from game_service.lifecycle_constants import (
    INTENT_DENY_MORALE_BASE,
    INTENT_EXPIRE_MORALE_PENALTY,
    INTENT_EXPIRY_DAYS,
    INTENT_GRANT_THRESHOLD,
    INTENT_MAX_MATCHES_PER_SHOW,
)
from game_service.world_service import create_world
from models.game_models import (
    Base,
    BookingVisionDB,
    ChampionshipDB,
    GameFederationDB,
    MatchDB,
    MatchParticipantDB,
    ShowSegmentDB,
    StorylineDB,
    StorylineParticipantDB,
    WrestlerBackstoryDB,
    WrestlerHistoryDB,
    WrestlerIntentDB,
    WrestlerPushDB,
    WrestlerStatsDB,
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
    made = await create_world(db, "Answers", world_config={"seed": 11})
    await db.commit()
    return made


@pytest.fixture
async def fed(db, world):
    for candidate in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id)):
        title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=candidate.id, is_active=True, is_tag_team=False))).first()
        roster = await intent_service.roster(db, world.id, candidate.id)
        if title and len(roster) >= 6:
            title.current_holder_id = roster[-1].id
            await db.flush()
            return candidate
    pytest.skip("generated world has no federation with a singles title and six wrestlers")


async def _roster(db, world, fed):
    champs = {c.current_holder_id for c in await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id))}
    return [w for w in await intent_service.roster(db, world.id, fed.id) if w.id not in champs]


async def _set_push(db, fed, wrestler, tier):
    push = (await db.scalars(select(WrestlerPushDB).filter_by(federation_id=fed.id, wrestler_id=wrestler.id))).first()
    if push is None:
        push = WrestlerPushDB(world_id=fed.world_id, federation_id=fed.id, wrestler_id=wrestler.id)
        db.add(push)
    push.push_tier = tier
    await db.flush()


async def _set_ego_politics(db, wrestler, ego, politics):
    backstory = (await db.scalars(select(WrestlerBackstoryDB).filter_by(wrestler_id=wrestler.id))).first()
    if backstory is None:
        backstory = WrestlerBackstoryDB(wrestler_id=wrestler.id)
        db.add(backstory)
    backstory.real_personality = {**(backstory.real_personality or {}), "ego": ego}
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id))).first()
    if stats is None:
        stats = WrestlerStatsDB(wrestler_id=wrestler.id)
        db.add(stats)
    stats.backstage_politics = politics
    await db.flush()


async def _match_pairs(db, show):
    pairs = []
    for seg in await db.scalars(select(ShowSegmentDB).filter_by(show_id=show.id).order_by(ShowSegmentDB.position)):
        if seg.match_id:
            ids = {p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=seg.match_id))}
            pairs.append((ids, await db.get(MatchDB, seg.match_id), seg.position))
    return pairs


async def test_main_eventer_gets_a_challenge_and_a_jobber_does_not(db, world, fed):
    a, b, c = (await _roster(db, world, fed))[:3]
    for w, pop in ((a, 80), (b, 30), (c, 85)):
        w.popularity = pop
    await _set_push(db, fed, a, "main_event")
    await _set_push(db, fed, b, "jobber")
    await _set_ego_politics(db, a, 50, 50)
    await _set_ego_politics(db, b, 50, 50)
    star = await intent_service.create_intent(db, world.id, a.id, "challenge", DATE, target_wrestler_id=c.id)
    low = await intent_service.create_intent(db, world.id, b.id, "challenge", DATE, target_wrestler_id=c.id)
    assert (await intent_service.evaluate_intent(db, star))[0] == "grant"
    decision, score, note = await intent_service.evaluate_intent(db, low)
    assert decision == "deny" and score < INTENT_GRANT_THRESHOLD and str(INTENT_GRANT_THRESHOLD) in note


async def test_title_pipeline_tips_a_title_shot(db, world, fed):
    wrestler = (await _roster(db, world, fed))[0]
    wrestler.popularity = 60
    await _set_push(db, fed, wrestler, "upper_midcard")
    await _set_ego_politics(db, wrestler, 50, 50)
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, is_tag_team=False).where(ChampionshipDB.current_holder_id.isnot(None)))).first()
    intent = await intent_service.create_intent(db, world.id, wrestler.id, "title_shot", DATE,
                                          championship_id=title.id)
    vision = (await db.scalars(select(BookingVisionDB).filter_by(federation_id=fed.id))).first()
    if vision is None:
        vision = BookingVisionDB(world_id=world.id, federation_id=fed.id)
        db.add(vision)
    # The generated vision may already name this wrestler, so start from an empty pipeline.
    vision.title_pipelines = {}
    await db.flush()
    without = (await intent_service.evaluate_intent(db, intent))[1]
    vision.title_pipelines = {title.id: {"next_challengers": [wrestler.id]}}
    await db.flush()
    assert (await intent_service.evaluate_intent(db, intent))[1] == without + 25


async def test_deny_costs_morale_by_ego_and_politics_and_logs_history(db, world, fed):
    calm, diva = (await _roster(db, world, fed))[:2]
    await _set_ego_politics(db, calm, 0, 0)
    await _set_ego_politics(db, diva, 100, 100)
    assert await intent_service.deny_morale_cost(db, calm) == INTENT_DENY_MORALE_BASE
    assert await intent_service.deny_morale_cost(db, diva) == INTENT_DENY_MORALE_BASE + 4 + 2
    diva.morale = 70
    intent = await intent_service.create_intent(db, world.id, diva.id, "match_request", DATE)
    await intent_service.resolve_intent(db, intent, "deny", DATE, note="Not this week")
    assert (intent.status, intent.resolved_date, intent.resolution_note) == ("denied", DATE, "Not this week")
    assert diva.morale == 70 - (INTENT_DENY_MORALE_BASE + 6)
    entry = (await db.scalars(select(WrestlerHistoryDB).filter_by(wrestler_id=diva.id, event_type="request_denied"))).one()
    assert entry.details == {"intent_id": intent.id, "intent_type": "match_request"}
    with pytest.raises(ValueError):
        await intent_service.resolve_intent(db, intent, "grant", DATE)
    with pytest.raises(ValueError):
        await intent_service.resolve_intent(db, await intent_service.create_intent(
            db, world.id, calm.id, "match_request", DATE), "maybe", DATE)


@pytest.mark.parametrize("intent_type,storyline_type", [
    ("feud_proposal", "feud"), ("alliance_proposal", "alliance"),
])
async def test_granted_pitch_starts_a_storyline(db, world, fed, intent_type, storyline_type):
    a, b = (await _roster(db, world, fed))[:2]
    intent = await intent_service.create_intent(db, world.id, a.id, intent_type, DATE, target_wrestler_id=b.id)
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert intent.status == "fulfilled"
    storyline = await db.get(StorylineDB, intent.payload["storyline_id"])
    assert storyline.storyline_type == storyline_type and storyline.federation_id == fed.id
    members = {p.wrestler_id for p in await db.scalars(select(StorylineParticipantDB).filter_by(storyline_id=storyline.id))}
    assert members == {a.id, b.id}
    assert (await db.scalar(select(func.count()).select_from(WrestlerHistoryDB).filter_by(wrestler_id=a.id, event_type="request_granted")) or 0) == 1


async def test_npc_booker_answers_npc_federations_only(db, world, fed):
    a = (await _roster(db, world, fed))[0]
    intent = await intent_service.create_intent(db, world.id, a.id, "match_request", DATE)
    fed.is_npc = False
    await db.flush()
    assert await intent_service.resolve_npc_intents(db, world.id, DATE) == []
    assert intent.status == "pending"
    fed.is_npc = True
    await db.flush()
    assert await intent_service.resolve_npc_intents(db, world.id, DATE) == [intent]
    assert intent.status in ("granted", "denied")


async def test_player_match_requests_are_always_granted_by_npc_bookers(db, world, fed):
    a = (await _roster(db, world, fed))[0]
    await _set_push(db, fed, a, "jobber")
    a.popularity = 1
    intent = await intent_service.create_intent(db, world.id, a.id, "match_request", DATE, source="player")
    assert (await intent_service.evaluate_intent(db, intent))[0] == "grant"


async def test_expiry_costs_a_little_morale(db, world, fed):
    a = (await _roster(db, world, fed))[0]
    a.morale = 50
    await intent_service.create_intent(db, world.id, a.id, "match_request", "2026-03-01")
    await intent_service.expire_intents(db, world.id, f"2026-03-{1 + INTENT_EXPIRY_DAYS:02d}")
    assert a.morale == 50 - INTENT_EXPIRE_MORALE_PENALTY
    assert (await db.scalar(select(func.count()).select_from(WrestlerHistoryDB).filter_by(wrestler_id=a.id, event_type="request_ignored")) or 0) == 1


async def test_agents_never_file_for_a_players_wrestler(db, world, fed):
    a = (await _roster(db, world, fed))[0]
    a.is_npc = False
    await db.flush()
    assert await intent_service.intent_from_action(db, world.id, a, "issue_open_challenge", DATE) is None


async def _weekly_show(db, world, fed):
    show = await show_service.create_show(db, world.id, fed.id, "Weekly TV", game_date=world.current_game_date)
    await db.flush()
    return show


async def test_granted_title_shot_books_a_title_match_against_the_champion(db, world, fed):
    challenger = (await _roster(db, world, fed))[0]
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, is_tag_team=False).where(ChampionshipDB.current_holder_id.isnot(None)))).first()
    intent = await intent_service.create_intent(db, world.id, challenger.id, "title_shot", DATE,
                                          championship_id=title.id)
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    show = await _weekly_show(db, world, fed)
    await show_service.npc_book_card(db, show)
    pairs = await _match_pairs(db, show)
    booked = [m for ids, m, _ in pairs if ids == {challenger.id, title.current_holder_id}]
    assert len(booked) == 1
    assert booked[0].is_title_match and booked[0].championship_id == title.id
    assert intent.status == "fulfilled" and intent.payload["show_id"] == show.id
    # Late on the card: after the regular matches, before only a storyline main event.
    positions = [p for _, _, p in pairs]
    assert next(p for _, m, p in pairs if m is booked[0]) in positions[-2:]


async def test_intent_matches_are_capped_per_show(db, world, fed):
    wrestlers = await _roster(db, world, fed)
    made = []
    for a, b in ((wrestlers[0], wrestlers[1]), (wrestlers[2], wrestlers[3]), (wrestlers[4], None)):
        intent = await intent_service.create_intent(
            db, world.id, a.id, "challenge" if b else "match_request", DATE,
            target_wrestler_id=b.id if b else None, enforce_caps=False)
        await intent_service.resolve_intent(db, intent, "grant", DATE)
        made.append(intent)
    show = await _weekly_show(db, world, fed)
    await show_service.npc_book_card(db, show)
    assert sum(1 for i in made if i.status == "fulfilled") == INTENT_MAX_MATCHES_PER_SHOW
    assert sum(1 for i in made if i.status == "granted") == len(made) - INTENT_MAX_MATCHES_PER_SHOW
    pairs = [ids for ids, _, _ in await _match_pairs(db, show)]
    for intent in made:
        if intent.status == "fulfilled" and intent.target_wrestler_id:
            assert {intent.wrestler_id, intent.target_wrestler_id} in pairs


async def test_title_shot_for_own_title_is_dropped(db, world, fed):
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, is_tag_team=False).where(ChampionshipDB.current_holder_id.isnot(None)))).first()
    challenger = (await _roster(db, world, fed))[0]
    intent = await intent_service.create_intent(db, world.id, challenger.id, "title_shot", DATE,
                                          championship_id=title.id)
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    title.current_holder_id = challenger.id
    await db.flush()
    await show_service.npc_book_card(db, await _weekly_show(db, world, fed))
    assert intent.status == "denied" and "title picture" in intent.resolution_note


async def test_legacy_queue_migrates_and_drops_strays(db, world, fed):
    a, b = (await _roster(db, world, fed))[:2]
    world.world_config = {**world.world_config, "pending_match_requests": [
        {"wrestler_id": a.id, "federation_id": fed.id, "opponent_id": b.id, "type": "open_challenge",
         "date": "2026-02-27"},
        {"wrestler_id": "ghost", "federation_id": fed.id, "type": "request_match"},
        {"wrestler_id": b.id, "federation_id": "elsewhere", "type": "request_match"},
        "junk",
    ]}
    await db.flush()
    made = await intent_service.migrate_legacy_requests(db, world)
    assert "pending_match_requests" not in world.world_config
    assert [(i.wrestler_id, i.intent_type, i.target_wrestler_id, i.status, i.source) for i in made] == [
        (a.id, "challenge", b.id, "granted", "player"),
    ]
    assert await intent_service.migrate_legacy_requests(db, world) == []
    assert (await db.scalar(select(func.count()).select_from(WrestlerIntentDB)) or 0) == 1


async def test_describe_reads_like_a_feed_line(db, world, fed):
    a = (await _roster(db, world, fed))[0]
    intent = await intent_service.create_intent(db, world.id, a.id, "match_request", DATE)
    await intent_service.resolve_intent(db, intent, "deny", DATE)
    assert await intent_service.describe(db, intent) == f"[BOOKER] Booker turned down {a.name}'s match request"
    intent.status = "expired"
    assert await intent_service.describe(db, intent) == f"[BOOKER] {a.name}'s match request went unanswered"
