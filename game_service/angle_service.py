"""Angles on the card: backstage confrontations, interviews and attacks.

The card schema always allowed these segment types, but nothing booked or ran
them. Now a booker can put one on a card, NPC bookers add one when a feud is
hot, and each one runs with the show:

- backstage: two wrestlers confront each other.
- interview: one wrestler talks, and may call someone out.
- attack: one wrestler jumps another, who comes out of it a little hurt.
- celebration: a wrestler or a group enjoys a win, and a rival may crash it.

A confrontation, an interview, an attack or a celebration takes up to six people:
the lead's side (``partners``) and the target's (``against``). A side that belongs
together (a stable or a regular team) reads better, and more bodies mean more heat.

An angle's rating comes from the cast's charisma, mic skill and popularity,
plus the heat of any feud between them. It heats that feud (an attack most),
starts a feud between two people who had none (an attack always, a
confrontation sometimes), and moves the show's momentum like a promo does.
"""

from __future__ import annotations

import random

from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, ShowDB, ShowSegmentDB, StorylineDB,
)

ANGLE_KINDS = {"backstage", "interview", "attack", "betrayal", "signing", "celebration"}
GROUP_KINDS = {"backstage", "interview", "attack", "celebration"}
MAX_CAST = 6
SEGMENT_TYPE = {"backstage": "backstage", "interview": "interview", "attack": "angle", "betrayal": "angle",
                "signing": "angle", "celebration": "angle"}
KIND_FOR_SEGMENT = {"backstage": "backstage", "interview": "interview", "angle": "attack"}
ANGLE_SEGMENT_TYPES = set(SEGMENT_TYPE.values())
FEUD_HEAT = {"backstage": 8, "interview": 6, "attack": 12, "betrayal": 15, "signing": 10, "celebration": 14}
ATTACK_CONDITION_COST = 6
NEW_FEUD_CHANCE = {"backstage": 0.5, "interview": 0.3, "attack": 1.0, "betrayal": 1.0, "signing": 1.0,
                   "celebration": 1.0}
# A stable split: the one who turns leaves the group, a betrayal feud starts with
# the one they turned on, and everyone left in the group loses morale.
BETRAYAL_MORALE = 8
BETRAYAL_START_HEAT = 55
BETRAYAL_RATING_BONUS = 0.4
# A contract signing books the two for the next pay-per-view. It ends with both
# names on the dotted line, or with the table going over and a brawl.
SIGNING_ENDS = ("clean", "brawl")
BRAWL_HEAT = 16
BRAWL_CONDITION_COST = 4
BRAWL_RATING_BONUS = 0.3
# A group on screen. Each extra person adds heat; people who belong together play it better.
EXTRA_HEAT = 0.10
TOGETHER_RATING_BONUS = 0.2
CELEBRATION_MORALE = 3
NEW_CHAMPION_DAYS = 14
NEW_CHAMPION_BONUS = 0.3

TEMPLATES = {
    "backstage": "Backstage: {a} confronts {b}",
    "interview": "Interview: {a}",
    "interview_target": "Interview: {a} calls out {b}",
    "attack": "Angle: {a} attacks {b}",
    "betrayal": "Angle: {a} turns on {b}",
    "signing": "Contract signing: {a} and {b}",
    "celebration": "Celebration: {a}",
    "celebration_target": "Celebration: {a}, until {b} crash{es} it",
}


def _names(people: list[GameWrestlerDB]) -> str:
    names = [w.name for w in people]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def describe(kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None, partners: list[GameWrestlerDB] = (),
             against: list[GameWrestlerDB] = ()) -> str:
    left, right = _names([a, *partners]), _names([b, *against]) if b is not None else ""
    template = f"{kind}_target" if kind in ("interview", "celebration") and b is not None else kind
    text = TEMPLATES[template].format(a=left, b=right, es="" if against else "es")
    if partners:  # "A and B confront C", not "confronts"
        for one, many in ((" confronts ", " confront "), (" attacks ", " attack "), (" calls out ", " call out ")):
            text = text.replace(one, many)
    return text


def validate(kind: str, wrestler_id: str | None, target_id: str | None) -> None:
    if kind not in ANGLE_KINDS:
        raise ValueError("Angle kind must be backstage, interview, attack, celebration, betrayal or signing")
    if not wrestler_id:
        raise ValueError("An angle needs a wrestler")
    if kind in ("backstage", "attack", "betrayal", "signing") and not target_id:
        raise ValueError("A backstage confrontation, attack, betrayal or contract signing needs a second wrestler")
    if target_id and target_id == wrestler_id:
        raise ValueError("An angle needs two different wrestlers")


def check_group(db: Session, kind: str, wrestler_id: str, target_id: str | None, partners: list[str],
                against: list[str]) -> None:
    """A group angle: six people at most, everyone once, and nobody backing up a side that isn't there."""
    if not partners and not against:
        return
    if kind not in GROUP_KINDS:
        raise ValueError("Groups work in a confrontation, an interview, an attack or a celebration")
    if against and not target_id:
        raise ValueError("Pick who leads the other side first")
    cast = [w for w in (wrestler_id, *partners, target_id, *against) if w]
    if len(set(cast)) != len(cast):
        raise ValueError("Everyone can only be in the segment once")
    if len(cast) > MAX_CAST:
        raise ValueError(f"A segment holds up to {MAX_CAST} people")


def cast_ids(angle: dict | None) -> list[str]:
    """Everyone in an angle: the lead, the target, then those backing each up."""
    cast = angle or {}
    return [w for w in (cast.get("wrestler_id"), cast.get("target_wrestler_id"), *(cast.get("partners") or []),
                        *(cast.get("against") or [])) if w]


def company(db: Session, wrestler: GameWrestlerDB, exclude: set[str], limit: int = 2) -> list[GameWrestlerDB]:
    """Stablemates who can stand with someone tonight, most popular first."""
    from models.game_models import StableDB, StableMemberDB
    ids = [sid for (sid,) in db.query(StableMemberDB.stable_id).join(
        StableDB, StableDB.id == StableMemberDB.stable_id).filter(
        StableMemberDB.wrestler_id == wrestler.id, StableMemberDB.is_active.is_(True), StableDB.is_active.is_(True))]
    if not ids:
        return []
    mates = db.query(GameWrestlerDB).join(StableMemberDB, StableMemberDB.wrestler_id == GameWrestlerDB.id).filter(
        StableMemberDB.stable_id.in_(ids), StableMemberDB.is_active.is_(True), GameWrestlerDB.id != wrestler.id,
        GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.isnot(True),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all()
    return [w for w in dict.fromkeys(mates) if w.id not in exclude][:limit]


def shared_stable(db: Session, a_id: str, b_id: str):
    """The active stable both wrestlers are active members of, if any."""
    from models.game_models import StableDB, StableMemberDB
    ids = [sid for (sid,) in db.query(StableMemberDB.stable_id).filter(
        StableMemberDB.wrestler_id == a_id, StableMemberDB.is_active.is_(True))]
    if not ids:
        return None
    return (db.query(StableDB).join(StableMemberDB, StableMemberDB.stable_id == StableDB.id)
            .filter(StableDB.id.in_(ids), StableDB.is_active.is_(True), StableMemberDB.wrestler_id == b_id,
                    StableMemberDB.is_active.is_(True)).first())


def add_to_card(db: Session, show: ShowDB, kind: str, wrestler: GameWrestlerDB,
                target: GameWrestlerDB | None, *, position: int,
                description: str | None = None,
                booked_by_federation_id: str | None = None, ends: str | None = None,
                partners: list[GameWrestlerDB] = (), against: list[GameWrestlerDB] = ()) -> ShowSegmentDB:
    validate(kind, wrestler.id, target.id if target else None)
    check_group(db, kind, wrestler.id, target.id if target else None, [w.id for w in partners],
                [w.id for w in against])
    if kind == "betrayal" and shared_stable(db, wrestler.id, target.id) is None:
        raise ValueError(f"{wrestler.name} and {target.name} aren't in the same stable")
    if kind == "signing":
        from game_service import contract_signing_service
        if ends is not None and ends not in SIGNING_ENDS:
            raise ValueError("A contract signing ends clean or in a brawl")
        if contract_signing_service.next_ppv(db, show) is None:
            raise ValueError("Schedule a pay-per-view after this show first: the signing books its match")
    seg = ShowSegmentDB(
        show_id=show.id, position=position, segment_type=SEGMENT_TYPE[kind],
        planned_duration_minutes=5 if kind in ("attack", "betrayal") else 7,
        description=(description or "").strip() or describe(kind, wrestler, target, partners, against),
        angle={"kind": kind, "wrestler_id": wrestler.id,
              "target_wrestler_id": target.id if target else None,
              **({"partners": [w.id for w in partners]} if partners else {}),
              **({"against": [w.id for w in against]} if against else {}),
              **({"ends": ends or "clean"} if kind == "signing" else {})},
        booked_by_federation_id=booked_by_federation_id,
    )
    db.add(seg)
    db.flush()
    return seg


def _talent(db: Session, w: GameWrestlerDB) -> float:
    stats = lookups.one(db, WrestlerStatsDB, wrestler_id=w.id)
    charisma = stats.charisma if stats and stats.charisma is not None else 50
    mic = stats.mic_skill if stats and stats.mic_skill is not None else 50
    pop = w.popularity if w.popularity is not None else 50
    return 0.4 * charisma + 0.35 * mic + 0.25 * pop


def _side_talent(db: Session, lead: GameWrestlerDB, others: list[GameWrestlerDB]) -> float:
    """The lead carries most of a side; the rest of the group shares a third."""
    if not others:
        return _talent(db, lead)
    return 0.67 * _talent(db, lead) + 0.33 * sum(_talent(db, w) for w in others) / len(others)


def rate(db: Session, kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None, feud_heat: int,
         partners: list[GameWrestlerDB] = (), against: list[GameWrestlerDB] = ()) -> float:
    talents = [_side_talent(db, a, partners)] + ([_side_talent(db, b, against)] if b else [])
    base = sum(talents) / len(talents)               # 0-100
    rating = 1.0 + base / 33.0                        # 50 -> ~2.5, 80 -> ~3.4
    rating += feud_heat / 100.0                       # a hot feud adds up to a star
    if kind == "attack":
        rating += 0.2                                 # violence pops a crowd
    elif kind == "betrayal":
        rating += BETRAYAL_RATING_BONUS               # a stable splitting is a big night
    elif kind == "brawl":
        rating += BRAWL_RATING_BONUS                  # the table goes over
    if any(shared_stable(db, lead.id, mate.id) for lead, side in ((a, partners), (b, against)) for mate in side[:1]):
        rating += TOGETHER_RATING_BONUS               # a real group, not extras
    rating += random.uniform(-0.3, 0.3)
    return round(max(1.0, min(5.0, rating)), 2)


def run(db: Session, seg: ShowSegmentDB, show: ShowDB, game_date: str, log_event) -> tuple[float, list[str]]:
    """Run an angle segment. Returns (rating, event lines)."""
    from game_service import storyline_service as sl_svc
    cast = seg.angle or {}
    kind = cast.get("kind") or KIND_FOR_SEGMENT.get(seg.segment_type, "interview")
    a = db.get(GameWrestlerDB, cast.get("wrestler_id")) if cast.get("wrestler_id") else None
    b = db.get(GameWrestlerDB, cast.get("target_wrestler_id")) if cast.get("target_wrestler_id") else None
    if a is None:
        seg.is_completed = True
        seg.rating = 1.0
        return 1.0, []

    partners, against = ([w for w in (db.get(GameWrestlerDB, wid) for wid in cast.get(side) or []) if w is not None]
                         for side in ("partners", "against"))
    stable = shared_stable(db, a.id, b.id) if kind == "betrayal" and b is not None else None
    if kind == "betrayal" and stable is None:
        kind = "attack"   # the group split some other way before the show; it plays as an attack
    feud = sl_svc._find_storyline_between(db, a.id, b.id, show.world_id) if b else None
    brawl = kind == "signing" and cast.get("ends") == "brawl"
    rating = rate(db, "brawl" if brawl else kind, a, b, feud.heat if feud else 0, partners, against)
    if kind == "celebration" and _new_champion(db, [a, *partners], game_date):
        rating = round(min(5.0, rating + NEW_CHAMPION_BONUS), 2)
    lines = [seg.description or describe(kind, a, b, partners, against)]

    if kind == "signing" and b is not None:
        from game_service import contract_signing_service
        lines.extend(contract_signing_service.sign(db, seg, show, a, b, brawl=brawl))
        if brawl:
            for w in (a, b):
                w.condition = max(0, (w.condition if w.condition is not None else 100) - BRAWL_CONDITION_COST)

    if stable is not None:
        lines.extend(_split(db, stable, a, b, show, game_date))
        if feud is None:
            feud = sl_svc.create_storyline(
                db, show.world_id, show.federation_id, [a.id, b.id], storyline_type="betrayal",
                name=f"Betrayal: {a.name} vs {b.name}",
                description=f"{a.name} turned on {b.name} and walked out of {stable.name}.",
                game_date=game_date)
            feud.heat = max(feud.heat or 0, BETRAYAL_START_HEAT)

    if kind in ("attack", "betrayal") and b is not None:
        for w in (b, *against):
            w.condition = max(0, (w.condition if w.condition is not None else 100) - ATTACK_CONDITION_COST)
    if kind == "celebration" and b is None:
        for w in (a, *partners):
            w.morale = min(100, (w.morale if w.morale is not None else 50) + CELEBRATION_MORALE)

    if b is not None:
        heat = round((BRAWL_HEAT if brawl else FEUD_HEAT[kind]) * (0.5 + rating / 5)
                     * (1 + EXTRA_HEAT * (len(partners) + len(against))))
        if feud is not None:
            sl_svc.progress_storyline(db, feud, kind, heat)
        # A legend is only in town for one night, so they start no new feud.
        elif (cast.get("surprise") or {}).get("type") != "legend" and random.random() < NEW_FEUD_CHANCE[kind]:
            feud = sl_svc.create_storyline(
                db, show.world_id, show.federation_id, [a.id, b.id],
                storyline_type="feud", game_date=game_date,
            )
            lines.append(f"{a.name} and {b.name} have a score to settle.")
            if kind == "signing":
                sl_svc.progress_storyline(db, feud, kind, heat)
    elif rating >= 3.5:
        for w in (a, *partners):
            w.popularity = min(100, unless_none(w.popularity, 50) + 1)

    seg.is_completed = True
    seg.rating = rating
    seg.actual_duration_minutes = seg.planned_duration_minutes
    seg.crowd_reaction = "pop" if rating >= 3.5 else ("silence" if rating < 2.0 else "mixed")
    involved = cast_ids(cast) + ([feud.id] if feud else [])
    log_event(f"angle_{kind}", lines[0], involved, importance=7 if kind == "betrayal" else 6 if kind == "attack" else 5)
    return rating, lines


def _new_champion(db: Session, people: list[GameWrestlerDB], game_date: str) -> bool:
    """Whether anyone here won the belt they hold in the last two weeks."""
    from datetime import date, timedelta
    from models.game_models import ChampionshipDB
    since = (date.fromisoformat(game_date) - timedelta(days=NEW_CHAMPION_DAYS)).isoformat()
    return db.query(ChampionshipDB.id).filter(
        ChampionshipDB.current_holder_id.in_([w.id for w in people]), ChampionshipDB.current_reign_start >= since,
    ).first() is not None


def _split(db: Session, stable, a: GameWrestlerDB, b: GameWrestlerDB, show: ShowDB, game_date: str) -> list[str]:
    """The betrayer leaves the stable and the members left behind lose morale."""
    from game_service import stable_service
    from models.game_models import StableMemberDB
    stable_name = stable.name
    stable_service.remove_member(db, stable.id, a.id, game_date, commit=False)
    left = [wid for (wid,) in db.query(StableMemberDB.wrestler_id).filter(
        StableMemberDB.stable_id == stable.id, StableMemberDB.is_active.is_(True))]
    for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(left)).all() if left else []:
        w.morale = max(0, (w.morale if w.morale is not None else 70) - BETRAYAL_MORALE)
    return [f"{a.name} has left {stable_name}."]


def npc_angle_for_card(db: Session, show: ShowDB, booked_ids: set[str]) -> tuple | None:
    """The hottest feud whose two sides aren't already in a match tonight: (kind, a, b)."""
    feuds = db.query(StorylineDB).filter(
        StorylineDB.federation_id == show.federation_id,
        StorylineDB.status.in_(["active", "climax"]),
        StorylineDB.storyline_type.in_(sl_kinds()),
    ).order_by(StorylineDB.heat.desc()).all()
    from game_service import storyline_service
    casts = storyline_service.casts(db, [feud.id for feud in feuds])
    for feud in feuds:
        ids = casts.get(feud.id, [])[:2]
        if len(ids) < 2 or set(ids) & booked_ids:
            continue
        a, b = db.get(GameWrestlerDB, ids[0]), db.get(GameWrestlerDB, ids[1])
        if a is None or b is None or a.is_injured or b.is_injured:
            continue
        kind = "attack" if feud.status == "climax" else "backstage"
        return kind, a, b
    return None


def sl_kinds() -> list[str]:
    from game_service.storyline_service import BLOWOFF_TYPES
    return sorted(BLOWOFF_TYPES)
