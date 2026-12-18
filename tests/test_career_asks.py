"""Career asks: raises, releases, time off, gimmick changes and booking complaints."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import career_asks, contract_renewal_service, injuries, intent_service
from game_service.lifecycle_constants import INTENT_EXPIRY_DAYS
from game_service.ticker_query_helpers import get_active_gimmick
from game_service.world_service import create_world
from game_service.wrestler_lifecycle_service import recover_injury
from models.game_models import (
    Base,
    ChampionshipDB,
    ContractDB,
    ContractRenewalDB,
    GameFederationDB,
    GimmickHistoryDB,
    WrestlerIntentDB,
    WrestlerRelationshipDB,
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
    made = await create_world(db, "Asks", world_config={"seed": 17})
    made.current_game_date = DATE
    await db.commit()
    return made


@pytest.fixture
async def fed(db, world):
    for candidate in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id)):
        if len(await intent_service.roster(db, world.id, candidate.id)) >= 6:
            return candidate
    pytest.skip("generated world has no federation with six wrestlers")


async def _uncrowned(db, world, fed):
    champs = {c.current_holder_id for c in await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id))}
    return [w for w in await intent_service.roster(db, world.id, fed.id) if w.id not in champs]


async def _contract(db, wrestler, fed):
    return (await db.scalars(select(ContractDB).filter_by(wrestler_id=wrestler.id, federation_id=fed.id, status="active"))).first()


def _content(wrestler, contract, *, salary_share=1.2):
    """A wrestler with nothing to ask for."""
    wrestler.condition = 90
    wrestler.morale = 70
    wrestler.popularity = 60
    wrestler.is_injured = False
    wrestler.last_booked_date = DATE
    contract.end_date = "2027-03-01"
    contract.salary_weekly = 100000.0 * salary_share


async def _ask(db, world, fed, wrestler, kind, payload=None):
    intent = await intent_service.create_intent(
        db, world.id, wrestler.id, kind, DATE, federation_id=fed.id,
        payload=dict(payload or {}, cost=career_asks.COSTS[kind]), enforce_caps=False,
    )
    await db.flush()
    return intent


async def test_each_reason_leads_to_its_own_ask(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    contract = await _contract(db, wrestler, fed)
    _content(wrestler, contract)
    assert await career_asks.want(db, wrestler, contract, DATE) is None

    wrestler.condition = 30
    assert (await career_asks.want(db, wrestler, contract, DATE))[0] == "time_off"
    wrestler.condition = 90

    wrestler.morale = 10
    assert (await career_asks.want(db, wrestler, contract, DATE))[0] == "release_request"
    contract.end_date = "2026-03-20"  # nearly out anyway: they wait it out
    assert (await career_asks.want(db, wrestler, contract, DATE) or ("none",))[0] != "release_request"
    wrestler.morale = 70
    contract.end_date = "2027-03-01"

    contract.salary_weekly = 100.0
    kind, details = await career_asks.want(db, wrestler, contract, DATE)
    assert kind == "raise_request" and details["salary_from"] == 100.0
    contract.salary_weekly = 100000.0

    wrestler.last_booked_date = "2026-01-15"
    kind, details = await career_asks.want(db, wrestler, contract, DATE)
    assert kind == "booking_complaint" and details["days_unused"] >= career_asks.UNUSED_DAYS
    wrestler.last_booked_date = DATE

    gimmick = await get_active_gimmick(db, wrestler.id)
    if gimmick is None:
        gimmick = GimmickHistoryDB(wrestler_id=wrestler.id, gimmick_name=wrestler.name,
                                   start_date="2025-01-01", is_active=True)
        db.add(gimmick)
    gimmick.staleness = 80
    wrestler.popularity = 20
    await db.flush()
    assert (await career_asks.want(db, wrestler, contract, DATE))[0] == "gimmick_change"


async def test_granting_a_raise_pays_them_more(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    contract = await _contract(db, wrestler, fed)
    contract.salary_weekly = 2000.0
    intent = await _ask(db, world, fed, wrestler, "raise_request")
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert intent.status == "fulfilled"
    assert 2200.0 <= contract.salary_weekly <= 2400.0
    assert intent.payload["salary_from"] == 2000.0 and intent.payload["salary_to"] == contract.salary_weekly


async def test_granting_a_release_ends_the_deal_and_closes_renewal_talks(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    contract = await _contract(db, wrestler, fed)
    talk = ContractRenewalDB(world_id=world.id, contract_id=contract.id, wrestler_id=wrestler.id,
                             federation_id=fed.id, status="open", current_salary=1000.0,
                             ask_salary=1200.0, deadline="2026-04-01", opened_date=DATE)
    db.add(talk)
    intent = await _ask(db, world, fed, wrestler, "release_request")
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert intent.status == "fulfilled"
    assert contract.end_date == DATE
    assert talk.status == "released"


async def test_a_champion_cannot_be_released_until_they_drop_the_title(db, world, fed):
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True))).first()
    if title is None:
        pytest.skip("no title")
    champ = (await intent_service.roster(db, world.id, fed.id))[0]
    title.current_holder_id = champ.id
    await db.flush()
    intent = await _ask(db, world, fed, champ, "release_request")
    with pytest.raises(ValueError):
        await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert intent.status == "pending" and intent.resolved_date is None
    assert (await career_asks.evaluate(db, intent, champ))[0] == "deny"


async def test_time_off_rests_them_and_they_come_back_fresh(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    wrestler.condition = 30
    wrestler.morale = 50
    intent = await _ask(db, world, fed, wrestler, "time_off")
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert wrestler.is_injured
    assert wrestler.injury["plan"] == "time_off"
    assert 2 <= intent.payload["weeks"] <= 4
    assert injuries.describe(wrestler.injury) == "time off"
    with pytest.raises(ValueError):
        injuries.rush_back(db, world, wrestler, lambda *a, **k: None)

    assert recover_injury(wrestler, wrestler.injury_return_date)
    assert wrestler.condition == 100
    assert wrestler.morale == 50 + career_asks.TIME_OFF_RETURN_MORALE
    assert wrestler.injury is None


async def test_refusing_time_off_wears_them_down(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    wrestler.condition = 35
    wrestler.morale = 60
    intent = await _ask(db, world, fed, wrestler, "time_off")
    base = await intent_service.deny_morale_cost(db, wrestler)
    await intent_service.resolve_intent(db, intent, "deny", DATE)
    assert wrestler.condition == 35 - career_asks.TIME_OFF_CONDITION
    assert wrestler.morale == 60 - base - career_asks.TIME_OFF_MORALE


async def test_an_ignored_complaint_spreads_to_their_friends(db, world, fed):
    wrestler, friend = (await _uncrowned(db, world, fed))[:2]
    db.add(WrestlerRelationshipDB(world_id=world.id, wrestler1_id=wrestler.id, wrestler2_id=friend.id,
                                  kayfabe_alignment="allies"))
    wrestler.morale = 60
    friend.morale = 60
    intent = await _ask(db, world, fed, wrestler, "booking_complaint", {"days_unused": 30})
    intent.created_date = "2026-01-01"
    await db.flush()
    expired = await intent_service.expire_intents(db, world.id, DATE)
    assert intent in expired and intent.status == "expired"
    assert friend.morale == 60 - career_asks.COMPLAINT_ALLY_MORALE
    assert wrestler.morale < 60 - career_asks.COMPLAINT_MORALE


async def test_a_granted_complaint_waits_for_a_spot_on_the_next_show(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    intent = await _ask(db, world, fed, wrestler, "booking_complaint", {"days_unused": 30})
    await intent_service.resolve_intent(db, intent, "grant", DATE)
    assert intent.status == "granted"
    assert intent in await intent_service.granted_match_intents(db, fed.id)


async def test_a_refused_gimmick_change_costs_popularity_and_a_granted_one_repackages(db, world, fed):
    first, second = (await _uncrowned(db, world, fed))[:2]
    first.popularity = 30
    refused = await _ask(db, world, fed, first, "gimmick_change", {"staleness": 75})
    await intent_service.resolve_intent(db, refused, "deny", DATE)
    assert first.popularity == 30 - career_asks.GIMMICK_POPULARITY

    before = second.gimmick_changes or 0
    granted = await _ask(db, world, fed, second, "gimmick_change", {"staleness": 75})
    await intent_service.resolve_intent(db, granted, "grant", DATE)
    assert granted.status == "fulfilled"
    assert second.gimmick_changes == before + 1
    assert granted.payload["archetype"]


async def test_refused_raises_and_releases_raise_the_next_renewal_ask(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    contract = await _contract(db, wrestler, fed)
    contract.salary_weekly = 1000.0
    wrestler.morale = 55
    plain = await contract_renewal_service.wrestler_ask(db, contract, wrestler, DATE)

    raise_ask = await _ask(db, world, fed, wrestler, "raise_request")
    await intent_service.resolve_intent(db, raise_ask, "deny", DATE)
    wrestler.morale = 55
    assert await career_asks.grudge(db, wrestler.id, fed.id, DATE) == pytest.approx(career_asks.RAISE_GRUDGE)
    bumped = await contract_renewal_service.wrestler_ask(db, contract, wrestler, DATE)
    assert bumped >= plain

    release = await _ask(db, world, fed, wrestler, "release_request")
    await intent_service.resolve_intent(db, release, "deny", DATE)
    assert await career_asks.grudge(db, wrestler.id, fed.id, DATE) == pytest.approx(career_asks.GRUDGE_CAP)
    # A year later it's forgotten.
    assert await career_asks.grudge(db, wrestler.id, fed.id, "2027-06-01") == 0


async def test_ai_booker_keeps_stars_and_rests_the_tired(db, world, fed):
    star, plain = (await _uncrowned(db, world, fed))[:2]
    star.popularity = 90
    plain.popularity = 30
    assert (await career_asks.evaluate(db, await _ask(db, world, fed, star, "release_request"), star))[0] == "deny"
    assert (await career_asks.evaluate(db, await _ask(db, world, fed, plain, "release_request"), plain))[0] == "grant"
    assert (await career_asks.evaluate(db, await _ask(db, world, fed, plain, "time_off"), plain))[0] == "grant"
    assert (await career_asks.evaluate(db, await _ask(db, world, fed, plain, "booking_complaint"), plain))[0] == "grant"
    assert (await career_asks.evaluate(
        db, await _ask(db, world, fed, plain, "gimmick_change", {"staleness": 50}), plain))[0] == "deny"


async def test_daily_tick_asks_a_few_and_keeps_to_the_weekly_cap(db, world, fed, monkeypatch):
    monkeypatch.setattr(career_asks, "ASK_CHANCE", 1.0)
    for wrestler in await intent_service.roster(db, world.id, fed.id):
        wrestler.condition = 20  # everyone is worn out
        wrestler.is_npc = True
    await db.flush()
    made = await career_asks.tick(db, world, DATE)
    mine = [i for i in made if i.federation_id == fed.id]
    assert 1 <= len(mine) <= career_asks.WEEKLY_CAP
    assert all(i.intent_type == "time_off" for i in mine)
    assert all("cost" in i.payload for i in mine)
    # The weekly cap holds for the rest of the week.
    assert not [i for i in await career_asks.tick(db, world, "2026-03-04") if i.federation_id == fed.id]


async def test_expired_asks_count_as_ignored(db, world, fed):
    wrestler = (await _uncrowned(db, world, fed))[0]
    wrestler.condition = 35
    intent = await _ask(db, world, fed, wrestler, "time_off")
    intent.created_date = "2026-01-01"
    await db.flush()
    assert INTENT_EXPIRY_DAYS < 60
    await intent_service.expire_intents(db, world.id, DATE)
    assert intent.status == "expired"
    assert wrestler.condition == 35 - career_asks.TIME_OFF_CONDITION
    assert (await db.scalars(select(WrestlerIntentDB).filter_by(id=intent.id))).one().status == "expired"
