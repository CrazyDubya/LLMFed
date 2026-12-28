"""What two promotions agree on for a while: a bet, a promise not to poach, or a dare.

A **bet** runs four weeks. Whoever's shows average the better rating wins, and the
loser pays up in something real:

* **a star:** each side puts one wrestler up. The loser lends theirs for four weeks,
  with no fee (the borrower pays the salary, as in any loan);
* **a dark week:** the loser runs no weekly TV for a whole week.

Either way the winner takes some of the loser's momentum. AI promoters answer on the
spot, by who they are and how the last weeks went. A star who can't travel when the
bet ends (booked, champion, in talks) is waited for, and after two weeks the
winner gets the best person who can.

A **no-poach pact** runs half a year. Neither side signs the other's people, and
whoever does pays the price they agreed on the spot. AI promoters keep their word:
they stop making offers for the other side's roster. Loans, trades and people the
other side has let go don't count.

A **dare** runs a quarter: both sides chase the same target (``MEASURES``). Hit it and
it's yours to brag about. If both do, or both miss, whoever got further wins. It costs
nobody anything but momentum, and the winner's trophy stays on the page.

Each kind of pact is an entry in ``KINDS``: how to check its terms, how an AI
promoter answers and what happens when it ends.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import notification_service
from game_service import promoter_deal_service as deals
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, PromoterDealDB, PromotionPactDB, ShowDB,
    ShowSegmentDB, TalentOfferDB, WorldDB, WorldNewsDB,
)

OPEN = ("proposed", "active", "collecting")
RESPOND_DAYS = 7
SHOWN = 12

BET_WEEKS = 4
BET_MIN_SHOWS = 2
STAKES = {"star": "The loser lends a star for four weeks", "dark": "The loser runs no weekly TV for a week"}
LOAN_WEEKS = 4
COLLECT_DAYS = 14
DARK_NOTICE_DAYS = 3
MOMENTUM = 4
SORE, PLEASED = -6, 3


NO_POACH_DAYS = 182
MIN_PRICE, MAX_PRICE, SUGGESTED_PRICE = 10_000, 1_000_000, 100_000
BROKEN_REGARD, KEPT_REGARD = -30, 8


DARE_DAYS = 91
DARE_MOMENTUM = 3


class PactError(ValueError):
    pass


def _name(fed: GameFederationDB) -> str:
    return str(fed.short_name or fed.name)


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _feds(db: Session, pact: PromotionPactDB) -> Tuple[GameFederationDB, GameFederationDB]:
    return db.get(GameFederationDB, pact.proposer_federation_id), db.get(GameFederationDB, pact.partner_federation_id)


def between(db: Session, world_id: str, a: str, b: str, kind: str, *statuses: str) -> List[PromotionPactDB]:
    return db.query(PromotionPactDB).filter(
        PromotionPactDB.world_id == world_id, PromotionPactDB.kind == kind,
        PromotionPactDB.status.in_(statuses or OPEN), PromotionPactDB.proposer_federation_id.in_([a, b]),
        PromotionPactDB.partner_federation_id.in_([a, b])).order_by(PromotionPactDB.proposed_on, PromotionPactDB.id).all()


# -- the bet ------------------------------------------------------------------------------

def _shows(db: Session, fed_id: str, start: str, end: str) -> List[float]:
    return [r for (r,) in db.query(ShowDB.overall_rating).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.is_canceled.isnot(True),
        ShowDB.overall_rating.isnot(None), ShowDB.game_date >= start, ShowDB.game_date <= end)]


def average(db: Session, fed_id: str, start: str, end: str) -> Optional[float]:
    ratings = _shows(db, fed_id, start, end)
    return round(sum(ratings) / len(ratings), 2) if ratings else None


def _bet_terms(db: Session, world: WorldDB, me: GameFederationDB, them: GameFederationDB, asked: Dict[str, Any]) -> dict:
    stake = asked.get("stake")
    if stake not in STAKES:
        raise PactError("Bet a star or a dark week.")
    for fed in (me, them):
        running = db.query(PromotionPactDB.id).filter(
            PromotionPactDB.kind == "bet", PromotionPactDB.status.in_(("active", "collecting")),
            (PromotionPactDB.proposer_federation_id == fed.id) | (PromotionPactDB.partner_federation_id == fed.id)).first()
        if running:
            raise PactError(f"{_name(fed)} already has a bet running.")
    if stake == "dark":
        return {"stake": stake}
    chosen = {}
    for key, fed in (("mine", me), ("theirs", them)):
        wid = asked.get(key)
        person = next((w for w in deals.dealable(db, world, str(fed.id)) if w["wrestler_id"] == wid), None)
        if person is None:
            raise PactError(f"Pick someone {_name(fed)} could lend: no champions, no one in a deal or in talks.")
        if person["max_loan_weeks"] < LOAN_WEEKS:
            raise PactError(f"{person['name']}'s contract is nearly up.")
        chosen[str(fed.id)] = {"wrestler_id": wid, "name": person["name"]}
    return {"stake": stake, "stars": chosen}


def _bet_ai(db: Session, world: WorldDB, pact: PromotionPactDB, me: GameFederationDB, them: GameFederationDB,
            style: str, regard: int) -> Tuple[bool, str]:
    """Would this AI promoter take the bet? ``me`` made the offer."""
    today = str(world.current_game_date)
    ours = average(db, str(them.id), _after(today, -28), today) or 0.0
    yours = average(db, str(me.id), _after(today, -28), today) or 0.0
    if style == "upstart":
        return True, "You're on. The future doesn't lose to you."
    if style == "showman":
        return (True, "Put it on every poster in town!") if regard > -80 else (False, "Not with you. Not even for the headlines.")
    if style == "old_school":
        if (pact.terms or {}).get("stake") == "star":
            return False, "I don't gamble with people's livelihoods."
        return (True, "A quiet week never killed anyone. You're on.") if regard >= -20 else (False, "I don't shake hands with you.")
    return (True, "I've seen your numbers. Easy money.") if ours >= yours else (False, "I only bet when I know I'll win.")


def _bet_done(db: Session, world: WorldDB, pact: PromotionPactDB, today: str, log_event: Callable) -> None:
    one, two = _feds(db, pact)
    end = _after(str(pact.ends_on), -1)
    counts = {str(f.id): len(_shows(db, str(f.id), str(pact.starts_on), end)) for f in (one, two)}
    marks = {str(f.id): average(db, str(f.id), str(pact.starts_on), end) for f in (one, two)}
    pact.result = {"averages": marks, "shows": counts}
    short = next((f for f in (one, two) if counts[str(f.id)] < BET_MIN_SHOWS), None)
    if short is not None:
        pact.status, pact.outcome = "void", f"The bet is off: {_name(short)} ran fewer than {BET_MIN_SHOWS} shows."
        return
    a, b = marks[str(one.id)], marks[str(two.id)]
    if a == b:
        pact.status, pact.outcome = "settled", f"A tie at {a:.2f} stars. Nobody pays."
        return
    winner, loser = (one, two) if (a or 0) > (b or 0) else (two, one)
    winner.momentum = min(100, (50 if winner.momentum is None else winner.momentum) + MOMENTUM)
    loser.momentum = max(0, (50 if loser.momentum is None else loser.momentum) - MOMENTUM)
    _tell_ai(db, winner, loser)
    pact.result = {**pact.result, "winner_id": winner.id, "loser_id": loser.id}
    line = f"{_name(winner)} won the bet, {max(a or 0, b or 0):.2f} stars to {min(a or 0, b or 0):.2f}."
    log_event("promotion_bet", line, [winner.id, loser.id], importance=7)
    db.add(WorldNewsDB(world_id=world.id, headline=f"{_name(winner)} beats {_name(loser)} in a month-long bet"[:200],
                       body=f"{line} {STAKES[pact.terms['stake']]}.", category="business", game_date=today,
                       is_kayfabe=False, source="The Ledger", related_entities=[winner.id, loser.id]))
    if pact.terms["stake"] == "star":
        pact.status, pact.outcome = "collecting", f"{line} {pact.terms['stars'][str(loser.id)]['name']} is on the way."
        _collect(db, world, pact, today, log_event)
        return
    ready = date.fromisoformat(today) + timedelta(days=DARK_NOTICE_DAYS)
    monday = ready + timedelta(days=(7 - ready.weekday()) % 7)
    dark = {"dark_from": monday.isoformat(), "dark_to": (monday + timedelta(days=6)).isoformat()}
    pact.result = {**pact.result, **dark}
    pact.status = "settled"
    pact.outcome = f"{line} {_name(loser)} goes dark from {dark['dark_from']} to {dark['dark_to']}."
    for show in db.query(ShowDB).filter(
            ShowDB.federation_id == loser.id, ShowDB.is_completed.isnot(True), ShowDB.is_canceled.isnot(True),
            ShowDB.show_type != "ppv", ShowDB.game_date >= dark["dark_from"], ShowDB.game_date <= dark["dark_to"]):
        show.is_canceled = True
        log_event("show", f"Show canceled: {show.name} (lost a bet)", [loser.id])


def _collect(db: Session, world: WorldDB, pact: PromotionPactDB, today: str, log_event: Callable) -> None:
    """Send the loser's star over, or wait until they can travel."""
    result = dict(pact.result or {})
    winner, loser = db.get(GameFederationDB, result["winner_id"]), db.get(GameFederationDB, result["loser_id"])
    can = {w["wrestler_id"]: w for w in deals.dealable(db, world, str(loser.id)) if w["max_loan_weeks"] >= LOAN_WEEKS}
    star = pact.terms["stars"][str(loser.id)]["wrestler_id"]
    if star not in can:
        if today < _after(str(pact.ends_on), COLLECT_DAYS):
            return
        ranked = db.query(GameWrestlerDB.id).filter(GameWrestlerDB.id.in_(can)).order_by(
            GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).first()
        if ranked is None:
            pact.status, pact.outcome = "settled", f"{_name(loser)} had nobody who could travel, so {_name(winner)} settled for bragging rights."
            return
        star = ranked[0]
    terms = deals._loan_terms(db, world, winner, loser, star, LOAN_WEEKS, 0)
    deal = PromoterDealDB(world_id=world.id, kind="loan", status="proposed", proposer_federation_id=winner.id,
                          partner_federation_id=loser.id, terms=terms, proposed_on=today, respond_by=_after(today, RESPOND_DAYS))
    db.add(deal)
    db.flush()
    try:
        with db.begin_nested():
            deals.accept(db, deal, world, log_event)
    except ValueError as e:   # a league rule in the way today may not be tomorrow
        db.delete(deal)
        db.flush()
        if today >= _after(str(pact.ends_on), COLLECT_DAYS):
            pact.status, pact.outcome = "settled", f"{_name(winner)} won, but the loan couldn't happen: {e}"
        return
    name = db.get(GameWrestlerDB, star).name
    pact.result = {**result, "loan_deal_id": deal.id, "wrestler_id": star}
    pact.status, pact.outcome = "settled", f"{_name(winner)} won. {name} joins them for {LOAN_WEEKS} weeks."


def is_dark(db: Session, federation_id: str, day: str) -> bool:
    """Whether a lost bet keeps this promotion's weekly TV off the air that day."""
    since = _after(day, -60)
    rows = db.query(PromotionPactDB.result).filter(
        PromotionPactDB.kind == "bet", PromotionPactDB.status == "settled", PromotionPactDB.ends_on >= since,
        (PromotionPactDB.proposer_federation_id == federation_id) | (PromotionPactDB.partner_federation_id == federation_id))
    return any(r and r.get("loser_id") == federation_id and r.get("dark_from", "9") <= day <= r.get("dark_to", "")
               for (r,) in rows)


# -- the no-poach pact ------------------------------------------------------------------

def _peace_terms(db: Session, world: WorldDB, me: GameFederationDB, them: GameFederationDB, asked: Dict[str, Any]) -> dict:
    price = asked.get("price")
    price = SUGGESTED_PRICE if price is None else int(price)
    if not MIN_PRICE <= price <= MAX_PRICE:
        raise PactError(f"The price for breaking it is ${MIN_PRICE:,} to ${MAX_PRICE:,}.")
    return {"price": price}


def _peace_ai(db: Session, world: WorldDB, pact: PromotionPactDB, me: GameFederationDB, them: GameFederationDB,
              style: str, regard: int) -> Tuple[bool, str]:
    if style == "shark":
        return ((True, "At that price? You couldn't afford to cross me.") if pact.terms["price"] >= SUGGESTED_PRICE
                else (False, "Make it hurt or don't waste my time."))
    if style == "upstart":
        return ((True, "Fine. We'll build our own stars.") if regard >= 25 or (them.prestige or 0) >= (me.prestige or 0)
                else (False, "Your roster is my shopping list."))
    if style == "old_school":
        return (True, "That's how it used to be done. You have my word.") if regard >= -20 else (False, "Your word isn't worth much to me.")
    return (True, "Deal. Drama belongs in the ring.") if regard >= 0 else (False, "And lose the best stories in the business?")


def _peace_done(db: Session, world: WorldDB, pact: PromotionPactDB, today: str, log_event: Callable) -> None:
    pact.status, pact.outcome = "settled", "Both sides kept their word to the end."
    one, two = _feds(db, pact)
    for ai, other in ((one, two), (two, one)):
        _regard(db, ai, other, KEPT_REGARD)


def no_poach(db: Session, world_id: str, federation_id: str) -> Dict[str, PromotionPactDB]:
    """The promotions this one has agreed not to sign from, with each pact."""
    rows = db.query(PromotionPactDB).filter(
        PromotionPactDB.world_id == world_id, PromotionPactDB.kind == "no_poach", PromotionPactDB.status == "active",
        (PromotionPactDB.proposer_federation_id == federation_id) | (PromotionPactDB.partner_federation_id == federation_id))
    return {str(p.partner_federation_id if p.proposer_federation_id == federation_id else p.proposer_federation_id): p
            for p in rows}


def signed_from(db: Session, world: WorldDB, buyer: GameFederationDB, seller: GameFederationDB, name: str, today: str,
                log_event: Callable) -> Optional[float]:
    """Someone moved from one side to the other. If they'd agreed not to, it costs what they said it would."""
    pact = no_poach(db, str(world.id), str(buyer.id)).get(str(seller.id))
    if pact is None:
        return None
    price = float(pact.terms["price"])
    buyer.budget, seller.budget = (buyer.budget or 0) - price, (seller.budget or 0) + price
    pact.status, pact.result = "broken", {"broken_by": buyer.id, "wrestler": name}
    pact.outcome = f"{_name(buyer)} signed {name} and paid {_name(seller)} ${price:,.0f} for breaking it."
    _regard(db, seller, buyer, BROKEN_REGARD, today, f"signed {name} after giving their word")
    log_event("promotion_pact", pact.outcome, [buyer.id, seller.id], importance=7)
    notification_service.notify_players(db, str(world.id), "deal", f"{_name(buyer)} broke your pact", pact.outcome,
                                        federation_ids=[seller.id], link=notification_service.WORLD, key=f"broken:{pact.id}")
    db.flush()
    return price


# -- the dare -----------------------------------------------------------------------------

class Measure(NamedTuple):
    title: str      # "average {goal} stars a show"
    low: float
    high: float
    fallback: float


MEASURES: Dict[str, Measure] = {
    "rating": Measure("average {:.2f} stars a show", 1.0, 5.0, 3.5),
    "fans": Measure("draw {:,.0f} fans", 1_000, 10_000_000, 50_000),
    "classics": Measure("put on {:,.0f} matches of four stars or better", 1, 200, 5),
    "money": Measure("grow the budget by ${:,.0f}", 1_000, 100_000_000, 250_000),
}


DARE_WORDS = {"rating": "Average rating of your shows", "fans": "Fans through the door",
              "classics": "Matches of four stars or better", "money": "How much the budget grows"}


def measure(db: Session, fed: GameFederationDB, key: str, start: str, end: str, budget: Optional[float] = None) -> float:
    """How far a promotion got between two days. ``budget`` is what it started with, for money."""
    if key == "rating":
        return average(db, str(fed.id), start, end) or 0.0
    if key == "money":
        return round(float(fed.budget or 0) - float(budget if budget is not None else fed.budget or 0))
    shows = db.query(ShowDB).filter(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True),
                                    ShowDB.is_canceled.isnot(True), ShowDB.game_date >= start, ShowDB.game_date <= end)
    if key == "fans":
        return sum(s.attendance or 0 for s in shows)
    return db.query(MatchDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id.in_([s.id for s in shows]), MatchDB.is_completed.is_(True), MatchDB.match_rating >= 4.0).count()


def _dare_terms(db: Session, world: WorldDB, me: GameFederationDB, them: GameFederationDB, asked: Dict[str, Any]) -> dict:
    key, goal = asked.get("measure"), asked.get("goal")
    if key not in MEASURES:
        raise PactError("Pick what the dare is about.")
    m = MEASURES[key]
    if goal is None or not m.low <= float(goal) <= m.high:
        raise PactError(f"Pick a target from {m.low:,.0f} to {m.high:,.0f}.")
    return {"measure": key, "goal": round(float(goal), 2)}


def _dare_ai(db: Session, world: WorldDB, pact: PromotionPactDB, me: GameFederationDB, them: GameFederationDB,
             style: str, regard: int) -> Tuple[bool, str]:
    today = str(world.current_game_date)
    key, goal = pact.terms["measure"], pact.terms["goal"]
    pace = measure(db, them, key, _after(today, -DARE_DAYS), today) if key != "money" else goal
    if pace * 2 < goal and style != "upstart":
        return False, "Nobody hits that. Dare me to do something real."
    if style == "shark" and key != "money" and pace < measure(db, me, key, _after(today, -DARE_DAYS), today):
        return False, "I don't race people who are already ahead."
    if style == "old_school" and regard < -20:
        return False, "I've nothing to prove to you."
    return True, {"shark": "You'll regret asking.", "old_school": "Alright, kid. Show me what you've got.",
                  "showman": "A race! Sell tickets to it.", "upstart": "Double it if you like. We're in."}[style]


def _dare_done(db: Session, world: WorldDB, pact: PromotionPactDB, today: str, log_event: Callable) -> None:
    one, two = _feds(db, pact)
    key, goal, end = pact.terms["measure"], pact.terms["goal"], _after(str(pact.ends_on), -1)
    got = {str(f.id): measure(db, f, key, str(pact.starts_on), end, (pact.terms.get("budgets") or {}).get(str(f.id)))
           for f in (one, two)}
    pact.status, pact.result = "settled", {"got": got}
    a, b = got[str(one.id)], got[str(two.id)]
    if a == b:
        pact.outcome = "Dead level. Nobody gets to brag."
        return
    winner, loser = (one, two) if a > b else (two, one)
    hit = max(a, b) >= goal
    pact.result = {**pact.result, "winner_id": winner.id, "loser_id": loser.id, "hit": hit}
    winner.momentum = min(100, (50 if winner.momentum is None else winner.momentum) + DARE_MOMENTUM)
    target = MEASURES[key].title.format(goal)
    pact.outcome = (f"The dare was to {target}. {_name(winner)} did it, and {_name(loser)} "
                    f"{'did too but not by as much' if min(a, b) >= goal else 'fell short'}." if hit else
                    f"The dare was to {target}. Both fell short, but {_name(winner)} got closer.")
    log_event("season_trophy", f"TROPHY: {_name(winner)} won a dare against {_name(loser)}: {target}.",
              [winner.id, loser.id], importance=6)
    db.add(WorldNewsDB(world_id=world.id, headline=f"{_name(winner)} wins the dare against {_name(loser)}"[:200],
                       body=pact.outcome, category="business", game_date=today, is_kayfabe=False, source="The Ledger",
                       related_entities=[winner.id, loser.id]))


# -- every kind ---------------------------------------------------------------------------

class Kind(NamedTuple):
    label: str
    days: int
    terms: Callable[..., dict]
    ai: Callable[..., Tuple[bool, str]]
    done: Callable[..., None]


KINDS: Dict[str, Kind] = {
    "bet": Kind("a bet", BET_WEEKS * 7, _bet_terms, _bet_ai, _bet_done),
    "dare": Kind("a dare", DARE_DAYS, _dare_terms, _dare_ai, _dare_done),
    "no_poach": Kind("a no-poach pact", NO_POACH_DAYS, _peace_terms, _peace_ai, _peace_done),
}


def _regard(db: Session, ai: GameFederationDB, other: GameFederationDB, change: int, day: Optional[str] = None,
            grudge: Optional[str] = None) -> None:
    """An AI promoter's view of a player promotion, up or down. Nothing for anyone else."""
    from game_service import rival_service
    if ai.is_npc and not other.is_npc:
        standing = rival_service._standing(db, str(ai.id), str(other.id))
        if standing is not None:
            standing.regard = max(-100, min(100, standing.regard + change))
            if day and grudge:
                rival_service._grudge(standing, day, grudge, abs(change))


def _tell_ai(db: Session, winner: GameFederationDB, loser: GameFederationDB) -> None:
    """AI promoters remember how it went."""
    _regard(db, loser, winner, SORE)
    _regard(db, winner, loser, PLEASED)


def propose(db: Session, world: WorldDB, me_id: str, partner_id: str, kind: str, asked: Dict[str, Any],
            log_event: Callable) -> PromotionPactDB:
    """Offer one. An AI promoter answers at once."""
    if kind not in KINDS:
        raise PactError("Unknown kind of pact.")
    me, them = deals.player_federation(db, str(world.id), me_id), deals.deal_federation(db, str(world.id), partner_id)
    if me is None or them is None or me.id == them.id:
        raise PactError("Pick another active promotion in this world.")
    if between(db, str(world.id), me_id, partner_id, kind, "proposed", "active"):
        raise PactError(f"There's already {KINDS[kind].label} open with {_name(them)}.")
    today = str(world.current_game_date)
    pact = PromotionPactDB(world_id=world.id, kind=kind, status="proposed", proposer_federation_id=me.id,
                           partner_federation_id=them.id, terms=KINDS[kind].terms(db, world, me, them, asked),
                           proposed_on=today, respond_by=_after(today, RESPOND_DAYS))
    db.add(pact)
    db.flush()
    if not them.is_npc:
        notification_service.notify_players(
            db, str(world.id), "deal", f"{_name(me)} offered you {KINDS[kind].label}", f"Answer by {pact.respond_by}.",
            federation_ids=[them.id], link=notification_service.WORLD, key=f"pact:{pact.id}")
        return pact
    from game_service import rival_service
    rival_service.ensure_rivals(db, world)
    person = rival_service.promoter(db, str(them.id))
    standing = rival_service._standing(db, str(them.id), me_id, create=False)
    yes, words = KINDS[kind].ai(db, world, pact, me, them, person.style if person else "shark",
                                int(standing.regard or 0) if standing else 0)
    if yes:
        _start(db, world, pact, log_event)
    else:
        pact.status = "declined"
    pact.outcome = f"{person.name if person else _name(them)}: \"{words}\""
    db.flush()
    return pact


def _start(db: Session, world: WorldDB, pact: PromotionPactDB, log_event: Callable) -> None:
    one, two = _feds(db, pact)
    today = str(world.current_game_date)
    # Check the terms again: they may have been fine a week ago and not today.
    if pact.kind == "bet":
        stars = (pact.terms or {}).get("stars") or {}
        KINDS["bet"].terms(db, world, one, two, {
            "stake": pact.terms["stake"], "mine": (stars.get(str(one.id)) or {}).get("wrestler_id"),
            "theirs": (stars.get(str(two.id)) or {}).get("wrestler_id")})
    if pact.kind == "dare":
        pact.terms = {**pact.terms, "budgets": {str(f.id): float(f.budget or 0) for f in (one, two)}}
    if pact.kind == "no_poach":
        # AI offers already out for the other roster are taken back.
        homes = {str(one.id): two, str(two.id): one}
        for offer in db.query(TalentOfferDB).filter(TalentOfferDB.status == "pending",
                                                    TalentOfferDB.federation_id.in_(homes)):
            if homes[str(offer.federation_id)].is_npc is False and db.get(GameFederationDB, offer.federation_id).is_npc \
                    and db.query(ContractDB.id).filter_by(wrestler_id=offer.wrestler_id, status="active",
                                                          federation_id=homes[str(offer.federation_id)].id).first():
                offer.status, offer.outcome = "rejected", "Taken back under a no-poach pact."
    pact.status, pact.starts_on = "active", _after(today, 1)
    pact.ends_on = _after(today, 1 + KINDS[str(pact.kind)].days)
    log_event("promotion_pact", f"{_name(one)} and {_name(two)} have {KINDS[str(pact.kind)].label} until {pact.ends_on}.",
              [one.id, two.id], importance=6)


def answer(db: Session, world: WorldDB, pact: PromotionPactDB, me_id: str, yes: bool, log_event: Callable) -> None:
    if pact.status != "proposed":
        raise PactError("That offer has been answered.")
    if me_id != pact.partner_federation_id:
        raise PactError("The other side has to answer that.")
    if yes:
        _start(db, world, pact, log_event)
    else:
        pact.status = "declined"
    me = db.get(GameFederationDB, me_id)
    notification_service.notify_players(
        db, str(world.id), "deal", f"{_name(me)} said {'yes' if yes else 'no'} to {KINDS[str(pact.kind)].label}",
        federation_ids=[pact.proposer_federation_id], link=notification_service.WORLD)
    db.flush()


def withdraw(db: Session, pact: PromotionPactDB, me_id: str) -> None:
    if pact.status != "proposed" or me_id != pact.proposer_federation_id:
        raise PactError("Only an offer of yours that's still waiting can be taken back.")
    pact.status = "withdrawn"
    db.flush()


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private_event: Callable) -> None:
    """Once a day: let old offers lapse, settle what's over and keep collecting."""
    for pact in db.query(PromotionPactDB).filter(
            PromotionPactDB.world_id == world.id, PromotionPactDB.status.in_(OPEN)).order_by(
            PromotionPactDB.proposed_on, PromotionPactDB.id).all():
        before = pact.status
        if pact.status == "proposed" and str(pact.respond_by) < today:
            pact.status, pact.outcome = "expired", "No answer in time."
        elif pact.status == "active" and str(pact.ends_on) <= today:
            KINDS[str(pact.kind)].done(db, world, pact, today, log_event)
        elif pact.status == "collecting":
            _collect(db, world, pact, today, log_event)
        if pact.status != before:
            private_event(f"[{str(pact.kind).upper()}] {pact.outcome}",
                          federation_ids=[pact.proposer_federation_id, pact.partner_federation_id])
    db.flush()


# -- the page -----------------------------------------------------------------------------

def serialize(db: Session, world: WorldDB, pact: PromotionPactDB, me_id: str) -> Dict[str, Any]:
    one, two = _feds(db, pact)
    mine, theirs = (one, two) if str(one.id) == me_id else (two, one)
    standing = None
    if pact.kind == "bet" and pact.status == "active":
        today = str(world.current_game_date)
        standing = {"you": average(db, me_id, str(pact.starts_on), today),
                    "them": average(db, str(theirs.id), str(pact.starts_on), today)}
    terms = pact.terms or {}
    if pact.kind == "dare" and pact.status == "active":
        mine_so_far, theirs_so_far = (
            measure(db, f, terms["measure"], str(pact.starts_on), str(world.current_game_date),
                    (terms.get("budgets") or {}).get(str(f.id))) for f in (mine, theirs))
        # Another promotion's money is private; everything else on a dare is public.
        standing = {"you": mine_so_far, "them": None if terms["measure"] == "money" else theirs_so_far}
    stars = terms.get("stars") or {}
    return {"id": pact.id, "kind": pact.kind, "status": pact.status, "with": _name(theirs), "yours": str(one.id) == me_id,
            "stake": (pact.terms or {}).get("stake"), "your_star": (stars.get(str(mine.id)) or {}).get("name"),
            "their_star": (stars.get(str(theirs.id)) or {}).get("name"), "respond_by": pact.respond_by,
            "starts_on": pact.starts_on, "ends_on": pact.ends_on, "standing": standing,
            "won": None if not (pact.result or {}).get("winner_id") else pact.result["winner_id"] == me_id,
            "price": terms.get("price"), "measure": terms.get("measure"), "goal": terms.get("goal"),
            "target": MEASURES[terms["measure"]].title.format(terms["goal"]) if pact.kind == "dare" else None,
            "outcome": pact.outcome}


def view(db: Session, world: WorldDB, me_id: str) -> Dict[str, Any]:
    rows = db.query(PromotionPactDB).filter(
        PromotionPactDB.world_id == world.id,
        (PromotionPactDB.proposer_federation_id == me_id) | (PromotionPactDB.partner_federation_id == me_id)).order_by(
        PromotionPactDB.proposed_on.desc(), PromotionPactDB.created_at.desc(), PromotionPactDB.id).limit(SHOWN * 3).all()
    rows.sort(key=lambda p: p.status not in OPEN)
    today = str(world.current_game_date)
    others = [*deals.partners(db, str(world.id), me_id), *deals.ai_partners(db, str(world.id))]
    won = db.query(PromotionPactDB.result).filter(
        PromotionPactDB.kind == "dare", PromotionPactDB.status == "settled",
        (PromotionPactDB.proposer_federation_id == me_id) | (PromotionPactDB.partner_federation_id == me_id))
    me = db.get(GameFederationDB, me_id)
    crews = deals.dealable_in(db, world, [me_id, *(str(f.id) for f in others)])
    dares = []
    for key, m in MEASURES.items():
        pace = measure(db, me, key, _after(today, -DARE_DAYS), today) if key != "money" else 0.0
        goal = min(m.high, max(m.low, pace * 1.1)) if pace else m.fallback
        dares.append({"key": key, "title": DARE_WORDS[key], "min": m.low, "max": m.high,
                      "suggested": round(goal, 2) if key == "rating" else round(goal)})
    return {"federation_id": me_id, "trophies": sum(1 for (r,) in won if (r or {}).get("winner_id") == me_id),
            "dares": dares, "bet_weeks": BET_WEEKS, "loan_weeks": LOAN_WEEKS,
            "price": {"min": MIN_PRICE, "max": MAX_PRICE, "suggested": SUGGESTED_PRICE},
            "average": average(db, me_id, _after(today, -28), today),
            "roster": crews[me_id],
            "partners": [{"federation_id": f.id, "name": _name(f), "is_ai": bool(f.is_npc),
                          "average": average(db, str(f.id), _after(today, -28), today),
                          "roster": crews[str(f.id)]} for f in others if str(f.id) != me_id],
            "pacts": [serialize(db, world, p, me_id) for p in rows[:SHOWN]]}
