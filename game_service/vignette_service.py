"""Debut vignettes: build anticipation for a new signing before their first match.

A player-run promotion can start a run of vignettes for someone on its
roster who hasn't wrestled on its shows yet. Each televised show the
promotion runs (weekly shows and PPVs, not house shows) airs one vignette,
and each adds anticipation: 15 points plus twice the show's star rating, so
a vignette on a good show lands harder. Anticipation tops out at 100.

The run is planned for one to six weeks. Once its planned vignettes have
aired the crowd waits; every show after that without the debut costs 5
points, because a tease that drags stops working.

When the wrestler finally wrestles on one of the promotion's shows, the run
ends in a debut: popularity rises by an eighth of the anticipation (up to
12) and morale by 5, and the debut goes in the news. A debut with no
vignettes aired gets nothing extra. A run can be called off.

Nothing here draws from ``random``: a seeded world plays the same with or
without vignettes, apart from the vignettes themselves.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from game_service import house_shows
from models.game_models import (
    ContractDB, DebutVignetteDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB,
)

MIN_WEEKS, MAX_WEEKS = 1, 6
BASE_GAIN = 15
RATING_GAIN = 2
CAP = 100
OVERDUE_DECAY = 5
POP_DIVISOR = 8
MAX_POP = 12
DEBUT_MORALE = 5
RUNNING = "running"


class VignetteError(ValueError):
    """A run of vignettes that can't start or stop."""


async def _on_roster(db: AsyncSession, fed_id: str, wrestler_id: str) -> bool:
    return (await db.scalar(
        select(ContractDB.id).where(
            ContractDB.federation_id == fed_id, ContractDB.wrestler_id == wrestler_id,
            ContractDB.status == "active",
        ).limit(1)
    )) is not None


async def has_wrestled_for(db: AsyncSession, fed_id: str, wrestler_id: str) -> bool:
    """Has this wrestler been in a completed match on one of the promotion's shows?"""
    return (await db.scalar(
        select(MatchParticipantDB.id)
        .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .where(
            MatchParticipantDB.wrestler_id == wrestler_id, ShowDB.federation_id == fed_id,
            MatchDB.is_completed.is_(True),
        )
        .limit(1)
    )) is not None


async def start(
    db: AsyncSession, fed: GameFederationDB, wrestler: GameWrestlerDB, weeks: int, today: str,
) -> DebutVignetteDB:
    if not MIN_WEEKS <= int(weeks) <= MAX_WEEKS:
        raise VignetteError(f"A run of vignettes is {MIN_WEEKS} to {MAX_WEEKS} weeks.")
    if wrestler.world_id != fed.world_id or not wrestler.is_active or not await _on_roster(db, fed.id, wrestler.id):
        raise VignetteError(f"{wrestler.name} isn't on your roster.")
    if await has_wrestled_for(db, fed.id, wrestler.id):
        raise VignetteError(f"{wrestler.name} has already wrestled on your shows.")
    existing = await db.scalar(
        select(DebutVignetteDB.id)
        .filter_by(federation_id=fed.id, wrestler_id=wrestler.id, status=RUNNING)
        .limit(1)
    )
    if existing:
        raise VignetteError(f"{wrestler.name}'s vignettes are already running.")
    row = DebutVignetteDB(world_id=fed.world_id, federation_id=fed.id, wrestler_id=wrestler.id,
                          started_on=today, weeks=int(weeks), aired=0, anticipation=0, status=RUNNING,
                          log=[])
    db.add(row)
    await db.flush()
    return row


def cancel(db: AsyncSession, row: DebutVignetteDB, today: str) -> DebutVignetteDB:
    if row.status != RUNNING:
        raise VignetteError("Those vignettes have already ended.")
    row.status, row.ended_on = "canceled", today
    return row


async def on_show(
    db: AsyncSession, show: ShowDB, fed: Optional[GameFederationDB], segments: List[ShowSegmentDB],
    log_event: Optional[Callable] = None,
) -> List[str]:
    """After a show: debut anyone with a running campaign who wrestled on it, and air a vignette for the rest."""
    if fed is None or fed.is_npc is not False:
        return []
    rows = list((await db.scalars(
        select(DebutVignetteDB)
        .where(DebutVignetteDB.federation_id == fed.id, DebutVignetteDB.status == RUNNING)
        .order_by(DebutVignetteDB.started_on, DebutVignetteDB.id)
    )).all())
    if not rows:
        return []
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    on_card = (
        set((await db.scalars(
            select(MatchParticipantDB.wrestler_id)
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .where(MatchParticipantDB.match_id.in_(match_ids), MatchDB.is_completed.is_(True))
        )).all())
        if match_ids else set()
    )
    televised = not house_shows.is_house(show)
    lines = []
    for row in rows:
        wrestler = await db.get(GameWrestlerDB, row.wrestler_id)
        if wrestler is None:
            continue
        if row.wrestler_id in on_card:
            lines.append(_debut(row, wrestler, show, log_event))
        elif televised:
            _air(row, show)
    return lines


def _air(row: DebutVignetteDB, show: ShowDB) -> None:
    if row.aired >= row.weeks:
        row.anticipation = max(0, (row.anticipation or 0) - OVERDUE_DECAY)
        note = "overdue"
    else:
        gain = BASE_GAIN + int(round((show.overall_rating or 0) * RATING_GAIN))
        row.anticipation = min(CAP, (row.anticipation or 0) + gain)
        note = "aired"
    row.aired = (row.aired or 0) + 1
    row.log = [*(row.log or []), {"show_id": show.id, "show": show.name, "date": show.game_date, "note": note,
                                 "anticipation": row.anticipation}]


def debut_pop(anticipation: int) -> int:
    return min(MAX_POP, (anticipation or 0) // POP_DIVISOR)


def _debut(row: DebutVignetteDB, wrestler: GameWrestlerDB, show: ShowDB, log_event: Optional[Callable]) -> str:
    pop = debut_pop(row.anticipation) if row.aired else 0
    wrestler.popularity = min(100, (wrestler.popularity or 50) + pop)
    if pop:
        wrestler.morale = min(100, (wrestler.morale if wrestler.morale is not None else 75) + DEBUT_MORALE)
    row.status, row.ended_on, row.pop_gain = "debuted", show.game_date, pop
    aired = row.aired or 0
    line = (f"{wrestler.name} debuted on {show.name} after {aired} vignette{'s' if aired != 1 else ''}"
            + (f", and the crowd was ready (+{pop} popularity)." if pop else "."))
    if log_event is not None:
        log_event("debut", line, [wrestler.id, show.federation_id], 6 if pop >= 6 else 4)
    return line


async def serialize(db: AsyncSession, row: DebutVignetteDB) -> Dict:
    wrestler = await db.get(GameWrestlerDB, row.wrestler_id)
    return {"id": row.id, "wrestler_id": row.wrestler_id, "wrestler": wrestler.name if wrestler else None,
            "started_on": row.started_on, "weeks": row.weeks, "aired": row.aired, "anticipation": row.anticipation,
            "status": row.status, "ended_on": row.ended_on, "pop_gain": row.pop_gain,
            "overdue": row.status == RUNNING and (row.aired or 0) >= row.weeks,
            "debut_pop_now": debut_pop(row.anticipation) if row.aired else 0, "log": row.log or []}


async def listing(db: AsyncSession, fed: GameFederationDB) -> Dict:
    rows = list((await db.scalars(
        select(DebutVignetteDB)
        .where(DebutVignetteDB.federation_id == fed.id)
        .order_by(DebutVignetteDB.started_on.desc(), DebutVignetteDB.id)
        .limit(20)
    )).all())
    eligible = []
    if fed.is_npc is False:
        running = {r.wrestler_id for r in rows if r.status == RUNNING}
        ids = list((await db.scalars(
            select(ContractDB.wrestler_id)
            .where(ContractDB.federation_id == fed.id, ContractDB.status == "active")
        )).all())
        wrestlers = (
            list((await db.scalars(
                select(GameWrestlerDB)
                .where(GameWrestlerDB.id.in_(ids), GameWrestlerDB.is_active.isnot(False))
                .order_by(GameWrestlerDB.name)
            )).all())
            if ids else []
        )
        for w in wrestlers:
            if w.id not in running and not await has_wrestled_for(db, fed.id, w.id):
                eligible.append({"wrestler_id": w.id, "name": w.name})
    return {"federation_id": fed.id, "runs": [await serialize(db, r) for r in rows], "eligible": eligible,
            "weeks": [MIN_WEEKS, MAX_WEEKS]}
