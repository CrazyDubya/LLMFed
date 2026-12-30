"""Contract renewals: talks to keep a wrestler before their deal runs out.

When an active contract is within ``RENEWAL_WINDOW_DAYS`` of its end date, a
renewal opens. The wrestler names a weekly ask from their market value, their
current pay, their morale and what drives them (``drive_service``). Then:

* An AI-run federation with an AI wrestler settles it the same day: it keeps
  wrestlers who draw and whom it can afford, and a wrestler with low morale
  walks.
* A player promoter makes offers. An AI wrestler signs at or above their ask,
  counters at their ask when an offer is close, and walks after
  ``MAX_OFFERS`` offers that fall short.
* A wrestler player is offered terms by their federation. They can accept,
  counter once, or walk. An AI federation takes a counter within
  ``NPC_COUNTER_ROOM`` of its offer and its budget, and otherwise holds firm.

A signed renewal extends the same contract (new salary, new end date). A
wrestler who walks, is released, or has no deal by the end date leaves when
the contract runs out, through the usual expiry, and becomes a free agent.

Money in renewals is private: feed lines with amounts go only to the players
involved. Public lines say who re-signed or is leaving, never for how much.
"""

from __future__ import annotations

from typing import Callable, Optional

from sqlalchemy.orm import Session

from game_service import drive_service, lookups, notification_service, pact_service, sealed_bid_service
from game_service.audit_service import record_change
from game_service.formatting import format_usd
from game_service.inter_federation_service import OFFER_EXPIRY_DAYS, advance_game_date
from game_service.salary_calculator import MAX_BUDGET_FRACTION, MIN_SALARY, calculate_salary
from models.defaults import unless_none
from models.game_models import (
    ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB, PlayerDB, TalentOfferDB, WorldDB,
    WrestlerStatsDB,
)

RENEWAL_WINDOW_DAYS = 56  # talks open 8 weeks before a contract ends
DEFAULT_LENGTH_WEEKS = 52
MIN_LENGTH_WEEKS = 13
MAX_LENGTH_WEEKS = 156
# A renewal ask stays within this band of current pay, so one renewal can't
# double or halve a salary, and market value (not last year's deal) drives it.
ASK_FLOOR = 0.80
ASK_CEILING = 1.50
LOYAL_MORALE = 70  # at or above: a small discount to stay
UNHAPPY_MORALE = 40  # below: wants more to stay
WALK_MORALE = 35  # below: an AI wrestler won't re-sign with an AI federation
KEEP_POPULARITY = 35  # an AI federation keeps wrestlers at or above this
COUNTER_SHARE = 0.85  # an offer this close to the ask gets a counter, not a no
MAX_OFFERS = 3
# AI federations decide on AI wrestlers in the last week, after the 15 days in which
# another promoter can bid for a wrestler whose deal is running out.
AI_DECIDE_DAYS = 7  # short offers an AI wrestler takes before walking
NPC_COUNTER_ROOM = 1.15  # an AI federation takes a counter up to 15% over its offer

OPEN = ("open", "offered", "countered")
STATUSES = OPEN + ("signed", "walked", "released", "lapsed")


def _round(amount: float) -> float:
    return float(max(MIN_SALARY, int(round(amount / 50.0)) * 50))


def market_salary(db: Session, wrestler: GameWrestlerDB) -> float:
    """What the wrestler is worth on the open market, without noise or a budget cap."""
    stats = lookups.one(db, WrestlerStatsDB, wrestler_id=wrestler.id)
    ring, charisma = 50.0, 50
    if stats:
        ring = (unless_none(stats.power, 50) + unless_none(stats.speed, 50) + unless_none(stats.technical, 50) + unless_none(stats.psychology, 50)) / 4
        charisma = unless_none(stats.charisma, 50)
    win_rate = max(0.0, min(1.0, 0.5 + (wrestler.win_streak or 0) * 0.05))
    return float(calculate_salary(
        popularity=unless_none(wrestler.popularity, 50), charisma=charisma, avg_ring_skill=ring,
        win_rate=win_rate, morale=50, noise=False,
    ))


def wrestler_ask(db: Session, contract: ContractDB, wrestler: GameWrestlerDB,
                 game_date: Optional[str] = None) -> float:
    """The weekly salary the wrestler asks for to stay. Top merch sellers ask for more."""
    from game_service import merch_service
    ask = market_salary(db, wrestler)
    morale = wrestler.morale if wrestler.morale is not None else 50
    if morale >= LOYAL_MORALE:
        ask *= 0.95
    elif morale < UNHAPPY_MORALE:
        ask *= 1.10
    ask *= 1 + merch_service.renewal_bonus(db, contract.federation_id, wrestler.id, game_date)
    # Raises and releases this federation refused make them ask for more.
    from game_service import career_asks
    ask *= 1 + career_asks.grudge(db, wrestler.id, contract.federation_id, game_date)
    ask *= drive_service.ask_factor(db, drive_service.of_wrestler(db, wrestler.id), contract.federation_id)
    current = contract.salary_weekly or MIN_SALARY
    return _round(min(max(ask, current * ASK_FLOOR), current * ASK_CEILING))


def federation_cap(fed: GameFederationDB) -> float:
    """The most an AI federation pays one wrestler a week: a share of its budget."""
    return max(float(MIN_SALARY), (fed.budget or 0) * MAX_BUDGET_FRACTION)


def _wants_to_keep(fed: GameFederationDB, wrestler: GameWrestlerDB, salary: float) -> bool:
    return bool(wrestler.is_active) and (wrestler.popularity or 0) >= KEEP_POPULARITY and salary <= federation_cap(fed)


def _player(db: Session, world_id: str, **kw) -> Optional[PlayerDB]:
    return db.query(PlayerDB).filter_by(world_id=world_id, is_active=True, **kw).first()


def promoter_player(db: Session, renewal: ContractRenewalDB) -> Optional[PlayerDB]:
    return _player(db, renewal.world_id, federation_id=renewal.federation_id)


def wrestler_player(db: Session, renewal: ContractRenewalDB) -> Optional[PlayerDB]:
    return _player(db, renewal.world_id, wrestler_id=renewal.wrestler_id)


def _names(db: Session, renewal: ContractRenewalDB) -> tuple[str, str]:
    wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
    fed = db.get(GameFederationDB, renewal.federation_id)
    return (wrestler.name if wrestler else "Unknown",
            (fed.short_name or fed.name) if fed else "Unknown")


def _close(renewal: ContractRenewalDB, status: str, game_date: str, outcome: str) -> None:
    renewal.status = status
    renewal.closed_date = game_date
    renewal.outcome = outcome


def _sign(db: Session, renewal: ContractRenewalDB, salary: float, game_date: str,
          log_event: Optional[Callable] = None) -> None:
    contract = db.get(ContractDB, renewal.contract_id)
    if contract is None or contract.status != "active" or not contract.end_date:
        raise ValueError("The contract is no longer active.")
    old_end, old_salary = contract.end_date, contract.salary_weekly
    contract.end_date = advance_game_date(old_end, renewal.length_weeks * 7)
    contract.salary_weekly = salary
    if renewal.offer_clauses:
        from game_service import clause_service
        contract.clauses = clause_service.build(renewal.offer_clauses, game_date)
    name, fed_name = _names(db, renewal)
    _close(renewal, "signed", game_date,
           f"Signed for {format_usd(salary, suffix='/week')}, {renewal.length_weeks} weeks more.")
    wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
    if wrestler is not None:
        wrestler.morale = min(100, unless_none(wrestler.morale, 50) + 5)
    for field, old, new in (("end_date", old_end, contract.end_date), ("salary_weekly", old_salary, salary)):
        record_change(
            db, entity_type="contract", entity_id=contract.id, field_name=field,
            old_value=old, new_value=new, action="renew", actor_type="system",
            world_id=renewal.world_id, reason="contract_renewal",
        )
    if log_event:
        log_event("contract_renewed", f"{name} re-signs with {fed_name}.",
                  [renewal.wrestler_id, renewal.federation_id], importance=5)


def _leaving_line(name: str, fed_name: str, status: str) -> str:
    if status == "released":
        return f"{fed_name} won't renew {name}, who leaves when the deal ends."
    return f"{name} has turned down a new deal and will leave {fed_name} when it ends."


def _settle_npc(db: Session, renewal: ContractRenewalDB, wrestler: GameWrestlerDB, fed: GameFederationDB,
                game_date: str, log_event: Callable) -> None:
    name, fed_name = _names(db, renewal)
    if not _wants_to_keep(fed, wrestler, renewal.ask_salary):
        _close(renewal, "released", game_date, "The federation chose not to renew.")
    elif (wrestler.morale if wrestler.morale is not None else 50) < WALK_MORALE:
        _close(renewal, "walked", game_date, "The wrestler chose to leave.")
    else:
        _sign(db, renewal, renewal.ask_salary, game_date, log_event)
        return
    log_event("contract_not_renewed", _leaving_line(name, fed_name, renewal.status),
              [renewal.wrestler_id, renewal.federation_id], importance=5)


def _new_renewal(db: Session, contract: ContractDB, wrestler: GameWrestlerDB, game_date: str) -> ContractRenewalDB:
    renewal = ContractRenewalDB(
        world_id=contract.world_id, contract_id=contract.id, wrestler_id=wrestler.id,
        federation_id=contract.federation_id, status="open", current_salary=contract.salary_weekly or MIN_SALARY,
        ask_salary=wrestler_ask(db, contract, wrestler, game_date), length_weeks=DEFAULT_LENGTH_WEEKS,
        deadline=contract.end_date, opened_date=game_date,
    )
    db.add(renewal)
    db.flush()
    return renewal


def talks_for(db: Session, contract: ContractDB) -> Optional[ContractRenewalDB]:
    """The talks about this contract's current end date, if any."""
    return db.query(ContractRenewalDB).filter_by(contract_id=contract.id, deadline=contract.end_date).first()


def open_early(db: Session, contract: ContractDB, wrestler: GameWrestlerDB, game_date: str) -> ContractRenewalDB:
    """Open talks before the window, when a promoter raises the contract backstage."""
    if contract.status != "active" or not contract.end_date or contract.end_date <= game_date:
        raise ValueError(f"{wrestler.name} has no deal with an end date to talk about.")
    if contract.loan_deal_id:
        raise ValueError(f"{wrestler.name} is here on loan, so their contract isn't yours to talk about.")
    if talks_for(db, contract) is not None:
        raise ValueError(f"Contract talks with {wrestler.name} are already under way.")
    return _new_renewal(db, contract, wrestler, game_date)


def process_renewals(db: Session, world: WorldDB, game_date: str,
                     log_event: Callable, private_event: Callable) -> None:
    """Close talks whose contract ran out, then open talks for contracts entering the window."""
    # Someone who retired or signed elsewhere in the middle of talks has nothing left to talk about. Left open,
    # one such talk would stop everyone's renewals until its deadline.
    for renewal in db.query(ContractRenewalDB).join(ContractDB, ContractDB.id == ContractRenewalDB.contract_id).filter(
        ContractRenewalDB.world_id == world.id,
        ContractRenewalDB.status.in_(OPEN),
        ContractDB.status != "active",
    ).order_by(ContractRenewalDB.id).all():
        _close(renewal, "lapsed", game_date, "The contract ended before the talks did.")

    for renewal in db.query(ContractRenewalDB).filter(
        ContractRenewalDB.world_id == world.id,
        ContractRenewalDB.status.in_(OPEN),
        ContractRenewalDB.deadline <= game_date,
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all():
        _close(renewal, "lapsed", game_date, "The contract ran out with no new deal.")
        name, fed_name = _names(db, renewal)
        private_event(f"[CONTRACT] {name}'s deal with {fed_name} ran out with no new deal.",
                      federation_ids=[renewal.federation_id], wrestler_ids=[renewal.wrestler_id])

    window_end = advance_game_date(game_date, RENEWAL_WINDOW_DAYS)
    # One talk per contract end date: a contract renewed last year comes up again.
    opened = set(db.query(ContractRenewalDB.contract_id, ContractRenewalDB.deadline).filter(
        ContractRenewalDB.world_id == world.id))
    due = db.query(ContractDB, GameWrestlerDB, GameFederationDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id,
    ).join(GameFederationDB, GameFederationDB.id == ContractDB.federation_id).filter(
        ContractDB.world_id == world.id,
        ContractDB.status == "active",
        ContractDB.loan_deal_id.is_(None),  # a loan ends on its own date
        ContractDB.end_date.isnot(None),
        ContractDB.end_date > game_date,
        ContractDB.end_date <= window_end,
        GameWrestlerDB.is_active.is_(True),
        GameFederationDB.is_active.is_(True),
    ).order_by(ContractDB.end_date, ContractDB.id).all()
    for contract, wrestler, fed in due:
        if (contract.id, contract.end_date) in opened:
            continue
        renewal = _new_renewal(db, contract, wrestler, game_date)
        promoter, talent = promoter_player(db, renewal), wrestler_player(db, renewal)
        if promoter is None and talent is None:
            continue  # settled below, in the last week
        fed_name = fed.short_name or fed.name
        if promoter is not None:
            private_event(
                f"[CONTRACT] {wrestler.name}'s deal with {fed_name} ends {contract.end_date}. "
                f"They ask {format_usd(renewal.ask_salary, suffix='/week')} to stay "
                f"(now {format_usd(renewal.current_salary, suffix='/week')}).",
                federation_ids=[fed.id],
            )
        if talent is not None and promoter is not None:
            private_event(f"[CONTRACT] Your deal with {fed_name} ends {contract.end_date}. "
                          f"Talks are open with your promoter.", wrestler_ids=[wrestler.id])

    _offer_player_renewals(db, world, game_date, private_event)
    _settle_ai_talks(db, world, game_date, log_event)
    _ai_rival_bids(db, world, game_date, private_event)


def _offer_player_renewals(db: Session, world: WorldDB, game_date: str, private_event: Callable) -> None:
    talks = db.query(ContractRenewalDB, GameWrestlerDB, GameFederationDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractRenewalDB.wrestler_id,
    ).join(GameFederationDB, GameFederationDB.id == ContractRenewalDB.federation_id).join(
        PlayerDB, PlayerDB.wrestler_id == ContractRenewalDB.wrestler_id,
    ).filter(
        ContractRenewalDB.world_id == world.id,
        ContractRenewalDB.status == "open",
        ContractRenewalDB.deadline > game_date,
        PlayerDB.world_id == world.id,
        PlayerDB.is_active.is_(True),
        GameWrestlerDB.is_active.is_(True),
        GameFederationDB.is_active.is_(True),
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all()
    for renewal, wrestler, fed in talks:
        if promoter_player(db, renewal) is not None:
            continue
        fed_name = fed.short_name or fed.name
        offer = _round(min(renewal.ask_salary, federation_cap(fed)))
        if _wants_to_keep(fed, wrestler, offer):
            renewal.status, renewal.offer_salary, renewal.offers_made = "offered", offer, 1
            private_event(
                f"[CONTRACT] {fed_name} offers {format_usd(offer, suffix='/week')} for "
                f"{renewal.length_weeks} more weeks. "
                f"Your deal ends {renewal.deadline}.", wrestler_ids=[wrestler.id],
            )
            _alert_wrestler_offer(db, renewal)
        else:
            _close(renewal, "released", game_date, "The federation chose not to renew.")
            private_event(f"[CONTRACT] {fed_name} won't renew your deal, which ends {renewal.deadline}.",
                          wrestler_ids=[wrestler.id])


def _alert(db: Session, world_id: str, kind: str, title: str, body: str, **kw) -> None:
    notification_service.safely(notification_service.notify_players, db, world_id, kind, title, body, **kw)


def _alert_wrestler_offer(db: Session, renewal: ContractRenewalDB) -> None:
    _, fed_name = _names(db, renewal)
    _alert(db, renewal.world_id, "offer",
           f"{fed_name} offers {format_usd(renewal.offer_salary, suffix='/week')} to keep you",
           f"For {renewal.length_weeks} more weeks. Your deal ends {renewal.deadline}.",
           wrestler_ids=[renewal.wrestler_id], link=notification_service.WRESTLER,
           key=f"renewal-offer:{renewal.id}:{renewal.offers_made}")


def _rival_bid_pending(db: Session, contract_id: str) -> bool:
    return db.query(TalentOfferDB.id).filter(
        TalentOfferDB.source_contract_id == contract_id,
        TalentOfferDB.status == "pending",
        TalentOfferDB.buyout_fee.is_(None),
    ).first() is not None


def _ai_rival_bids(db: Session, world: WorldDB, game_date: str, private_event: Callable) -> None:
    """AI federations bid for a player promoter's AI wrestlers whose deals are about to end.

    A wrestler who draws gets one bid, from the most prestigious AI federation
    that can afford their ask, once the deal is inside the window for offers.
    The bid takes them when the deal ends unless their promoter signs them
    first. The promoter hears that a bid came in, not how much it was.
    """
    window_end = advance_game_date(game_date, OFFER_EXPIRY_DAYS)
    for renewal in db.query(ContractRenewalDB).filter(
        ContractRenewalDB.world_id == world.id,
        ContractRenewalDB.status.in_(OPEN),
        ContractRenewalDB.deadline > game_date,
        ContractRenewalDB.deadline < window_end,
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all():
        if promoter_player(db, renewal) is None or wrestler_player(db, renewal) is not None:
            continue
        wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
        if wrestler is None or not wrestler.is_npc or (wrestler.popularity or 0) < KEEP_POPULARITY:
            continue
        if sealed_bid_service.is_star(world, wrestler):
            continue  # their next deal is settled on a sealed-bid night
        if db.query(TalentOfferDB.id).filter(
            TalentOfferDB.source_contract_id == renewal.contract_id,
            TalentOfferDB.buyout_fee.is_(None),
            TalentOfferDB.offered_date >= renewal.opened_date,
            TalentOfferDB.federation_id.in_(db.query(GameFederationDB.id).filter(GameFederationDB.is_npc)),
        ).first():
            continue  # one AI bid per renewal
        salary = _round(max(renewal.ask_salary, renewal.current_salary))
        promised = pact_service.no_poach(db, world.id, renewal.federation_id)
        bidder = next((fed for fed in db.query(GameFederationDB).filter(
            GameFederationDB.world_id == world.id, GameFederationDB.is_npc, GameFederationDB.is_active,
            GameFederationDB.id != renewal.federation_id,
        ).order_by(GameFederationDB.prestige.desc(), GameFederationDB.id)
            if federation_cap(fed) >= salary and fed.id not in promised), None)
        if bidder is None:
            continue
        db.add(TalentOfferDB(
            world_id=world.id, federation_id=bidder.id, wrestler_id=wrestler.id,
            source_contract_id=renewal.contract_id, buyout_fee=None, salary_offered=salary,
            contract_length_weeks=DEFAULT_LENGTH_WEEKS, offered_date=game_date,
            expires_date=advance_game_date(game_date, OFFER_EXPIRY_DAYS),
        ))
        db.flush()
        _, fed_name = _names(db, renewal)
        private_event(
            f"[CONTRACT] {bidder.short_name or bidder.name} has made {wrestler.name} an offer for when their deal "
            f"with {fed_name} ends on {renewal.deadline}. Sign them before then to keep them.",
            federation_ids=[renewal.federation_id],
        )
        _alert(db, world.id, "offer", f"A rival made {wrestler.name} an offer",
               f"{bidder.short_name or bidder.name} wants them when their deal ends on {renewal.deadline}. "
               "Sign them before then to keep them.",
               federation_ids=[renewal.federation_id], link=notification_service.TALENT,
               key=f"rival-bid:{renewal.id}")


def _settle_ai_talks(db: Session, world: WorldDB, game_date: str, log_event: Callable) -> None:
    """AI federations decide on AI wrestlers in the last week, unless another promoter has bid.

    A pending bid for the wrestler when the deal ends wins the wrestler's attention: the
    federation does not renew, and the bid is settled on the day the deal ends.
    """
    decide_by = advance_game_date(game_date, AI_DECIDE_DAYS)
    for renewal in db.query(ContractRenewalDB).filter(
        ContractRenewalDB.world_id == world.id,
        ContractRenewalDB.status == "open",
        ContractRenewalDB.deadline <= decide_by,
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all():
        if promoter_player(db, renewal) is not None or wrestler_player(db, renewal) is not None:
            continue
        if _rival_bid_pending(db, renewal.contract_id):
            continue
        wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
        fed = db.get(GameFederationDB, renewal.federation_id)
        if wrestler is None or fed is None:
            continue
        _settle_npc(db, renewal, wrestler, fed, game_date, log_event)


# ---------------------------------------------------------------------------
# Player moves
# ---------------------------------------------------------------------------

def _require(renewal: ContractRenewalDB, *statuses: str) -> None:
    if renewal.status not in statuses:
        raise ValueError(f"These talks are {renewal.status}.")


def _length(length_weeks: Optional[int]) -> int:
    weeks = DEFAULT_LENGTH_WEEKS if length_weeks is None else int(length_weeks)
    if not MIN_LENGTH_WEEKS <= weeks <= MAX_LENGTH_WEEKS:
        raise ValueError(f"Length must be {MIN_LENGTH_WEEKS} to {MAX_LENGTH_WEEKS} weeks.")
    return weeks


def _salary(amount: float) -> float:
    if amount is None or amount < MIN_SALARY:
        raise ValueError(f"Salary must be at least {format_usd(MIN_SALARY, suffix='/week')}.")
    return float(amount)


def _league_check(db: Session, renewal: ContractRenewalDB, salary: float) -> None:
    """A raise mustn't take a player promotion over the league's salary cap."""
    from game_service import league_rules
    contract = db.get(ContractDB, renewal.contract_id)
    current = (contract.salary_weekly or 0) if contract is not None else 0
    league_rules.check(db, db.get(WorldDB, renewal.world_id), renewal.federation_id,
                       add_salary=float(salary) - current)


def promoter_offer(db: Session, renewal: ContractRenewalDB, salary: float, length_weeks: Optional[int],
                   game_date: str, log_event: Callable, clauses: Optional[list] = None) -> ContractRenewalDB:
    """The promoter offers terms. An AI wrestler answers at once; a wrestler player answers later.

    Clauses (game_service.clause_service) make the wrestler take less money to sign.
    """
    from game_service import clause_service
    _require(renewal, "open", "countered")
    salary, renewal.length_weeks = _salary(salary), _length(length_weeks)
    offered = clause_service.clean(clauses)
    _league_check(db, renewal, salary)
    renewal.offer_salary = salary
    renewal.offer_clauses = offered or None
    drive = drive_service.of_wrestler(db, renewal.wrestler_id)
    ask = clause_service.effective_ask(renewal.ask_salary, offered, drive)
    renewal.offers_made = (renewal.offers_made or 0) + 1
    if wrestler_player(db, renewal) is not None:
        renewal.status, renewal.outcome = "offered", None
        _alert_wrestler_offer(db, renewal)
        return renewal
    wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
    if salary >= ask * drive.settle:
        _sign(db, renewal, salary, game_date, log_event)
    elif renewal.offers_made >= MAX_OFFERS:
        if wrestler is not None:
            wrestler.morale = max(0, unless_none(wrestler.morale, 50) - 5)
        _close(renewal, "walked", game_date, "Too many short offers; the wrestler will leave when the deal ends.")
        name, fed_name = _names(db, renewal)
        log_event("contract_not_renewed", _leaving_line(name, fed_name, "walked"),
                  [renewal.wrestler_id, renewal.federation_id], importance=5)
    elif salary >= ask * COUNTER_SHARE:
        renewal.status, renewal.counter_salary = "countered", _round(ask)
        renewal.outcome = f"Close. They'll sign for {format_usd(renewal.counter_salary, suffix='/week')}."
    else:
        if wrestler is not None:
            wrestler.morale = max(0, unless_none(wrestler.morale, 50) - 3)
        renewal.status = "open"
        renewal.outcome = f"Turned down. {MAX_OFFERS - renewal.offers_made} offer(s) left before they walk."
    return renewal


def promoter_accept_counter(db: Session, renewal: ContractRenewalDB, game_date: str,
                            log_event: Callable) -> ContractRenewalDB:
    _require(renewal, "countered")
    _league_check(db, renewal, renewal.counter_salary)
    _sign(db, renewal, renewal.counter_salary, game_date, log_event)
    return renewal


def promoter_release(db: Session, renewal: ContractRenewalDB, game_date: str,
                     log_event: Callable) -> ContractRenewalDB:
    _require(renewal, *OPEN)
    _close(renewal, "released", game_date, "The federation chose not to renew.")
    name, fed_name = _names(db, renewal)
    log_event("contract_not_renewed", _leaving_line(name, fed_name, "released"),
              [renewal.wrestler_id, renewal.federation_id], importance=5)
    return renewal


def wrestler_accept(db: Session, renewal: ContractRenewalDB, game_date: str,
                    log_event: Callable) -> ContractRenewalDB:
    _require(renewal, "offered")
    _sign(db, renewal, renewal.offer_salary, game_date, log_event)
    return renewal


def _agent_speaks(db: Session, renewal: ContractRenewalDB, salary: float) -> None:
    """The wrestler's agent, if they have one, says their piece. The words never change the deal."""
    from game_service import agent_voice
    from models.career_models import CareerProfileDB
    world = db.get(WorldDB, renewal.world_id)
    wrestler = db.get(GameWrestlerDB, renewal.wrestler_id)
    if world is None or wrestler is None:
        return
    profile = lookups.one(db, CareerProfileDB, wrestler_id=wrestler.id)
    style = (profile.agent if profile else None) or "none"
    renewal.agent_line, _ = agent_voice.line(db, world, renewal, wrestler, style, salary,
                                             db.get(GameFederationDB, renewal.federation_id))


def wrestler_counter(db: Session, renewal: ContractRenewalDB, salary: float, game_date: str,
                     log_event: Callable) -> ContractRenewalDB:
    """A wrestler player asks for more. An AI federation decides at once; a player promoter later."""
    _require(renewal, "offered")
    if renewal.counter_salary is not None and promoter_player(db, renewal) is None:
        raise ValueError("They've given their final offer: accept it or walk.")
    salary = _salary(salary)
    renewal.counter_salary = salary
    _agent_speaks(db, renewal, salary)
    if promoter_player(db, renewal) is not None:
        renewal.status, renewal.outcome = "countered", None
        name, _ = _names(db, renewal)
        _alert(db, renewal.world_id, "offer", f"{name} wants {format_usd(salary, suffix='/week')} to stay",
               "Their counter is waiting in contract talks.", federation_ids=[renewal.federation_id],
               link=notification_service.TALENT, key=f"counter:{renewal.id}:{renewal.offers_made}")
        return renewal
    from game_service import career_service
    fed = db.get(GameFederationDB, renewal.federation_id)
    room, put_off, fee = career_service.counter_terms(
        db, renewal.wrestler_id, db.get(WorldDB, renewal.world_id), NPC_COUNTER_ROOM)
    if (not put_off and salary <= renewal.offer_salary * room and fed is not None
            and salary <= federation_cap(fed)):
        _sign(db, renewal, salary, game_date, log_event)
        renewal.outcome = (renewal.outcome or "") + career_service.agent_fee_line(fee, salary)
    elif put_off:
        renewal.outcome = (
            f"Your agent pushed too hard. They hold firm at {format_usd(renewal.offer_salary, suffix='/week')}. "
            "That's their final offer."
        )
    else:
        renewal.outcome = (
            f"They hold firm at {format_usd(renewal.offer_salary, suffix='/week')}. That's their final offer."
        )
    return renewal


def wrestler_walk(db: Session, renewal: ContractRenewalDB, game_date: str,
                  log_event: Callable) -> ContractRenewalDB:
    _require(renewal, *OPEN)
    _close(renewal, "walked", game_date, "You chose to leave when the deal ends.")
    name, fed_name = _names(db, renewal)
    log_event("contract_not_renewed", _leaving_line(name, fed_name, "walked"),
              [renewal.wrestler_id, renewal.federation_id], importance=5)
    return renewal


def serialize(db: Session, renewal: ContractRenewalDB) -> dict:
    name, fed_name = _names(db, renewal)
    return {
        "id": renewal.id, "wrestler_id": renewal.wrestler_id, "wrestler_name": name,
        "federation_id": renewal.federation_id, "federation_name": fed_name,
        "status": renewal.status, "current_salary": renewal.current_salary,
        "ask_salary": renewal.ask_salary, "offer_salary": renewal.offer_salary,
        "counter_salary": renewal.counter_salary, "length_weeks": renewal.length_weeks,
        "offers_made": renewal.offers_made, "offers_left": max(0, MAX_OFFERS - (renewal.offers_made or 0)),
        "deadline": renewal.deadline, "opened_date": renewal.opened_date,
        "closed_date": renewal.closed_date, "outcome": renewal.outcome, "agent_line": renewal.agent_line,
        # Another federation has bid for the wrestler for when this deal ends.
        "rival_bid": renewal.status in OPEN and _rival_bid_pending(db, renewal.contract_id),
        "offer_clauses": list(renewal.offer_clauses or []),
        "market_value": _market_value(db, renewal.wrestler_id),
        "drive": drive_service.summary(drive_service.of_wrestler(db, renewal.wrestler_id)),
    }


def _market_value(db: Session, wrestler_id: str) -> Optional[dict]:
    from game_service import market_value_service
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    return market_value_service.for_wrestler(db, wrestler) if wrestler is not None else None
