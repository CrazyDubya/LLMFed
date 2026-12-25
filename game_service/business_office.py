"""The business office: the money levers a promoter can pull.

Four things live here, all on one ``FederationBusinessDB`` row per promotion:

* Ticket prices (cheap, standard, premium): cheaper seats fill more of the
  building, dearer seats bring more per head.
* Production (lean, standard, lavish): a weekly cost against a small lift or
  dip in how every show is rated.
* TV talks with an invented network: it makes an offer from the promotion's
  prestige, momentum and recent ratings, the promoter accepts, counters (twice
  at most) or walks. A signed deal pays every Sunday for a year and has a
  ratings clause: three weekly shows under the floor and the network cuts
  the fee by a fifth.
* Sponsors, two at most, each with a condition. A family sponsor leaves after
  a hardcore match; a ratings sponsor leaves after two weeks under its floor.

Standard tickets and standard production change nothing, so a promotion that
never opens the office plays exactly as before. Nothing here spends the AI
budget unless the world allows the ``business_exec`` feature, and then only
for the network executive's one line when talks open.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import llm_policy
from models.federation_models import FederationBusinessDB
from models.game_models import GameFederationDB, ShowDB, WorldDB
from models.ids import stable_key

FEATURE = "business_exec"

TICKET_LEVELS: Dict[str, Dict[str, float]] = {
    "cheap": {"price": 0.75, "fill": 0.10},
    "standard": {"price": 1.0, "fill": 0.0},
    "premium": {"price": 1.3, "fill": -0.10},
}
# Weekly cost against the standard operating costs already paid, and the
# lift (in stars) on every show the promotion runs.
PRODUCTION_LEVELS: Dict[str, Dict[str, float]] = {
    "lean": {"weekly": -4000.0, "rating": -0.2},
    "standard": {"weekly": 0.0, "rating": 0.0},
    "lavish": {"weekly": 9000.0, "rating": 0.2},
}

NETWORKS = (
    "Channel Nine Sports", "Blacktop TV", "Ironline Network", "WaveSport", "The Midnight Channel",
    "Crossbar Broadcasting", "Summit Sports Network", "Velvet Rope TV",
)
CONTRACT_DAYS = 364
MAX_COUNTERS = 2
STRIKES_TO_CUT = 3
CUT_SHARE = 0.2
TALKS_COOLDOWN_DAYS = 28

MAX_SPONSORS = 2
SPONSORS: Tuple[Dict[str, Any], ...] = (
    {"name": "Sunny Valley Cereal", "kind": "family", "rate": 1.4,
     "condition": "No hardcore matches: no cage, Hell in a Cell, tables, ladder, street fight or No DQ."},
    {"name": "Kidsville Toys", "kind": "family", "rate": 1.3,
     "condition": "No hardcore matches: no cage, Hell in a Cell, tables, ladder, street fight or No DQ."},
    {"name": "Voltage Energy Drink", "kind": "ratings", "rate": 1.2, "min_rating": 3.0,
     "condition": "Your weekly shows average 3.0 stars or better."},
    {"name": "Apex Auto Group", "kind": "ratings", "rate": 1.1, "min_rating": 2.5,
     "condition": "Your weekly shows average 2.5 stars or better."},
    {"name": "Hometown Hardware", "kind": "local", "rate": 0.7,
     "condition": "None. Smaller money, no strings."},
    {"name": "Big Rig Logistics", "kind": "local", "rate": 0.8,
     "condition": "None. Smaller money, no strings."},
)
HARDCORE_MATCH_TYPES = {"cage", "hell_in_a_cell", "tables", "ladder", "i_quit", "last_man_standing"}
HARDCORE_WORDS = ("no dq", "no disqualification", "street fight", "street_fight", "hardcore", "falls count anywhere")
RATING_MISSES_TO_LEAVE = 2


# ---------------------------------------------------------------------------
# The row
# ---------------------------------------------------------------------------

def row(db: Session, federation_id: str) -> Optional[FederationBusinessDB]:
    return db.query(FederationBusinessDB).filter(FederationBusinessDB.federation_id == federation_id).first()


def get_or_create(db: Session, fed: GameFederationDB) -> FederationBusinessDB:
    office = row(db, fed.id)
    if office is None:
        office = FederationBusinessDB(federation_id=fed.id, world_id=fed.world_id, ticket_level="standard",
                                      production_level="standard", sponsors=[])
        db.add(office)
        db.flush()
    return office


def ticket_levers(db: Session, federation_id: Optional[str]) -> Dict[str, float]:
    office = row(db, federation_id) if federation_id else None
    return TICKET_LEVELS.get(office.ticket_level if office else "standard", TICKET_LEVELS["standard"])


def production_lift(db: Session, federation_id: Optional[str]) -> float:
    office = row(db, federation_id) if federation_id else None
    return PRODUCTION_LEVELS.get(office.production_level if office else "standard",
                                 PRODUCTION_LEVELS["standard"])["rating"]


def set_levers(db: Session, fed: GameFederationDB, ticket_level: Optional[str],
               production_level: Optional[str], medical_level: Optional[str] = None) -> FederationBusinessDB:
    from game_service import medical_service
    if ticket_level is not None and ticket_level not in TICKET_LEVELS:
        raise ValueError(f"Ticket prices are {', '.join(TICKET_LEVELS)}.")
    if production_level is not None and production_level not in PRODUCTION_LEVELS:
        raise ValueError(f"Production is {', '.join(PRODUCTION_LEVELS)}.")
    if medical_level is not None and medical_level not in medical_service.LEVELS:
        raise ValueError(f"Medical staff is {', '.join(medical_service.LEVELS)}.")
    office = get_or_create(db, fed)
    if ticket_level is not None:
        office.ticket_level = ticket_level
    if production_level is not None:
        office.production_level = production_level
    if medical_level is not None:
        office.medical_level = medical_level
    return office


def _rng(*parts: Any) -> random.Random:
    """A private dice roll, so the business office never shifts the world's own random stream."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _recent_weekly_shows(db: Session, fed_id: str, limit: int = 4) -> List[ShowDB]:
    return (db.query(ShowDB)
            .filter(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.show_type == "weekly")
            .order_by(ShowDB.game_date.desc(), ShowDB.id.desc()).limit(limit).all())


def _avg(values: List[float]) -> Optional[float]:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None


# ---------------------------------------------------------------------------
# TV talks
# ---------------------------------------------------------------------------

def market_value(db: Session, fed: GameFederationDB) -> float:
    """What a network thinks the promotion's weekly TV slot is worth."""
    shows = _recent_weekly_shows(db, fed.id)
    tv = _avg([s.tv_rating for s in shows])
    value = 2000 + (fed.prestige or 50) * 250 + ((fed.momentum or 50) - 50) * 150 + (tv if tv is not None else 1.5) * 3000
    return max(5000.0, round(value, -2))


def _exec_line(fed: GameFederationDB, network: str, offer: float) -> Tuple[str, bool]:
    fallback = (f"\"We like what {fed.name} is doing. ${offer:,.0f} a week for a year, "
                f"and we need the ratings to hold up. That's a fair number.\"")
    if not llm_policy.allowed(FEATURE):
        return fallback, False
    from game_service.character_agent import _llm_call
    system = ("You are a TV network executive negotiating to air a pro wrestling show. Speak in one or two short "
              "sentences, in quotes, confident and businesslike. Never change the number you are given.")
    user = (f"Network: {network}. Promotion: {fed.name}, prestige {fed.prestige}/100, momentum {fed.momentum}/100. "
            f"Open with an offer of ${offer:,.0f} a week for one year, with a ratings clause.")
    reply = _llm_call(system, user, fallback, temperature=0.8, max_tokens=90, feature=FEATURE)
    reply = (reply or "").strip() or fallback
    return reply, reply != fallback


def open_talks(db: Session, world: WorldDB, fed: GameFederationDB) -> FederationBusinessDB:
    office = get_or_create(db, fed)
    if office.tv_talks and office.tv_talks.get("status") == "open":
        raise ValueError("Talks with a network are already open.")
    contract = office.tv_contract
    if contract and world.current_tick < contract["until_tick"] - 28:
        raise ValueError("Your TV deal still has more than four weeks to run.")
    closed = office.tv_talks or {}
    if closed.get("status") == "walked" and world.current_tick < closed.get("cooldown_until", 0):
        raise ValueError("The networks need a few weeks before they'll talk again.")
    value = market_value(db, fed)
    dice = _rng(stable_key(fed.id), world.current_tick, "network")
    network = dice.choice(NETWORKS)
    offer = round(value * dice.uniform(0.8, 0.9), -2)
    ceiling = round(value * dice.uniform(1.1, 1.2), -2)
    line, from_ai = _exec_line(fed, network, offer)
    office.tv_talks = {
        "status": "open", "network": network, "offer": offer, "ceiling": ceiling, "value": value,
        "round": 0, "exec_line": line, "exec_line_ai": from_ai, "opened_tick": world.current_tick,
        "history": [f"{network} offered ${offer:,.0f} a week."],
    }
    return office


def _talks(office: FederationBusinessDB) -> Dict[str, Any]:
    talks = office.tv_talks
    if not talks or talks.get("status") != "open":
        raise ValueError("No TV talks are open. Open talks with a network first.")
    return dict(talks)


def counter(db: Session, world: WorldDB, fed: GameFederationDB, ask: float) -> FederationBusinessDB:
    office = get_or_create(db, fed)
    talks = _talks(office)
    if ask <= talks["offer"]:
        raise ValueError("Ask for more than the offer on the table, or accept it.")
    history = list(talks["history"]) + [f"You asked for ${ask:,.0f}."]
    if ask <= talks["value"]:
        talks.update(offer=round(ask, -2), history=history + [f"{talks['network']} agreed to ${ask:,.0f}."])
        office.tv_talks = talks
        return _sign(db, office, world, fed)
    if talks["round"] >= MAX_COUNTERS or ask > talks["ceiling"] * 1.25:
        history.append(f"{talks['network']} walked away from the table.")
        talks.update(status="walked", history=history, cooldown_until=world.current_tick + TALKS_COOLDOWN_DAYS)
        office.tv_talks = talks
        return office
    meet = round(min(talks["ceiling"], (talks["offer"] + ask) / 2), -2)
    talks.update(offer=max(meet, talks["offer"]), round=talks["round"] + 1,
                 history=history + [f"{talks['network']} came back with ${max(meet, talks['offer']):,.0f}."])
    office.tv_talks = talks
    return office


def accept(db: Session, world: WorldDB, fed: GameFederationDB) -> FederationBusinessDB:
    office = get_or_create(db, fed)
    talks = _talks(office)
    talks["history"] = list(talks["history"]) + ["You accepted."]
    office.tv_talks = talks
    return _sign(db, office, world, fed)


def walk(db: Session, world: WorldDB, fed: GameFederationDB) -> FederationBusinessDB:
    office = get_or_create(db, fed)
    talks = _talks(office)
    talks.update(status="walked", cooldown_until=world.current_tick + TALKS_COOLDOWN_DAYS,
                 history=list(talks["history"]) + ["You walked away."])
    office.tv_talks = talks
    return office


def _sign(db: Session, office: FederationBusinessDB, world: WorldDB, fed: GameFederationDB) -> FederationBusinessDB:
    talks = dict(office.tv_talks)
    # The floor sits a fifth under the ratings the promotion has been drawing lately.
    recent = _avg([s.tv_rating for s in _recent_weekly_shows(db, fed.id)])
    expected = recent if recent is not None else (fed.prestige or 50) / 35.0
    office.tv_contract = {
        "network": talks["network"], "weekly_fee": talks["offer"], "signed_tick": world.current_tick,
        "until_tick": world.current_tick + CONTRACT_DAYS, "min_rating": round(max(0.5, expected * 0.8), 1),
        "strikes": 0, "checked_show_ids": [s.id for s in _recent_weekly_shows(db, fed.id, limit=7)],
    }
    talks["status"] = "signed"
    office.tv_talks = talks
    fed.tv_deal_value = talks["offer"]
    return office


def has_contract(db: Session, federation_id: str) -> bool:
    office = row(db, federation_id)
    return bool(office and office.tv_contract)


# ---------------------------------------------------------------------------
# Sponsors
# ---------------------------------------------------------------------------

def _sponsor_weekly(fed: GameFederationDB, rate: float) -> float:
    return round((1500 + (fed.prestige or 50) * 60) * rate, -2)


def _signed(office: FederationBusinessDB) -> List[Dict[str, Any]]:
    return [s for s in (office.sponsors or []) if s.get("status") == "signed"]


def offer_sponsor(db: Session, world: WorldDB, fed: GameFederationDB) -> Optional[Dict[str, Any]]:
    """Put one new sponsor offer on the table, if there's room and none is waiting."""
    office = get_or_create(db, fed)
    sponsors = list(office.sponsors or [])
    if len(_signed(office)) >= MAX_SPONSORS or any(s.get("status") == "offered" for s in sponsors):
        return None
    taken = {s["name"] for s in sponsors if s.get("status") in ("signed", "offered")}
    left_recently = {s["name"] for s in sponsors if s.get("status") == "left"}
    choices = [s for s in SPONSORS if s["name"] not in taken and s["name"] not in left_recently]
    if not choices:
        return None
    pick = _rng(stable_key(fed.id), world.current_tick, "sponsor").choice(choices)
    offer = {
        "id": f"sp-{world.current_tick}-{len(sponsors)}", "name": pick["name"], "kind": pick["kind"],
        "condition": pick["condition"], "min_rating": pick.get("min_rating"),
        "weekly": _sponsor_weekly(fed, pick["rate"]), "status": "offered", "offered_tick": world.current_tick,
        "misses": 0, "note": None,
    }
    office.sponsors = sponsors + [offer]
    return offer


def answer_sponsor(db: Session, world: WorldDB, fed: GameFederationDB, sponsor_id: str,
                   action: str) -> FederationBusinessDB:
    office = get_or_create(db, fed)
    sponsors = [dict(s) for s in (office.sponsors or [])]
    found = next((s for s in sponsors if s.get("id") == sponsor_id), None)
    if found is None:
        raise ValueError("That sponsor isn't on your books.")
    if action in ("accept", "decline") and found["status"] != "offered":
        raise ValueError("That sponsor offer isn't open.")
    if action == "end" and found["status"] != "signed":
        raise ValueError("That sponsor isn't signed.")
    if action == "accept":
        if len([s for s in sponsors if s["status"] == "signed"]) >= MAX_SPONSORS:
            raise ValueError(f"You can carry {MAX_SPONSORS} sponsors at most.")
        found.update(status="signed", signed_tick=world.current_tick)
    elif action == "decline":
        found.update(status="declined")
    elif action == "end":
        found.update(status="ended", note="You ended the deal.")
    else:
        raise ValueError("Accept, decline or end.")
    office.sponsors = sponsors
    return office


def _is_hardcore(match) -> bool:
    kind = (getattr(match, "match_type", "") or "").lower()
    if kind in HARDCORE_MATCH_TYPES:
        return True
    stip = (getattr(match, "stipulation", None) or "").lower()
    return any(word in stip for word in HARDCORE_WORDS)


def after_show(db: Session, show: ShowDB, matches: List[Any]) -> List[str]:
    """A family sponsor walks the moment a hardcore match airs. Returns lines for the promoter."""
    office = row(db, show.federation_id) if show.federation_id else None
    if office is None or not any(_is_hardcore(m) for m in matches):
        return []
    lines = []
    sponsors = [dict(s) for s in (office.sponsors or [])]
    for sponsor in sponsors:
        if sponsor.get("status") == "signed" and sponsor.get("kind") == "family":
            sponsor.update(status="left", note=f"Pulled out after a hardcore match at {show.name}.", reported=False)
            lines.append(f"{sponsor['name']} pulled their sponsorship after a hardcore match at {show.name}.")
    if lines:
        office.sponsors = sponsors
    return lines


# ---------------------------------------------------------------------------
# Sunday books
# ---------------------------------------------------------------------------

def _check_contract(db: Session, office: FederationBusinessDB, fed: GameFederationDB,
                    world: WorldDB) -> List[str]:
    contract = dict(office.tv_contract or {})
    if not contract:
        return []
    lines = []
    checked = set(contract.get("checked_show_ids") or [])
    for show in _recent_weekly_shows(db, fed.id, limit=7):
        if show.id in checked or show.tv_rating is None:
            continue
        checked.add(show.id)
        if show.tv_rating < contract["min_rating"]:
            contract["strikes"] = contract.get("strikes", 0) + 1
            lines.append(f"{show.name} drew a {show.tv_rating} rating, under {contract['network']}'s "
                         f"floor of {contract['min_rating']} (strike {contract['strikes']} of {STRIKES_TO_CUT}).")
    contract["checked_show_ids"] = sorted(checked)[-30:]
    if contract.get("strikes", 0) >= STRIKES_TO_CUT:
        cut = round(contract["weekly_fee"] * CUT_SHARE, -2)
        contract["weekly_fee"] = round(contract["weekly_fee"] - cut, -2)
        contract["strikes"] = 0
        fed.tv_deal_value = contract["weekly_fee"]
        lines.append(f"{contract['network']} invoked the ratings clause and cut the fee by ${cut:,.0f} "
                     f"to ${contract['weekly_fee']:,.0f} a week.")
    if world.current_tick >= contract["until_tick"]:
        lines.append(f"Your deal with {contract['network']} ran out. Open talks to get back on TV.")
        office.tv_contract = None
        fed.tv_deal_value = 0.0
        return lines
    office.tv_contract = contract
    return lines


def _check_rating_sponsors(db: Session, office: FederationBusinessDB, fed: GameFederationDB) -> List[str]:
    shows = _recent_weekly_shows(db, fed.id, limit=1)
    week_rating = shows[0].overall_rating if shows else None
    if week_rating is None:
        return []
    lines = []
    sponsors = [dict(s) for s in (office.sponsors or [])]
    for sponsor in sponsors:
        if sponsor.get("status") != "signed" or sponsor.get("kind") != "ratings":
            continue
        if week_rating >= (sponsor.get("min_rating") or 0):
            sponsor["misses"] = 0
            continue
        sponsor["misses"] = sponsor.get("misses", 0) + 1
        if sponsor["misses"] >= RATING_MISSES_TO_LEAVE:
            sponsor.update(status="left", note="Pulled out after two weeks under their ratings floor.")
            lines.append(f"{sponsor['name']} pulled out after two weeks of shows under {sponsor['min_rating']} stars.")
        else:
            lines.append(f"{sponsor['name']} is unhappy: this week's show rated {week_rating}, under their "
                         f"{sponsor['min_rating']}-star floor. One more week like that and they leave.")
    office.sponsors = sponsors
    return lines


def settle_week(db: Session, world: WorldDB, fed: GameFederationDB, *, salaries: float, operations: float,
                shows_net: float, notify: Optional[Callable[[str], None]] = None) -> Dict[str, float]:
    """Sunday's books for a promotion with an office. Returns extra income and extra cost to add.

    The world ticker still pays salaries, operations and show money itself; this
    adds the office's lines (sponsors, production) and writes last week's sheet.
    """
    office = row(db, fed.id)
    if office is None:
        return {"income": 0.0, "expense": 0.0}
    lines = _check_contract(db, office, fed, world)
    lines += _check_rating_sponsors(db, office, fed)
    sponsors = [dict(s) for s in (office.sponsors or [])]
    for sponsor in sponsors:
        if sponsor.get("reported") is False:
            lines.append(f"{sponsor['name']}: {sponsor['note']}")
            sponsor["reported"] = True
    office.sponsors = sponsors
    sponsor_money = sum(s["weekly"] for s in _signed(office))
    production = PRODUCTION_LEVELS[office.production_level]["weekly"]
    from game_service import medical_service
    medical = medical_service.weekly_cost(office)
    healed = medical_service.treat(db, fed, office, world.current_game_date)
    if healed:
        lines.append(f"Medical staff brought {len(healed)} injured wrestler(s) back sooner.")
    from game_service import business_cycle_service
    tv = round(float(fed.tv_deal_value or 0) * business_cycle_service.multiplier(world, world.current_game_date), 2)
    income = {"tv": tv, "shows": round(shows_net, 2), "sponsors": sponsor_money}
    costs = {"salaries": round(salaries, 2), "operations": round(operations, 2), "production": production}
    if medical:
        costs["medical"] = medical
    office.last_week = {
        "date": world.current_game_date, "income": income, "costs": costs,
        "net": round(sum(income.values()) - sum(costs.values()), 2), "notes": lines,
    }
    offered = offer_sponsor(db, world, fed)
    if offered:
        lines.append(f"{offered['name']} wants to sponsor you for ${offered['weekly']:,.0f} a week.")
        office.last_week = dict(office.last_week, notes=lines)
    if notify:
        for line in lines:
            notify(line)
    out = {"income": sponsor_money, "expense": production + medical}
    if medical:
        out["medical"] = medical
    return out


# ---------------------------------------------------------------------------
# What the promoter sees
# ---------------------------------------------------------------------------

def serialize(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    from game_service import business_cycle_service, medical_service
    office = get_or_create(db, fed)
    talks = office.tv_talks
    talks_view = None
    if talks:
        talks_view = {k: talks[k] for k in ("status", "network", "offer", "round", "exec_line", "history")
                      if k in talks}
        talks_view["counters_left"] = max(0, MAX_COUNTERS - talks.get("round", 0))
        if talks.get("status") == "walked":
            talks_view["days_until_new_talks"] = max(0, talks.get("cooldown_until", 0) - world.current_tick)
    contract = office.tv_contract
    contract_view = None
    if contract:
        contract_view = {k: contract[k] for k in ("network", "weekly_fee", "min_rating", "strikes")}
        contract_view["days_left"] = max(0, contract["until_tick"] - world.current_tick)
        contract_view["strikes_to_cut"] = STRIKES_TO_CUT
    shows = _recent_weekly_shows(db, fed.id)
    return {
        "federation_id": fed.id,
        "budget": round(fed.budget or 0, 2),
        "ticket_level": office.ticket_level,
        "production_level": office.production_level,
        "medical_level": medical_service.level_of(office),
        "business_cycle": business_cycle_service.describe(world, world.current_game_date),
        "medical_levels": medical_service.LEVELS,
        "ticket_levels": TICKET_LEVELS,
        "production_levels": PRODUCTION_LEVELS,
        "tv_contract": contract_view,
        "tv_talks": talks_view,
        "market_value": market_value(db, fed),
        "recent_tv_rating": _avg([s.tv_rating for s in shows]),
        "recent_show_rating": _avg([s.overall_rating for s in shows]),
        "sponsors": [
            {k: s.get(k) for k in ("id", "name", "kind", "condition", "weekly", "status", "note", "misses")}
            for s in (office.sponsors or []) if s.get("status") in ("offered", "signed", "left")
        ],
        "max_sponsors": MAX_SPONSORS,
        "last_week": office.last_week,
    }
