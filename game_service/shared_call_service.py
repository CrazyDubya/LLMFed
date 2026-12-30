"""Two wrestler players in the same match call it together, in secret.

When players sit on both sides of a match, a pick is sealed: it isn't rolled until
the other one has picked the same beat, and neither sees what the other chose. Each
can pick ahead, so nobody has to be online at the same time. Once both picks for a
beat are in, they play off each other:

* one goes big while the other gives: the big move is likelier and the crowd loves it;
* both go big: a spectacle if both land, a collision if neither does;
* both give: nobody leads and it drags;
* a cheat against someone selling makes a proper villain; two cheats are a mess;
* waiting to counter pays off against someone who goes for their finisher.

Picks still sealed when the show runs are played on their own, the way a single
player's calls are.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from game_service import notification_service
from game_service import play_match_service as play
from models.game_models import (
    GameWrestlerDB, MatchDB, MatchParticipantDB, PlayedMatchDB, PlayerDB, ShowDB, WorldDB,
)

GIVE = {"feel_out", "sell", "grab_rope"}
BIG = {"fly", "high_risk", "signature", "kick_out", "finisher"}
SET_UP = 0.2      # a big move is likelier when the other one is giving
READ = 0.25       # waiting for the counter against the finisher
WATCHED = -0.3    # the referee is watching when both cheat
# What two players' crowd can add up to, in stars.
MIN_SWING, MAX_SWING = -0.4, 0.7


def _style(call: str) -> str:
    return "cheat" if call == "cheat" else "give" if call in GIVE else "big" if call in BIG else "fight"


def other_player(db: Session, match: MatchDB, wrestler_id: str) -> Optional[GameWrestlerDB]:
    """The other player's wrestler, when there are exactly two players in the match and they're opponents."""
    parts = {p.wrestler_id: p for p in db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")}
    me = parts.get(wrestler_id)
    played = [wid for (wid,) in db.query(PlayerDB.wrestler_id).filter(
        PlayerDB.world_id == match.world_id, PlayerDB.is_active.is_(True), PlayerDB.wrestler_id.in_(parts))
        if wid != wrestler_id]
    if len(played) != 1 or (me is not None and me.booked_team is not None
                            and parts[played[0]].booked_team == me.booked_team):
        return None
    return db.get(GameWrestlerDB, played[0])


def seal(beat: dict, call: dict, label: str, them: GameWrestlerDB) -> Dict[str, Any]:
    return {"beat": beat["key"], "title": beat["title"], "call": call["key"], "label": label, "success": None,
            "edge": 0, "crowd": 0, "sealed": True, "line": f"Sealed until {them.name} picks theirs."}


def _nudge(mine: str, theirs: str) -> float:
    a, b = _style(mine), _style(theirs)
    if a == "big" and b == "give":
        return SET_UP
    if {mine, theirs} == {"counter", "finisher"}:
        return READ if mine == "counter" else -READ
    return WATCHED if a == b == "cheat" else 0.0


def _together(mine: str, theirs: str, won: Optional[bool], they_won: Optional[bool]) -> tuple[int, str]:
    """How the two picks went over with the crowd, for each of the two: (crowd, line)."""
    a, b = _style(mine), _style(theirs)
    styles, landed = {a, b}, [x for x in (won, they_won) if x]
    if {mine, theirs} == {"counter", "finisher"}:
        return (1, "One went for it and the other was waiting.")
    if styles == {"big", "give"}:
        return (1, "You set each other up perfectly.") if landed else (0, "The set-up was there, but the move wasn't.")
    if a == b == "big":
        return ((2, "You traded your biggest shots and both landed.") if len(landed) == 2
                else (-1, "You both went big at once and got in each other's way.") if not landed else (0, ""))
    if a == b == "give":
        return (-1, "You both waited for the other to lead.")
    if a == b == "cheat":
        return (-1, "You both cheated and it turned into a mess.")
    if styles == {"cheat", "give"} and landed:
        return (1, "They hated the cheat, which was the point.")
    if a == b == "fight" and len(landed) == 2:
        return (1, "You went back and forth and the crowd bit on all of it.")
    return (0, "")


def _play(db: Session, world: WorldDB, show: ShowDB, me: GameWrestlerDB, opp: Optional[GameWrestlerDB], entry: dict,
          nudge: float = 0.0) -> dict:
    """Roll one sealed pick."""
    call = next(c for b in play.BEATS if b["key"] == entry["beat"] for c in b["calls"] if c["key"] == entry["call"])
    success, (edge, crowd) = play.roll_call(db, world, show, me, opp, entry["beat"], call, nudge)
    return {**{k: v for k, v in entry.items() if k != "sealed"}, "success": success, "edge": edge, "crowd": crowd,
            "line": play.outcome_line(call, success, me, opp)}


def _save(row: PlayedMatchDB, beats: list) -> None:
    row.beats = beats
    row.edge = sum(b["edge"] for b in beats)
    row.crowd = sum(b["crowd"] for b in beats)


def resolve(db: Session, world: WorldDB, show: ShowDB, a: PlayedMatchDB, b: PlayedMatchDB) -> int:
    """Play every beat both have picked. Returns how many it played."""
    one, two = db.get(GameWrestlerDB, a.wrestler_id), db.get(GameWrestlerDB, b.wrestler_id)
    mine, theirs, count = list(a.beats or []), list(b.beats or []), 0
    for i, (x, y) in enumerate(zip(mine, theirs)):
        if not x.get("sealed") or not y.get("sealed"):
            continue
        x, y = (_play(db, world, show, one, two, x, _nudge(x["call"], y["call"])),
                _play(db, world, show, two, one, y, _nudge(y["call"], x["call"])))
        crowd, line = _together(x["call"], y["call"], x["success"], y["success"])
        for entry, other in ((x, y), (y, x)):
            entry["crowd"] += crowd
            entry["theirs"] = other["label"]
            entry["together"] = line or None
        mine[i], theirs[i], count = x, y, count + 1
    if count:
        _save(a, mine)
        _save(b, theirs)
    return count


def after_pick(db: Session, world: WorldDB, match: MatchDB, show: ShowDB, row: PlayedMatchDB,
               them: GameWrestlerDB) -> None:
    """A sealed pick is in: play what's ready, and tell the other player the first time."""
    other = play.played(db, match.id, str(them.id))
    if other is not None:
        resolve(db, world, show, row, other)
    if other is None or not other.beats:
        me = db.get(GameWrestlerDB, row.wrestler_id)
        notification_service.notify_players(
            db, str(world.id), "request", f"{me.name} is calling your match",
            f"Pick your moments for {show.name} on {show.game_date} before the bell. Your picks play off theirs.",
            wrestler_ids=[them.id], link=notification_service.WRESTLER, key=f"call-together:{match.id}")


def open_sealed(db: Session, match: MatchDB, calls: list[PlayedMatchDB]) -> None:
    """The bell is about to ring: picks nobody answered are played alone. ``calls`` is ``play.for_match``."""
    rows = [r for r in calls if any(b.get("sealed") for b in r.beats)]
    if not rows:
        return
    world, show = db.get(WorldDB, match.world_id), play.show_of(db, match)
    if world is None or show is None:
        return
    for row in rows:
        me, opp = db.get(GameWrestlerDB, row.wrestler_id), play.opponent(db, match, row.wrestler_id)
        _save(row, [_play(db, world, show, me, opp, b) if b.get("sealed") else b for b in row.beats])
    db.flush()


def status(db: Session, match: MatchDB, wrestler_id: str) -> Optional[Dict[str, Any]]:
    """Who you're calling it with and how far they've got, never what they picked."""
    them = other_player(db, match, wrestler_id)
    if them is None:
        return None
    row = play.played(db, match.id, str(them.id))
    return {"wrestler_id": them.id, "name": them.name, "picked": len(row.beats or []) if row else 0}
