"""Deals between player promoters in the same world: loans, trades and joint supershows.

Terms Stephen set (Dec 11):

- A loan runs 1 to 8 weeks. The borrower pays the wrestler's salary while they
  are away, plus any fee agreed, and champions can't be loaned.
- A trade swaps wrestlers with their contracts unchanged, and either side can
  add cash.
- A joint supershow: each promoter books half the card of one of the host's
  shows, and the gate splits as agreed (50/50 unless they say otherwise).
- Both promoters must accept. AI-run promotions stay out for now.

A loan works through a stand-in contract at the borrower, for the same salary,
that ends when the loan does. The home contract waits as ``loaned`` and comes
back when the wrestler goes home. Payroll, booking and rosters all follow the
active contract, so the borrower pays and books the wrestler while they're away.

Proposing a deal shows both promoters the salaries in it, since whoever takes a
wrestler on pays them.
"""

from __future__ import annotations

import inspect

from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set


from game_service import league_rules
from game_service.inter_federation_service import advance_game_date
from models.game_models import (
    ChampionshipDB, ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB, MatchParticipantDB,
    PlayerDB, PromoterDealDB, ShowDB, ShowSegmentDB, WorldDB,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

KINDS = ("loan", "trade", "supershow")
# A trade or loan that both promoters said yes to can wait on the host (league rules' veto).
OPEN = ("proposed", "awaiting_host", "active")
STATUSES = OPEN + ("completed", "declined", "withdrawn", "expired", "void", "vetoed")

MIN_LOAN_WEEKS = 1
MAX_LOAN_WEEKS = 8
MAX_TRADE_EACH = 3
MAX_MONEY = 1_000_000
RESPOND_DAYS = 7
MIN_SEGMENTS_EACH = 2
MAX_SEGMENTS_EACH = 6
DEFAULT_SEGMENTS_EACH = 4
MIN_GUEST_SHARE = 10
MAX_GUEST_SHARE = 90

RENEWAL_OPEN = ("open", "offered", "countered")


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def _fed_name(fed: GameFederationDB) -> str:
    return fed.short_name or fed.name


# -----------------------------------------------------------------
# Who can deal, and with which wrestlers
# -----------------------------------------------------------------

async def player_federation(db: AsyncSession, world_id: str, federation_id: Optional[str]) -> Optional[GameFederationDB]:
    """The federation, if it is active, player-run and in this world."""
    if not federation_id:
        return None
    fed = (await db.scalars(select(GameFederationDB).filter_by(id=federation_id, world_id=world_id))).first()
    if fed is None or fed.is_npc or not fed.is_active:
        return None
    runner = (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.federation_id == fed.id, PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True)))).first()
    return fed if runner else None


async def partners(db: AsyncSession, world_id: str, federation_id: str) -> List[GameFederationDB]:
    """Other player-run promotions in the world, by name."""
    rows = list((await db.scalars(select(GameFederationDB).join(PlayerDB, PlayerDB.federation_id == GameFederationDB.id).where(GameFederationDB.world_id == world_id, GameFederationDB.id != federation_id, GameFederationDB.is_active.is_(True), GameFederationDB.is_npc.is_(False), PlayerDB.world_id == world_id, PlayerDB.player_type == "promoter", PlayerDB.is_active.is_(True)).order_by(GameFederationDB.name, GameFederationDB.id))).all())
    return list({fed.id: fed for fed in rows}.values())


def deal_wrestler_ids(deal: PromoterDealDB) -> List[str]:
    terms = deal.terms or {}
    if deal.kind == "loan":
        return [terms["wrestler_id"]] if terms.get("wrestler_id") else []
    return list(terms.get("give_wrestler_ids") or []) + list(terms.get("get_wrestler_ids") or [])


async def _in_open_deals(db: AsyncSession, world_id: str, exclude_deal_id: Optional[str] = None) -> Set[str]:
    ids: Set[str] = set()
    for deal in await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world_id, PromoterDealDB.status.in_(OPEN))):
        if deal.id != exclude_deal_id:
            ids.update(deal_wrestler_ids(deal))
    return ids


async def _champions(db: AsyncSession, world_id: str, wrestler_ids: Iterable[str]) -> Set[str]:
    ids = list(wrestler_ids)
    if not ids:
        return set()
    return {row[0] for row in await db.execute(select(ChampionshipDB.current_holder_id).where(ChampionshipDB.world_id == world_id, ChampionshipDB.current_holder_id.in_(ids)))}


async def _player_run(db: AsyncSession, world_id: str, wrestler_ids: Iterable[str]) -> Set[str]:
    ids = list(wrestler_ids)
    if not ids:
        return set()
    return {row[0] for row in await db.execute(select(PlayerDB.wrestler_id).where(PlayerDB.world_id == world_id, PlayerDB.wrestler_id.in_(ids), PlayerDB.is_active.is_(True)))}


async def _in_talks(db: AsyncSession, world_id: str, wrestler_ids: Iterable[str]) -> Set[str]:
    ids = list(wrestler_ids)
    if not ids:
        return set()
    return {row[0] for row in await db.execute(select(ContractRenewalDB.wrestler_id).where(ContractRenewalDB.world_id == world_id, ContractRenewalDB.wrestler_id.in_(ids), ContractRenewalDB.status.in_(RENEWAL_OPEN)))}


async def _booked_ahead(db: AsyncSession, world_id: str, wrestler_ids: Iterable[str]) -> Set[str]:
    """Wrestlers on a card that hasn't run yet."""
    ids = list(wrestler_ids)
    if not ids:
        return set()
    return {row[0] for row in await db.execute(select(MatchParticipantDB.wrestler_id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(ShowDB.world_id == world_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), MatchParticipantDB.wrestler_id.in_(ids)))}


async def _home_contracts(db: AsyncSession, world_id: str, federation_id: str,
                    wrestler_ids: Optional[Sequence[str]] = None) -> List[tuple]:
    stmt = select(ContractDB, GameWrestlerDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id,
    ).where(
        ContractDB.world_id == world_id, ContractDB.federation_id == federation_id,
        ContractDB.status == "active", ContractDB.loan_deal_id.is_(None),
        GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active.is_(True),
    )
    if wrestler_ids is not None:
        stmt = stmt.where(GameWrestlerDB.id.in_(list(wrestler_ids)))
    return list((await db.execute(stmt.order_by(GameWrestlerDB.name, GameWrestlerDB.id))).all())


async def _blockers(db: AsyncSession, world_id: str, wrestler_ids: Sequence[str],
              exclude_deal_id: Optional[str] = None) -> Dict[str, str]:
    """Why each wrestler can't be dealt right now, if anything stops it."""
    reasons: Dict[str, str] = {}
    checks = (
        (await _champions(db, world_id, wrestler_ids), "holds a title"),
        (await _player_run(db, world_id, wrestler_ids), "is played by someone"),
        (await _in_open_deals(db, world_id, exclude_deal_id), "is already in a deal"),
        (await _in_talks(db, world_id, wrestler_ids), "is in contract talks"),
        (await _booked_ahead(db, world_id, wrestler_ids), "is booked on a card that hasn't run yet"),
    )
    for wrestler_id in wrestler_ids:
        for blocked, reason in checks:
            if wrestler_id in blocked:
                reasons[wrestler_id] = reason
                break
    return reasons


async def dealable(db: AsyncSession, world: WorldDB, federation_id: str) -> List[dict]:
    """A promotion's wrestlers who could go into a deal today."""
    rows = await _home_contracts(db, world.id, federation_id)
    blocked = await _blockers(db, world.id, [w.id for _, w in rows])
    return [{
        "wrestler_id": wrestler.id, "name": wrestler.name, "contract_end_date": contract.end_date,
        "max_loan_weeks": _max_loan_weeks(contract, world.current_game_date),
    } for contract, wrestler in rows if wrestler.id not in blocked]


def _max_loan_weeks(contract: ContractDB, game_date: str) -> int:
    for weeks in range(MAX_LOAN_WEEKS, 0, -1):
        if not contract.end_date or contract.end_date >= advance_game_date(game_date, weeks * 7):
            return weeks
    return 0


# -----------------------------------------------------------------
# Proposing
# -----------------------------------------------------------------

async def _require_pair(db: AsyncSession, world: WorldDB, proposer_id: str, partner_id: str) -> tuple:
    proposer = await player_federation(db, world.id, proposer_id)
    if proposer is None:
        raise ValueError("Only a promotion run by a player can make deals.")
    partner = await player_federation(db, world.id, partner_id)
    if partner is None or partner.id == proposer.id:
        raise ValueError("Deals are only with another promotion run by a player in this world.")
    return proposer, partner


def _money_in(amount: Optional[float], what: str) -> float:
    try:
        value = round(float(amount or 0), 2)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"The {what} must be a number.")
    if abs(value) > MAX_MONEY:
        raise ValueError(f"The {what} can be at most {_money(MAX_MONEY)}.")
    return value


async def _check_wrestlers(db: AsyncSession, world: WorldDB, federation: GameFederationDB, wrestler_ids: Sequence[str],
                     exclude_deal_id: Optional[str] = None) -> Dict[str, tuple]:
    """The home contracts of these wrestlers at this federation, or why one can't be dealt."""
    rows = {w.id: (c, w) for c, w in await _home_contracts(db, world.id, federation.id, wrestler_ids)}
    for wrestler_id in wrestler_ids:
        if wrestler_id not in rows:
            raise ValueError(f"Everyone in the deal must be an active wrestler signed to {_fed_name(federation)}.")
    blocked = await _blockers(db, world.id, wrestler_ids, exclude_deal_id)
    for wrestler_id, reason in blocked.items():
        raise ValueError(f"{rows[wrestler_id][1].name} {reason}, so they can't go into a deal.")
    return rows


async def _new_deal(db: AsyncSession, world: WorldDB, kind: str, proposer: GameFederationDB, partner: GameFederationDB,
              terms: dict) -> PromoterDealDB:
    deal = PromoterDealDB(
        world_id=world.id, kind=kind, status="proposed",
        proposer_federation_id=proposer.id, partner_federation_id=partner.id, terms=terms,
        proposed_on=world.current_game_date,
        respond_by=advance_game_date(world.current_game_date, RESPOND_DAYS),
    )
    db.add(deal)
    await db.flush()
    from game_service import notification_service
    await notification_service.safely(
        notification_service.notify_players, db, world.id, "deal",
        f"{_fed_name(proposer)} proposed a {kind.replace('_', ' ')}",
        f"Answer by {deal.respond_by}.", federation_ids=[partner.id],
        link=notification_service.TALENT, key=f"deal:{deal.id}",
    )
    return deal


async def _loan_terms(db: AsyncSession, world: WorldDB, proposer: GameFederationDB, partner: GameFederationDB,
                wrestler_id: str, weeks: int, fee: float, exclude_deal_id: Optional[str] = None) -> dict:
    if not isinstance(weeks, int) or isinstance(weeks, bool) or not MIN_LOAN_WEEKS <= weeks <= MAX_LOAN_WEEKS:
        raise ValueError(f"A loan runs {MIN_LOAN_WEEKS} to {MAX_LOAN_WEEKS} weeks.")
    fee = _money_in(fee, "loan fee")
    if fee < 0:
        raise ValueError("The loan fee can't be negative.")
    lender = None
    for fed in (proposer, partner):
        if await _home_contracts(db, world.id, fed.id, [wrestler_id]):
            lender = fed
    if lender is None:
        raise ValueError("Pick an active wrestler signed to one of the two promotions.")
    contract, wrestler = (await _check_wrestlers(db, world, lender, [wrestler_id], exclude_deal_id))[wrestler_id]
    if _max_loan_weeks(contract, world.current_game_date) < weeks:
        raise ValueError(f"{wrestler.name}'s contract ends {contract.end_date}, before a {weeks}-week loan would.")
    borrower = partner if lender.id == proposer.id else proposer
    return {
        "wrestler_id": wrestler.id, "lender_federation_id": lender.id, "borrower_federation_id": borrower.id,
        "weeks": weeks, "fee": fee, "salary_weekly": contract.salary_weekly,
    }


async def propose_loan(db: AsyncSession, world: WorldDB, proposer_id: str, partner_id: str, wrestler_id: str,
                 weeks: int, fee: float = 0) -> PromoterDealDB:
    """Offer to lend a wrestler, or ask to borrow one. The wrestler's promotion is the lender."""
    proposer, partner = await _require_pair(db, world, proposer_id, partner_id)
    terms = await _loan_terms(db, world, proposer, partner, wrestler_id, weeks, fee)
    await league_rules.check_deal(db, world, "loan", proposer.id, partner.id, terms)
    return await _new_deal(db, world, "loan", proposer, partner, terms)


async def _trade_terms(db: AsyncSession, world: WorldDB, proposer: GameFederationDB, partner: GameFederationDB,
                 give_ids: Sequence[str], get_ids: Sequence[str], cash: float,
                 exclude_deal_id: Optional[str] = None) -> dict:
    give_ids, get_ids = list(dict.fromkeys(give_ids or [])), list(dict.fromkeys(get_ids or []))
    if not give_ids and not get_ids:
        raise ValueError("A trade needs at least one wrestler.")
    if len(give_ids) > MAX_TRADE_EACH or len(get_ids) > MAX_TRADE_EACH:
        raise ValueError(f"Each side can trade at most {MAX_TRADE_EACH} wrestlers.")
    if set(give_ids) & set(get_ids):
        raise ValueError("A wrestler can only be on one side of a trade.")
    cash = _money_in(cash, "cash")
    give = await _check_wrestlers(db, world, proposer, give_ids, exclude_deal_id)
    get = await _check_wrestlers(db, world, partner, get_ids, exclude_deal_id)
    return {
        "give_wrestler_ids": give_ids, "get_wrestler_ids": get_ids, "cash": cash,
        "salaries": {wid: c.salary_weekly for wid, (c, _) in {**give, **get}.items()},
    }


async def propose_trade(db: AsyncSession, world: WorldDB, proposer_id: str, partner_id: str,
                  give_ids: Sequence[str], get_ids: Sequence[str], cash: float = 0) -> PromoterDealDB:
    """Offer wrestlers for wrestlers. Positive cash is paid by the proposer, negative by the partner."""
    proposer, partner = await _require_pair(db, world, proposer_id, partner_id)
    terms = await _trade_terms(db, world, proposer, partner, give_ids, get_ids, cash)
    await league_rules.check_deal(db, world, "trade", proposer.id, partner.id, terms)
    return await _new_deal(db, world, "trade", proposer, partner, terms)


async def open_supershow(db: AsyncSession, show_id: str, exclude_deal_id: Optional[str] = None) -> Optional[PromoterDealDB]:
    """The open supershow deal on this show, if any."""
    stmt = select(PromoterDealDB).where(
        PromoterDealDB.show_id == show_id, PromoterDealDB.kind == "supershow", PromoterDealDB.status.in_(OPEN),
    )
    if exclude_deal_id:
        stmt = stmt.where(PromoterDealDB.id != exclude_deal_id)
    return (await db.scalars(stmt)).first()


async def joint_deal(db: AsyncSession, show_id: str) -> Optional[PromoterDealDB]:
    """The accepted supershow deal that makes this a joint show, if any."""
    return (await db.scalars(select(PromoterDealDB).where(PromoterDealDB.show_id == show_id, PromoterDealDB.kind == "supershow", PromoterDealDB.status == "active"))).first()


async def segments_booked(db: AsyncSession, show: ShowDB, federation_id: str) -> int:
    """Segments on the card booked by this side. Unmarked segments are the host's."""
    stmt = select(func.count()).select_from(ShowSegmentDB).where(
        ShowSegmentDB.show_id == show.id, ShowSegmentDB.slot.is_(None),
    )
    if federation_id == show.federation_id:
        stmt = stmt.where((ShowSegmentDB.booked_by_federation_id.is_(None))
                          | (ShowSegmentDB.booked_by_federation_id == federation_id))
    else:
        stmt = stmt.where(ShowSegmentDB.booked_by_federation_id == federation_id)
    return await db.scalar(stmt) or 0


async def booking_room(db: AsyncSession, show: ShowDB, federation_id: str) -> None:
    """On a joint show, refuse a booking once this side's half of the card is full."""
    deal = await joint_deal(db, show.id)
    if deal is None:
        return
    each = (deal.terms or {}).get("segments_each") or DEFAULT_SEGMENTS_EACH
    if await segments_booked(db, show, federation_id) >= each:
        raise ValueError(f"Your half of this joint card is full: {each} segments each.")


async def _host_show(db: AsyncSession, world: WorldDB, host: GameFederationDB, show_id: Optional[str],
               segments_each: int, exclude_deal_id: Optional[str] = None) -> ShowDB:
    show = await db.get(ShowDB, show_id) if show_id else None
    if show is None or show.world_id != world.id or show.federation_id != host.id:
        raise ValueError(f"Pick one of {_fed_name(host)}'s upcoming shows.")
    if show.is_completed or show.is_canceled or show.game_date <= world.current_game_date:
        raise ValueError(f"{show.name} has already run or is too close: pick a show at least a day away.")
    if await open_supershow(db, show.id, exclude_deal_id):
        raise ValueError(f"{show.name} is already in a supershow deal.")
    booked = await segments_booked(db, show, host.id)
    if booked > segments_each:
        raise ValueError(f"{show.name} already has {booked} segments, more than the {segments_each} "
                         "each side would book.")
    return show


async def _supershow_terms(db: AsyncSession, world: WorldDB, proposer: GameFederationDB, partner: GameFederationDB,
                     show_id: Optional[str], guest_share: int, segments_each: int,
                     exclude_deal_id: Optional[str] = None) -> dict:
    for value, low, high, what in (
        (guest_share, MIN_GUEST_SHARE, MAX_GUEST_SHARE, "guest's share of the gate"),
        (segments_each, MIN_SEGMENTS_EACH, MAX_SEGMENTS_EACH, "segments each side books"),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"The {what} must be {low} to {high}.")
    show = await _host_show(db, world, proposer, show_id, segments_each, exclude_deal_id)
    return {
        "show_id": show.id, "show_name": show.name, "show_date": show.game_date,
        "host_federation_id": proposer.id, "guest_federation_id": partner.id,
        "guest_share": guest_share, "segments_each": segments_each,
    }


async def propose_supershow(db: AsyncSession, world: WorldDB, proposer_id: str, partner_id: str, show_id: str,
                      guest_share: int = 50, segments_each: int = DEFAULT_SEGMENTS_EACH) -> PromoterDealDB:
    """Invite another promoter to book half of one of your upcoming shows and share its gate."""
    proposer, partner = await _require_pair(db, world, proposer_id, partner_id)
    terms = await _supershow_terms(db, world, proposer, partner, show_id, guest_share, segments_each)
    deal = await _new_deal(db, world, "supershow", proposer, partner, terms)
    deal.show_id = terms["show_id"]
    deal.respond_by = min(deal.respond_by, terms["show_date"])
    return deal


# -----------------------------------------------------------------
# Answering
# -----------------------------------------------------------------

def _require(deal: PromoterDealDB, *statuses: str) -> None:
    if deal.status not in statuses:
        raise ValueError(f"This deal is {deal.status}, so that can't be done now.")


def _close(deal: PromoterDealDB, status: str, game_date: str, outcome: str) -> None:
    deal.status, deal.decided_on, deal.outcome = status, game_date, outcome


def decline(db: AsyncSession, deal: PromoterDealDB, game_date: str) -> None:
    _require(deal, "proposed")
    _close(deal, "declined", game_date, "They said no.")


def withdraw(db: AsyncSession, deal: PromoterDealDB, game_date: str) -> None:
    _require(deal, "proposed")
    _close(deal, "withdrawn", game_date, "Withdrawn before they answered.")


def _pay(payer: GameFederationDB, payee: GameFederationDB, amount: float, what: str) -> None:
    if amount <= 0:
        return
    if (payer.budget or 0) < amount:
        raise ValueError(f"{_fed_name(payer)} can't cover the {_money(amount)} {what} right now.")
    payer.budget = (payer.budget or 0) - amount
    payee.budget = (payee.budget or 0) + amount


def _record(db: AsyncSession, world: WorldDB, contract: ContractDB, field: str, old, new, reason: str) -> None:
    from game_service.audit_service import record_change
    record_change(
        db, entity_type="contract", entity_id=contract.id, field_name=field, old_value=old, new_value=new,
        action="update", actor_type="system", world_id=world.id, reason=reason,
    )


async def _leave_vision(db: AsyncSession, federation_id: str, wrestler_id: str, game_date: str) -> None:
    from game_service.booking_vision_service import adapt_vision_for_departure
    from models.game_models import BookingVisionDB
    vision = (await db.scalars(select(BookingVisionDB).where(BookingVisionDB.federation_id == federation_id))).first()
    if vision:
        await adapt_vision_for_departure(db, vision, wrestler_id, game_date)


async def _feds(db: AsyncSession, deal: PromoterDealDB) -> tuple:
    proposer = (await db.scalars(select(GameFederationDB).filter_by(id=deal.proposer_federation_id).with_for_update())).one()
    partner = (await db.scalars(select(GameFederationDB).filter_by(id=deal.partner_federation_id).with_for_update())).one()
    return proposer, partner


async def accept(db: AsyncSession, deal: PromoterDealDB, world: WorldDB, log_event: Callable,
           host_approved: bool = False) -> None:
    """The partner's yes. Checks every term again, then the deal happens at once.

    With the league's host veto on, a trade or loan between two other promoters
    waits for the host instead (``awaiting_host``) until :func:`host_decide`.
    """
    _require(deal, "awaiting_host" if host_approved else "proposed")
    game_date = world.current_game_date
    proposer, partner = await _require_pair(db, world, deal.proposer_federation_id, deal.partner_federation_id)
    proposer, partner = await _feds(db, deal)
    await league_rules.check_deal(db, world, deal.kind, proposer.id, partner.id, deal.terms or {})
    if not host_approved and await league_rules.needs_host(db, world, deal.kind, (proposer.id, partner.id)):
        old = dict(deal.terms or {})
        if deal.kind == "loan":  # check the terms still stand before the host sees them
            await _loan_terms(db, world, proposer, partner, old.get("wrestler_id"), old.get("weeks"), old.get("fee"),
                        exclude_deal_id=deal.id)
        else:
            await _trade_terms(db, world, proposer, partner, old.get("give_wrestler_ids") or [],
                         old.get("get_wrestler_ids") or [], old.get("cash") or 0, exclude_deal_id=deal.id)
        deal.status, deal.decided_on = "awaiting_host", game_date
        deal.outcome = "Both said yes. Waiting on the host."
        await db.flush()
        return
    if deal.kind == "loan":
        await _accept_loan(db, deal, world, proposer, partner, game_date, log_event)
    elif deal.kind == "trade":
        await _accept_trade(db, deal, world, proposer, partner, game_date, log_event)
    elif deal.kind == "supershow":
        await _accept_supershow(db, deal, world, proposer, partner, game_date, log_event)
    else:
        raise ValueError("Unknown kind of deal.")
    deal.decided_on = game_date
    await db.flush()


async def host_decide(db: AsyncSession, deal: PromoterDealDB, world: WorldDB, approve: bool, log_event: Callable,
                auto: bool = False) -> None:
    """The host lets a trade or loan through, or vetoes it."""
    _require(deal, "awaiting_host")
    game_date = world.current_game_date
    proposer, partner = (await db.get(GameFederationDB, deal.proposer_federation_id),
                         await db.get(GameFederationDB, deal.partner_federation_id))
    if not approve:
        _close(deal, "vetoed", game_date, "The host vetoed it.")
        log_event("deal_vetoed", f"The host vetoed a {deal.kind} between {_fed_name(proposer)} and "
                                 f"{_fed_name(partner)}.", [proposer.id, partner.id], importance=5)
        await db.flush()
        return
    await accept(db, deal, world, log_event, host_approved=True)
    note = "No word from the host in time, so it went through." if auto else "The host approved it."
    deal.outcome = f"{deal.outcome} {note}".strip() if deal.outcome else note
    log_event("deal_approved", f"{note.rstrip('.')}: a {deal.kind} between {_fed_name(proposer)} and "
                               f"{_fed_name(partner)}.", [proposer.id, partner.id], importance=4)
    await db.flush()


async def _accept_loan(db, deal, world, proposer, partner, game_date, log_event) -> None:
    old = dict(deal.terms or {})
    terms = await _loan_terms(db, world, proposer, partner, old.get("wrestler_id"), old.get("weeks"), old.get("fee"),
                        exclude_deal_id=deal.id)
    if terms["lender_federation_id"] != old.get("lender_federation_id"):
        raise ValueError("The wrestler has changed promotions since this was offered.")
    if terms["salary_weekly"] != old.get("salary_weekly"):
        raise ValueError("The wrestler's salary changed since this was offered. Make a new offer.")
    lender = proposer if proposer.id == terms["lender_federation_id"] else partner
    borrower = partner if lender is proposer else proposer
    _pay(borrower, lender, terms["fee"], "loan fee")

    home = (await _home_contracts(db, world.id, lender.id, [terms["wrestler_id"]]))[0][0]
    ends_on = advance_game_date(game_date, terms["weeks"] * 7)
    home.status = "loaned"
    _record(db, world, home, "status", "active", "loaned", "loaned_out")
    stand_in = ContractDB(
        world_id=world.id, wrestler_id=home.wrestler_id, federation_id=borrower.id, status="active",
        salary_weekly=home.salary_weekly, start_date=game_date, end_date=ends_on,
        is_exclusive=home.is_exclusive, merchandise_split=home.merchandise_split,
        downside_guarantee=home.downside_guarantee, loan_deal_id=deal.id,
    )
    db.add(stand_in)
    await db.flush()
    await _leave_vision(db, lender.id, home.wrestler_id, game_date)

    deal.terms = {**terms, "original_contract_id": home.id, "loan_contract_id": stand_in.id}
    deal.status, deal.starts_on, deal.ends_on = "active", game_date, ends_on
    deal.outcome = f"On loan until {ends_on}."
    wrestler = await db.get(GameWrestlerDB, home.wrestler_id)
    weeks = terms["weeks"]
    log_event(
        "wrestler_loaned",
        f"{wrestler.name} joins {_fed_name(borrower)} on loan from {_fed_name(lender)} "
        f"for {weeks} week{'s' if weeks != 1 else ''}.",
        [wrestler.id, lender.id, borrower.id], importance=6,
    )


async def _accept_trade(db, deal, world, proposer, partner, game_date, log_event) -> None:
    old = dict(deal.terms or {})
    terms = await _trade_terms(db, world, proposer, partner, old.get("give_wrestler_ids") or [],
                         old.get("get_wrestler_ids") or [], old.get("cash") or 0, exclude_deal_id=deal.id)
    if terms["salaries"] != old.get("salaries"):
        raise ValueError("A salary in this trade changed since it was offered. Make a new offer.")
    cash = terms["cash"]
    if cash > 0:
        _pay(proposer, partner, cash, "cash in the trade")
    elif cash < 0:
        _pay(partner, proposer, -cash, "cash in the trade")
    moves = [(wid, proposer, partner) for wid in terms["give_wrestler_ids"]] + \
            [(wid, partner, proposer) for wid in terms["get_wrestler_ids"]]
    names: Dict[str, List[str]] = {proposer.id: [], partner.id: []}
    for wrestler_id, old_fed, new_fed in moves:
        contract, wrestler = (await _home_contracts(db, world.id, old_fed.id, [wrestler_id]))[0]
        contract.federation_id = new_fed.id
        _record(db, world, contract, "federation_id", old_fed.id, new_fed.id, "traded")
        await _leave_vision(db, old_fed.id, wrestler_id, game_date)
        names[new_fed.id].append(wrestler.name)
    deal.terms = terms
    _close(deal, "completed", game_date, "Trade done.")
    parts = [f"{' and '.join(names[fed.id])} to {_fed_name(fed)}" for fed in (proposer, partner) if names[fed.id]]
    log_event(
        "wrestlers_traded",
        f"{_fed_name(proposer)} and {_fed_name(partner)} make a trade: {'; '.join(parts)}.",
        [wid for wid, _, _ in moves] + [proposer.id, partner.id], importance=6,
    )


async def _accept_supershow(db, deal, world, proposer, partner, game_date, log_event) -> None:
    old = dict(deal.terms or {})
    terms = await _supershow_terms(db, world, proposer, partner, deal.show_id, old.get("guest_share"),
                             old.get("segments_each"), exclude_deal_id=deal.id)
    deal.terms = terms
    deal.status, deal.starts_on, deal.ends_on = "active", game_date, terms["show_date"]
    deal.outcome = f"Joint show on {terms['show_date']}."
    log_event(
        "joint_supershow",
        f"{_fed_name(proposer)} and {_fed_name(partner)} announce a joint supershow: "
        f"{terms['show_name']} on {terms['show_date']}.",
        [proposer.id, partner.id], importance=7,
    )


async def _emit_private(private_event: Callable, *args, **kwargs) -> None:
    res = await _emit_private(private_event, *args, **kwargs)
    if inspect.isawaitable(res):
        await res


async def _settle_supershow(db: AsyncSession, deal: PromoterDealDB, game_date: str, private_event: Callable) -> None:
    """Split the gate once the joint show has run; call the deal off if it never will."""
    terms = deal.terms or {}
    show = await db.get(ShowDB, deal.show_id) if deal.show_id else None
    host = await db.get(GameFederationDB, terms.get("host_federation_id"))
    guest = await db.get(GameFederationDB, terms.get("guest_federation_id"))
    feds = [f.id for f in (host, guest) if f is not None]
    if show is None or show.is_canceled or (not show.is_completed and show.game_date < game_date):
        _close(deal, "void", game_date, "The show didn't run, so there was no gate to split.")
        await _emit_private(private_event, f"[DEAL] The joint supershow {terms.get('show_name', '')} didn't run. No gate to split.",
                      federation_ids=feds)
        return
    if not show.is_completed:
        return
    gate = round(show.gate_revenue or 0, 2)
    cut = round(gate * (terms.get("guest_share") or 0) / 100, 2)
    if host is not None and guest is not None and cut > 0:
        host.weekly_revenue = (host.weekly_revenue or 0) - cut
        guest.weekly_revenue = (guest.weekly_revenue or 0) + cut
    deal.terms = {**terms, "gate": gate, "guest_cut": cut}
    _close(deal, "completed", game_date, f"The gate was {_money(gate)}; {_money(cut)} went to the guest.")
    if host is not None and guest is not None:
        await _emit_private(private_event, 
            f"[DEAL] {show.name} drew {_money(gate)} at the gate. {_fed_name(guest)}'s share is {_money(cut)}.",
            federation_ids=feds,
        )


# -----------------------------------------------------------------
# Each day
# -----------------------------------------------------------------

async def process_deals(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable,
                  private_event: Callable) -> None:
    """Let unanswered offers lapse and bring loaned wrestlers home. Runs before contracts expire."""
    for deal in list((await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world.id, PromoterDealDB.status == "proposed", PromoterDealDB.respond_by <= game_date).order_by(PromoterDealDB.respond_by, PromoterDealDB.id))).all()):
        _close(deal, "expired", game_date, "No answer in time.")
        partner = await db.get(GameFederationDB, deal.partner_federation_id)
        await _emit_private(private_event, f"[DEAL] Your {deal.kind} offer to {_fed_name(partner)} lapsed with no answer.",
                      federation_ids=[deal.proposer_federation_id])

    for deal in list((await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world.id, PromoterDealDB.status == "awaiting_host", PromoterDealDB.decided_on <= advance_game_date(game_date, -league_rules.HOST_DAYS)).order_by(PromoterDealDB.decided_on, PromoterDealDB.id))).all()):
        try:
            async with db.begin_nested():
                await host_decide(db, deal, world, True, log_event, auto=True)
        except ValueError as e:
            _close(deal, "void", game_date, f"It couldn't go through: {e}")
        await _emit_private(private_event, f"[DEAL] {deal.outcome}",
                      federation_ids=[deal.proposer_federation_id, deal.partner_federation_id])

    for deal in list((await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world.id, PromoterDealDB.kind == "loan", PromoterDealDB.status == "active", PromoterDealDB.ends_on <= game_date).order_by(PromoterDealDB.ends_on, PromoterDealDB.id))).all()):
        await end_loan(db, world, deal, game_date, log_event, private_event)

    for deal in list((await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world.id, PromoterDealDB.kind == "supershow", PromoterDealDB.status == "active", PromoterDealDB.ends_on <= game_date).order_by(PromoterDealDB.ends_on, PromoterDealDB.id))).all()):
        await _settle_supershow(db, deal, game_date, private_event)


async def end_loan(db: AsyncSession, world: WorldDB, deal: PromoterDealDB, game_date: str, log_event: Callable,
             private_event: Callable) -> None:
    from game_service.wrestler_lifecycle_service import vacate_wrestler_titles
    terms = deal.terms or {}
    stand_in = await db.get(ContractDB, terms.get("loan_contract_id"))
    home = await db.get(ContractDB, terms.get("original_contract_id"))
    wrestler = await db.get(GameWrestlerDB, terms.get("wrestler_id"))
    lender = await db.get(GameFederationDB, terms.get("lender_federation_id"))
    borrower = await db.get(GameFederationDB, terms.get("borrower_federation_id"))
    returning = stand_in is not None and stand_in.status == "active"
    if returning:
        stand_in.status, stand_in.end_date = "loan_ended", game_date
        _record(db, world, stand_in, "status", "active", "loan_ended", "loan_ended")
    if home is not None and home.status == "loaned":
        new = "active" if returning and wrestler is not None and wrestler.is_active else "terminated"
        home.status = new
        if new == "terminated":
            home.end_date = game_date
        _record(db, world, home, "status", "loaned", new, "loan_ended")
    if wrestler is not None and borrower is not None:
        await vacate_wrestler_titles(db, wrestler, game_date, reason="loan_ended", federation_id=borrower.id)
    _close(deal, "completed", game_date, "The loan ended and they went home." if returning else "The loan ended.")
    if wrestler is not None and lender is not None and borrower is not None and returning:
        log_event("loan_ended", f"{wrestler.name}'s loan at {_fed_name(borrower)} ends. "
                                f"They're back with {_fed_name(lender)}.",
                  [wrestler.id, lender.id, borrower.id], importance=5)
        await _emit_private(private_event, f"[DEAL] {wrestler.name}'s loan is over. They're back on {_fed_name(lender)}'s roster.",
                      federation_ids=[lender.id, borrower.id])
    await db.flush()


# -----------------------------------------------------------------
# Views
# -----------------------------------------------------------------

def _wrestler(names: Dict[str, str], wrestler_id: str, salaries: Optional[dict] = None) -> dict:
    row = {"wrestler_id": wrestler_id, "name": names.get(wrestler_id, "Unknown")}
    if salaries is not None:
        row["salary_weekly"] = salaries.get(wrestler_id)
    return row


async def serialize(db: AsyncSession, deal: PromoterDealDB, viewer_federation_id: str) -> dict:
    feds = {f.id: f for f in await db.scalars(select(GameFederationDB).where(GameFederationDB.id.in_(
        [deal.proposer_federation_id, deal.partner_federation_id])))}
    wrestler_ids = deal_wrestler_ids(deal)
    names = dict((await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_(wrestler_ids)))).all())
    terms = deal.terms or {}
    you_proposed = deal.proposer_federation_id == viewer_federation_id
    out = {
        "id": deal.id, "kind": deal.kind, "status": deal.status,
        "proposer": {"federation_id": deal.proposer_federation_id,
                     "name": _fed_name(feds[deal.proposer_federation_id])},
        "partner": {"federation_id": deal.partner_federation_id,
                    "name": _fed_name(feds[deal.partner_federation_id])},
        "you_proposed": you_proposed,
        "can_answer": deal.status == "proposed" and not you_proposed,
        "waiting_on_host": deal.status == "awaiting_host",
        "can_withdraw": deal.status == "proposed" and you_proposed,
        "proposed_on": deal.proposed_on, "respond_by": deal.respond_by, "decided_on": deal.decided_on,
        "starts_on": deal.starts_on, "ends_on": deal.ends_on, "outcome": deal.outcome,
    }
    if deal.kind == "supershow":
        mine = viewer_federation_id == terms.get("host_federation_id")
        out["supershow"] = {
            "show_id": deal.show_id, "show_name": terms.get("show_name"), "show_date": terms.get("show_date"),
            "host_federation_id": terms.get("host_federation_id"),
            "guest_federation_id": terms.get("guest_federation_id"),
            "guest_share": terms.get("guest_share"), "segments_each": terms.get("segments_each"),
            "gate": terms.get("gate"), "guest_cut": terms.get("guest_cut"), "you_host": mine,
        }
    elif deal.kind == "loan":
        out["loan"] = {
            "wrestler": _wrestler(names, terms.get("wrestler_id")),
            "lender_federation_id": terms.get("lender_federation_id"),
            "borrower_federation_id": terms.get("borrower_federation_id"),
            "weeks": terms.get("weeks"), "fee": terms.get("fee"), "salary_weekly": terms.get("salary_weekly"),
        }
    elif deal.kind == "trade":
        salaries = terms.get("salaries") or {}
        out["trade"] = {
            "give": [_wrestler(names, wid, salaries) for wid in terms.get("give_wrestler_ids") or []],
            "get": [_wrestler(names, wid, salaries) for wid in terms.get("get_wrestler_ids") or []],
            "cash": terms.get("cash") or 0,
        }
    return out


async def host_view(db: AsyncSession, deal: PromoterDealDB) -> dict:
    """What the host sees of a deal waiting on them: who moves and any money, but no salaries."""
    feds = {f.id: f for f in await db.scalars(select(GameFederationDB).where(GameFederationDB.id.in_(
        [deal.proposer_federation_id, deal.partner_federation_id])))}
    names = dict((await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(
        GameWrestlerDB.id.in_(deal_wrestler_ids(deal))))).all())
    terms = deal.terms or {}
    out = {
        "id": deal.id, "kind": deal.kind, "agreed_on": deal.decided_on,
        "proposer": _fed_name(feds[deal.proposer_federation_id]),
        "partner": _fed_name(feds[deal.partner_federation_id]),
    }
    if deal.kind == "loan":
        out["loan"] = {"wrestler": names.get(terms.get("wrestler_id"), "Unknown"), "weeks": terms.get("weeks"),
                       "fee": terms.get("fee") or 0,
                       "to": _fed_name(feds[terms["borrower_federation_id"]])
                       if terms.get("borrower_federation_id") in feds else None}
    else:
        out["trade"] = {"give": [names.get(w, "Unknown") for w in terms.get("give_wrestler_ids") or []],
                        "get": [names.get(w, "Unknown") for w in terms.get("get_wrestler_ids") or []],
                        "cash": terms.get("cash") or 0}
    return out


async def upcoming_shows(db: AsyncSession, world: WorldDB, federation_id: str) -> List[dict]:
    """A promotion's shows that could host a joint supershow."""
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world.id, ShowDB.federation_id == federation_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowDB.game_date > world.current_game_date).order_by(ShowDB.game_date, ShowDB.id).limit(20))).all())
    return [{"show_id": show.id, "name": show.name, "game_date": show.game_date,
             "segments_booked": await segments_booked(db, show, federation_id)}
            for show in shows if await open_supershow(db, show.id) is None]


async def overview(db: AsyncSession, world: WorldDB, federation_id: str) -> dict:
    """Everything a promoter's Deals screen shows: their deals, who they can deal with, and with whom."""
    open_first = {status: index for index, status in enumerate(STATUSES)}
    deals = list((await db.scalars(select(PromoterDealDB).where(PromoterDealDB.world_id == world.id, (PromoterDealDB.proposer_federation_id == federation_id)
        | (PromoterDealDB.partner_federation_id == federation_id)).order_by(PromoterDealDB.created_at.desc(), PromoterDealDB.id.desc()).limit(100))).all())
    deals.sort(key=lambda d: open_first.get(d.status, len(STATUSES)))
    return {
        "federation_id": federation_id,
        "game_date": world.current_game_date,
        "limits": {"min_loan_weeks": MIN_LOAN_WEEKS, "max_loan_weeks": MAX_LOAN_WEEKS,
                   "max_trade_each": MAX_TRADE_EACH, "respond_days": RESPOND_DAYS,
                   "min_segments_each": MIN_SEGMENTS_EACH, "max_segments_each": MAX_SEGMENTS_EACH,
                   "min_guest_share": MIN_GUEST_SHARE, "max_guest_share": MAX_GUEST_SHARE},
        "roster": await dealable(db, world, federation_id),
        "shows": await upcoming_shows(db, world, federation_id),
        "partners": [{"federation_id": fed.id, "name": _fed_name(fed), "roster": await dealable(db, world, fed.id)}
                     for fed in await partners(db, world.id, federation_id)],
        "deals": [await serialize(db, deal, federation_id) for deal in deals],
        "waiting_on_you": sum(1 for d in deals if d.status == "proposed" and d.partner_federation_id == federation_id),
    }
