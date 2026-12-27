"""A franchise running itself: the decisions a promoter would make, made from their guidance.

Runs inside each game day for every promotion whose guidance says so (see
:func:`covered`). Most of it happens on the franchise's office day, once a
week; what can't wait (a card for tomorrow, a contract about to end, trouble
backstage) is looked at every day.

Each decision goes through :func:`choose`: the options are weighed with the
owner's guidance and the year's plan, the best one is carried out by
``moves.run``, and the whole thing is written to the ledger. Decisions the
owner keeps for themself wait there for their answer instead.

It never touches a card or a choice the owner has already made, never spends
AI money, and draws its own dice, so a world where nobody uses it plays out
exactly as before.
"""

from __future__ import annotations

import logging
import random
import zlib
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from game_service import asking_price, divisions, league_rules, rng
from game_service.franchise import guidance as guidance_service
from game_service.franchise import ledger, moves, plans
from game_service.franchise.deciding import Decision, Option, decide
from game_service.franchise.moves import Desk, MoveError
from models.defaults import unless_none
from models.franchise_models import FranchiseDecisionDB, FranchiseGuidanceDB
from models.game_models import (
    ChampionshipDB, ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB, PlayerDB,
    PPVEventDB, PromoterDealDB, ShowDB, ShowSegmentDB, StorylineDB, StorylineParticipantDB, WorldDB, WrestlerIntentDB,
    WrestlerStatsDB,
)
from models.ids import stable_key

logger = logging.getLogger(__name__)

RENEW_BEFORE_DAYS = 21
MAX_CANDIDATES = 8
SIGN_A_WEEK_SHORT = 4  # signings in a week while the roster is under the owner's minimum
CARD_DAYS_AHEAD = 1
MIN_TO_RUN = 4  # wrestlers a new promotion needs before it can count on a weekly show
RETRIES = 3


def clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


# -- who is covered ----------------------------------------------------------

def covers(row: Optional[FranchiseGuidanceDB], tick: int) -> bool:
    """Whether the autopilot runs this whole franchise on this day."""
    if row is None:
        return False
    return row.mode == "on" or tick <= int((row.memory or {}).get("cover_until") or -1)


def covered(db: Session, world: WorldDB) -> List[Tuple[FranchiseGuidanceDB, GameFederationDB]]:
    rows = db.query(FranchiseGuidanceDB, GameFederationDB).join(
        GameFederationDB, GameFederationDB.id == FranchiseGuidanceDB.federation_id,
    ).filter(
        FranchiseGuidanceDB.world_id == world.id, GameFederationDB.is_active.is_(True),
        GameFederationDB.is_npc.is_(False),
    ).order_by(GameFederationDB.id).all()
    return [(row, fed) for row, fed in rows if covers(row, world.current_tick or 0)]


def cover(db: Session, world: WorldDB, fed: GameFederationDB, days: int) -> None:
    """Run the whole franchise for the next ``days``, whatever its mode."""
    row = guidance_service.get_or_create(db, fed)
    guidance_service.remember(row, cover_until=(world.current_tick or 0) + days)


# -- making a decision -------------------------------------------------------

def dice(d: Desk, label: str) -> random.Random:
    """The franchise's own dice for one decision, the same in every replay."""
    seed = rng.world_seed(d.world) or 0
    return random.Random(rng.derive(seed, f"franchise:{stable_key(d.fed.id)}:{d.world.current_tick}:{label}"))


def pick(d: Desk, kind: str, options: Sequence[Option], label: str = "") -> Decision:
    g = d.guidance
    return decide(kind, options, g["priorities"], g["boldness"], dice(d, f"{kind}:{label}"),
                  plans.lean(d.memory, int(d.today[:4])))


def _keep(decision: Decision) -> List[Dict[str, Any]]:
    """The options as a waiting decision needs them: with what would carry each one out."""
    rows = decision.considered(limit=8)
    for row, weighed in zip(rows, decision.weighed):
        row["move"], row["params"] = weighed.option.move, dict(weighed.option.params)
    return rows


def choose(d: Desk, kind: str, options: Sequence[Option], *, weight: int = 1, subject_id: Optional[str] = None,
           label: str = "", ask: Optional[str] = None, quiet: str = "nothing") -> Optional[Option]:
    """Decide, act and write it down. Returns what was done, or None when nothing was.

    ``quiet`` is the option key not worth a line in the record when it wins. ``ask`` words the question
    when the owner has kept this kind of decision.
    """
    options = list(options)
    if kind in d.guidance["ask_me"]:
        _ask(d, kind, options, weight=weight, subject_id=subject_id, label=label, ask=ask)
        return None
    for _ in range(RETRIES):
        decision = pick(d, kind, options, label)
        chosen = decision.chosen
        if chosen is None or chosen.key == quiet:
            return None
        try:
            line = moves.run(d, chosen.move or "nothing", chosen.params)
        except MoveError as exc:
            # It looked possible and wasn't: rule it out and think again.
            options = [Option(o.key, o.label, o.gives, o.risk, o.move, o.params, str(exc).rstrip(".")) if o is chosen
                       else o for o in options]
            continue
        ledger.record(d.db, d.world, d.fed, kind=kind, headline=line, reason=decision.reason,
                      options=decision.considered(), weight=weight, subject_id=subject_id or chosen.params.get("wrestler_id"))
        return chosen
    return None


def _ask(d: Desk, kind: str, options: Sequence[Option], *, weight: int, subject_id: Optional[str], label: str,
         ask: Optional[str]) -> None:
    decision = pick(d, kind, options, label)
    if decision.chosen is None or all(w.option.key == "nothing" for w in decision.weighed if w.score is not None):
        return
    already = d.db.query(FranchiseDecisionDB.id).filter(
        FranchiseDecisionDB.federation_id == d.fed.id, FranchiseDecisionDB.kind == kind,
        FranchiseDecisionDB.status == "waiting", FranchiseDecisionDB.subject_id.is_(None) if subject_id is None
        else FranchiseDecisionDB.subject_id == subject_id).first()
    if already:
        return
    headline = ask or guidance_service.KINDS[kind]
    ledger.record(d.db, d.world, d.fed, kind=kind, headline=headline,
                  reason=f"It would pick: {decision.chosen.label}. {decision.reason}", options=_keep(decision),
                  status="waiting", weight=max(weight, 2), subject_id=subject_id,
                  answer_by=ledger.after(d.today, d.guidance["answer_days"]))


def answer(d: Desk, row: FranchiseDecisionDB, key: Optional[str], source: str = "owner") -> FranchiseDecisionDB:
    """Settle a waiting decision with the option picked. ``None`` leaves it."""
    if row.status != "waiting":
        raise MoveError("That has already been settled.")
    option = next((o for o in row.options or [] if o.get("key") == key), None)
    if key is not None and option is None:
        raise MoveError("That isn't one of the options.")
    if option is None or option.get("key") == "nothing":
        row.status, row.headline = "left", f"{row.headline}: left as it was"
        return row
    line = moves.run(d, option.get("move") or "nothing", option.get("params"))
    row.status, row.source, row.headline = "done", source, line
    row.game_date, row.tick = d.today, d.world.current_tick or 0
    row.before = ledger.standing(d.db, d.fed, row.subject_id)
    row.options = [{k: v for k, v in o.items() if k not in ("move", "params")} for o in row.options]
    return row


def settle_waiting(d: Desk) -> None:
    """Decisions nobody answered in time: take the pick, or leave it, as the owner said."""
    for row in ledger.waiting(d.db, d.fed.id):
        if row.answer_by and row.answer_by > d.today:
            continue
        if d.guidance["if_no_answer"] == "leave":
            answer(d, row, None)
            continue
        for option in row.options or []:
            if option.get("blocked"):
                continue
            try:
                answer(d, row, option["key"], source="guidance")
                break
            except MoveError:
                continue
        if row.status == "waiting":
            row.status, row.headline = "failed", f"{row.headline}: nothing on the list was possible anymore"


# -- reading the franchise ---------------------------------------------------

def roster(d: Desk) -> List[GameWrestlerDB]:
    return d.db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == d.fed.id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all()


def ring(d: Desk, wrestler_ids: Sequence[str]) -> Dict[str, float]:
    """Average ring work per wrestler, 0 to 100."""
    if not wrestler_ids:
        return {}
    rows = d.db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(list(wrestler_ids))).all()
    return {s.wrestler_id: (unless_none(s.power, 50) + unless_none(s.speed, 50) + unless_none(s.technical, 50) + unless_none(s.psychology, 50)) / 4
            for s in rows}


def youth(age: Optional[int]) -> float:
    return clamp((29 - (age or 30)) / 10)


OPERATIONS = 12_500.0  # a normal week's running costs (the ticker draws 5,000 to 20,000)
CAREFUL = 0.7  # plan on this much of what a show should make


def _fill(fed: GameFederationDB) -> float:
    """How full a building should be, on an ordinary card."""
    return clamp(unless_none(fed.prestige, 20) / 120 + 0.18 + max(0, unless_none(fed.momentum, 50) - 50) / 250, 0.25, 1.0)


def show_nets(fed: GameFederationDB) -> Dict[str, Tuple[int, float, float]]:
    """What a weekly show should clear in each size of building: (seats, rent, what's left)."""
    from game_service.world_service import VENUE_TIERS
    fill, ticket = _fill(fed), (15 + unless_none(fed.prestige, 20) * 0.6) * (0.8 + _fill(fed) * 0.4)
    return {tier: (seats, rent, seats * fill * ticket - rent) for tier, (_low, seats, rent) in VENUE_TIERS.items()}


def income(d: Desk, crew: int) -> float:
    """A careful guess at a week's money before wages: TV, sponsors and one show, less running costs."""
    from game_service import business_office
    office = business_office.get_or_create(d.db, d.fed)
    steady = (d.fed.tv_deal_value or 0.0) + sum(
        s.get("weekly") or 0 for s in office.sponsors or [] if s.get("status") == "active")
    cash = max(d.fed.budget or 0.0, 0.0)
    show = max((net for _s, rent, net in show_nets(d.fed).values() if rent <= max(cash * 0.4, 1500)), default=0.0)
    return steady + (show * CAREFUL if crew >= MIN_TO_RUN else 0.0) - OPERATIONS


def next_ppv_money(d: Desk, weeks: int) -> float:
    """What the next pay-per-view inside these weeks should bring, on a careful guess."""
    from game_service.celebrity_service import PPV_PRICE
    from game_service.ppv_calendar_service import get_next_ppv
    found = get_next_ppv(d.db, d.fed.id, d.today)
    if found is None or found.scheduled_date > ledger.after(d.today, weeks * 7):
        return 0.0
    return max(1000.0, (d.fed.prestige or 0) * 1500 * 0.5) * PPV_PRICE * CAREFUL


def cost(d: Desk, weekly: float, weeks: int = 26) -> float:
    """How much half a year of this weekly cost hurts, from 0 to -1: beside the money in hand and coming in."""
    crew, _ = league_rules.standing(d.db, d.fed.id)
    means = max(d.fed.budget or 0, 40_000.0) + max(0.0, income(d, crew)) * weeks
    return -clamp(weekly * weeks / means, 0.0, 1.0)


def person_gives(w: GameWrestlerDB, ring_work: float, scale: float = 1.0) -> Dict[str, float]:
    return {
        "stars": scale * (w.popularity or 0) / 100, "quality": scale * ring_work / 100,
        "prestige": scale * (w.popularity or 0) / 250, "growth": scale * (w.popularity or 0) / 250,
        "youth": 0.6 * youth(w.age),
    }


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


# -- the decisions -----------------------------------------------------------

def season_plan(d: Desk) -> None:
    year = int(d.today[:4])
    if plans.current(d.memory, year) or (d.memory.get("asked_plan") == year):
        return
    broke = (d.fed.budget or 0) < d.guidance["limits"]["cash_floor"]
    options = []
    for key, plan in plans.PLANS.items():
        gives = dict(plan["gives"])
        if broke:
            gives["money"] = gives.get("money", 0) * (2.0 if gives.get("money", 0) < 0 else 1.6)
        last = (d.memory.get("plan") or {}).get("key")
        if key == last:
            # Changing course every January is its own cost.
            gives["tradition"] = gives.get("tradition", 0) + 0.2
        options.append(Option(key, plan["label"], gives, plan["risk"], "set_plan", {"plan": key}))
    guidance_service.remember(d.row, asked_plan=year)
    choose(d, "season_plan", options, weight=5, ask=f"What's the plan for {year}?")
    _culture(d)
    _challenges(d)


def _culture(d: Desk) -> None:
    from game_service import culture_service
    current = culture_service.culture_of(d.fed)
    gives = {
        "balanced": ({"tradition": 0.2}, 0.0), "strict": ({"quality": 0.35, "loyalty": -0.25}, 0.1),
        "family": ({"loyalty": 0.6, "quality": -0.2}, 0.0),
        "cutthroat": ({"quality": 0.5, "loyalty": -0.6, "growth": 0.1}, 0.4),
    }
    options = [Option("nothing", "Keep it as it is", {**gives[current][0], "tradition": 0.35}, gives[current][1])]
    options += [Option(key, f"Run it {culture_service.CULTURES[key]['label'].lower()}", g, r, "set_culture",
                       {"culture": key}) for key, (g, r) in gives.items() if key != current]
    choose(d, "culture", options, weight=3, ask="How should the locker room be run this year?")


def _challenges(d: Desk) -> None:
    from game_service import season_service
    gives = {
        "four_star_show": ({"quality": 0.6, "prestige": 0.3}, 0.3), "sellout": ({"growth": 0.5, "stars": 0.3}, 0.3),
        "new_champion": ({"stars": 0.3, "youth": 0.3}, 0.0), "ten_shows": ({"growth": 0.4, "tradition": 0.2}, 0.0),
        "hot_feud": ({"stars": 0.4, "quality": 0.3}, 0.25), "grow_budget": ({"money": 0.7}, 0.2),
        "promo_wins": ({"stars": 0.3}, 0.5),
    }
    left = {k: v for k, v in gives.items() if k in season_service.CHALLENGES}
    for number in range(season_service.MAX_CHALLENGES):
        options = [Option(k, season_service.CHALLENGES[k]["title"], g, r, "take_challenge", {"challenge": k})
                   for k, (g, r) in left.items()]
        done = choose(d, "season_plan", options, label=f"challenge{number}") if options else None
        if done is None:
            return
        left.pop(done.key, None)


def _pay_blocks(d: Desk, salary: float, payroll: float, short: bool, opponent: float = 0.0) -> Optional[str]:
    """Why this wage is too much, or None. ``opponent`` is what somebody to face them would cost on top."""
    limits = d.guidance["limits"]
    if limits["salary_max"] is not None and salary > limits["salary_max"]:
        return f"over your {_money(limits['salary_max'])} a week limit"
    if limits["payroll_max"] is not None and payroll + salary > limits["payroll_max"]:
        return f"payroll would pass your {_money(limits['payroll_max'])} limit"
    if league_rules.applies(d.db, d.world, d.fed.id):
        cap = league_rules.rules(d.world)["salary_cap"]
        if cap is not None and payroll + salary > cap:
            return f"payroll would pass the league's {_money(cap)} cap"
    # The bill for the crew it takes to put on a show comes before the first gate does.
    cash, floor, crew = d.fed.budget or 0.0, limits["cash_floor"], league_rules.standing(d.db, d.fed.id)[0] + 1
    missing = max(0, MIN_TO_RUN - crew)
    wages = payroll + salary * (1 + missing)
    weeks = 6 if short else 13
    coming = weeks * (income(d, crew + missing) - wages) + next_ppv_money(d, weeks)
    if cash - wages >= 0 and cash + coming >= floor:
        return None
    if crew <= MIN_TO_RUN and _small_show(d) >= payroll + salary + opponent:
        return None  # broke or not, a show with them on it pays for itself, and no show never will
    return f"{_money(wages)} a week in wages is more than we have" if cash - wages < 0 \
        else f"it would take cash under the {_money(floor)} you want kept"


def _small_show(d: Desk) -> float:
    """What a club show should clear in a week, on a careful guess."""
    return show_nets(d.fed)["club"][2] * CAREFUL


def signing_options(d: Desk, *, short: bool) -> List[Option]:
    """The best few free agents for this franchise, and the choice of nobody."""
    g = d.guidance
    signed = d.db.query(ContractDB.wrestler_id).filter(ContractDB.world_id == d.world.id, ContractDB.status == "active")
    free = d.db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == d.world.id, GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_npc.is_(True),
        GameWrestlerDB.is_injured.is_(False), GameWrestlerDB.id.notin_(signed),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).limit(60).all()
    here = roster(d)
    women = sum(divisions.gender_of(w) == "female" for w in here)
    men = len(here) - women
    mixed = divisions.intergender(d.world)
    work = ring(d, [w.id for w in free])
    count, payroll = league_rules.standing(d.db, d.fed.id)

    def need(w: GameWrestlerDB) -> float:
        # One of a kind has nobody to face, so finish a pair before starting another; then a division needs bodies.
        same, other = (women, men) if divisions.gender_of(w) == "female" else (men, women)
        if mixed:
            return 0.5 if same + other < 2 else 0.0
        return 1.0 if same == 1 else 0.0 if same == 0 and other == 1 else 0.3 if same < 4 else 0.0

    def opponent(w: GameWrestlerDB) -> float:
        # Nobody has a match alone, so the first of a pair has to leave room to pay the second.
        division = divisions.gender_of(w)
        if any(mixed or divisions.gender_of(o) == division for o in here):
            return 0.0
        return min((asking_price.of(o) for o in free if o.id != w.id and (mixed or divisions.gender_of(o) == division)),
                   default=0.0)

    weights = g["priorities"]
    free.sort(key=lambda w: (-(sum(weights[f] * v for f, v in person_gives(w, work.get(w.id, 50)).items())
                               + 5 * need(w)), w.id))
    # A small promotion can't have its pick of the stars, so look down the list as well as at its top.
    looked = free[:MAX_CANDIDATES // 2] + sorted(free[MAX_CANDIDATES // 2:], key=lambda w: (w.popularity or 0, w.id)
                                                 )[:MAX_CANDIDATES // 2]
    options = []
    caps = [g["limits"]["payroll_max"]] + (
        [league_rules.rules(d.world)["salary_cap"]] if league_rules.applies(d.db, d.world, d.fed.id) else [])
    caps = [c for c in caps if c is not None]
    # Under a cap, a roster still to be filled has to share what's left.
    share = (min(caps) - payroll) / (g["limits"]["roster_min"] - count) if caps and short else None
    for w in looked:
        salary = asking_price.of(w)
        gives = person_gives(w, work.get(w.id, 50))
        gives["money"] = cost(d, salary) - (clamp(salary / max(share, 1.0) - 1, 0, 1.0) * 0.6 if share is not None else 0)
        gives["quality"] = gives["quality"] + need(w)
        blocked = "on your never-sign list" if w.id in g["avoid"] else _pay_blocks(
            d, salary, payroll, short, opponent(w))
        risk = 0.25 if (w.age or 30) > 37 else 0.1
        options.append(Option(w.id, f"{w.name} at {_money(salary)} a week", gives, risk, "sign",
                              {"wrestler_id": w.id, "salary": salary}, blocked))
    options.append(Option("nothing", "Nobody this week", {"money": 0.15, "tradition": 0.5, "stars": 0.35, "quality": 0.35},
                          0.0, blocked=f"the roster is under your minimum of {g['limits']['roster_min']}"
                          if count < g["limits"]["roster_min"] and any(not o.blocked for o in options) else None))
    return options


def staffing(d: Desk) -> None:
    """Sign free agents when the roster needs them, and once in a while when someone good is about."""
    limits = d.guidance["limits"]
    for number in range(SIGN_A_WEEK_SHORT):
        count, _ = league_rules.standing(d.db, d.fed.id)
        short = count < limits["roster_min"]
        if count >= limits["roster_max"] or (not short and number):
            return
        done = choose(d, "signing", signing_options(d, short=short), weight=2, label=str(number),
                      ask="Who should we sign?")
        if done is None:
            return


def buying(d: Desk) -> None:
    """A promotion with money looks at who a rival has: once a month, or every week while it's short of people."""
    from game_service import contract_renewal_service, inter_federation_service
    count, payroll = league_rules.standing(d.db, d.fed.id)
    short = count < d.guidance["limits"]["roster_min"]
    if count >= d.guidance["limits"]["roster_max"] or (d.fed.budget or 0) < (100_000 if short else 250_000):
        return
    if not short:
        if d.memory.get("looked_at_rivals") == d.today[:7]:
            return
        guidance_service.remember(d.row, looked_at_rivals=d.today[:7])
    market = inter_federation_service.get_talent_market(d.db, d.world, d.fed.id).targets
    ids = [t.wrestler_id for t in market if t.buyout_fee is not None and t.buyout_fee < (d.fed.budget or 0) * (0.35 if short else 0.15)]
    people = d.db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).order_by(
        GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).limit(5).all() if ids else []
    if not people:
        return
    fees = {t.wrestler_id: (t.buyout_fee, t.salary_weekly) for t in market}
    work = ring(d, [w.id for w in people])
    options = []
    for w in people:
        fee, salary = fees[w.id]
        pay = max(contract_renewal_service.market_salary(d.db, w), (salary or 0) * 1.1)
        gives = person_gives(w, work.get(w.id, 50))
        gives["money"] = -clamp((fee + pay * 26) / max(d.fed.budget, 1.0) * 3, 0, 1)
        blocked = "on your never-sign list" if w.id in d.guidance["avoid"] else _pay_blocks(d, pay, payroll, short)
        options.append(Option(w.id, f"{w.name}, for a {_money(fee)} fee", gives, 0.3, "buy_out",
                              {"wrestler_id": w.id, "salary": pay, "kind": "buyout"}, blocked))
    options.append(Option("nothing", "Nobody", {"money": 0.2, "tradition": 0.5, "loyalty": 0.4, "stars": 0.3,
                                                "quality": 0.3}))
    choose(d, "buyout", options, weight=3, ask="Should we buy a rival's wrestler?")


def _worth(d: Desk, w: Optional[GameWrestlerDB]) -> float:
    """What a wrestler is worth to this owner, by their own priorities."""
    if w is None:
        return 0.0
    wanted = 100.0 if w.id in d.guidance["build_around"] else 50.0 if w.id in d.guidance["protect"] else 0.0
    gives = person_gives(w, ring(d, [w.id]).get(w.id, 50))
    return wanted + sum(d.guidance["priorities"][f] * v for f, v in gives.items())


def renewals(d: Desk) -> None:
    g = d.guidance
    talks = d.db.query(ContractRenewalDB).filter(
        ContractRenewalDB.federation_id == d.fed.id, ContractRenewalDB.status.in_(("open", "countered")),
        ContractRenewalDB.deadline <= ledger.after(d.today, RENEW_BEFORE_DAYS), ContractRenewalDB.deadline > d.today,
    ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all()
    # There may not be room for everyone's raise, so the ones worth most to this owner go first.
    talks.sort(key=lambda t: -_worth(d, d.db.get(GameWrestlerDB, t.wrestler_id)))
    count, payroll = league_rules.standing(d.db, d.fed.id)
    for talk in talks:
        w = d.db.get(GameWrestlerDB, talk.wrestler_id)
        if w is None or not w.is_active:
            continue
        work = ring(d, [w.id]).get(w.id, 50)
        ask = talk.counter_salary if talk.status == "countered" and talk.counter_salary else talk.ask_salary
        wanted = w.id in g["protect"] or w.id in g["build_around"]
        raise_ = max(0.0, ask - (talk.current_salary or 0))
        blocked = None if wanted else _pay_blocks(d, raise_, payroll, True)
        keep = person_gives(w, work)
        keep["loyalty"], keep["money"] = 0.35, cost(d, ask)
        short_deal = {**{k: v * 0.75 for k, v in keep.items()}, "money": keep["money"] * 0.7}
        haggle = {**keep, "money": keep["money"] * 0.85, "loyalty": 0.05}
        gone_reason = "you want to keep them" if wanted else \
            f"the roster would drop under your minimum of {g['limits']['roster_min']}" \
            if count <= g["limits"]["roster_min"] and not blocked else None
        options = [
            Option("keep", f"A year at {_money(ask)} a week", keep, 0.1, "renew",
                   {"wrestler_id": w.id, "salary": ask, "weeks": 52}, blocked),
            Option("short", f"Six months at {_money(ask)} a week", short_deal, 0.05, "renew",
                   {"wrestler_id": w.id, "salary": ask, "weeks": 26}, blocked),
            Option("haggle", "Offer 90% of what they ask", haggle, 0.35, "renew",
                   {"wrestler_id": w.id, "share": 0.9, "weeks": 52},
                   blocked or ("they have already come back with a price" if talk.status == "countered"
                               or talk.offers_made else None)),
            Option("flat", f"Offer what they make now, {_money(talk.current_salary or 0)} a week",
                   {**keep, "money": cost(d, talk.current_salary or 0), "loyalty": -0.1}, 0.6, "renew",
                   {"wrestler_id": w.id, "salary": talk.current_salary, "weeks": 52},
                   "they have already turned that down" if talk.offers_made else None),
            Option("let_go", "Let the deal run out",
                   {"money": -cost(d, ask) * 1.1, "loyalty": -0.25, "youth": -0.3 * youth(w.age), "stars": 0.3,
                    "quality": 0.35}, 0.0, "let_go", {"wrestler_id": w.id}, gone_reason),
        ]
        choose(d, "renewal", options, weight=2, subject_id=w.id, label=w.id,
               ask=f"{w.name}'s deal ends {talk.deadline}. What do we do?")


def requests(d: Desk) -> None:
    from game_service import intent_service
    pending = d.db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.world_id == d.world.id, WrestlerIntentDB.federation_id == d.fed.id,
        WrestlerIntentDB.status == "pending").order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.id).all()
    for intent in pending:
        verdict, _score, note = intent_service.evaluate_intent(d.db, intent)
        w = d.db.get(GameWrestlerDB, intent.wrestler_id)
        wanted = w is not None and (w.id in d.guidance["protect"] or w.id in d.guidance["build_around"])
        leans = 0.3 if verdict == "grant" else -0.3
        yes = {"loyalty": 0.35, "quality": leans, "growth": leans / 2}
        blocked = None
        if intent.intent_type == "raise_request":
            yes["money"] = -0.25
        elif intent.intent_type == "release_request" and wanted:
            blocked = "you want to keep them"
        elif intent.intent_type == "release_request" \
                and league_rules.standing(d.db, d.fed.id)[0] <= d.guidance["limits"]["roster_min"]:
            blocked = f"the roster would drop under your minimum of {d.guidance['limits']['roster_min']}"
        elif intent.intent_type == "release_request":
            yes["stars"] = -0.3 * (w.popularity or 0) / 100 if w is not None else 0.0
        choose(d, "request", [
            Option("grant", "Say yes", yes, 0.05, "answer_request",
                   {"request_id": intent.id, "answer": "grant", "note": f"Autopilot: {note}"}, blocked),
            Option("deny", "Say no", {"loyalty": -0.25, "tradition": 0.1, "quality": -leans / 2}, 0.0, "answer_request",
                   {"request_id": intent.id, "answer": "deny", "note": f"Autopilot: {note}"}),
        ], subject_id=intent.wrestler_id, label=intent.id,
            ask=f"{moves.request_words(d.db, intent)}: yes or no?")


def incidents(d: Desk) -> None:
    from game_service import incident_service
    gives = {
        "fine": ({"money": 0.05, "quality": 0.1, "loyalty": -0.05}, 0.05),
        "suspend": ({"prestige": 0.25, "loyalty": -0.1, "stars": -0.25, "tradition": 0.1}, 0.1),
        "talk": ({"loyalty": 0.25}, 0.05), "storyline": ({"stars": 0.3, "growth": 0.25, "quality": 0.05}, 0.3),
    }
    for row in incident_service.open_incidents(d.db, d.fed.id):
        guilty = d.db.get(GameWrestlerDB, row.wrestler_id)
        options = []
        for key in incident_service.allowed(row):
            g, risk = gives[key]
            blocked = "you asked for them to be protected" if key == "suspend" and guilty is not None \
                and guilty.id in d.guidance["protect"] else None
            options.append(Option(key, incident_service.RESPONSE_LABELS[key], g, risk, "handle_incident",
                                  {"incident_id": row.id, "response": key}, blocked))
        choose(d, "incident", options, weight=2, subject_id=row.wrestler_id, label=row.id,
               ask=f"{guilty.name if guilty else 'A wrestler'}: {incident_service.LABELS[row.kind].lower()}. "
                   "How do we handle it?")


def feuds(d: Desk) -> None:
    here = [w for w in roster(d) if not w.is_injured]
    if len(here) < 4:
        return
    live = d.db.query(StorylineDB).filter(
        StorylineDB.federation_id == d.fed.id, StorylineDB.status.in_(("brewing", "active", "climax"))).all()
    if len(live) >= min(4, 1 + len(here) // 6):
        return
    busy = {w for (w,) in d.db.query(StorylineParticipantDB.wrestler_id).filter(
        StorylineParticipantDB.storyline_id.in_([s.id for s in live]))} if live else set()
    pool = [w for w in here if w.id not in busy][:10]
    work = ring(d, [w.id for w in pool])
    mixed = divisions.intergender(d.world)
    lead = set(d.guidance["build_around"])
    pairs = []
    for i, a in enumerate(pool):
        for b in pool[i + 1:]:
            if not divisions.can_face(a, b, mixed):
                continue
            gives = {k: (person_gives(a, work.get(a.id, 50))[k] + person_gives(b, work.get(b.id, 50))[k]) / 2
                     for k in ("stars", "quality", "youth", "growth")}
            if {a.alignment, b.alignment} == {"face", "heel"}:
                gives["quality"] += 0.25
            if lead & {a.id, b.id}:
                gives["stars"] += 0.4
            pairs.append((sum(gives.values()), a, b, gives))
    pairs.sort(key=lambda p: (-p[0], p[1].id, p[2].id))
    options = [Option(f"{a.id}:{b.id}", f"{a.name} against {b.name}", gives, 0.1, "start_feud",
                      {"wrestler_id": a.id, "rival_id": b.id}) for _t, a, b, gives in pairs[:6]]
    if options:
        choose(d, "feud", options, weight=2, ask="Who should feud next?")


def pushes(d: Desk) -> None:
    """Once a month: who is worth more than the spot they have?"""
    from game_service import creative_plan_service as creative
    vision = creative.get_vision(d.db, d.fed.id)
    if vision is None:
        return
    placed = {w: t for t, ids in (vision.push_tiers or {}).items() for w in ids or []}
    order = [t for t in creative.PUSH_TIERS]
    here = {w.id: w for w in roster(d)}
    work = ring(d, list(here))
    lead = set(d.guidance["build_around"])
    options = [Option("nothing", "Leave everyone where they are", {"tradition": 0.5, "loyalty": 0.3})]
    for wid, w in here.items():
        tier = placed.get(wid)
        if tier not in order or w.is_injured:
            continue
        at = order.index(tier)
        hot = creative.drift(tier, w.popularity or 0) == "hot"
        cold = creative.drift(tier, w.popularity or 0) == "cold"
        if at > 0 and (hot or wid in lead or (youth(w.age) > 0.3 and work.get(wid, 50) > 55)):
            gives = {"youth": max(0.0, youth(w.age)) * 0.8, "stars": 0.2 + (0.3 if hot else 0) + (0.6 if wid in lead else 0),
                     "quality": (work.get(wid, 50) - 50) / 60, "loyalty": -0.1}
            up = order[at - 1]
            options.append(Option(f"up:{wid}", f"Move {w.name} up", gives, 0.15, "push", {"wrestler_id": wid, "tier": up}))
        elif cold and at + 1 < len(order) and wid not in lead and wid not in d.guidance["protect"]:
            options.append(Option(f"down:{wid}", f"Move {w.name} down", {"quality": 0.35, "loyalty": -0.3, "stars": 0.1},
                                  0.1, "push", {"wrestler_id": wid, "tier": order[at + 1]}))
    choose(d, "push", options[:9], weight=2, ask="Who should be pushed?")


def business(d: Desk) -> None:
    """TV and sponsors every week; prices, production and medical care each quarter."""
    from game_service import business_office
    office = business_office.get_or_create(d.db, d.fed)
    contract, talks = office.tv_contract, office.tv_talks or {}
    tick = d.world.current_tick or 0
    if (not contract or tick >= contract["until_tick"] - 21) and not (
            talks.get("status") == "walked" and tick < talks.get("cooldown_until", 0)):
        choose(d, "business", [
            Option("take", "Take the first TV offer", {"money": 0.45, "growth": 0.4}, 0.0, "tv_talks", {"ask": 1.0}),
            Option("ask", "Ask the network for a little more", {"money": 0.55, "growth": 0.4}, 0.1, "tv_talks",
                   {"ask": 1.08}),
            Option("hard", "Ask the network for a lot more", {"money": 0.75, "growth": 0.4, "prestige": 0.1}, 0.55,
                   "tv_talks", {"ask": 1.3}),
        ], weight=3, label="tv", ask="How do we play the TV talks?")
    rating = ledger._recent_rating(d.db, d.fed.id)
    for s in [s for s in office.sponsors or [] if s.get("status") == "offered"]:
        gives, risk = {"money": 0.15 + clamp(s["weekly"] * 26 / max(d.fed.budget or 0, 40_000), 0, 0.6)}, 0.0
        if s["kind"] == "family":
            gives["quality"] = -0.2
        elif s["kind"] == "ratings":
            risk = 0.35 if rating is None or rating < (s.get("min_rating") or 0) else 0.05
        choose(d, "business", [
            Option("accept", f"Take {s['name']} on", gives, risk, "answer_sponsor", {"sponsor_id": s["id"], "answer": "accept"}),
            Option("decline", f"Turn {s['name']} down", {"quality": 0.05, "tradition": 0.05}, 0.0, "answer_sponsor",
                   {"sponsor_id": s["id"], "answer": "decline"}),
        ], label=s["id"], ask=f"{s['name']} wants to sponsor us. {s['condition']}")

    quarter = f"{d.today[:4]}-{(int(d.today[5:7]) - 1) // 3}"
    if d.memory.get("levers") == quarter:
        return
    guidance_service.remember(d.row, levers=quarter)
    shows = d.db.query(ShowDB).filter(ShowDB.federation_id == d.fed.id, ShowDB.is_completed.is_(True)).order_by(
        ShowDB.game_date.desc(), ShowDB.id).limit(6).all()
    fills = [(s.attendance or 0) / s.capacity for s in shows if s.capacity]
    fill = sum(fills) / len(fills) if fills else 0.5
    now = office.ticket_level
    tickets = {"cheap": ({"growth": 0.45, "loyalty": 0.1, "money": 0.1 if fill < 0.45 else -0.35}, 0.0),
               "standard": ({"tradition": 0.2, "money": 0.1}, 0.0),
               "premium": ({"money": 0.55 if fill > 0.8 else 0.05, "growth": -0.3, "prestige": 0.1}, 0.15)}
    choose(d, "business", [Option("nothing" if k == now else k, f"{k.capitalize()} tickets", g, r, "set_prices", {"tickets": k})
                           for k, (g, r) in tickets.items()], weight=2, label="tickets", ask="What should tickets cost?")
    now = office.production_level
    quarter_cost = {k: v["weekly"] for k, v in business_office.PRODUCTION_LEVELS.items()}
    production = {k: {"money": -clamp(quarter_cost[k] * 26 / max(d.fed.budget or 0, 60_000)),
                      "quality": {"lean": -0.35, "standard": 0.0, "lavish": 0.45}[k],
                      "prestige": {"lean": -0.1, "standard": 0.0, "lavish": 0.15}[k]} for k in quarter_cost}
    choose(d, "business", [Option("nothing" if k == now else k, f"{k.capitalize()} production", g, 0.0, "set_prices",
                                  {"production": k}) for k, g in production.items()], weight=2, label="production",
           ask="How should the shows look?")
    from game_service import medical_service
    now = medical_service.level_of(office)
    care = {"none": 0.0, "basic": 0.15, "good": 0.3, "elite": 0.42}
    choose(d, "business", [
        Option("nothing" if k == now else k, f"{k.capitalize() if k != 'none' else 'No'} medical staff",
               {"loyalty": care[k], "quality": care[k] / 2,
                "money": cost(d, medical_service.LEVELS[k]["weekly"])}, 0.0, "set_prices", {"medical": k})
        for k in care], label="medical", ask="How good should the medical staff be?")


def school(d: Desk) -> None:
    from game_service import school_service
    found = moves.school_of(d)
    budget, floor = d.fed.budget or 0, d.guidance["limits"]["cash_floor"]
    if found is None:
        price = school_service.LEVELS[1]["cost"]
        if d.today[8:10] > "07" or budget < price + floor:
            return
        choose(d, "school", [
            Option("open", "Open a school", {"youth": 0.8, "growth": 0.15, "tradition": 0.15,
                                             "money": -clamp((price + 1500 * 26) / budget * 1.5, 0, 1)}, 0.15, "open_school"),
            Option("nothing", "Not yet", {"money": 0.15, "stars": 0.1}),
        ], weight=3, ask="Should we open a wrestling school?")
        return
    count, payroll = league_rules.standing(d.db, d.fed.id)
    for t in moves.trainees(d, "enrolled"):
        w = d.db.get(GameWrestlerDB, t.wrestler_id)
        if not school_service.is_ready(t, w.stats):
            continue
        full = f"the roster is at your most, {d.guidance['limits']['roster_max']}" \
            if count >= d.guidance["limits"]["roster_max"] else None
        if choose(d, "school", [
            Option("call_up", f"Call {w.name} up", {"youth": 0.7, "quality": 0.15, "money": 0.05}, 0.1, "call_up",
                   {"trainee_id": t.id, "wrestler_id": w.id}, full),
            Option("nothing", "Keep them training", {"quality": 0.2, "youth": 0.2}),
        ], weight=2, subject_id=w.id, label=t.id, ask=f"{w.name} is ready. Call them up?"):
            count += 1
    scouted = moves.trainees(d, "scouted")
    room = school_service.LEVELS[found.level]["slots"] - len(moves.trainees(d, "enrolled"))
    if scouted and room > 0:
        options = []
        for t in scouted[:5]:
            w = d.db.get(GameWrestlerDB, t.wrestler_id)
            hope = (t.report_low + t.report_high) / 200
            options.append(Option(t.id, f"{w.name}, {t.report_low} to {t.report_high}", {"youth": hope, "quality": hope / 3},
                                  (t.report_high - t.report_low) / 100, "enroll", {"trainee_id": t.id}))
        options.append(Option("nothing", "None of them", {"money": 0.1, "youth": 0.3}))
        choose(d, "school", options, label="enroll", ask="Which prospect gets a place in the school?")
    elif room > 0 and d.today[8:10] <= "14" and budget > floor + 10_000:
        depth = "full" if budget > 150_000 else "quick"
        lean = {"northeast": "quality", "south": "tradition", "west": "stars", "midwest": "money", "mexico": "stars",
                "japan": "quality", "uk": "quality"}
        choose(d, "school", [Option(r, f"Scout {info['label']}", {"youth": info["ceiling"][1] / 100, lean[r]: 0.3}, 0.0,
                                    "scout", {"region": r, "depth": depth})
                             for r, info in sorted(school_service.REGIONS.items())], label="scout",
               ask="Where should we scout?")
    if found.coach_id is None:
        coaches = school_service.coach_candidates(d.db, d.world, d.fed.id)
        coaches.sort(key=lambda w: (-(w.stats.psychology or 0), w.id))
        if coaches:
            moves.run(d, "set_coach", {"wrestler_id": coaches[0].id}) if _free_to_coach(d, coaches[0].id) else None
    if found.level < max(school_service.LEVELS) and d.today[5:] <= "01-07":
        price = school_service.LEVELS[found.level + 1]["cost"]
        choose(d, "school", [
            Option("upgrade", "Upgrade the school", {"youth": 0.6, "prestige": 0.1,
                                                     "money": -clamp(price * 3 / max(budget, 1), 0, 1)}, 0.1, "upgrade_school",
                   blocked=None if budget > price + floor else "there isn't the money"),
            Option("nothing", "Keep it as it is", {"money": 0.1, "tradition": 0.2}),
        ], weight=2, label="upgrade", ask="Should we upgrade the school?")


def _free_to_coach(d: Desk, wrestler_id: str) -> bool:
    from models.game_models import SchoolDB
    return d.db.query(SchoolDB.id).filter(SchoolDB.world_id == d.world.id, SchoolDB.coach_id == wrestler_id).first() is None


def deals(d: Desk) -> None:
    rows = d.db.query(PromoterDealDB).filter(
        PromoterDealDB.world_id == d.world.id, PromoterDealDB.partner_federation_id == d.fed.id,
        PromoterDealDB.status == "proposed").order_by(PromoterDealDB.respond_by, PromoterDealDB.id).all()
    for row in rows:
        terms = row.terms or {}
        ids = list(terms.get("get_wrestler_ids") or []) + list(terms.get("give_wrestler_ids") or [])
        ids += [terms["wrestler_id"]] if terms.get("wrestler_id") else []
        people = {w.id: w for w in d.db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids))} if ids else {}
        star = {i: (w.popularity or 0) / 100 for i, w in people.items()}
        budget = max(d.fed.budget or 0, 40_000.0)
        losing: List[str] = []
        if row.kind == "trade":
            losing = terms.get("get_wrestler_ids") or []
            swap = sum(star.get(i, 0) for i in terms.get("give_wrestler_ids") or []) - sum(star.get(i, 0) for i in losing)
            gives = {"stars": clamp(swap), "money": clamp((terms.get("cash") or 0) / budget), "tradition": -0.1,
                     "youth": clamp(sum(youth(people[i].age) for i in terms.get("give_wrestler_ids") or [] if i in people)
                                    - sum(youth(people[i].age) for i in losing if i in people)) * 0.5}
        elif row.kind == "loan":
            lending = terms.get("lender_federation_id") == d.fed.id
            losing = [terms.get("wrestler_id")] if lending else []
            side = 1 if lending else -1
            gives = {"stars": -side * star.get(terms.get("wrestler_id"), 0) * 0.5,
                     "money": side * clamp(((terms.get("fee") or 0) + (terms.get("salary_weekly") or 0)
                                            * (terms.get("weeks") or 1)) / budget)}
        else:
            gives = {"growth": 0.5, "stars": 0.3, "money": (terms.get("guest_share", 50) - 40) / 100, "tradition": -0.1}
        blocked = "it would take someone you protect" if set(losing) & set(d.guidance["protect"] + d.guidance["build_around"]) \
            else None
        choose(d, "deal", [
            Option("accept", "Say yes", gives, 0.15, "answer_deal", {"deal_id": row.id, "answer": "accept"}, blocked),
            Option("decline", "Say no", {"tradition": 0.1, "money": 0.05}, 0.0, "answer_deal",
                   {"deal_id": row.id, "answer": "decline"}),
        ], weight=3, label=row.id, ask=f"Another promoter offers {'a ' + row.kind if row.kind != 'supershow' else 'a joint supershow'}")


# -- shows and cards ---------------------------------------------------------

def show_day(fed: GameFederationDB) -> int:
    """The promotion's night of the week, worked out the way AI promotions' is."""
    return zlib.crc32(stable_key(fed.id).encode()) % 7


def schedule_week(d: Desk) -> None:
    """Put this week's TV on the calendar, unless the owner already has something on."""
    from game_service import brand_service, commission_service, pact_service, show_service
    from game_service.world_service import VENUES
    from game_service.ppv_calendar_service import get_next_ppv
    if brand_service.brands(d.db, d.fed.id):
        nights = [(ledger.after(d.today, n), b) for n in range(7)
                  for b in brand_service.brand_for_today(d.db, d.fed.id, ledger.after(d.today, n))]
    else:
        nights = [(ledger.after(d.today, (show_day(d.fed) - date.fromisoformat(d.today).weekday()) % 7), None)]
    fit = [divisions.gender_of(w) for w in roster(d) if not w.is_injured]
    if len(fit) < 2 or (not divisions.intergender(d.world) and max(fit.count(g) for g in set(fit)) < 2):
        return  # nobody to put against anybody
    for night, brand in nights:
        if pact_service.is_dark(d.db, d.fed.id, night):
            continue  # a lost bet: no TV that week
        near = [ledger.after(night, n) for n in range(-3, 4)] if brand is None else [night]
        clash = d.db.query(ShowDB.id).filter(
            ShowDB.federation_id == d.fed.id, ShowDB.game_date.in_(near), ShowDB.is_canceled.is_(False),
            ShowDB.is_completed.is_(False), ShowDB.show_type != "house_show").first()
        if clash or d.db.query(PPVEventDB.id).filter(PPVEventDB.federation_id == d.fed.id,
                                                     PPVEventDB.scheduled_date == night).first():
            continue
        region = commission_service.licensed_region(
            d.db, d.fed, d.fed.home_region if d.fed.home_region in VENUES else "Northeast", d.today)
        fill = _fill(d.fed)
        options, budget = [], max(d.fed.budget or 0, 30_000.0)
        for tier, (capacity, rent, net) in show_nets(d.fed).items():
            options.append(Option(tier, f"A {tier} for {capacity:,}", {
                "money": clamp(net / budget), "growth": min(1.0, capacity * fill / 12_000) * 0.6,
                "prestige": {"club": -0.05, "arena": 0.1, "stadium": 0.25}[tier]},
                {"club": 0.0, "arena": 0.1, "stadium": 0.45}[tier] * (1.3 - fill),
                params={"capacity": capacity},
                blocked="there isn't the money" if rent > (d.fed.budget or 0) and tier != "club" else None))
        tier = pick(d, "venue", options, night).chosen
        capacity = tier.params["capacity"] if tier else 1200
        nxt = get_next_ppv(d.db, d.fed.id, night)
        name = brand.show_name if brand is not None else f"{d.fed.short_name or d.fed.name} Weekly"
        if nxt is not None and nxt.scheduled_date <= ledger.after(night, 7):
            name = f"{name}: Last stop before {nxt.name}"
        venue = VENUES[region][tier.key][zlib.crc32(night.encode()) % len(VENUES[region][tier.key])] if tier else None
        show_service.create_show(d.db, d.world.id, d.fed.id, name[:100], "weekly", venue=venue, capacity=capacity,
                                 game_date=night, region=region, brand_id=brand.id if brand is not None else None)


def cards(d: Desk) -> int:
    """Book every empty card that runs today or tomorrow. Returns how many were booked."""
    from game_service import card_draft_service, league_clock, show_service
    for ppv in d.db.query(PPVEventDB).filter(
            PPVEventDB.federation_id == d.fed.id, PPVEventDB.scheduled_date == d.today, PPVEventDB.show_id.is_(None),
            PPVEventDB.is_completed.is_(False)).order_by(PPVEventDB.created_at, PPVEventDB.id).all():
        show_service.create_ppv_show(d.db, d.fed, ppv)
        ppv.is_completed = True
    shows = d.db.query(ShowDB).filter(
        ShowDB.federation_id == d.fed.id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= d.today, ShowDB.game_date <= ledger.after(d.today, CARD_DAYS_AHEAD),
    ).order_by(ShowDB.game_date, ShowDB.id).all()
    booked = 0
    for show in shows:
        if d.db.query(ShowSegmentDB.id).filter(ShowSegmentDB.show_id == show.id).first():
            continue
        try:
            draft = card_draft_service.draft(d.db, show)
            segments = [league_clock._bookable(s) for s in draft["segments"]]
            segments, notes = follow_wishes(d, show, segments)
            if not segments:
                continue
            with d.db.begin_nested():
                card_draft_service.book(d.db, show, segments)
        except card_draft_service.DraftError as exc:
            logger.info("Autopilot could not book %s: %s", show.id, exc)
            continue
        booked += 1
        main = segments[-1]
        names = guidance_service.names(d.db, main.get("participant_ids") or [main.get("wrestler_id")])
        line = f"Booked {show.name} ({show.game_date}): {len(segments)} segments, " \
               f"{' vs '.join(names.values()) or 'no one'} on last."
        ledger.record(d.db, d.world, d.fed, kind="card", headline=line, reason=" ".join(notes) or None,
                      weight=2 if show.show_type == "ppv" else 1)
    return booked


def follow_wishes(d: Desk, show: ShowDB, segments: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The owner's wishes on a drafted card: planned title changes, and who shouldn't lose."""
    notes: List[str] = []
    wishes = dict(d.memory.get("title_plans") or {})
    if show.show_type == "ppv" and wishes:
        fit = {w.id: w for w in roster(d) if not w.is_injured}
        mixed = divisions.intergender(d.world)
        for title_id, winner_id in list(wishes.items()):
            title = d.db.get(ChampionshipDB, title_id)
            winner = fit.get(winner_id)
            if title is None or not title.is_active or title.current_holder_id == winner_id:
                wishes.pop(title_id)
                continue
            rivals = [fit.get(title.current_holder_id)] if title.current_holder_id else \
                [w for w in fit.values() if w.id != winner_id]
            rival = next((r for r in rivals if r is not None and winner is not None
                          and divisions.can_face(winner, r, mixed) and divisions.fits_title(r, title)), None)
            if winner is None or rival is None:
                continue
            pair = {winner_id, rival.id}
            segments = [s for s in segments if not pair & set(s.get("participant_ids") or [s.get("wrestler_id")])]
            segments.append({"kind": "match", "participant_ids": [rival.id, winner_id], "match_type": "singles",
                             "stipulation": None, "is_title_match": True, "championship_id": title_id,
                             "planned_winner_id": winner_id, "planned_finish": "pinfall", "request_id": None})
            wishes.pop(title_id)
            notes.append(f"{winner.name} takes the {title.name}, as planned.")
        guidance_service.remember(d.row, title_plans=wishes or None)
    safe, lead = set(d.guidance["protect"]) | set(d.guidance["build_around"]), set(d.guidance["build_around"])
    for s in segments:
        pair = s.get("participant_ids") or []
        if s["kind"] != "match" or len(pair) != 2 or s.get("planned_winner_id") not in pair or not safe & set(pair):
            continue
        winner_id = s["planned_winner_id"]
        loser_id = next(i for i in pair if i != winner_id)
        better = loser_id in safe and winner_id not in safe or loser_id in lead and winner_id not in lead
        if better and not any("as planned" in n and guidance_service.names(d.db, [winner_id]).get(winner_id, "") in n
                              for n in notes):
            s["planned_winner_id"] = loser_id
            notes.append(f"{guidance_service.names(d.db, [loser_id])[loser_id]} wins, as you asked for them to be protected.")
    return segments, notes


# -- the day -----------------------------------------------------------------

DAILY: Tuple[Callable[[Desk], Any], ...] = (settle_waiting, renewals, requests, incidents, deals)
WEEKLY: Tuple[Callable[[Desk], Any], ...] = (season_plan, business, staffing, buying, school, feuds)


def run_office(d: Desk, *, plan_ppvs: Optional[Callable[[GameFederationDB, str], None]] = None) -> None:
    """One day at the desk."""
    year, week, _ = date.fromisoformat(d.today).isocalendar()
    office_day = d.memory.get("office_week") != f"{year}-{week}"
    steps: List[Callable[[Desk], Any]] = list(DAILY)
    if office_day:
        guidance_service.remember(d.row, office_week=f"{year}-{week}")
        steps += WEEKLY
        if d.memory.get("office_month") != d.today[:7]:
            guidance_service.remember(d.row, office_month=d.today[:7])
            steps.append(pushes)
        steps.append(schedule_week)
        if plan_ppvs is not None:
            steps.append(lambda desk: plan_ppvs(desk.fed, desk.today))
        steps.append(lambda desk: ledger.settle_outcomes(desk.db, desk.world, desk.fed))
    steps.append(cards)
    for step in steps:
        # One broken step shouldn't cost the franchise its day.
        try:
            with d.db.begin_nested():
                step(d)
        except Exception:
            logger.exception("Autopilot step %s failed for %s", getattr(step, "__name__", "step"), d.fed.id)


def run_day(db: Session, world: WorldDB, log_event: Callable,
            plan_ppvs: Optional[Callable[[GameFederationDB, str], None]] = None,
            tell: Optional[Callable[[str, str], None]] = None) -> int:
    """Run every covered franchise's day. Returns how many ran."""
    from game_service import creative_plan_service, llm_policy
    found = covered(db, world)
    for row, fed in found:
        player = db.query(PlayerDB).filter(
            PlayerDB.world_id == world.id, PlayerDB.federation_id == fed.id, PlayerDB.is_active.is_(True)).first()
        d = Desk(db, world, fed, row, log_event, player)
        with llm_policy.offline(), creative_plan_service._isolated_random():
            run_office(d, plan_ppvs=plan_ppvs)
            db.flush()
        if tell is not None:
            for decision in ledger.recent(db, fed.id, min_weight=2, since_tick=(world.current_tick or 0) - 1):
                if decision.status in ("done", "waiting"):
                    tell(fed.id, f"[{'YOUR CALL' if decision.status == 'waiting' else 'AUTOPILOT'}] {decision.headline}")
    return len(found)


__all__ = ["answer", "choose", "cover", "covered", "covers", "run_day", "run_office"]
