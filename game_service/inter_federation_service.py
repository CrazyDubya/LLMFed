"""
Inter-Federation Service — extracted from WorldTicker.

Handles market share dynamics, talent offers between federations,
federation momentum, and TV deal adjustments.

All functions take (db, world, events) where *events* is a list to
which human-readable event strings are appended.  The caller is
responsible for persisting narrative log entries via a callback.
"""

import logging
import random
from typing import Callable, List

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models.defaults import unless_none
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB,
    ContractDB, ShowDB, TalentOfferDB,
)
from models.game_schemas import TalentMarketResponse, TalentOfferCreate, TalentOfferResponse, TalentOfferTarget
from game_service.manager_service import end_foreign_bonds
from game_service.multiplayer_service import OUTBID, rank_offers
from game_service.player_action_handler import get_active_contract
from game_service.salary_calculator import calculate_salary_from_db
from game_service.wrestler_lifecycle_service import vacate_wrestler_titles

logger = logging.getLogger(__name__)

OFFER_EXPIRY_DAYS = 15
BUYOUT_WEEKS = 4

# Lazy import to avoid circular deps
_news_service = None


def _get_news_service():
    global _news_service
    if _news_service is None:
        from game_service import news_service as _ns
        _news_service = _ns
    return _news_service


def advance_game_date(date_str: str, days: int = 1) -> str:
    """Advance a YYYY-MM-DD date string by N days."""
    from datetime import datetime, timedelta
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    dt += timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def get_day_of_week(date_str: str) -> int:
    """Get day of week (0=Monday, 6=Sunday) from date string."""
    from datetime import datetime
    return datetime.strptime(date_str, "%Y-%m-%d").weekday()


# -----------------------------------------------------------------
# Public API — each function mirrors the old WorldTicker method
# -----------------------------------------------------------------

def update_federation_momentum(db: Session, world: WorldDB, events: List[str],
                               log_event: Callable, game_date: str):
    """Daily federation momentum adjustment."""
    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id,
        GameFederationDB.is_active,
    ).all()

    fed_ids = [fed.id for fed in feds]
    shows_by_fed = {}
    for show in db.query(ShowDB).filter(
        ShowDB.federation_id.in_(fed_ids),
        ShowDB.is_completed,
        ShowDB.game_date == game_date,
    ).order_by(ShowDB.created_at, ShowDB.id).all():
        shows_by_fed.setdefault(show.federation_id, show)

    roster_ids = {fed.id: set() for fed in feds}
    for contract in db.query(ContractDB).filter(
        ContractDB.federation_id.in_(fed_ids),
        ContractDB.status == "active",
    ).all():
        roster_ids[contract.federation_id].add(contract.wrestler_id)
    wrestler_ids = {wid for roster in roster_ids.values() for wid in roster}
    wrestlers_by_id = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(wrestler_ids),
    ).all()}

    for fed in feds:
        momentum = unless_none(fed.momentum, 50)

        # Recent show quality (check last show)
        last_show = shows_by_fed.get(fed.id)

        if last_show and last_show.overall_rating:
            if last_show.overall_rating >= 4.0:
                momentum += 3
            elif last_show.overall_rating >= 3.0:
                momentum += 1
            elif last_show.overall_rating < 2.0:
                momentum -= 2

        # Roster morale check
        wrestlers = [wrestlers_by_id[wid] for wid in roster_ids[fed.id]
                     if wid in wrestlers_by_id]
        if wrestlers:
            avg_morale = sum(w.morale for w in wrestlers) / len(wrestlers)
            if avg_morale < 40:
                momentum -= 3  # Scandal/low morale

        # Natural regression toward 50
        if momentum > 50:
            momentum -= 1
        elif momentum < 50:
            momentum += 1

        fed.momentum = max(0, min(100, momentum))


def grow_show_market(fed: GameFederationDB, region: str, rating: float, fill_rate: float,
                     factor: float = 1.0) -> None:
    quality = max(0.0, min(1.0, rating / 5.0))
    fill = max(0.0, min(1.0, fill_rate))
    growth = round(3.0 * quality * fill * factor, 1)
    if growth > 0:
        strengths = dict(fed.regional_strength or {})
        strengths[region] = round(max(0, min(100, strengths.get(region, 50) + growth)), 1)
        fed.regional_strength = strengths


def redistribute_market_share(db: Session, world: WorldDB, events: List[str],
                              log_event: Callable):
    """Redistribute market share based on momentum and show quality."""
    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id,
        GameFederationDB.is_active,
    ).all()

    if not feds:
        return

    total_momentum = sum(unless_none(f.momentum, 50) for f in feds)
    if total_momentum == 0:
        return

    for fed in feds:
        # Market share proportional to momentum
        target_share = (unless_none(fed.momentum, 50) / total_momentum) * 100
        current = fed.market_share or 0
        # Gradual shift toward target (10% per week)
        fed.market_share = round(current + (target_share - current) * 0.1, 1)

        # Regional strength in the fed's home market tracks its momentum
        # more directly than the (national) market_share figure does.
        region = fed.home_region
        if region:
            strengths = dict(fed.regional_strength or {})
            current_regional = strengths.get(region, 50)
            strengths[region] = round(
                max(0, min(100, current_regional + (unless_none(fed.momentum, 50) - current_regional) * 0.1)), 1,
            )
            fed.regional_strength = strengths


def generate_talent_offers(db: Session, world: WorldDB, events: List[str],
                           log_event: Callable, game_date: str):
    """NPC feds make talent offers to rivals' wrestlers."""
    npc_feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id,
        GameFederationDB.is_npc,
        GameFederationDB.is_active,
        GameFederationDB.budget > 50000,
    ).all()

    for fed in npc_feds:
        if random.random() > 0.15:  # 15% chance per week
            continue

        # Find targets: popular wrestlers from other feds with low morale
        targets = db.query(GameWrestlerDB).join(ContractDB).filter(
            GameWrestlerDB.world_id == world.id,
            GameWrestlerDB.is_active,
            GameWrestlerDB.is_npc,
            ContractDB.federation_id != fed.id,
            ContractDB.status == "active",
            ContractDB.loan_deal_id.is_(None),
        ).filter(
            (GameWrestlerDB.popularity > 60) | (GameWrestlerDB.morale < 40)
        ).all()

        if not targets:
            continue

        target = random.choice(targets)

        # An AI promoter who gave their word doesn't go after that roster.
        from game_service import pact_service
        promised = pact_service.no_poach(db, world.id, fed.id)
        if promised:
            home = get_active_contract(db, target.id, world.id)
            if home is not None and home.federation_id in promised:
                continue

        # Check no existing pending offer
        existing = db.query(TalentOfferDB).filter(
            TalentOfferDB.wrestler_id == target.id,
            TalentOfferDB.status == "pending",
        ).first()
        if existing:
            continue

        salary = calculate_salary_from_db(db, target.id, federation_id=fed.id)
        expires = advance_game_date(game_date, 14)

        db.add(TalentOfferDB(
            world_id=world.id,
            federation_id=fed.id,
            wrestler_id=target.id,
            salary_offered=salary,
            contract_length_weeks=52,
            offered_date=game_date,
            expires_date=expires,
        ))
        log_event(
            "talent_offer",
            f"{fed.short_name or fed.name} makes an offer to {target.name}",
            [fed.id, target.id], importance=5,
        )


def _offer_response(offer: TalentOfferDB, wrestler_name: str) -> TalentOfferResponse:
    return TalentOfferResponse(
        id=offer.id, wrestler_name=wrestler_name, kind="buyout" if offer.buyout_fee is not None else "expiring",
        salary_offered=offer.salary_offered, buyout_fee=offer.buyout_fee, status=offer.status,
        expires_date=offer.expires_date, outcome=offer.outcome,
    )


def _market_contracts(db: Session, world: WorldDB, federation_id: str):
    return db.query(ContractDB, GameWrestlerDB, GameFederationDB).join(
        GameWrestlerDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).join(GameFederationDB, ContractDB.federation_id == GameFederationDB.id).filter(
        ContractDB.world_id == world.id,
        ContractDB.status == "active",
        ContractDB.loan_deal_id.is_(None),  # a wrestler on loan isn't for sale
        GameWrestlerDB.world_id == world.id,
        GameWrestlerDB.is_npc,
        GameWrestlerDB.is_active,
        GameFederationDB.world_id == world.id,
        GameFederationDB.id != federation_id,
        GameFederationDB.is_active,
    )


def _target_terms(contract: ContractDB, game_date: str, seller: GameFederationDB) -> tuple[bool, float | None]:
    """Whether a deal is ending soon enough for an expiring offer, and the buyout fee, if one is allowed.

    Any federation's wrestlers can get an offer for when their deal ends. Only
    AI federations' wrestlers can be bought out of a running deal.
    """
    end = contract.end_date
    expiring = bool(end and game_date < end < advance_game_date(game_date, OFFER_EXPIRY_DAYS))
    buyout = seller.is_npc and (end is None or end > advance_game_date(game_date))
    return expiring, round(contract.salary_weekly * BUYOUT_WEEKS, 2) if buyout else None


def get_talent_market(db: Session, world: WorldDB, federation_id: str) -> TalentMarketResponse:
    offers = db.query(TalentOfferDB, GameWrestlerDB.name).join(
        GameWrestlerDB, TalentOfferDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        TalentOfferDB.world_id == world.id, TalentOfferDB.federation_id == federation_id,
        TalentOfferDB.source_contract_id.is_not(None), GameWrestlerDB.world_id == world.id,
    ).order_by(TalentOfferDB.created_at.desc(), TalentOfferDB.id.desc()).all()
    pending = {offer.wrestler_id for offer, _ in offers if offer.status == "pending"}
    from game_service import pact_service  # it needs this module's dates
    promised = pact_service.no_poach(db, world.id, federation_id)
    targets = []
    for contract, wrestler, seller in _market_contracts(db, world, federation_id).order_by(
        GameWrestlerDB.name, GameWrestlerDB.id,
    ):
        if wrestler.id in pending:
            continue
        expiring, buyout_fee = _target_terms(contract, world.current_game_date, seller)
        if expiring or buyout_fee is not None:
            targets.append(TalentOfferTarget(
                wrestler_id=wrestler.id, wrestler_name=wrestler.name, federation_name=seller.name,
                contract_end_date=contract.end_date,
                # Another promoter's payroll is private.
                salary_weekly=contract.salary_weekly if seller.is_npc else None,
                can_make_expiring_offer=expiring, buyout_fee=buyout_fee,
                pact_price=promised[seller.id].terms["price"] if seller.id in promised else None,
            ))
    return TalentMarketResponse(targets=targets, offers=[_offer_response(offer, name) for offer, name in offers])


def create_promoter_offer(
    db: Session, world: WorldDB, federation_id: str, terms: TalentOfferCreate,
) -> TalentOfferResponse:
    buyer = db.query(GameFederationDB).filter_by(world_id=world.id, id=federation_id).with_for_update().first()
    if not buyer or buyer.is_npc or not buyer.is_active:
        raise ValueError("Only an active player federation can make talent offers.")
    target = _market_contracts(db, world, federation_id).filter(GameWrestlerDB.id == terms.wrestler_id).first()
    if not target:
        raise ValueError("Choose an active NPC wrestler signed to a rival federation.")
    contract, wrestler, seller = target
    expiring, buyout_fee = _target_terms(contract, world.current_game_date, seller)
    if terms.kind == "expiring" and not expiring:
        raise ValueError("The target contract must expire within the next 14 game days.")
    from game_service import sealed_bid_service
    if terms.kind == "expiring" and sealed_bid_service.is_star(world, wrestler):
        raise ValueError(f"{wrestler.name} is a star. When their deal ends, sealed bids and one night settle it.")
    if terms.kind == "buyout" and not seller.is_npc:
        raise ValueError("You can't buy out another promoter's wrestler. Make an offer when their deal is ending.")
    if terms.kind == "buyout" and buyout_fee is None:
        raise ValueError("This contract ends before a buyout can take effect.")
    fee = buyout_fee if terms.kind == "buyout" else None
    if fee is not None and buyer.budget < fee:
        raise ValueError("Your federation cannot afford the buyout fee.")
    if db.query(TalentOfferDB).filter(
        TalentOfferDB.world_id == world.id, TalentOfferDB.federation_id == buyer.id,
        TalentOfferDB.wrestler_id == wrestler.id, TalentOfferDB.status == "pending",
        TalentOfferDB.source_contract_id.is_not(None),
    ).first():
        raise ValueError("You already have a pending offer for this wrestler.")
    from game_service import league_rules
    league_rules.check(db, world, buyer.id, add_wrestlers=1, add_salary=terms.salary_offered)
    offer = TalentOfferDB(
        world_id=world.id, federation_id=buyer.id, wrestler_id=wrestler.id,
        source_contract_id=contract.id, buyout_fee=fee, salary_offered=terms.salary_offered,
        offered_date=world.current_game_date, expires_date=advance_game_date(world.current_game_date, OFFER_EXPIRY_DAYS),
    )
    db.add(offer)
    db.flush()
    return _offer_response(offer, wrestler.name)


def _finish_promoter_offer(db: Session, offer: TalentOfferDB, status: str, outcome: str) -> bool:
    updated = db.query(TalentOfferDB).filter_by(id=offer.id, status="pending").update(
        {"status": status, "outcome": outcome}, synchronize_session=False,
    )
    db.expire(offer, ["status", "outcome"])
    return updated == 1


def process_promoter_offers(
    db: Session, world: WorldDB, events: List[str], log_event: Callable, game_date: str,
    adapt_departure: Callable,
):
    offers = db.query(TalentOfferDB).filter(
        TalentOfferDB.world_id == world.id, TalentOfferDB.status == "pending",
        TalentOfferDB.source_contract_id.is_not(None),
    ).order_by(TalentOfferDB.created_at, TalentOfferDB.id).all()
    signed = set()
    for offer in rank_offers(db, world.id, offers):
        if offer.wrestler_id in signed:
            _finish_promoter_offer(db, offer, "rejected", OUTBID)
            continue
        if offer.expires_date <= game_date:
            _finish_promoter_offer(db, offer, "expired", "The offer deadline passed.")
            continue
        ineligible = "The original contract or federation is no longer eligible."
        wrestler = db.query(GameWrestlerDB).filter_by(
            world_id=world.id, id=offer.wrestler_id, is_npc=True, is_active=True,
        ).first()
        source = db.query(ContractDB).filter_by(
            world_id=world.id, id=offer.source_contract_id, wrestler_id=offer.wrestler_id,
        ).first()
        buyer = db.query(GameFederationDB).filter_by(
            world_id=world.id, id=offer.federation_id, is_active=True,
        ).first()
        if not wrestler or not source or not buyer:
            _finish_promoter_offer(db, offer, "rejected", ineligible)
            continue
        seller = db.query(GameFederationDB).filter_by(
            world_id=world.id, id=source.federation_id, is_active=True,
        ).first()
        # Buyouts are a player promoter buying from an AI federation. Offers for
        # when a deal ends can come from anyone, for anyone's wrestler.
        if not seller or (offer.buyout_fee is not None and (buyer.is_npc or not seller.is_npc)):
            _finish_promoter_offer(db, offer, "rejected", ineligible)
            continue
        current = get_active_contract(db, wrestler.id, world.id)
        if offer.buyout_fee is None:
            if source.status == "active" and source == current and source.end_date and source.end_date > game_date:
                continue
            if current or source.status != "expired" or source.end_date != game_date:
                _finish_promoter_offer(db, offer, "rejected", ineligible)
                continue
        elif source.status != "active" or source != current:
            _finish_promoter_offer(db, offer, "rejected", ineligible)
            continue
        if offer.buyout_fee is not None and buyer.budget < offer.buyout_fee:
            _finish_promoter_offer(db, offer, "rejected", "Your federation no longer has enough budget.")
            continue
        if offer.salary_offered < source.salary_weekly:
            _finish_promoter_offer(db, offer, "rejected", "The wrestler declined a lower weekly salary.")
            continue
        from game_service import league_rules
        try:
            league_rules.check(db, world, buyer.id, add_wrestlers=1, add_salary=offer.salary_offered)
        except league_rules.LeagueRuleError as e:
            _finish_promoter_offer(db, offer, "rejected", str(e))
            continue
        if not _finish_promoter_offer(db, offer, "accepted", f"Signed with {buyer.name}."):
            continue
        if offer.buyout_fee is not None:
            buyer.budget -= offer.buyout_fee
            seller.budget += offer.buyout_fee
            source.status, source.end_date = "terminated", game_date
            adapt_departure(wrestler.id, seller.id, game_date)
        _vacate_on_departure(db, wrestler, seller, events, log_event, game_date)
        _sign_offered_talent(
            db, world, offer, wrestler, buyer, events, log_event, game_date,
            end_date=advance_game_date(game_date, offer.contract_length_weeks * 7),
        )
        from game_service import pact_service
        pact_service.signed_from(db, world, buyer, seller, wrestler.name, game_date, log_event)
        signed.add(wrestler.id)
        db.query(TalentOfferDB).filter(
            TalentOfferDB.world_id == world.id, TalentOfferDB.wrestler_id == wrestler.id,
            TalentOfferDB.status == "pending", TalentOfferDB.source_contract_id.is_(None),
            or_(TalentOfferDB.expires_date.is_(None), TalentOfferDB.expires_date > game_date),
        ).update({"status": "rejected", "outcome": OUTBID}, synchronize_session=False)


def _sign_offered_talent(
    db: Session, world: WorldDB, offer: TalentOfferDB, wrestler: GameWrestlerDB, fed: GameFederationDB | None,
    events: List[str], log_event: Callable, game_date: str, end_date: str | None = None,
):
    db.add(ContractDB(
        world_id=world.id, wrestler_id=wrestler.id, federation_id=offer.federation_id,
        salary_weekly=offer.salary_offered, start_date=game_date, end_date=end_date, is_exclusive=True,
    ))
    offer.status = "accepted"
    end_foreign_bonds(db, world.id, wrestler, offer.federation_id, game_date)
    db.flush()
    fed_name = (fed.short_name or fed.name) if fed else "Unknown"
    log_event(
        "talent_signing", f"BREAKING: {wrestler.name} signs with {fed_name}!",
        [wrestler.id, offer.federation_id], importance=8,
    )
    events.append(f"{wrestler.name} signs with {fed_name}!")
    _get_news_service().generate_signing_news(db, world.id, wrestler.name, fed_name, game_date)
    if fed:
        fed.momentum = min(100, unless_none(fed.momentum, 50) + 3)


def _vacate_on_departure(db: Session, wrestler: GameWrestlerDB, seller: GameFederationDB,
                         events: List[str], log_event: Callable, game_date: str) -> None:
    """A champion who signs elsewhere leaves the old promotion's belts behind."""
    for title in vacate_wrestler_titles(db, wrestler, game_date, reason="vacated", federation_id=seller.id):
        log_event(
            "title_vacated", f"The {title.name} is vacated after {wrestler.name} leaves {seller.name}",
            [wrestler.id, title.id], importance=7,
        )
        events.append(f"TITLE VACATED: {title.name}")


def process_talent_offers(db: Session, world: WorldDB, events: List[str],
                          log_event: Callable, game_date: str, adapt_departure: Callable | None = None):
    """Process pending talent offers -- NPC wrestlers decide.

    Leaving a running deal costs the buyer the same fee a player promoter pays
    (``BUYOUT_WEEKS`` of the old salary), paid to the promotion that loses them.
    """
    offers = db.query(TalentOfferDB).filter(
        TalentOfferDB.world_id == world.id,
        TalentOfferDB.status == "pending",
        TalentOfferDB.source_contract_id.is_(None),
    ).order_by(TalentOfferDB.created_at, TalentOfferDB.id).all()

    # Rival offers for the same wrestler are weighed best first: pay, then
    # prestige, then time. Once one is accepted, the rest lose.
    signed = set()
    for offer in rank_offers(db, world.id, offers):
        if offer.status != "pending":
            continue
        if offer.wrestler_id in signed:
            offer.status = "rejected"
            offer.outcome = OUTBID
            continue
        # Expired?
        if offer.expires_date and offer.expires_date <= game_date:
            offer.status = "expired"
            continue

        wrestler = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id == offer.wrestler_id
        ).first()
        if not wrestler or not wrestler.is_npc:
            continue

        # Current contract
        current = get_active_contract(db, wrestler.id)
        if current is not None and current.loan_deal_id:
            continue  # on loan: the offer waits until they're home

        accept_chance = 0.1  # Base 10%
        if wrestler.morale < 30:
            accept_chance += 0.3
        if current and offer.salary_offered > current.salary_weekly * 1.5:
            accept_chance += 0.2
        if wrestler.popularity > 70:
            accept_chance -= 0.1  # Popular wrestlers are pickier

        if random.random() < accept_chance:
            fed = db.query(GameFederationDB).filter(
                GameFederationDB.id == offer.federation_id
            ).first()
            # Accept: buy out and end the old contract, create a new one
            seller = db.get(GameFederationDB, current.federation_id) if current else None
            if current:
                fee = round((current.salary_weekly or 0) * BUYOUT_WEEKS, 2)
                if fed is None or (fed.budget or 0) < fee:
                    offer.status = "rejected"
                    offer.outcome = "The promotion couldn't pay the buyout."
                    continue
                offer.buyout_fee = fee
                fed.budget -= fee
                current.status = "terminated"
                current.end_date = game_date
                if seller is not None:
                    seller.budget = (seller.budget or 0) + fee
                    if adapt_departure is not None:
                        adapt_departure(wrestler.id, seller.id, game_date)
                    _vacate_on_departure(db, wrestler, seller, events, log_event, game_date)
                    buyer_name = fed.short_name or fed.name
                    log_event(
                        "talent_buyout",
                        f"{buyer_name} pays {seller.short_name or seller.name} ${fee:,.0f} to buy out {wrestler.name}",
                        [wrestler.id, seller.id, fed.id], importance=6,
                    )
            _sign_offered_talent(
                db, world, offer, wrestler, fed, events, log_event, game_date,
                end_date=advance_game_date(game_date, (offer.contract_length_weeks or 52) * 7),
            )
            signed.add(wrestler.id)
        else:
            offer.status = "rejected"


QUARTER_MONTHS = (1, 4, 7, 10)
AI_TV_SHARE = 0.85  # what an AI promotion's network pays of the slot's worth


def is_quarter_sunday(game_date: str) -> bool:
    """The first Sunday of January, April, July and October."""
    return (get_day_of_week(game_date) == 6 and int(game_date[8:10]) <= 7
            and int(game_date[5:7]) in QUARTER_MONTHS)


def adjust_tv_deals(db: Session, world: WorldDB, events: List[str],
                    log_event: Callable):
    """Each quarter the networks look at every promotion without a signed TV deal.

    An AI promotion with no TV money gets a slot at the going rate. After that a
    hot promotion's fee goes up and a cold one's comes down. A deal signed in
    the business office fixes the fee until it runs out.
    """
    if not is_quarter_sunday(world.current_game_date):
        return

    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id,
        GameFederationDB.is_active,
    ).order_by(GameFederationDB.id).all()

    from game_service import business_office
    for fed in feds:
        if business_office.has_contract(db, fed.id):
            continue
        momentum = 50 if fed.momentum is None else fed.momentum
        old = fed.tv_deal_value or 0.0
        if not old:
            if fed.is_npc:
                fed.tv_deal_value = round(business_office.market_value(db, fed) * AI_TV_SHARE, -2)
        elif momentum > 70:
            fed.tv_deal_value = round(old * (1 + random.uniform(0.10, 0.20)), -2)
        elif momentum < 30 and old > 5000:
            fed.tv_deal_value = round(max(5000, old * (1 - random.uniform(0.05, 0.15))), -2)
        new = fed.tv_deal_value or 0.0
        if new == old:
            continue
        name = fed.short_name or fed.name
        line = (f"{name} lands a weekly TV slot worth ${new:,.0f}" if not old else
                f"{name}'s TV fee goes {'up' if new > old else 'down'} to ${new:,.0f} a week")
        log_event("tv_deal", line, [fed.id], importance=5)
        events.append(line)
