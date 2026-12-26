"""Road agents: old hands who lay out matches before the bell.

A promoter hires up to :data:`MOST` of them, from the retired and from the
veterans on their own roster. Each has one speciality, taken from what they
were best at in the ring, and is paid :data:`WAGE` a week. The promoter gives
an agent up to :data:`A_NIGHT` matches on a card.

What an agent adds depends on how well they read a match (their ring
psychology) and whether this one is their kind of match:

* their speciality: up to :data:`BEST` of a star;
* anything else: a third of that.

A veteran can't lay out a match they're in. An agent who's gone by the time of
the show just isn't there. The hires are a per-world note; who lays out which
match is on the match.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
    WrestlerRelationshipDB, WrestlerStatsDB,
)
from models.ids import stable_key

KEY = "road_agents"
MOST, A_NIGHT, WAGE = 3, 2, 600.0
BEST, OTHER = 0.35, 1 / 3
VETERAN_YEARS, LEAST_PSYCHOLOGY = 15, 50
OFFERED = 8

SPECIALITIES: Dict[str, Dict[str, str]] = {
    "technical": {"label": "Mat wrestling", "for": "two good technicians"},
    "flying": {"label": "High flying", "for": "people who leave their feet"},
    "big": {"label": "Big men", "for": "heavyweights over 115 kg"},
    "rough": {"label": "Rough stuff", "for": "matches with weapons, cages or no rules"},
    "teams": {"label": "Tag teams", "for": "tag matches and crowds of people"},
    "feuds": {"label": "Grudges", "for": "people who already hate each other"},
}
ROUGH_WORDS = ("no dq", "hardcore", "street", "cage", "cell", "ladder", "table", "chair", "last man", "i quit", "barbed", "strap", "extreme")


class RoadAgentError(ValueError):
    """Can't be done; the text says why."""


def _all(db: Session, world_id: str) -> Dict[str, List[Dict[str, str]]]:
    return {fid: list(hired) for fid, hired in world_notes.load(db, world_id, KEY).items()}


def speciality(wrestler: GameWrestlerDB, stats: Optional[WrestlerStatsDB]) -> str:
    """What they'd be best at teaching, from what they were best at."""
    if stats is None:
        return "feuds"
    scores = {
        "technical": max(stats.technical or 0, stats.submission or 0),
        "flying": stats.aerial or 0,
        "big": (stats.power or 0) - (0 if (wrestler.weight_kg or 100) >= 115 else 15),
        "rough": max(stats.brawling or 0, 40 + max(stats.cage_specialist or 0, stats.ladder_specialist or 0, stats.hardcore_specialist or 0)),
        "teams": stats.selling or 0,
        "feuds": ((stats.charisma or 0) + (stats.mic_skill or 0)) / 2,
    }
    return max(sorted(scores), key=lambda k: scores[k])


def _person(wrestler: GameWrestlerDB, stats: Optional[WrestlerStatsDB]) -> Dict[str, Any]:
    kind = speciality(wrestler, stats)
    reads = (stats.psychology or 0) if stats is not None else 0
    return {"id": wrestler.id, "name": wrestler.name, "speciality": kind, "label": SPECIALITIES[kind]["label"],
            "suits": SPECIALITIES[kind]["for"], "reads": reads, "worth": round(BEST * reads / 100, 2),
            "retired": not wrestler.is_active}


def _willing(db: Session, world_id: str, federation_id: str) -> List[Tuple[GameWrestlerDB, WrestlerStatsDB]]:
    """The retired, and this promotion's own veterans, who read a match well enough, best first."""
    signed = db.query(ContractDB.wrestler_id).filter(
        ContractDB.world_id == world_id, ContractDB.federation_id == federation_id, ContractDB.status == "active")
    rows = db.query(GameWrestlerDB, WrestlerStatsDB).join(WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).filter(
        GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_npc.is_(True), WrestlerStatsDB.psychology >= LEAST_PSYCHOLOGY,
        (GameWrestlerDB.is_active.is_(False) & GameWrestlerDB.retirement_date.isnot(None))
        | (GameWrestlerDB.id.in_(signed) & (GameWrestlerDB.experience_years >= VETERAN_YEARS))).all()
    return sorted(((w, s) for w, s in rows), key=lambda r: (-(r[1].psychology or 0), r[0].name, stable_key(r[0].id)))


def hire(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, log_event: Callable) -> None:
    everybody = _all(db, world.id)
    mine = everybody.get(federation_id, [])
    if len(mine) >= MOST:
        raise RoadAgentError(f"You have {MOST} road agents. Let one go first.")
    boss = next((fid for fid, hired in everybody.items() if any(a["id"] == wrestler_id for a in hired)), None)
    if boss is not None:
        raise RoadAgentError("They already work for you." if boss == federation_id else "They're laying out matches for somebody else.")
    found = next((w for w, _s in _willing(db, world.id, federation_id) if w.id == wrestler_id), None)
    if found is None:
        raise RoadAgentError("They aren't looking for that kind of work.")
    everybody[federation_id] = [*mine, {"id": wrestler_id, "since": world.current_game_date}]
    world_notes.save(db, world.id, KEY, everybody)
    fed = db.get(GameFederationDB, federation_id)
    log_event("road_agent", f"{found.name} joins {fed.name} as a road agent.", [found.id, federation_id], 4)


def let_go(db: Session, world: WorldDB, federation_id: str, wrestler_id: str) -> None:
    everybody = _all(db, world.id)
    mine = everybody.get(federation_id, [])
    left = [a for a in mine if a["id"] != wrestler_id]
    if len(left) == len(mine):
        raise RoadAgentError("They don't work for you.")
    everybody[federation_id] = left
    world_notes.save(db, world.id, KEY, everybody)


def _works_for(db: Session, world_id: str, federation_id: str) -> List[str]:
    """The agents still here: a veteran who left the promotion without retiring took the job with them."""
    hired = [a["id"] for a in _all(db, world_id).get(federation_id, [])]
    if not hired:
        return []
    signed = {wid for (wid,) in db.query(ContractDB.wrestler_id).filter(
        ContractDB.wrestler_id.in_(hired), ContractDB.federation_id == federation_id, ContractDB.status == "active")}
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(hired))}
    return [i for i in hired if i in people and (not people[i].is_active or i in signed)]


def _matches(db: Session, show_id: str) -> List[MatchDB]:
    return db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show_id).order_by(ShowSegmentDB.position, ShowSegmentDB.id).all()


def assigned(match: Optional[MatchDB]) -> Optional[str]:
    value = (match.notes or {}).get("road_agent") if match is not None else None
    return value.get("id") if isinstance(value, dict) else None


def assign(db: Session, show: ShowDB, match_id: str, wrestler_id: Optional[str]) -> None:
    """Give a match on this card to an agent, or take it back with None."""
    card = _matches(db, show.id)
    match = next((m for m in card if m.id == match_id), None)
    if match is None:
        raise RoadAgentError("That match isn't on this card.")
    if match.is_completed or show.is_completed:
        raise RoadAgentError("That one's already been wrestled.")
    notes = {k: v for k, v in (match.notes or {}).items() if k != "road_agent"}
    if wrestler_id is not None:
        if wrestler_id not in _works_for(db, show.world_id, show.federation_id):
            raise RoadAgentError("They don't work for you.")
        if db.query(MatchParticipantDB.id).filter_by(match_id=match_id, wrestler_id=wrestler_id).first():
            raise RoadAgentError("They can't lay out a match they're in.")
        if sum(1 for m in card if m.id != match_id and assigned(m) == wrestler_id) >= A_NIGHT:
            raise RoadAgentError(f"An agent can lay out {A_NIGHT} matches a night.")
        notes["road_agent"] = {"id": wrestler_id}
    match.notes = notes or None
    db.flush()


def suits(db: Session, match: MatchDB, kind: str) -> bool:
    """Whether this is that agent's kind of match."""
    ids = [w for (w,) in db.query(MatchParticipantDB.wrestler_id).filter_by(match_id=match.id, role="competitor")]
    if not ids:
        return False
    if kind == "teams":
        return len(ids) > 2
    if kind == "rough":
        words = f"{match.match_type or ''} {match.stipulation or ''}".replace("_", " ").lower()
        return any(word in words for word in ROUGH_WORDS)
    if kind == "feuds":
        return db.query(WrestlerRelationshipDB.id).filter(
            WrestlerRelationshipDB.world_id == match.world_id, WrestlerRelationshipDB.wrestler1_id.in_(ids),
            WrestlerRelationshipDB.wrestler2_id.in_(ids), WrestlerRelationshipDB.rivalry_heat >= 40).first() is not None
    if kind == "big":
        weights = [w or 100 for (w,) in db.query(GameWrestlerDB.weight_kg).filter(GameWrestlerDB.id.in_(ids))]
        return sum(weights) / len(weights) >= 115
    skill = WrestlerStatsDB.technical if kind == "technical" else WrestlerStatsDB.aerial
    values = [v or 0 for (v,) in db.query(skill).filter(WrestlerStatsDB.wrestler_id.in_(ids))]
    return bool(values) and sum(values) / len(values) >= 60


def lay_out(db: Session, show: ShowDB, match: MatchDB, stars: float) -> Tuple[float, Optional[str]]:
    """The match's rating with the agent's work in it, and a line about it."""
    agent_id = assigned(match)
    if agent_id is None or agent_id not in _works_for(db, show.world_id, show.federation_id):
        return stars, None
    agent = db.get(GameWrestlerDB, agent_id)
    person = _person(agent, db.query(WrestlerStatsDB).filter_by(wrestler_id=agent_id).first())
    fits = suits(db, match, person["speciality"])
    better = round(min(5.0, stars + person["worth"] * (1 if fits else OTHER)), 2)
    match.notes = {**(match.notes or {}), "road_agent": {
        "id": agent_id, "name": agent.name, "label": person["label"], "suited": fits, "added": round(better - stars, 2)}}
    return better, f"{agent.name} laid this one out" + (", and it was their kind of match." if fits else ".")


def pay(db: Session, world: WorldDB) -> None:
    """The week's wages, on Mondays. Agents who are gone come off the books."""
    everybody = _all(db, world.id)
    changed = False
    for fid, hired in everybody.items():
        here = _works_for(db, world.id, fid)
        fed = db.get(GameFederationDB, fid)
        if fed is not None:
            fed.budget = (fed.budget or 0) - WAGE * len(here)
        if len(here) != len(hired):
            everybody[fid] = [a for a in hired if a["id"] in here]
            changed = True
    if changed:
        world_notes.save(db, world.id, KEY, everybody)


def view(db: Session, world: WorldDB, federation_id: str, show: Optional[ShowDB] = None) -> Dict[str, Any]:
    """Your agents, who else would take the job, and who has which match on a card."""
    mine = _works_for(db, world.id, federation_id)
    taken = {a["id"] for hired in _all(db, world.id).values() for a in hired}
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(mine))} if mine else {}
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(mine))} if mine else {}
    agents = [_person(people[i], stats.get(i)) for i in mine]
    matches = []
    for m in _matches(db, show.id) if show is not None else []:
        if m.is_completed or (m.notes or {}).get("cinematic"):
            continue
        names = [n for (n,) in db.query(GameWrestlerDB.name).join(
            MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id).filter(
            MatchParticipantDB.match_id == m.id, MatchParticipantDB.role == "competitor").order_by(MatchParticipantDB.id)]
        matches.append({"match_id": m.id, "names": names, "agent_id": assigned(m),
                        "suited": [a["id"] for a in agents if suits(db, m, a["speciality"])]})
    return {
        "agents": agents, "most": MOST, "wage": WAGE, "a_night": A_NIGHT, "matches": matches,
        "candidates": [_person(w, s) for w, s in _willing(db, world.id, federation_id) if w.id not in taken][:OFFERED],
    }
