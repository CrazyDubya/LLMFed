"""Team name generator: three suggested names for a tag team, and renaming it.

Suggestions come from the partners' ring styles (``tag_team_data`` pools),
their hometowns ("The Chicago Connection", or "The Midwest Express" when both
come from the same region) and their surnames ("Vale & Thorne"). They are
worked out from the partners' names and stats, so the same pair always gets
the same three, and none of them is a name a team in the world already uses.

A promoter can give one of their teams (both partners signed to them) any
name of 3 to 60 characters that no other team in the world has. Cards and
show pages then call the team by that name.
"""

from __future__ import annotations

import hashlib
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from core_engine.crowd import home_region
from game_service.tag_team_data import TAG_TEAM_NAMES, _classify_style
from models.game_models import ContractDB, GameWrestlerDB, TagTeamDB, WrestlerStatsDB

SUGGESTIONS = 3
MIN_LEN, MAX_LEN = 3, 60
HOMETOWN_PATTERNS = ("The {place} Connection", "{place} Pride", "The Pride of {place}")
REGION_PATTERNS = ("The {place} Express", "{place} Thunder")


class TeamNameError(ValueError):
    """A name a team can't take."""


def _h(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256(":".join(parts).encode()).digest()[:8], "big")


def _surname(name: str) -> str:
    parts = [p for p in (name or "").replace('"', " ").split() if p[:1].isalpha()]
    return parts[-1] if parts else (name or "?")


def _used(db: Session, world_id: str, except_id: Optional[str] = None) -> set:
    q = db.query(TagTeamDB.id, TagTeamDB.name).filter(TagTeamDB.world_id == world_id)
    return {n.strip().lower() for tid, n in q if n and tid != except_id}


def suggest(db: Session, world_id: str, w1: GameWrestlerDB, w2: GameWrestlerDB,
            except_team_id: Optional[str] = None) -> List[str]:
    used = _used(db, world_id, except_team_id)
    key = ":".join(sorted([w1.name or "", w2.name or ""]))
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_([w1.id, w2.id]))}
    s1, s2 = _classify_style(stats.get(w1.id)), _classify_style(stats.get(w2.id))
    style_pool = list(TAG_TEAM_NAMES.get(s1 if s1 == s2 else "mixed", [])) + list(TAG_TEAM_NAMES["generic"])

    candidates: List[str] = []
    towns = [(w.hometown or "").split(",")[0].strip() for w in (w1, w2)]
    regions = [home_region(w.hometown) for w in (w1, w2)]
    if towns[0] and towns[0] == towns[1]:
        candidates += [p.format(place=towns[0]) for p in HOMETOWN_PATTERNS]
    elif regions[0] and regions[0] == regions[1] and regions[0] != "International":
        candidates += [p.format(place=regions[0]) for p in REGION_PATTERNS]
    else:
        for town in towns:
            if town:
                candidates.append(HOMETOWN_PATTERNS[_h("town", key, town) % len(HOMETOWN_PATTERNS)].format(place=town))
    start = _h("style", key) % max(1, len(style_pool))
    rotated = style_pool[start:] + style_pool[:start]
    a, b = sorted([_surname(w1.name), _surname(w2.name)])
    surnames = [f"{a} & {b}", f"The {a}-{b} Connection"]

    picks: List[str] = []
    # One from each source first, then fill from the styles.
    for source in (rotated, candidates, surnames, rotated, surnames):
        for name in source:
            if name.strip().lower() not in used and name not in picks:
                picks.append(name)
                break
        if len(picks) == SUGGESTIONS:
            return picks
    for name in rotated + candidates + surnames:
        if len(picks) == SUGGESTIONS:
            break
        if name.strip().lower() not in used and name not in picks:
            picks.append(name)
    return picks


def _signed(db: Session, federation_id: str) -> set:
    return {wid for (wid,) in db.query(ContractDB.wrestler_id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active")}


def teams(db: Session, federation_id: str, world_id: str) -> Dict:
    signed = _signed(db, federation_id)
    rows = (db.query(TagTeamDB).filter(TagTeamDB.world_id == world_id, TagTeamDB.is_active.is_(True))
            .order_by(TagTeamDB.name).all())
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_({r.wrestler1_id for r in rows} | {r.wrestler2_id for r in rows}))} if rows else {}
    out = []
    for t in rows:
        if t.wrestler1_id not in signed or t.wrestler2_id not in signed:
            continue
        w1, w2 = people.get(t.wrestler1_id), people.get(t.wrestler2_id)
        if w1 is None or w2 is None:
            continue
        out.append({"team_id": t.id, "name": t.name, "partners": [w1.name, w2.name],
                    "suggestions": suggest(db, world_id, w1, w2, except_team_id=t.id)})
    return {"federation_id": federation_id, "teams": out}


def rename(db: Session, team: TagTeamDB, federation_id: str, name: str) -> TagTeamDB:
    clean = " ".join((name or "").split())
    if not MIN_LEN <= len(clean) <= MAX_LEN:
        raise TeamNameError(f"A team name is {MIN_LEN} to {MAX_LEN} characters.")
    signed = _signed(db, federation_id)
    if team.wrestler1_id not in signed or team.wrestler2_id not in signed or not team.is_active:
        raise TeamNameError("That team isn't one of yours.")
    taken = db.query(TagTeamDB.id).filter(TagTeamDB.world_id == team.world_id, TagTeamDB.id != team.id,
                                          func.lower(TagTeamDB.name) == clean.lower()).first()
    if taken:
        raise TeamNameError(f"Another team is already called {clean}.")
    team.name = clean
    return team


def team_for(db: Session, wrestler_ids: List[str]) -> Optional[TagTeamDB]:
    """The active team made of exactly these two wrestlers, if any."""
    if len(set(wrestler_ids)) != 2:
        return None
    a, b = wrestler_ids
    return db.query(TagTeamDB).filter(
        TagTeamDB.is_active.is_(True),
        ((TagTeamDB.wrestler1_id == a) & (TagTeamDB.wrestler2_id == b))
        | ((TagTeamDB.wrestler1_id == b) & (TagTeamDB.wrestler2_id == a))).first()
