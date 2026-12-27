"""Trouble at the building: about one live night in five, something goes wrong between two segments.

The lights fail, the ring breaks, or somebody in the next match is stuck at the airport.
The promoter gets one choice and the show doesn't go on until they've made it. Every choice
costs something: money, the crowd, or the match. Only live nights have trouble, so a show
that runs by itself is never worse off for it, and a night left half finished carries on as booked.
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import rng
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)
from models.ids import stable_key

ODDS = 0.2
GENERATOR, REPAIR, QUICK_REPAIR, CHARTER = 4_000, 6_000, 2_000, 5_000
WORSE = -0.25                      # stars off a match fought by phone light or on the floor
CROWD_LOW, CROWD_HIGH = 20, 85
PLAIN = ("singles", "tag_team", "triple_threat", "fatal_four_way")  # matches a crew can move to the floor


def _option(key: str, label: str, detail: str) -> Dict[str, str]:
    return {"key": key, "label": label, "detail": detail}


def _gap(world: WorldDB, show: ShowDB, segments: int) -> Optional[int]:
    """Before which segment tonight's trouble comes, if any. The same answer however often it's asked."""
    if segments < 2:
        return None
    with rng.seeded(rng.world_seed(world), f"trouble:{stable_key(show.id)}", world.id):
        roll, gap = random.random(), random.randrange(1, segments)
    return gap if roll < ODDS else None


def _stand_in(db: Session, show: ShowDB, stuck: GameWrestlerDB, busy: set) -> Optional[GameWrestlerDB]:
    """The biggest name on the roster who is fit, in the same division and has the night off."""
    return db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == show.federation_id, ContractDB.status == "active",
        GameWrestlerDB.world_id == show.world_id, GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.is_injured.is_(False), GameWrestlerDB.is_npc.is_(True), GameWrestlerDB.gender == stuck.gender,
        GameWrestlerDB.id.notin_(busy),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).first()


def _kinds(db: Session, show: ShowDB, seg: ShowSegmentDB, after: Optional[ShowSegmentDB], busy: set) -> Dict[str, Dict[str, Any]]:
    """What could go wrong before this segment, ready to show."""
    match = db.get(MatchDB, seg.match_id) if seg.segment_type == "match" and seg.match_id else None
    by_light = "The crowd loves it, and the match suffers a little." if match else "The crowd loves it."
    out: Dict[str, Dict[str, Any]] = {"lights": {
        "line": "The lights have gone out. The whole building is dark.",
        "options": [_option("generator", f"Hire a generator (${GENERATOR:,})", "The show goes on as if nothing happened."),
                    _option("phones", "Go on by phone light", by_light),
                    _option("wait", "Wait for the power", "Free, but the crowd goes cold.")]}}
    if match is None or match.is_completed or match.match_type not in PLAIN:
        return out
    ring = [_option("repair", f"Fix it now (${REPAIR:,})", "The crowd sits through the repair."),
            _option("floor", "Fight on the floor", "The crowd is close and loud. The match suffers a little and everyone in it tires.")]
    if after is not None and after.segment_type != "match":
        ring.append(_option("shuffle", f"Run the next segment while the crew works (${QUICK_REPAIR:,})", "Nobody in the crowd notices."))
    out["ring"] = {"line": "The ring has broken. The middle has dropped a foot.", "options": ring}
    if match.match_type == "singles" and not match.is_title_match:
        for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter_by(match_id=match.id, role="competitor").order_by(
                MatchParticipantDB.wrestler_id):
            who = db.get(GameWrestlerDB, wid)
            stand_in = _stand_in(db, show, who, busy) if who is not None and who.is_npc else None
            if stand_in is not None:
                out["stuck"] = {
                    "line": f"{who.name} is stuck at the airport.", "wrestler_id": who.id, "stand_in_id": stand_in.id,
                    "options": [_option("charter", f"Charter a plane (${CHARTER:,})", f"{who.name} makes it, worn out."),
                                _option("stand_in", f"Send out {stand_in.name}", f"{who.name}'s match goes on without them. The crowd grumbles.")]}
                break
    return out


def strike(db: Session, world: WorldDB, show: ShowDB, state: dict, segments: List[ShowSegmentDB], booked: List[GameWrestlerDB]) -> None:
    """Called between segments of a live night: note tonight's trouble in ``state`` if this is where it comes."""
    done = set(state.get("done", []))
    left = [s for s in segments if s.id not in done]
    if state.get("trouble") or not left or len(done) != _gap(world, show, len(segments)):
        return
    seg = left[0]
    kinds = _kinds(db, show, seg, left[1] if len(left) > 1 else None, {w.id for w in booked})
    with rng.seeded(rng.world_seed(world), f"trouble:kind:{stable_key(show.id)}", world.id):
        kind = random.choice(sorted(kinds))
    state["trouble"] = {"kind": kind, "segment_id": seg.id, "answer": None, **kinds[kind]}


def waiting(state: Optional[dict]) -> bool:
    return bool(state and state.get("trouble") and not state["trouble"]["answer"])


def _crowd(state: dict, by: int) -> None:
    state["momentum"] = max(CROWD_LOW, min(CROWD_HIGH, state.get("momentum", 50) + by))


def _pay(db: Session, show: ShowDB, amount: int) -> None:
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is None or (fed.budget or 0) < amount:
        raise ValueError(f"That costs ${amount:,} and the budget can't cover it")
    fed.budget -= amount


def _people(db: Session, match_id: str) -> List[MatchParticipantDB]:
    return db.query(MatchParticipantDB).filter_by(match_id=match_id, role="competitor").all()


def answer(db: Session, show: ShowDB, state: dict, choice: str, move_next) -> str:
    """Do what the promoter chose. ``move_next()`` runs the segment after next first. Returns what happened, in a line."""
    trouble: Dict[str, Any] = state.get("trouble") or {}
    if not waiting(state):
        raise ValueError("Nothing needs deciding right now")
    if choice not in {o["key"] for o in trouble["options"]}:
        raise ValueError("Pick one of the choices")
    seg = db.get(ShowSegmentDB, trouble["segment_id"])
    costs = {"generator": GENERATOR, "repair": REPAIR, "shuffle": QUICK_REPAIR, "charter": CHARTER}
    if choice in costs:
        _pay(db, show, costs[choice])
    line = ""
    if choice == "generator":
        line = "The generator kicks in and the lights come back."
    elif choice == "phones":
        _crowd(state, 6)
        if seg.segment_type == "match":
            trouble["rating"] = WORSE
        line = "Thousands of phones light the building."
    elif choice == "wait":
        _crowd(state, -8)
        line = "Twenty minutes in the dark, and the crowd has gone quiet."
    elif choice == "repair":
        _crowd(state, -5)
        line = "The crew rebuilds the ring while everyone waits."
    elif choice == "floor":
        _crowd(state, 5)
        trouble["rating"] = WORSE
        for p in _people(db, seg.match_id):
            who = db.get(GameWrestlerDB, p.wrestler_id)
            who.condition = max(10, (100 if who.condition is None else who.condition) - 5)
        line = "They take the match to the floor, in among the crowd."
    elif choice == "shuffle":
        move_next()
        line = "The crew fixes the ring while the show goes on."
    else:
        stuck = db.get(GameWrestlerDB, trouble["wrestler_id"])
        if choice == "charter":
            stuck.condition = max(10, (100 if stuck.condition is None else stuck.condition) - 10)
            line = f"{stuck.name} lands with minutes to spare."
        else:
            stand_in, match = db.get(GameWrestlerDB, trouble["stand_in_id"]), db.get(MatchDB, seg.match_id)
            people = _people(db, match.id)
            for p in people:
                if p.wrestler_id == stuck.id:
                    p.wrestler_id = stand_in.id
            if match.winner_id == stuck.id:  # the one who turned up goes over
                match.winner_id = next(p.wrestler_id for p in people if p.wrestler_id != stand_in.id)
            _crowd(state, -3)
            line = f"{stand_in.name} takes {stuck.name}'s place."
    trouble["answer"], trouble["result"] = choice, line
    return line


def settle(db: Session, seg: ShowSegmentDB, state: dict, ratings: List[float], counted: bool) -> None:
    """After the segment that had the trouble: take what the choice cost off the match."""
    trouble = state.get("trouble") or {}
    off = trouble.get("rating")
    if not off or trouble.get("segment_id") != seg.id:
        return
    match = db.get(MatchDB, seg.match_id) if seg.match_id else None
    if match is None or match.match_rating is None:
        return
    match.match_rating = seg.rating = round(max(0.5, match.match_rating + off), 2)
    if counted:
        ratings[-1] = match.match_rating


def public(state: dict) -> Optional[Dict[str, Any]]:
    """What everyone following the night sees."""
    trouble = state.get("trouble")
    return {k: trouble.get(k) for k in ("kind", "line", "options", "answer", "result", "segment_id")} if trouble else None
