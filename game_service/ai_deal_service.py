"""Loans, trades and joint supershows with AI promotions, who bargain in character.

An AI promotion answers an offer the moment it is made: yes, no, or an offer of
their own that you can accept or leave. What they'll take depends on what the
wrestlers are worth to them, on their promoter's style, and on how they feel
about you.

- What a wrestler is worth: half a year of the salary they'd command today,
  tilted by what the promoter values (old school: ring work; showman: charisma;
  upstart: youth), plus or minus how good a contract comes with them.
- Style sets the margin they want on top. A shark wants a quarter more than
  they give up; old school is happy close to even.
- Regard moves that margin, and a promoter who can't stand you won't deal.
- Their two biggest names cost extra, and they won't let the roster get thin.

They also come to you: about one Monday in five, an AI promotion asks to buy
or borrow someone from your roster. The same limits as any deal apply
(``promoter_deal_service``), and nothing happens without your yes.
"""

from __future__ import annotations

import math
import random
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from game_service import divisions, promoter_deal_service as deals, rng
from game_service.inter_federation_service import advance_game_date
from game_service.salary_calculator import calculate_salary
from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, PromoterDealDB, ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

WORTH_WEEKS = 26
TASTE = 0.3  # how far a promoter's taste moves a price, at most, either way
MARGIN = {"shark": 0.25, "old_school": 0.05, "showman": 0.10, "upstart": 0.12}
REGARD_SWING = 0.25  # regard of 100 takes this much off the margin; -100 adds it
WONT_DEAL_BELOW = -40
STARS_KEPT = 2
STAR_PRICE = 1.6
ROSTER_FLOOR = 10
CASH_SHARE = 0.10  # the most of their budget an AI promotion puts into one deal
LOAN_FEE_SHARE = 0.35  # of the wrestler's market salary, for each week away
COUNTER_REACH = 0.6  # if the gap is bigger than this share of what they give up, they just say no
GUEST_SHARE_FLOOR, GUEST_SHARE_CAP = 25, 65
SHARE_COUNTER_REACH = 25

PATIENCE, PATIENCE_DAYS = 3, 7  # turned-down offers in a week before they stop listening
DONE_DEAL_REGARD = 4

OFFER_ODDS = 0.2
OFFER_GAP_DAYS = 21
OFFER_LOAN_WEEKS = 4
BOOK_AHEAD_DAYS = 3

LINES: Dict[str, Dict[str, str]] = {
    "yes": {"shark": "Done. Sign it before I change my mind.", "old_school": "That's fair. You have my word.",
            "showman": "I love it. The people are going to talk.", "upstart": "Bold. I'm in."},
    "no": {"shark": "You're not serious. Come back with real money.",
           "old_school": "I can't do that. It isn't right for my locker room.",
           "showman": "No. There's no story in that for me.", "upstart": "Hard pass. We're building something here."},
    "counter": {"shark": "Here's what it costs. Take it or leave it.", "old_school": "Close. Meet me here and we'll shake on it.",
                "showman": "Almost! Give me this and I'll sell it like the deal of the year.",
                "upstart": "Not like that. Like this."},
    "sore": {"shark": "After what you've pulled? I don't do business with you.",
             "old_school": "You and I have nothing to talk about.", "showman": "I'd rather go dark for a month.",
             "upstart": "We don't work with people like you."},
    "thin": {"shark": "I'm short-handed. Nobody's leaving.", "old_school": "I need every hand I have.",
             "showman": "I can't put on a show with empty seats in my own locker room.",
             "upstart": "We're too small to lose anyone."},
    "enough": {"shark": "Stop calling. Try me next week.", "old_school": "We've talked enough for one week.",
               "showman": "Let it breathe. Call me next week.", "upstart": "Give it a rest till next week."},
    "ask": {"shark": "I want them. Here's my price, and it's a good one.",
            "old_school": "I think I have a spot for one of yours. Hear me out.",
            "showman": "I have a story that needs one of your people.",
            "upstart": "One of yours fits what we're doing. Interested?"},
}


def is_ai(fed: Optional[GameFederationDB]) -> bool:
    return bool(fed is not None and fed.is_npc and fed.is_active)


def _style(db: Session, fed: GameFederationDB) -> str:
    from game_service import rival_service
    person = rival_service.promoter(db, fed.id)
    return person.style if person is not None and person.style in MARGIN else "old_school"


def _regard(db: Session, ai: GameFederationDB, other_id: str) -> int:
    from game_service import rival_service
    standing = rival_service._standing(db, ai.id, other_id, create=False)
    return int(standing.regard or 0) if standing is not None else 0


def margin(style: str, regard: int) -> float:
    """The share on top of an even deal this promoter wants. Friends pay less."""
    return max(0.0, MARGIN[style] - REGARD_SWING * regard / 100)


def _want(style: str, regard: int, player: GameFederationDB) -> float:
    """The margin they want from this player, whose own reputation counts too."""
    from game_service import promoter_persona_service
    return max(0.0, margin(style, regard) + promoter_persona_service.deal_margin(player))


# -- what a wrestler is worth ----------------------------------------------------------

def _market_salary(wrestler: GameWrestlerDB, stats: Optional[WrestlerStatsDB]) -> int:
    return calculate_salary(
        popularity=50 if wrestler.popularity is None else wrestler.popularity,
        charisma=unless_none(stats.charisma if stats else None, 50), avg_ring_skill=_ring(stats), noise=False)


def _ring(stats: Optional[WrestlerStatsDB]) -> float:
    if stats is None:
        return 50.0
    return (unless_none(stats.power, 50) + unless_none(stats.speed, 50) + unless_none(stats.technical, 50) + unless_none(stats.psychology, 50)) / 4


def _taste(style: str, wrestler: GameWrestlerDB, stats: Optional[WrestlerStatsDB]) -> float:
    if style == "old_school":
        trait = _ring(stats)
    elif style == "showman":
        trait = unless_none(stats.charisma if stats else None, 50)
    elif style == "upstart":
        trait = 100 - 4 * max(0, (wrestler.age or 30) - 18)  # 100 at 18, 50 at 30, 0 past 43
    else:  # sharks price what sells
        trait = 50 if wrestler.popularity is None else wrestler.popularity
    return 1 + TASTE * (max(0, min(100, trait)) - 50) / 50


class Appraiser:
    """Prices wrestlers the way one promoter sees them."""

    def __init__(self, db: Session, world: WorldDB, style: str):
        self.db, self.world, self.style = db, world, style

    def _rows(self, wrestler_ids: Sequence[str]) -> List[tuple]:
        return self.db.query(GameWrestlerDB, WrestlerStatsDB, ContractDB).outerjoin(
            WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id,
        ).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
            GameWrestlerDB.id.in_(list(wrestler_ids)), ContractDB.status == "active").all()

    def worth(self, wrestler_ids: Sequence[str]) -> Dict[str, float]:
        """Dollars each wrestler is worth, with their current contract, to this promoter."""
        out = {}
        today = self.world.current_game_date
        for wrestler, stats, contract in self._rows(wrestler_ids):
            market = _market_salary(wrestler, stats)
            weeks = WORTH_WEEKS
            if contract.end_date:
                left = (date.fromisoformat(contract.end_date[:10]) - date.fromisoformat(today)).days // 7
                weeks = max(1, min(WORTH_WEEKS, left))
            bargain = (market - (contract.salary_weekly or 0)) * weeks * 0.5
            value = market * weeks * _taste(self.style, wrestler, stats) + bargain
            out[wrestler.id] = max(0.0, value)
        return out

    def market(self, wrestler_id: str) -> int:
        rows = self._rows([wrestler_id])
        return _market_salary(rows[0][0], rows[0][1]) if rows else 0


def _roster(db: Session, federation_id: str) -> List[GameWrestlerDB]:
    """Everyone under contract, biggest name first."""
    return db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.name, GameWrestlerDB.id).all()


def _up(amount: float, step: int = 500) -> float:
    return float(math.ceil(max(0.0, amount) / step) * step)


def _down(amount: float, step: int = 500) -> float:
    return float(math.floor(max(0.0, amount) / step) * step)


# -- answering an offer ----------------------------------------------------------------

def _refusals(db: Session, world: WorldDB, ai_id: str, player_id: str, deal_id: str) -> int:
    since = advance_game_date(world.current_game_date, -PATIENCE_DAYS)
    return db.query(PromoterDealDB).filter(
        PromoterDealDB.world_id == world.id, PromoterDealDB.proposer_federation_id == player_id,
        PromoterDealDB.partner_federation_id == ai_id, PromoterDealDB.status == "declined",
        PromoterDealDB.decided_on > since, PromoterDealDB.id != deal_id).count()


def weigh(db: Session, world: WorldDB, deal: PromoterDealDB, ai: GameFederationDB, player: GameFederationDB) -> tuple:
    """How the AI promotion takes this offer: ``(verdict, why, terms they'd want instead)``."""
    style, regard = _style(db, ai), _regard(db, ai, player.id)
    if regard < WONT_DEAL_BELOW:
        return "no", "sore", None
    if _refusals(db, world, ai.id, player.id, deal.id) >= PATIENCE:
        return "no", "enough", None
    want = _want(style, regard, player)
    terms = dict(deal.terms or {})
    look = Appraiser(db, world, style)
    roster = _roster(db, ai.id)
    stars = {w.id for w in roster[:STARS_KEPT]}

    if deal.kind == "supershow":
        even = 100 * unless_none(ai.prestige, 50) / max(1, unless_none(ai.prestige, 50) + unless_none(player.prestige, 50))
        share = int(round(max(GUEST_SHARE_FLOOR, min(GUEST_SHARE_CAP, even * (1 + want)))))
        if terms["guest_share"] >= share:
            return "yes", "yes", None
        if share - terms["guest_share"] > SHARE_COUNTER_REACH:
            return "no", "no", None
        return "counter", "counter", {"guest_share": share}

    if deal.kind == "loan":
        fair = look.market(terms["wrestler_id"]) * terms["weeks"] * LOAN_FEE_SHARE
        if terms["lender_federation_id"] == ai.id:
            if len(roster) - 1 < ROSTER_FLOOR:
                return "no", "thin", None
            asking = _up(fair * (1 + want) * (STAR_PRICE if terms["wrestler_id"] in stars else 1))
            return ("yes", "yes", None) if terms["fee"] >= asking else ("counter", "counter", {"fee": asking})
        known = {w.id: w for w in roster}
        borrowed = db.get(GameWrestlerDB, terms["wrestler_id"])
        middle = roster[len(roster) // 2].popularity or 0 if roster else 0
        if borrowed is None or borrowed.id in known or (borrowed.popularity or 0) < middle:
            return "no", "no", None
        most = _down(min(fair * (1 - want), (ai.budget or 0) * CASH_SHARE))
        return ("yes", "yes", None) if terms["fee"] <= most else ("counter", "counter", {"fee": most})

    # A trade: what the player gives is what they'd get.
    get_ids, give_ids = terms["give_wrestler_ids"], terms["get_wrestler_ids"]
    if len(roster) + len(get_ids) - len(give_ids) < min(ROSTER_FLOOR, len(roster)):
        return "no", "thin", None
    worth = look.worth([*get_ids, *give_ids])
    gains = sum(worth.get(w, 0) for w in get_ids)
    costs = sum(worth.get(w, 0) * (STAR_PRICE if w in stars else 1) for w in give_ids)
    limit = (ai.budget or 0) * CASH_SHARE
    cash = terms["cash"]  # positive: the player pays
    # Fair cash: enough to make up the gap with their margin on what they give up, or on what they buy.
    needed = costs * (1 + want) - gains if give_ids else -gains * (1 - want)
    needed = _up(needed, 1000) if needed > 0 else -_down(min(-needed, limit), 1000)
    if cash >= needed:
        return "yes", "yes", None
    if needed > deals.MAX_MONEY or (give_ids and needed - cash > COUNTER_REACH * max(costs, 1)):
        return "no", "no", None
    return "counter", "counter", {"cash": needed}


def _counter(db: Session, world: WorldDB, deal: PromoterDealDB, ai: GameFederationDB, player: GameFederationDB,
             change: dict) -> PromoterDealDB:
    """Their own version of the offer, for the player to accept or leave."""
    terms = {**(deal.terms or {}), **change}
    if deal.kind == "loan":
        return deals.propose_loan(db, world, ai.id, player.id, terms["wrestler_id"], terms["weeks"], terms["fee"])
    return deals.propose_trade(db, world, ai.id, player.id, terms["get_wrestler_ids"], terms["give_wrestler_ids"],
                               -terms["cash"])


def answer(db: Session, world: WorldDB, deal: PromoterDealDB, log_event: Callable) -> PromoterDealDB:
    """The AI promotion's reply to an offer a player just made. Returns the deal that now stands:
    this one, accepted or turned down, or a counter-offer waiting on the player."""
    ai, player = db.get(GameFederationDB, deal.partner_federation_id), db.get(GameFederationDB, deal.proposer_federation_id)
    if not is_ai(ai) or ai is None or player is None or deal.status != "proposed":
        return deal
    style = _style(db, ai)
    verdict, why, change = weigh(db, world, deal, ai, player)
    if verdict == "yes":
        deals.accept(db, deal, world, log_event)
        deal.outcome = f"{LINES['yes'][style]} {deal.outcome or ''}".strip()
        warm(db, world, ai, player)
        return deal
    deals.decline(db, deal, world.current_game_date)
    deal.outcome = LINES[why][style]
    if verdict == "counter" and change:
        if deal.kind == "supershow":  # only the host can offer the show, so they name the number
            deal.outcome = f"{LINES['counter'][style]} I'd do it for {change['guest_share']}% of the gate."
            db.flush()
            return deal
        db.flush()  # the old offer has to be closed before the same wrestlers go into a new one
        theirs = _counter(db, world, deal, ai, player, change)
        theirs.terms = {**(theirs.terms or {}), "said": LINES["counter"][style]}
        deal.outcome = "They came back with an offer of their own."
        deal = theirs
    db.flush()
    return deal


def warm(db: Session, world: WorldDB, ai: GameFederationDB, player: GameFederationDB) -> None:
    """A deal done is remembered kindly."""
    from game_service import rival_service
    standing = rival_service._standing(db, ai.id, player.id)
    if standing is not None:
        standing.regard = rival_service._clamp((standing.regard or 0) + DONE_DEAL_REGARD)


# -- each day --------------------------------------------------------------------------

def _offer(db: Session, world: WorldDB, player: GameFederationDB, ai: GameFederationDB) -> Optional[PromoterDealDB]:
    """An AI promotion asks to borrow, or trade for, one of the player's better wrestlers."""
    style, regard = _style(db, ai), _regard(db, ai, player.id)
    want = _want(style, regard, player)
    yours = deals.dealable(db, world, player.id)
    ranked = [w.id for w in _roster(db, player.id)]
    top = [y for y in yours if y["wrestler_id"] in set(ranked[:max(3, len(ranked) // 2)])]
    if not top:
        return None
    look = Appraiser(db, world, style)
    target = random.choice(sorted(top, key=lambda y: ranked.index(y["wrestler_id"])))
    if random.random() < 0.5 and target["max_loan_weeks"] >= OFFER_LOAN_WEEKS:
        fee = _down(min(look.market(target["wrestler_id"]) * OFFER_LOAN_WEEKS * LOAN_FEE_SHARE * (1 - want),
                        (ai.budget or 0) * CASH_SHARE))
        return deals.propose_loan(db, world, ai.id, player.id, target["wrestler_id"], OFFER_LOAN_WEEKS, fee)
    stars = {w.id for w in _roster(db, ai.id)[:STARS_KEPT]}
    theirs = [t["wrestler_id"] for t in deals.dealable(db, world, ai.id) if t["wrestler_id"] not in stars]
    worth = look.worth([target["wrestler_id"], *theirs])
    goal = worth.get(target["wrestler_id"], 0) * (1 - want)
    if not theirs or goal <= 0:
        return None
    # The closest match who isn't worth more, with cash to make up the rest.
    below = [t for t in theirs if worth.get(t, 0) <= goal]
    if not below:
        return None
    swap = max(below, key=lambda t: (worth.get(t, 0), t))
    cash = _down(min(goal - worth.get(swap, 0), (ai.budget or 0) * CASH_SHARE), 1000)
    return deals.propose_trade(db, world, ai.id, player.id, [swap], [target["wrestler_id"]], cash)


def weekly_offers(db: Session, world: WorldDB, game_date: str) -> List[PromoterDealDB]:
    """Mondays: now and then an AI promotion makes a player's promotion an offer."""
    from game_service import league_rules, rival_service
    ais = [f for f in rival_service._ai_feds(db, world.id) if f.is_npc]
    since = advance_game_date(game_date, -OFFER_GAP_DAYS)
    made = []
    for player_id in league_rules.league_federation_ids(db, world.id):
        player = db.get(GameFederationDB, player_id)
        willing = [f for f in ais if _regard(db, f, player_id) >= WONT_DEAL_BELOW]
        if not willing or player is None or db.query(PromoterDealDB.id).filter(
            PromoterDealDB.world_id == world.id, PromoterDealDB.partner_federation_id == player_id,
            PromoterDealDB.proposer_federation_id.in_([f.id for f in ais]), PromoterDealDB.proposed_on > since,
        ).first():
            continue
        with rng.seeded(rng.world_seed(world), f"ai_offer:{player.name}:{game_date}", world.id):
            if random.random() >= OFFER_ODDS:
                continue
            ai = random.choice(sorted(willing, key=lambda f: (f.name, f.id)))
            try:
                with db.begin_nested():
                    deal = _offer(db, world, player, ai)
            except ValueError:  # a league rule or a booking stands in the way: no offer this week
                continue
        if deal is not None:
            deal.terms = {**(deal.terms or {}), "said": LINES["ask"][_style(db, ai)]}
            made.append(deal)
    db.flush()
    return made


def book_guest_halves(db: Session, world: WorldDB, game_date: str) -> int:
    """An AI guest books its half of a joint supershow a few days before the bell."""
    from game_service import show_service
    booked = 0
    for deal in db.query(PromoterDealDB).filter(
        PromoterDealDB.world_id == world.id, PromoterDealDB.kind == "supershow", PromoterDealDB.status == "active",
        PromoterDealDB.starts_on <= game_date, PromoterDealDB.ends_on >= game_date,
        PromoterDealDB.ends_on <= advance_game_date(game_date, BOOK_AHEAD_DAYS),
    ).order_by(PromoterDealDB.id).all():
        guest = db.get(GameFederationDB, (deal.terms or {}).get("guest_federation_id"))
        show = db.get(ShowDB, deal.show_id)
        if not is_ai(guest) or guest is None or show is None or show.is_completed or show.is_canceled:
            continue
        room = (deal.terms or {}).get("segments_each", 0) - deals.segments_booked(db, show, guest.id)
        free = [w for w in _roster(db, guest.id) if not w.is_injured and w.id not in _on_card(db, show.id)]
        mixed = divisions.intergender(world)
        while room > 0 and len(free) > 1:
            star = free.pop(0)
            foe = next((w for w in free if divisions.can_face(star, w, mixed)), None)
            if foe is None:
                continue
            free.remove(foe)
            try:
                with db.begin_nested():
                    segment = show_service.book_match(db, show.id, world.id, [star.id, foe.id],
                                                      planned_winner_id=star.id,
                                                      booked_by_federation_id=guest.id)
                    segment.booked_by_federation_id = guest.id
            except ValueError:
                continue
            room, booked = room - 1, booked + 1
    db.flush()
    return booked


def _on_card(db: Session, show_id: str) -> set:
    from models.game_models import MatchParticipantDB
    return {row[0] for row in db.query(MatchParticipantDB.wrestler_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).filter(ShowSegmentDB.show_id == show_id)}


def tick(db: Session, world: WorldDB, game_date: str) -> None:
    book_guest_halves(db, world, game_date)
    if date.fromisoformat(game_date).weekday() == 0:
        weekly_offers(db, world, game_date)
