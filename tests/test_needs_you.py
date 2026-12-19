"""What needs you: the decisions waiting on a promoter, for the Home screen."""

from sqlalchemy import delete

from models.core_models import WorldDB
from models.deal_models import PromoterDealDB
from models.federation_models import ContractRenewalDB
from models.intent_models import WrestlerIntentDB
from models.show_models import ShowDB, ShowSegmentDB
from models.talk_models import BackstageIncidentDB, BackstageTalkDB
from models.wrestler_models import GameWrestlerDB

from tests.test_away_digest import (  # noqa: F401  (fixtures)
    GUEST, HOST, OUTSIDER, _player, _plus, _roster, _shared_world, api, quiet,
)


def _needs_you(as_user, user_id, world_id):
    response = as_user(user_id).get(f"/game/worlds/{world_id}/needs-you")
    assert response.status_code == 200, response.text
    return response.json()


async def _clear_schedule(db, world_id, fed_id):
    """Drop the schedule a new game makes, so a test sets the next show itself."""
    await db.execute(delete(ShowDB).where(ShowDB.world_id == world_id, ShowDB.federation_id == fed_id))


async def test_home_lists_what_waits_on_you_soonest_first_with_the_screen_to_open(api):  # noqa: F811
    as_user, sessions = api
    world_id = _shared_world(as_user)
    async with sessions.begin() as db:
        host_fed = (await _player(db, world_id, HOST)).federation_id
        guest_fed = (await _player(db, world_id, GUEST)).federation_id
        today = (await db.get(WorldDB, world_id)).current_game_date
        await _clear_schedule(db, world_id, host_fed)
        star, rookie = await _roster(db, host_fed, 2)
        star_name = (await db.get(GameWrestlerDB, star.wrestler_id)).name
        rookie_name = (await db.get(GameWrestlerDB, rookie.wrestler_id)).name
        db.add_all([
            ContractRenewalDB(world_id=world_id, contract_id=star.id, wrestler_id=star.wrestler_id,
                              federation_id=host_fed, status="countered", current_salary=1000, ask_salary=1500,
                              deadline=_plus(today, 20), opened_date=today),
            BackstageTalkDB(world_id=world_id, federation_id=host_fed, wrestler_id=rookie.wrestler_id,
                            talk_date=today, approach="promise_title_shot", reply="Hold you to it.",
                            outcome="promised", promise_kind="title_shot", promise_deadline=_plus(today, 3),
                            promise_status="open"),
            WrestlerIntentDB(world_id=world_id, federation_id=host_fed, wrestler_id=star.wrestler_id,
                             intent_type="request_match", status="pending", created_date=today),
            WrestlerIntentDB(world_id=world_id, federation_id=host_fed, wrestler_id=rookie.wrestler_id,
                             intent_type="request_match", status="pending", created_date=today),
            BackstageIncidentDB(world_id=world_id, federation_id=host_fed, kind="fight",
                                wrestler_id=rookie.wrestler_id, occurred_on=today, summary="Shoving match.",
                                status="open"),
            PromoterDealDB(world_id=world_id, kind="loan", status="proposed", proposer_federation_id=guest_fed,
                           partner_federation_id=host_fed, terms={}, proposed_on=today,
                           respond_by=_plus(today, 10)),
            ShowDB(world_id=world_id, federation_id=host_fed, name="Monday Brawl", game_date=_plus(today, 5)),
        ])

    result = _needs_you(as_user, HOST, world_id)
    rows = [(i["kind"], i["screen"], i["text"]) for i in result["items"]]
    assert rows == [
        ("promise", "shows", f"You promised {rookie_name} a title shot by {_plus(today, 3)}."),
        ("next_show", "shows", f"Monday Brawl on {_plus(today, 5)} has nothing booked yet."),
        ("deal", "talent", f"Guest Wrestling offered you a loan. Answer by {_plus(today, 10)}."),
        ("renewal", "talent",
         f"{star_name} answered your offer. Their contract ends on {_plus(today, 20)}."),
        ("incident", "talent",
         f"{rookie_name} was in a backstage fight on {today}. It waits for your response."),
        ("requests", "lockerroom", "2 Locker Room requests waiting for your answer."),
    ]
    assert result["more"] == 0

    # None of the host's business is the guest's.
    assert _needs_you(as_user, GUEST, world_id) == {"items": [], "more": 0}


async def test_a_show_with_something_booked_needs_nothing(api):  # noqa: F811
    as_user, sessions = api
    world_id = _shared_world(as_user)
    async with sessions.begin() as db:
        host_fed = (await _player(db, world_id, HOST)).federation_id
        today = (await db.get(WorldDB, world_id)).current_game_date
        await _clear_schedule(db, world_id, host_fed)
        show = ShowDB(world_id=world_id, federation_id=host_fed, name="Monday Brawl", game_date=today)
        db.add(show)
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="promo"))

    assert _needs_you(as_user, HOST, world_id)["items"] == []


async def test_only_players_in_the_world_get_the_list(api):  # noqa: F811
    as_user, _ = api
    world_id = _shared_world(as_user)
    assert as_user(OUTSIDER).get(f"/game/worlds/{world_id}/needs-you").status_code == 404
