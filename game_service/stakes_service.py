"""Stakes matches: loser leaves town, career against career, hair against hair.

A singles match can carry stakes that bite when it's over:

* **Loser leaves town**: the loser is gone for 30 days and can't be booked.
  Any title they hold in the promotion is vacated. They come back to a pop.
* **Career against career**: the loser retires for good, contracts ended and
  titles vacated, the same way any retirement works.
* **Hair against hair**: the loser is shaved bald in the ring; it costs them
  popularity and morale and gives the winner a lift.

Stakes need exactly two wrestlers and a winner; a draw settles nothing. A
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

from sqlalchemy.orm import Session

from models.game_models import (
    GameNarrativeLogDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PlayerDB,
)

LEAVES_TOWN, CAREER, HAIR = "loser_leaves_town", "career", "hair"
KINDS: Dict[str, str] = {LEAVES_TOWN: "Loser Leaves Town", CAREER: "Career vs Career", HAIR: "Hair vs Hair"}
PLAYER_PROTECTED = (LEAVES_TOWN, CAREER)

LEAVE_DAYS = 30
LEFT_TOWN_PLAN = "left_town"
RETURN_POP = 5
WINNER_POP = {LEAVES_TOWN: 4, CAREER: 6, HAIR: 3}
HAIR_LOSER_POP = -4
HAIR_LOSER_MORALE = -8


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
    if len(parts) != 2:
        raise StakesError("Stakes need a one-on-one match.")
    ids = [p.wrestler_id for p in parts]
    if kind in PLAYER_PROTECTED:
        controlled = db.query(PlayerDB).filter(PlayerDB.wrestler_id.in_(ids)).first()
        if controlled is not None:
            name = db.get(GameWrestlerDB, controlled.wrestler_id).name
            raise StakesError(f"{name} is a player's wrestler; only hair can be on the line for them.")
    stakes = {"kind": kind, "label": KINDS[kind]}
    match.notes = {**(match.notes or {}), "stakes": stakes}
    if not (match.stipulation or "").strip():
        match.stipulation = KINDS[kind]
    return stakes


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
    if not stakes or stakes.get("result") or len(winners) != 1 or len(losers) != 1:
        return None
    from game_service.wrestler_lifecycle_service import retire_wrestler, vacate_wrestler_titles
    winner = db.get(GameWrestlerDB, winners[0].wrestler_id)
    loser = db.get(GameWrestlerDB, losers[0].wrestler_id)
    if winner is None or loser is None:
        return None
    kind = stakes["kind"]
    winner.popularity = _clamp((winner.popularity or 50) + WINNER_POP.get(kind, 0))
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
        loser.popularity = _clamp((loser.popularity or 50) + HAIR_LOSER_POP)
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
    wrestler.popularity = _clamp((wrestler.popularity or 50) + RETURN_POP)
    return f"{wrestler.name} is back in town, and the crowd is ready for them."
