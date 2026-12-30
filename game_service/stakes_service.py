"""Stakes matches: loser leaves town, career against career, hair against hair, and teams on the line.

A singles match can carry stakes that bite when it's over:

* **Loser leaves town**: the loser is gone for 30 days and can't be booked.
  Any title they hold in the promotion is vacated. They come back to a pop.
* **Career against career**: the loser retires for good, contracts ended and
  titles vacated, the same way any retirement works.
* **Hair against hair**: the loser is shaved bald in the ring; it costs them
  popularity and morale and gives the winner a lift.

Teams can put themselves on the line too:

* **Losing team splits**: a tag match between two regular teams. The losers are
  finished as a team and can't be booked on the same side for a year.
* **Losing stable disbands**: a match with one stable on each side (one against one,
  a tag match or War Games). The losing group is over and the winners gain standing.

The rest need exactly two wrestlers. All of them need a winner; a draw settles nothing. A
wrestler a player controls can't put their career or their place in town on
the line (a player's career is theirs to end). If the booker left the
stipulation empty it becomes the stakes' name, so the card, the booth and the
match rating all treat it as a gimmick match.

Stakes live on the match (``matches.notes["stakes"]``) with the result once
settled. Nothing is settled twice.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    GameNarrativeLogDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PlayerDB, StableDB, StableMemberDB,
    WorldStateDB,
)

LEAVES_TOWN, CAREER, HAIR = "loser_leaves_town", "career", "hair"
TEAM_SPLIT, STABLE_DISBANDS = "team_split", "stable_disbands"
GROUP_KINDS = (TEAM_SPLIT, STABLE_DISBANDS)
KINDS: Dict[str, str] = {LEAVES_TOWN: "Loser Leaves Town", CAREER: "Career vs Career", HAIR: "Hair vs Hair",
                         TEAM_SPLIT: "Losing Team Splits", STABLE_DISBANDS: "Losing Stable Disbands"}
PLAYER_PROTECTED = (LEAVES_TOWN, CAREER)

LEAVE_DAYS = 30
LEFT_TOWN_PLAN = "left_town"
RETURN_POP = 5
WINNER_POP = {LEAVES_TOWN: 4, CAREER: 6, HAIR: 3}
HAIR_LOSER_POP = -4
HAIR_LOSER_MORALE = -8
SPLIT_DAYS = 365
SPLIT_KEY = "split_teams"  # world_state: {"id|id": the day they may team again}
GROUP_WINNER_POP = 3
GROUP_LOSER_MORALE = -6
STABLE_WINNER_PRESTIGE = 10


class StakesError(ValueError):
    """Stakes that this match can't carry."""


def _clamp(value: int) -> int:
    return max(0, min(100, value))


def stakes_of(match: Optional[MatchDB]) -> Optional[dict]:
    notes = (match.notes or {}) if match is not None else {}
    stakes = notes.get("stakes") if isinstance(notes, dict) else None
    return dict(stakes) if isinstance(stakes, dict) else None


def _competitors(db: Session, match: MatchDB) -> List[MatchParticipantDB]:
    return (db.query(MatchParticipantDB)
            .filter(MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")
            .order_by(MatchParticipantDB.id).all())


def attach(db: Session, match: MatchDB, kind: Optional[str]) -> Optional[dict]:
    """Put stakes on a booked match. ``None`` or an empty kind does nothing."""
    if not kind:
        return None
    if kind not in KINDS:
        raise StakesError(f"Stakes can be: {', '.join(KINDS.values())}.")
    if match.is_completed:
        raise StakesError("That match has already happened.")
    if stakes_of(match):
        raise StakesError("That match already has stakes.")
    parts = _competitors(db, match)
    return _put_on(match, validate_booking(db, kind, [p.wrestler_id for p in parts], _sides(parts)))


def validate_booking(db: Session, kind: str, ids: List[str], sides: Dict) -> dict:
    """Check the proposed sides before changing either the stakes or the participants."""
    if kind not in KINDS:
        raise StakesError("Unknown stakes")
    if kind in GROUP_KINDS:
        groups = [_group(db, kind, side) for side in sides.values()]
        if len(groups) != 2 or not all(groups) or groups[0].id == groups[1].id:
            raise StakesError("Both sides have to be regular tag teams." if kind == TEAM_SPLIT
                              else "Each side has to come from its own stable.")
        return {"kind": kind, "label": KINDS[kind], "groups": [g.name for g in groups]}
    if len(ids) != 2:
        raise StakesError("Stakes need a one-on-one match.")
    if kind in PLAYER_PROTECTED:
        controlled = db.query(PlayerDB).filter(PlayerDB.wrestler_id.in_(ids)).first()
        if controlled is not None:
            name = db.get(GameWrestlerDB, controlled.wrestler_id).name
            raise StakesError(f"{name} is a player's wrestler; only hair can be on the line for them.")
    return {"kind": kind, "label": KINDS[kind]}


def _put_on(match: MatchDB, stakes: dict) -> dict:
    match.notes = {**(match.notes or {}), "stakes": stakes}
    if not (match.stipulation or "").strip():
        match.stipulation = stakes["label"]
    return stakes


def _sides(parts: List[MatchParticipantDB]) -> Dict:
    """Wrestler ids on each side; in a one-on-one match each is a side of their own."""
    out: Dict = {}
    for p in parts:
        team = getattr(p, "booked_team", None)
        out.setdefault(p.wrestler_id if team is None else team, []).append(p.wrestler_id)
    return out


def _group(db: Session, kind: str, side: List[str]):
    """The team or stable a side belongs to, if it is one."""
    if kind == TEAM_SPLIT:
        from game_service.team_name_service import team_for
        return team_for(db, side)
    rows = db.query(StableDB, func.count(StableMemberDB.wrestler_id)).join(
        StableMemberDB, StableMemberDB.stable_id == StableDB.id).filter(
        StableDB.is_active.is_(True), StableMemberDB.is_active.is_(True), StableMemberDB.wrestler_id.in_(side),
    ).group_by(StableDB.id).order_by(StableDB.id).all()
    return next((stable for stable, members in rows if members == len(side)), None)


def _pair(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def _splits(db: Session, world_id: str) -> Optional[WorldStateDB]:
    return lookups.one(db, WorldStateDB, world_id=world_id, key=SPLIT_KEY)


def split_until(db: Session, world_id: str, today: str) -> Dict[str, str]:
    """Pairs who lost their team in a stakes match and can't team yet: {"id|id": the day they can}."""
    row = _splits(db, world_id)
    return {pair: day for pair, day in ((row.value or {}) if row else {}).items() if day > today}


def check_sides(db: Session, world_id: str, today: str, ids: List[str], teams: List) -> None:
    """Refuse a booking that puts a split team back together too soon."""
    sides = [t for t in teams if t is not None]
    if len(set(sides)) == len(sides):
        return  # nobody has a partner
    apart = split_until(db, world_id, today)
    if not apart:
        return
    for i, a in enumerate(ids):
        for j in range(i + 1, len(ids)):
            day = apart.get(_pair(a, ids[j]))
            if day and teams[i] is not None and teams[i] == teams[j]:
                names = [db.get(GameWrestlerDB, wid).name for wid in (a, ids[j])]
                raise StakesError(f"{names[0]} and {names[1]} lost their team in the ring. They can't team until {day}.")


def _settle_group(db: Session, match: MatchDB, stakes: dict, winners: List[MatchParticipantDB],
                  losers: List[MatchParticipantDB], game_date: str) -> Optional[str]:
    kind = stakes["kind"]
    won, lost = [p.wrestler_id for p in winners], [p.wrestler_id for p in losers]
    winning, beaten = _group(db, kind, won), _group(db, kind, lost)
    if beaten is None:
        return None  # they'd already broken up before the bell
    members = lost
    if kind == TEAM_SPLIT:
        beaten.is_active, beaten.dissolved_date = False, game_date
        back = _after(game_date, SPLIT_DAYS)
        row = _splits(db, match.world_id)
        if row is None:
            row = WorldStateDB(world_id=match.world_id, key=SPLIT_KEY, value={})
            db.add(row)
        row.value = {**{p: d for p, d in (row.value or {}).items() if d > game_date}, _pair(*lost): back}
        line = f"{beaten.name} lost and are finished as a team. They can't team again until {back}."
    else:
        from game_service import stable_service
        members = [m for (m,) in db.query(StableMemberDB.wrestler_id).filter_by(stable_id=beaten.id, is_active=True)]
        stable_service.dissolve_stable(db, beaten.id, game_date, reason="lost a stakes match", commit=False)
        line = f"{beaten.name} lost, and the stable is no more."
        if winning is not None:
            winning.prestige = _clamp((winning.prestige or 0) + STABLE_WINNER_PRESTIGE)
    for wid in won:
        w = db.get(GameWrestlerDB, wid)
        w.popularity = _clamp(unless_none(w.popularity, 50) + GROUP_WINNER_POP)
    for wid in members:
        w = db.get(GameWrestlerDB, wid)
        w.morale = _clamp((w.morale if w.morale is not None else 75) + GROUP_LOSER_MORALE)
    match.notes = {**(match.notes or {}), "stakes": {**stakes, "result": line, "winner_id": won[0],
                                                     "loser_id": lost[0]}}
    db.add(GameNarrativeLogDB(world_id=match.world_id, game_date=game_date, tick=0, event_type="stakes_match",
                              description=line, involved_entities=[*won, *lost], importance=8))
    return line


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _hosting_federation_id(db: Session, match: MatchDB) -> Optional[str]:
    """The promotion whose show the match was on, if it was on one."""
    from models.game_models import ShowDB, ShowSegmentDB
    row = (db.query(ShowDB.federation_id).join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id)
           .filter(ShowSegmentDB.match_id == match.id).first())
    return row[0] if row else None


def settle(db: Session, match: MatchDB, winners: List[MatchParticipantDB], losers: List[MatchParticipantDB],
           game_date: str) -> Optional[str]:
    """Apply a finished match's stakes. Returns the line that says what happened, if anything did."""
    stakes = stakes_of(match)
    if not stakes or stakes.get("result") or not winners or not losers:
        return None
    if stakes["kind"] in GROUP_KINDS:
        return _settle_group(db, match, stakes, winners, losers, game_date)
    if len(winners) != 1 or len(losers) != 1:
        return None
    from game_service.wrestler_lifecycle_service import retire_wrestler, vacate_wrestler_titles
    winner = db.get(GameWrestlerDB, winners[0].wrestler_id)
    loser = db.get(GameWrestlerDB, losers[0].wrestler_id)
    if winner is None or loser is None:
        return None
    kind = stakes["kind"]
    winner.popularity = _clamp(unless_none(winner.popularity, 50) + WINNER_POP.get(kind, 0))
    vacated: List[str] = []
    if kind == LEAVES_TOWN:
        back = _after(game_date, LEAVE_DAYS)
        # Leaving town means leaving the promotion that ran the match, so only its titles go.
        vacated = [t.name for t in vacate_wrestler_titles(db, loser, game_date, reason="left town",
                                                          federation_id=_hosting_federation_id(db, match))]
        loser.is_injured = True
        loser.injury_return_date = back
        loser.injury = {"plan": LEFT_TOWN_PLAN, "weeks": LEAVE_DAYS // 7, "since": game_date,
                        "cause": "lost a loser leaves town match", "body_part": None, "severity": None}
        line = f"{loser.name} lost to {winner.name} and has to leave town until {back}."
    elif kind == CAREER:
        _contracts, titles = retire_wrestler(db, loser, game_date)
        vacated = [t.name for t in titles]
        loser.career_phase = "retired"
        line = f"{winner.name} ended {loser.name}'s career. {loser.name} has wrestled their last match."
    else:
        loser.popularity = _clamp(unless_none(loser.popularity, 50) + HAIR_LOSER_POP)
        loser.morale = _clamp((loser.morale if loser.morale is not None else 75) + HAIR_LOSER_MORALE)
        line = f"{winner.name} beat {loser.name}, and {loser.name} was shaved bald in the ring."
    if vacated:
        line += f" Vacated: {', '.join(vacated)}."
    match.notes = {**(match.notes or {}), "stakes": {**stakes, "result": line, "winner_id": winner.id,
                                                     "loser_id": loser.id}}
    db.add(GameNarrativeLogDB(world_id=match.world_id, game_date=game_date, tick=0, event_type="stakes_match",
                              description=line, involved_entities=[winner.id, loser.id], importance=8))
    return line


def on_return(wrestler: GameWrestlerDB) -> Optional[str]:
    """A wrestler back from leaving town comes back to a pop."""
    wrestler.popularity = _clamp(unless_none(wrestler.popularity, 50) + RETURN_POP)
    return f"{wrestler.name} is back in town, and the crowd is ready for them."
