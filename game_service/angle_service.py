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


from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, ShowDB, ShowSegmentDB, StorylineDB,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

ANGLE_KINDS = {"backstage", "interview", "attack"}
SEGMENT_TYPE = {"backstage": "backstage", "interview": "interview", "attack": "angle"}
KIND_FOR_SEGMENT = {v: k for k, v in SEGMENT_TYPE.items()}
ANGLE_SEGMENT_TYPES = set(SEGMENT_TYPE.values())
FEUD_HEAT = {"backstage": 8, "interview": 6, "attack": 12}
ATTACK_CONDITION_COST = 6
NEW_FEUD_CHANCE = {"backstage": 0.5, "interview": 0.3, "attack": 1.0}

TEMPLATES = {
    "backstage": "Backstage: {a} confronts {b}",
    "interview": "Interview: {a}",
    "interview_target": "Interview: {a} calls out {b}",
    "attack": "Angle: {a} attacks {b}",
}


def describe(kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None) -> str:
    if kind == "interview" and b is not None:
        return TEMPLATES["interview_target"].format(a=a.name, b=b.name)
    return TEMPLATES[kind].format(a=a.name, b=b.name if b else "")


def validate(kind: str, wrestler_id: str | None, target_id: str | None) -> None:
    if kind not in ANGLE_KINDS:
        raise ValueError("Angle kind must be backstage, interview or attack")
    if not wrestler_id:
        raise ValueError("An angle needs a wrestler")
    if kind in ("backstage", "attack") and not target_id:
        raise ValueError("A backstage confrontation or attack needs a second wrestler")
    if target_id and target_id == wrestler_id:
        raise ValueError("An angle needs two different wrestlers")


async def add_to_card(db: AsyncSession, show: ShowDB, kind: str, wrestler: GameWrestlerDB,
                target: GameWrestlerDB | None, *, position: int,
                description: str | None = None,
                booked_by_federation_id: str | None = None) -> ShowSegmentDB:
    validate(kind, wrestler.id, target.id if target else None)
    seg = ShowSegmentDB(
        show_id=show.id, position=position, segment_type=SEGMENT_TYPE[kind],
        planned_duration_minutes=5 if kind == "attack" else 7,
        description=(description or "").strip() or describe(kind, wrestler, target),
        angle={"kind": kind, "wrestler_id": wrestler.id,
              "target_wrestler_id": target.id if target else None},
        booked_by_federation_id=booked_by_federation_id,
    )
    db.add(seg)
    await db.flush()
    return seg


async def _talent(db: AsyncSession, w: GameWrestlerDB) -> float:
    stats = (await db.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == w.id))).first()
    charisma = stats.charisma if stats and stats.charisma is not None else 50
    mic = stats.mic_skill if stats and stats.mic_skill is not None else 50
    pop = w.popularity if w.popularity is not None else 50
    return 0.4 * charisma + 0.35 * mic + 0.25 * pop


async def rate(db: AsyncSession, kind: str, a: GameWrestlerDB, b: GameWrestlerDB | None, feud_heat: int) -> float:
    talents = [await _talent(db, a)] + ([await _talent(db, b)] if b else [])
    base = sum(talents) / len(talents)               # 0-100
    rating = 1.0 + base / 33.0                        # 50 -> ~2.5, 80 -> ~3.4
    rating += feud_heat / 100.0                       # a hot feud adds up to a star
    if kind == "attack":
        rating += 0.2                                 # violence pops a crowd
    rating += random.uniform(-0.3, 0.3)
    return round(max(1.0, min(5.0, rating)), 2)


async def run(db: AsyncSession, seg: ShowSegmentDB, show: ShowDB, game_date: str, log_event) -> tuple[float, list[str]]:
    """Run an angle segment. Returns (rating, event lines)."""
    from game_service import storyline_service as sl_svc
    cast = seg.angle or {}
    kind = cast.get("kind") or KIND_FOR_SEGMENT.get(seg.segment_type, "interview")
    a = await db.get(GameWrestlerDB, cast.get("wrestler_id")) if cast.get("wrestler_id") else None
    b = await db.get(GameWrestlerDB, cast.get("target_wrestler_id")) if cast.get("target_wrestler_id") else None
    if a is None:
        seg.is_completed = True
        seg.rating = 1.0
        return 1.0, []

    feud = await sl_svc._find_storyline_between(db, a.id, b.id, show.world_id) if b else None
    rating = await rate(db, kind, a, b, feud.heat if feud else 0)
    lines = [seg.description or describe(kind, a, b)]

    if kind == "attack" and b is not None:
        b.condition = max(0, (b.condition if b.condition is not None else 100) - ATTACK_CONDITION_COST)

    if b is not None:
        heat = round(FEUD_HEAT[kind] * (0.5 + rating / 5))
        if feud is not None:
            await sl_svc.progress_storyline(db, feud, kind, heat)
        # A legend is only in town for one night, so they start no new feud.
        elif (cast.get("surprise") or {}).get("type") != "legend" and random.random() < NEW_FEUD_CHANCE[kind]:
            feud = await sl_svc.create_storyline(
                db, show.world_id, show.federation_id, [a.id, b.id],
                storyline_type="feud", game_date=game_date,
            )
            lines.append(f"{a.name} and {b.name} have a score to settle.")
    elif rating >= 3.5:
        a.popularity = min(100, (a.popularity or 50) + 1)

    seg.is_completed = True
    seg.rating = rating
    seg.actual_duration_minutes = seg.planned_duration_minutes
    seg.crowd_reaction = "pop" if rating >= 3.5 else ("silence" if rating < 2.0 else "mixed")
    involved = [a.id] + ([b.id] if b else []) + ([feud.id] if feud else [])
    log_event(f"angle_{kind}", lines[0], involved, importance=6 if kind == "attack" else 5)
    return rating, lines


async def npc_angle_for_card(db: AsyncSession, show: ShowDB, booked_ids: set[str]) -> tuple | None:
    """The hottest feud whose two sides aren't already in a match tonight: (kind, a, b)."""
    feuds = list((await db.scalars(select(StorylineDB).options(selectinload(StorylineDB.participants)).where(StorylineDB.federation_id == show.federation_id, StorylineDB.status.in_(["active", "climax"]), StorylineDB.storyline_type.in_(sl_kinds())).order_by(StorylineDB.heat.desc()))).all())
    for feud in feuds:
        ids = [p.wrestler_id for p in feud.participants[:2]]
        if len(ids) < 2 or set(ids) & booked_ids:
            continue
        a, b = await db.get(GameWrestlerDB, ids[0]), await db.get(GameWrestlerDB, ids[1])
        if a is None or b is None or a.is_injured or b.is_injured:
            continue
        kind = "attack" if feud.status == "climax" else "backstage"
        return kind, a, b
    return None


def sl_kinds() -> list[str]:
    from game_service.storyline_service import BLOWOFF_TYPES
    return sorted(BLOWOFF_TYPES)
