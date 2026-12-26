"""What needs you: the decisions waiting on a promoter today, for the Home screen.

The away digest (away_digest_service) lists what waits on a player, but only
after days they missed. Home shows the same kind of list every time, with
each line pointing at the screen where the promoter acts on it:

- renewal talks where the promotion has the next move;
- backstage incidents still waiting for a response;
- deals another promoter offered that need an answer;
- promises from backstage talks coming due;
- promo battles where one of your wrestlers has been called out;
- Locker Room requests waiting for an answer;
- decisions your franchise kept for you, and a proposal to skip seasons;
- the next show, when nothing is booked on it yet;
- parts of a recent day that failed to run.

Only the promotion's own records go in, so nothing here comes from a rival's
plans. Items come back soonest first; ones with no date go last.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service.away_digest_service import PROMISE_SOON_DAYS, RENEWAL_YOUR_MOVE, _date_plus
from game_service.ticker_query_helpers import get_wrestler_names
from models.core_models import PlayerDB, WorldDB
from models.deal_models import PromoterDealDB
from models.federation_models import ContractRenewalDB, GameFederationDB
from models.intent_models import WrestlerIntentDB
from models.show_models import PromoBattleDB, ShowDB, ShowSegmentDB
from models.talk_models import BackstageIncidentDB, BackstageTalkDB
from models.wrestler_models import ContractDB

# Most items Home lists; the rest are counted.
MAX_ITEMS = 8

DEAL_KINDS = {"loan": "a loan", "trade": "a trade", "supershow": "a joint supershow"}
INCIDENT_KINDS = {"fight": "a backstage fight", "no_show": "a no-show", "prank": "a prank", "refusal": "a refusal"}


def _item(kind: str, text: str, screen: str, due: Optional[str] = None) -> Dict[str, Any]:
    return {"kind": kind, "text": text, "screen": screen, "due": due}


def _renewals(db: Session, world_id: str, fed_id: str) -> List[Dict[str, Any]]:
    rows = db.query(ContractRenewalDB).filter(
        ContractRenewalDB.world_id == world_id, ContractRenewalDB.federation_id == fed_id,
        ContractRenewalDB.status.in_(RENEWAL_YOUR_MOVE),
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all()
    names = get_wrestler_names(db, [r.wrestler_id for r in rows])
    items = []
    for row in rows:
        who = names.get(row.wrestler_id, "A wrestler")
        what = "answered your offer" if row.status == "countered" else "is waiting on your offer"
        items.append(_item("renewal", f"{who} {what}. Their contract ends on {row.deadline}.", "talent", row.deadline))
    return items


def _incidents(db: Session, world_id: str, fed_id: str) -> List[Dict[str, Any]]:
    rows = db.query(BackstageIncidentDB).filter(
        BackstageIncidentDB.world_id == world_id, BackstageIncidentDB.federation_id == fed_id,
        BackstageIncidentDB.status == "open",
    ).order_by(BackstageIncidentDB.occurred_on, BackstageIncidentDB.id).all()
    names = get_wrestler_names(db, [r.wrestler_id for r in rows])
    return [
        _item("incident",
              f"{names.get(r.wrestler_id, 'A wrestler')} was in {INCIDENT_KINDS.get(r.kind, 'an incident')} "
              f"on {r.occurred_on}. It waits for your response.", "talent")
        for r in rows
    ]


def _deals(db: Session, world_id: str, fed_id: str) -> List[Dict[str, Any]]:
    rows = db.query(PromoterDealDB, GameFederationDB.name).join(
        GameFederationDB, GameFederationDB.id == PromoterDealDB.proposer_federation_id,
    ).filter(
        PromoterDealDB.world_id == world_id, PromoterDealDB.partner_federation_id == fed_id,
        PromoterDealDB.status == "proposed",
    ).order_by(PromoterDealDB.respond_by, PromoterDealDB.id).all()
    return [
        _item("deal", f"{name} offered you {DEAL_KINDS.get(deal.kind, 'a deal')}. Answer by {deal.respond_by}.",
              "talent", deal.respond_by)
        for deal, name in rows
    ]


def _promises(db: Session, world_id: str, fed_id: str, today: str) -> List[Dict[str, Any]]:
    rows = db.query(BackstageTalkDB).filter(
        BackstageTalkDB.world_id == world_id, BackstageTalkDB.federation_id == fed_id,
        BackstageTalkDB.promise_status == "open",
        BackstageTalkDB.promise_deadline <= _date_plus(today, PROMISE_SOON_DAYS),
    ).order_by(BackstageTalkDB.promise_deadline, BackstageTalkDB.id).all()
    names = get_wrestler_names(db, [r.wrestler_id for r in rows])
    items = []
    for talk in rows:
        what = "a title shot" if talk.promise_kind == "title_shot" else "a match"
        items.append(_item("promise", f"You promised {names.get(talk.wrestler_id, 'a wrestler')} {what} "
                                      f"by {talk.promise_deadline}.", "shows", talk.promise_deadline))
    return items


def _promo_battles(db: Session, world_id: str, fed_id: str) -> List[Dict[str, Any]]:
    mine = db.query(ContractDB.wrestler_id).filter(
        ContractDB.world_id == world_id, ContractDB.federation_id == fed_id, ContractDB.status == "active",
    )
    rows = db.query(PromoBattleDB).filter(
        PromoBattleDB.world_id == world_id, PromoBattleDB.status == "open",
        PromoBattleDB.response_promo_id.is_(None), PromoBattleDB.opponent_wrestler_id.in_(mine),
    ).order_by(PromoBattleDB.expires_tick, PromoBattleDB.id).all()
    names = get_wrestler_names(db, [r.challenger_wrestler_id for r in rows] + [r.opponent_wrestler_id for r in rows])
    return [
        _item("promo_battle", f"{names.get(r.challenger_wrestler_id, 'Someone')} called out "
                              f"{names.get(r.opponent_wrestler_id, 'one of your wrestlers')}. "
                              "They need a promo back before the battle runs out.", "talent")
        for r in rows
    ]


def _requests(db: Session, world_id: str, fed_id: str) -> List[Dict[str, Any]]:
    count = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.world_id == world_id, WrestlerIntentDB.federation_id == fed_id,
        WrestlerIntentDB.status == "pending",
    ).count()
    if not count:
        return []
    return [_item("requests", f"{count} Locker Room request{'s' if count != 1 else ''} waiting for your answer.",
                  "lockerroom")]


def _franchise_calls(db: Session, fed_id: str) -> List[Dict[str, Any]]:
    from game_service.franchise import ledger
    return [_item("franchise", row.headline, "franchise", row.answer_by) for row in ledger.waiting(db, fed_id)]


def _skip_proposal(db: Session, world_id: str, player: PlayerDB) -> List[Dict[str, Any]]:
    from game_service.franchise import skips
    skip = skips.open_skip(db, world_id)
    if skip is None or skip.status != "proposed" or player.id in (skip.agreed or {}):
        return []
    many = "a season" if skip.seasons == 1 else f"{skip.seasons} seasons"
    return [_item("skip", f"There's a proposal to skip {many} and come back on {skip.until_date}. Say yes or no.",
                  "franchise")]


def _next_show(db: Session, world_id: str, fed_id: str, today: str) -> List[Dict[str, Any]]:
    show = db.query(ShowDB).filter(
        ShowDB.world_id == world_id, ShowDB.federation_id == fed_id,
        ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowDB.game_date >= today,
    ).order_by(ShowDB.game_date, ShowDB.id).first()
    if show is None:
        return []
    if db.query(ShowSegmentDB.id).filter(ShowSegmentDB.show_id == show.id).first() is not None:
        return []
    return [_item("next_show", f"{show.name} on {show.game_date} has nothing booked yet.", "shows", show.game_date)]


def _problems(db: Session, world: WorldDB) -> List[Dict[str, Any]]:
    """Parts of a day that failed this week, so a missing scoop or payday isn't a mystery."""
    from game_service import day_health
    return [
        _item("day_problem", f"Part of the day didn't run on {p['date']}: {p['step'].lower()}."
              + (f" It has failed {p['times']} times this week." if p["times"] > 1 else ""), "dashboard")
        for p in day_health.recent(db, world)
    ]


def build(db: Session, world: WorldDB, player: PlayerDB) -> Dict[str, Any]:
    """The decisions waiting on this player's promotion, soonest first."""
    fed_id = player.federation_id
    if not fed_id:
        return {"items": [], "more": 0}
    today = world.current_game_date
    dated, undated = [], []
    for item in (
        _problems(db, world) + _skip_proposal(db, world.id, player) + _franchise_calls(db, fed_id)
        + _renewals(db, world.id, fed_id) + _deals(db, world.id, fed_id) + _promises(db, world.id, fed_id, today)
        + _next_show(db, world.id, fed_id, today) + _incidents(db, world.id, fed_id)
        + _promo_battles(db, world.id, fed_id) + _requests(db, world.id, fed_id)
    ):
        (dated if item["due"] else undated).append(item)
    items = sorted(dated, key=lambda i: i["due"]) + undated
    return {"items": items[:MAX_ITEMS], "more": max(0, len(items) - MAX_ITEMS)}
