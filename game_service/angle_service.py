"""Angles on the card: backstage confrontations, interviews and attacks.

The card schema always allowed these segment types, but nothing booked or ran
them. Now a booker can put one on a card, NPC bookers add one when a feud is
hot, and each one runs with the show:

- backstage: two wrestlers confront each other.
- interview: one wrestler talks, and may call someone out.
- attack: one wrestler jumps another, who comes out of it a little hurt.

An angle's rating comes from the cast's charisma, mic skill and popularity,
plus the heat of any feud between them. It heats that feud (an attack most),
starts a feud between two people who had none (an attack always, a
confrontation sometimes), and moves the show's momentum like a promo does.
"""

from __future__ import annotations

import random

from sqlalchemy.orm import Session

from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, ShowDB, ShowSegmentDB, StorylineDB,
)

ANGLE_KINDS = {"backstage", "interview", "attack", "betrayal", "signing"}
SEGMENT_TYPE = {"backstage": "backstage", "interview": "interview", "attack": "angle", "betrayal": "angle",
                "signing": "angle"}
KIND_FOR_SEGMENT = {"backstage": "backstage", "interview": "interview", "angle": "attack"}
ANGLE_SEGMENT_TYPES = set(SEGMENT_TYPE.values())
FEUD_HEAT = {"backstage": 8, "interview": 6, "attack": 12, "betrayal": 15, "signing": 10}
ATTACK_CONDITION_COST = 6
NEW_FEUD_CHANCE = {"backstage": 0.5, "interview": 0.3, "attack": 1.0, "betrayal": 1.0, "signing": 1.0}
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

TEMPLATES = {
    "backstage": "Backstage: {a} confronts {b}",
    "interview": "Interview: {a}",
    "interview_target": "Interview: {a} calls out {b}",
    "attack": "Angle: {a} attacks {b}",
    "betrayal": "Angle: {a} turns on {b}",
    "signing": "Contract signing: {a} and {b}",
}


def describe(kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None) -> str:
    if kind == "interview" and b is not None:
        return TEMPLATES["interview_target"].format(a=a.name, b=b.name)
    return TEMPLATES[kind].format(a=a.name, b=b.name if b else "")


def validate(kind: str, wrestler_id: str | None, target_id: str | None) -> None:
    if kind not in ANGLE_KINDS:
        raise ValueError("Angle kind must be backstage, interview, attack, betrayal or signing")
    if not wrestler_id:
        raise ValueError("An angle needs a wrestler")
    if kind in ("backstage", "attack", "betrayal", "signing") and not target_id:
        raise ValueError("A backstage confrontation, attack, betrayal or contract signing needs a second wrestler")
    if target_id and target_id == wrestler_id:
        raise ValueError("An angle needs two different wrestlers")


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
                booked_by_federation_id: str | None = None, ends: str | None = None) -> ShowSegmentDB:
    validate(kind, wrestler.id, target.id if target else None)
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
        description=(description or "").strip() or describe(kind, wrestler, target),
        angle={"kind": kind, "wrestler_id": wrestler.id,
              "target_wrestler_id": target.id if target else None,
              **({"ends": ends or "clean"} if kind == "signing" else {})},
        booked_by_federation_id=booked_by_federation_id,
    )
    db.add(seg)
    db.flush()
    return seg


def _talent(db: Session, w: GameWrestlerDB) -> float:
    stats = db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id == w.id).first()
    charisma = stats.charisma if stats and stats.charisma is not None else 50
    mic = stats.mic_skill if stats and stats.mic_skill is not None else 50
    pop = w.popularity if w.popularity is not None else 50
    return 0.4 * charisma + 0.35 * mic + 0.25 * pop


def rate(db: Session, kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None, feud_heat: int) -> float:
    talents = [_talent(db, a)] + ([_talent(db, b)] if b else [])
    base = sum(talents) / len(talents)               # 0-100
    rating = 1.0 + base / 33.0                        # 50 -> ~2.5, 80 -> ~3.4
    rating += feud_heat / 100.0                       # a hot feud adds up to a star
    if kind == "attack":
        rating += 0.2                                 # violence pops a crowd
    elif kind == "betrayal":
        rating += BETRAYAL_RATING_BONUS               # a stable splitting is a big night
    elif kind == "brawl":
        rating += BRAWL_RATING_BONUS                  # the table goes over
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

    stable = shared_stable(db, a.id, b.id) if kind == "betrayal" and b is not None else None
    if kind == "betrayal" and stable is None:
        kind = "attack"   # the group split some other way before the show; it plays as an attack
    feud = sl_svc._find_storyline_between(db, a.id, b.id, show.world_id) if b else None
    brawl = kind == "signing" and cast.get("ends") == "brawl"
    rating = rate(db, "brawl" if brawl else kind, a, b, feud.heat if feud else 0)
    lines = [seg.description or describe(kind, a, b)]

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
        b.condition = max(0, (b.condition if b.condition is not None else 100) - ATTACK_CONDITION_COST)

    if b is not None:
        heat = round((BRAWL_HEAT if brawl else FEUD_HEAT[kind]) * (0.5 + rating / 5))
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
        a.popularity = min(100, (a.popularity or 50) + 1)

    seg.is_completed = True
    seg.rating = rating
    seg.actual_duration_minutes = seg.planned_duration_minutes
    seg.crowd_reaction = "pop" if rating >= 3.5 else ("silence" if rating < 2.0 else "mixed")
    involved = [a.id] + ([b.id] if b else []) + ([feud.id] if feud else [])
    log_event(f"angle_{kind}", lines[0], involved, importance=7 if kind == "betrayal" else 6 if kind == "attack" else 5)
    return rating, lines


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
    for feud in feuds:
        ids = [p.wrestler_id for p in feud.participants[:2]]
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
