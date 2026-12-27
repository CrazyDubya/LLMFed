"""Celebrity guests: a famous face on the show to pull in viewers who don't watch wrestling.

A promotion can book one celebrity per show from a pool of fictional stars,
sitting **ringside** or **involved** in the main event's finish. The
celebrity is paid when the show runs and brings mainstream attention scaled
by their fame (1 to 5):

* attendance rises by 2 points of fill per fame (never past capacity);
* a weekly show's TV rating rises 3% per fame, a PPV's buys 4% per fame.

Being involved doubles the attention, but wrestling fans don't love it: the
show loses a tenth of a star per two fame unless the celebrity is an athlete,
and there's a chance (their risk) the involvement goes wrong on air, which
costs another 0.3 stars. Celebrities lose their pull when overused: a
promotion that had one on either of its previous two shows gets half.

Or they can **wrestle**. Booked at least two weeks out for twice the fee, they train
until the show, and team with someone you book alone in a handicap match, which makes
it two against two. An athlete starts ahead, every day helps and so does a good
trainer from your roster. The better trained they are, the smaller the chance they
embarrass themselves, which hurts the match and the night; a good showing lifts both
and wins the wrestling fans over. It brings three times the attention.

The roll for a botch uses its own seeded generator, so a celebrity never
changes what the rest of the show draws from ``random``.

Everyone in the pool is made up. None is meant to be a real person.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date
from typing import Dict, List, Optional

from sqlalchemy.orm import Session, object_session

from game_service import content_pack_service
from models.defaults import unless_none
from models.game_models import (
    CelebrityAppearanceDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

POOL: Dict[str, Dict] = {
    "dex_harlow": {"name": "Dex Harlow", "known_for": "action film star", "fame": 5, "fee": 60_000,
                   "athlete": False, "risk": 0.15},
    "mina_vale": {"name": "Mina Vale", "known_for": "pop singer", "fame": 5, "fee": 55_000,
                  "athlete": False, "risk": 0.1},
    "brick_duvall": {"name": "Brick Duvall", "known_for": "retired football linebacker", "fame": 4,
                     "fee": 35_000, "athlete": True, "risk": 0.05},
    "jade_okafor": {"name": "Jade Okafor", "known_for": "late-night talk show host", "fame": 4, "fee": 30_000,
                    "athlete": False, "risk": 0.1},
    "viktor_lanz": {"name": "Viktor Lanz", "known_for": "mixed martial arts champion", "fame": 3, "fee": 20_000,
                    "athlete": True, "risk": 0.05},
    "rocco_pinetti": {"name": "Rocco Pinetti", "known_for": "reality TV chef", "fame": 3, "fee": 15_000,
                      "athlete": False, "risk": 0.2},
    "tess_monroe": {"name": "Tess Monroe", "known_for": "stand-up comedian", "fame": 2, "fee": 8_000,
                    "athlete": False, "risk": 0.15},
    "sunny_park": {"name": "Sunny Park", "known_for": "video game streamer", "fame": 2, "fee": 6_000,
                   "athlete": False, "risk": 0.1},
}
ROLES = {"ringside": "Sitting ringside", "involved": "Involved in the main event",
         "wrestles": "Wrestling in a match"}
WRESTLES_MULT = 3.0
WRESTLES_FEE = 2.0
TRAIN_DAYS = 14  # the least notice they'll take
TRAIN_CAP_DAYS = 42
SKILL_START = {True: 40, False: 15}  # athletes and everyone else
SKILL_PER_DAY = 1.0
TRAINER_MAX = 15
RESPECT_SKILL = 60
GOOD_SHOWING = 0.4  # stars a perfectly trained guest adds to the match
EMBARRASSED_MATCH = 0.6
PARTNER_POPULARITY = 2
FILL_PER_FAME = 0.02
TV_PER_FAME = 0.03
PPV_PER_FAME = 0.04
INVOLVED_MULT = 2.0
DISLIKE_PER_TWO_FAME = 0.1
BOTCH_COST = 0.3
FATIGUE_SHOWS = 2
FATIGUE_MULT = 0.5
PPV_PRICE = 49.99


class CelebrityError(ValueError):
    """A celebrity booking that can't be made."""


def _row(db: Session, show_id: str) -> Optional[CelebrityAppearanceDB]:
    return db.query(CelebrityAppearanceDB).filter(CelebrityAppearanceDB.show_id == show_id,
                                                  CelebrityAppearanceDB.status != "canceled").first()


def _recent(db: Session, show: ShowDB) -> bool:
    """Did either of the promotion's previous two shows have a celebrity?"""
    previous = (db.query(ShowDB.id)
                .filter(ShowDB.federation_id == show.federation_id, ShowDB.id != show.id,
                        ShowDB.is_completed.is_(True), ShowDB.game_date <= show.game_date)
                .order_by(ShowDB.game_date.desc(), ShowDB.id.desc()).limit(FATIGUE_SHOWS).all())
    ids = [p.id for p in previous]
    return bool(ids) and db.query(CelebrityAppearanceDB.id).filter(
        CelebrityAppearanceDB.show_id.in_(ids), CelebrityAppearanceDB.status == "appeared").first() is not None


def _roster_member(db: Session, show: ShowDB, wrestler_id: Optional[str]) -> Optional[GameWrestlerDB]:
    if not wrestler_id or db.query(ContractDB.id).filter(
            ContractDB.wrestler_id == wrestler_id, ContractDB.federation_id == show.federation_id,
            ContractDB.status == "active").first() is None:
        return None
    return db.get(GameWrestlerDB, wrestler_id)


def _wrestling_plan(db: Session, show: ShowDB, partner_id: Optional[str], trainer_id: Optional[str]) -> Dict:
    world = db.get(WorldDB, show.world_id)
    today = world.current_game_date
    if _days(today, show.game_date) < TRAIN_DAYS:
        raise CelebrityError(f"They need at least {TRAIN_DAYS} days to train. Pick a later show.")
    from game_service import house_shows
    if house_shows.is_house(show):
        raise CelebrityError("Nobody famous wrestles on a show that isn't televised.")
    partner = _roster_member(db, show, partner_id)
    if partner is None:
        raise CelebrityError("Pick who on your roster they team with.")
    if trainer_id and _roster_member(db, show, trainer_id) is None:
        raise CelebrityError("The trainer has to be on your roster.")
    return {"partner_id": partner.id, "trainer_id": trainer_id or None, "since": today}


def _pool(db: Session, world_id: str) -> Dict[str, Dict]:
    """Who can be booked in this world: its content pack's celebrities, or the usual ones."""
    return content_pack_service.celebrities(db.get(WorldDB, world_id), POOL)


def _star(row: CelebrityAppearanceDB) -> Dict:
    """The celebrity on a booking. Empty for one nobody knows any more."""
    db = object_session(row)
    return (_pool(db, row.world_id) if db is not None else {}).get(row.celebrity) or POOL.get(row.celebrity, {})


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def skill(db: Session, row: CelebrityAppearanceDB, on: str) -> int:
    """How ready they are to wrestle on a day, 0 to 100."""
    plan, star = row.plan or {}, _star(row)
    days = max(0, min(TRAIN_CAP_DAYS, _days(plan.get("since") or on, on)))
    points = SKILL_START[star["athlete"]] + days * SKILL_PER_DAY
    if plan.get("trainer_id"):
        stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=plan["trainer_id"]).first()
        if stats is not None:
            points += TRAINER_MAX * (unless_none(stats.psychology, 50) + unless_none(stats.technical, 50)) / 200
    return int(round(min(100, points)))


def embarrassment_risk(ready: int, risk: float) -> float:
    return round(max(0.05, min(0.9, 0.65 - ready / 140 + risk)), 2)


def guest_for_match(db: Session, show: ShowDB, match: MatchDB) -> Optional[Dict]:
    """The celebrity teaming with whoever stands alone in this handicap match, if that's the plan."""
    if match.match_type != "handicap":
        return None
    row = _row(db, show.id)
    if row is None or row.role != "wrestles" or row.status != "booked" or (row.plan or {}).get("match_id"):
        return None
    sides: Dict = {}
    for p in db.query(MatchParticipantDB).filter_by(match_id=match.id, role="competitor"):
        sides.setdefault(p.team, []).append(p.wrestler_id)
    alone = [ids[0] for ids in sides.values() if len(ids) == 1]
    if row.plan["partner_id"] not in alone:
        return None
    star, ready = _star(row), skill(db, row, show.game_date)
    bad = _botched(f"wrestles:{show.id}", embarrassment_risk(ready, star["risk"]))
    row.plan = {**row.plan, "match_id": match.id, "skill": ready, "embarrassed": bad}
    return {"name": star["name"], "partner_id": row.plan["partner_id"], "skill": ready, "embarrassed": bad}


def settle_match(db: Session, guest: Dict, rating: float) -> tuple:
    """What the guest did for the match: its new rating and a line for the feed."""
    partner = db.get(GameWrestlerDB, guest["partner_id"])
    name = partner.name if partner is not None else "their partner"
    if guest["embarrassed"]:
        return round(max(0.5, rating - EMBARRASSED_MATCH), 2), \
            f"{guest['name']} was out of their depth, and {name} had to carry the match."
    if partner is not None:
        partner.popularity = min(100, unless_none(partner.popularity, 50) + PARTNER_POPULARITY)
    return round(min(5.0, rating + GOOD_SHOWING * guest["skill"] / 100), 2), \
        f"{guest['name']} held their own beside {name}, and the crowd loved it."


def book(db: Session, show: ShowDB, key: str, role: str, partner_id: Optional[str] = None,
         trainer_id: Optional[str] = None) -> CelebrityAppearanceDB:
    if show.is_completed or show.is_canceled:
        raise CelebrityError("That show is over.")
    star = _pool(db, show.world_id).get(key)
    if star is None:
        raise CelebrityError("That celebrity isn't available.")
    if role not in ROLES:
        raise CelebrityError(f"A celebrity can be: {', '.join(ROLES.values()).lower()}.")
    if _row(db, show.id) is not None:
        raise CelebrityError("This show already has a celebrity booked.")
    plan = _wrestling_plan(db, show, partner_id, trainer_id) if role == "wrestles" else None
    fee = float(star["fee"]) * (WRESTLES_FEE if plan else 1)
    row = CelebrityAppearanceDB(world_id=show.world_id, federation_id=show.federation_id, show_id=show.id,
                                celebrity=key, role=role, fee=fee, status="booked", plan=plan)
    db.add(row)
    db.flush()
    return row


def cancel(db: Session, show: ShowDB) -> CelebrityAppearanceDB:
    row = _row(db, show.id)
    if row is None or row.status != "booked":
        raise CelebrityError("No celebrity is booked for this show.")
    row.status = "canceled"
    return row


def _botched(show_id: str, risk: float) -> bool:
    seed = int.from_bytes(hashlib.sha256(f"celebrity:{show_id}".encode()).digest()[:8], "big")
    return random.Random(seed).random() < risk


def apply_to_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], ticket_price: float) -> Optional[Dict]:
    """After the show's numbers are in: the celebrity's pull, cost and any trouble. Writes the outcome.

    Only a player-run promotion books celebrities, so AI-run shows skip the lookup.
    """
    if fed is None or fed.is_npc is not False:
        return None
    row = _row(db, show.id)
    if row is None or row.status != "booked":
        return None
    star = _star(row)
    if not star:
        return None
    fame = star["fame"]
    plan = row.plan or {}
    wrestled = row.role == "wrestles" and bool(plan.get("match_id"))
    mult = WRESTLES_MULT if wrestled else INVOLVED_MULT if row.role == "involved" else 1.0
    tired = _recent(db, show)
    if tired:
        mult *= FATIGUE_MULT
    capacity = show.capacity or 5000
    before = show.attendance or 0
    show.attendance = min(capacity, before + int(round(capacity * FILL_PER_FAME * fame * mult)))
    extra_gate = round((show.attendance - before) * (ticket_price or 0), 2)
    show.gate_revenue = round((show.gate_revenue or 0) + extra_gate, 2)
    fed.weekly_revenue = (fed.weekly_revenue or 0) + extra_gate - row.fee
    extra_buys = 0
    if show.show_type == "ppv" and show.ppv_buys:
        extra_buys = int(round(show.ppv_buys * PPV_PER_FAME * fame * mult))
        show.ppv_buys += extra_buys
        fed.weekly_revenue += extra_buys * PPV_PRICE
    if show.show_type == "weekly" and show.tv_rating:
        show.tv_rating = round(show.tv_rating * (1 + TV_PER_FAME * fame * mult), 2)
    rating_change = 0.0
    botched = False
    if row.role == "involved":
        if not star["athlete"]:
            rating_change -= DISLIKE_PER_TWO_FAME * fame / 2
        botched = _botched(show.id, star["risk"])
        if botched:
            rating_change -= BOTCH_COST
    elif wrestled:
        if not star["athlete"] and plan["skill"] < RESPECT_SKILL:
            rating_change -= DISLIKE_PER_TWO_FAME * fame / 2
        botched = plan["embarrassed"]
        if botched:
            rating_change -= BOTCH_COST
    if rating_change and show.overall_rating is not None:
        show.overall_rating = round(max(0.0, show.overall_rating + rating_change), 1)
    if row.role == "wrestles" and not wrestled:
        line = f"{star['name']} trained for weeks, but no match was booked for them on {show.name}. They waved from ringside."
    elif wrestled:
        line = f"{star['name']} ({star['known_for']}) wrestled on {show.name}" + (
            " and it showed that they don't do this for a living." if botched else " and earned some respect.")
    elif botched:
        line = f"{star['name']}'s big moment on {show.name} went wrong on live TV."
    else:
        line = f"{star['name']} ({star['known_for']}) was {ROLES[row.role].lower()} on {show.name}."
    if tired:
        line += " Fans have seen a lot of celebrities lately, so the buzz was smaller."
    outcome = {"attendance_added": show.attendance - before, "gate_added": extra_gate, "buys_added": extra_buys,
               "rating_change": round(rating_change, 2), "botched": botched, "fatigued": tired, "line": line}
    row.status, row.outcome = "appeared", outcome
    return outcome


def serialize(row: Optional[CelebrityAppearanceDB]) -> Optional[Dict]:
    if row is None:
        return None
    star = _star(row)
    return {"id": row.id, "show_id": row.show_id, "celebrity": row.celebrity, "name": star.get("name"),
            "known_for": star.get("known_for"), "role": row.role, "role_label": ROLES.get(row.role),
            "fee": row.fee, "status": row.status, "outcome": row.outcome}


def _training(db: Session, show: ShowDB, row: Optional[CelebrityAppearanceDB]) -> Optional[Dict]:
    """How the training is going: ready now, ready by the show, and the chance it goes badly."""
    if row is None or row.role != "wrestles":
        return None
    world, partner = db.get(WorldDB, show.world_id), db.get(GameWrestlerDB, row.plan["partner_id"])
    by_show = skill(db, row, show.game_date)
    match = db.query(MatchDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show.id, MatchDB.match_type == "handicap",
        MatchParticipantDB.wrestler_id == row.plan["partner_id"]).first()
    return {"partner": partner.name if partner is not None else "Unknown", "now": skill(db, row, min(
        world.current_game_date, show.game_date)), "by_show": by_show, "match_booked": match is not None,
        "risk": embarrassment_risk(by_show, _star(row)["risk"])}


def options(db: Session, show: ShowDB) -> Dict:
    """The pool, what's booked for this show, and whether fans are tired of celebrities."""
    pool: List[Dict] = [{"key": k, **{f: v for f, v in s.items()}} for k, s in _pool(db, show.world_id).items()]
    pool.sort(key=lambda s: (-s["fame"], s["fee"], s["key"]))
    row = _row(db, show.id)
    booked = serialize(row)
    if booked is not None:
        booked["training"] = _training(db, show, row)
    world = db.get(WorldDB, show.world_id)
    days = _days(world.current_game_date, show.game_date)
    return {"show_id": show.id, "booked": booked, "pool": pool, "train_days": days, "min_train_days": TRAIN_DAYS,
            "roles": [{"key": k, "label": v} for k, v in ROLES.items()], "fatigued": _recent(db, show)}
