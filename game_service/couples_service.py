"""On-screen couples: pair two of your wrestlers on television and see where the story goes.

It's a story, told on your shows. The crowd likes it at first: both of them get more popular in every
week they're both on a card, until the act gets old after eight weeks. Somewhere in the first
two months a third wrestler takes an interest. Write that in and you have a jealousy feud. Leave
it out and the couple loses some of its shine. When it's time to end it, they can part as
friends, or one can turn on the other, which starts a hot feud and makes a villain of them.

A couple the crowd has stopped caring about drifts apart by itself, and it's over if either leaves or
retires. Both have to be adults, signed to you and not played by anyone, because a player decides
their own story. The state is one note per world. Computer-run promotions don't do it.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import divisions, feud_template_service, rng, world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchParticipantDB, PlayerDB, PromoDB, ShowDB, ShowSegmentDB, StorylineDB, WorldDB,
)
from models.ids import stable_key

KEY = "couples"
MOST = 2
ADULT = 18
START, FRESH_WEEKS = 50, 8
POP, FIRST_POP = 1, 3
SEEN, UNSEEN, STALE, LEFT_OUT = 6, -8, -12, -10
RIVAL_FROM, RIVAL_TO = 3, 8              # the week somebody else takes an interest
TURN_HEAT = 20


def _all(db: Session, world_id: str) -> Dict[str, Any]:
    """``now`` and ``past``: each promotion's couples."""
    return {"now": {}, "past": {}, **world_notes.load(db, world_id, KEY)}


def _played(db: Session, world_id: str) -> set:
    return {w for (w,) in db.query(PlayerDB.wrestler_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.wrestler_id.isnot(None))}


def _roster(db: Session, fed: GameFederationDB) -> Dict[str, GameWrestlerDB]:
    return {w.id: w for w in db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True))}


def _free(db: Session, world: WorldDB, fed: GameFederationDB, couples: List[Dict[str, Any]]) -> Dict[str, GameWrestlerDB]:
    taken = {c[k] for c in couples for k in ("a", "b")} | _played(db, world.id)
    return {wid: w for wid, w in _roster(db, fed).items() if wid not in taken and (w.age or 0) >= ADULT}


def pair(db: Session, world: WorldDB, fed: GameFederationDB, a_id: str, b_id: str, log_event: Callable) -> None:
    book = _all(db, world.id)
    mine = book["now"].get(fed.id, [])
    if len(mine) >= MOST:
        raise ValueError(f"You can run {MOST} couples at a time.")
    free = _free(db, world, fed, mine)
    if a_id == b_id or a_id not in free or b_id not in free:
        raise ValueError("Pick two of your own wrestlers who aren't in a couple and aren't played by anyone.")
    a, b = free[a_id], free[b_id]
    if any({c["a"], c["b"]} == {a_id, b_id} for c in book["past"].get(fed.id, [])):
        raise ValueError("The crowd has seen that couple before.")
    for w in (a, b):
        w.popularity = min(100, (w.popularity or 0) + FIRST_POP)
    dice = random.Random(f"{rng.world_seed(world)}:couple:{stable_key(a_id)}:{stable_key(b_id)}:{world.current_game_date}")
    mine = [*mine, {"a": a_id, "b": b_id, "since": world.current_game_date, "weeks": 0, "shine": START, "rival": None,
                    "rival_week": dice.randint(RIVAL_FROM, RIVAL_TO), "rival_done": False}]
    book["now"][fed.id] = mine
    world_notes.save(db, world.id, KEY, book)
    log_event("couple", f"{a.name} and {b.name} walked out hand in hand on {fed.name} television.", [a_id, b_id], 4)


def _couple(book: Dict[str, Any], fed_id: str, wrestler_id: str) -> Dict[str, Any]:
    couple = next((c for c in book["now"].get(fed_id, []) if wrestler_id in (c["a"], c["b"])), None)
    if couple is None:
        raise ValueError("They aren't in a couple.")
    return couple


def _over(book: Dict[str, Any], fed_id: str, couple: Dict[str, Any]) -> None:
    book["now"][fed_id] = [c for c in book["now"][fed_id] if c is not couple]
    book["past"][fed_id] = [{"a": couple["a"], "b": couple["b"]}, *book["past"].get(fed_id, [])][:30]


def _feud(db: Session, world: WorldDB, fed: GameFederationDB, kind: str, a: str, b: str, heat: int) -> StorylineDB:
    made = feud_template_service.start(db, world, fed, kind, a, b)
    feud = db.get(StorylineDB, made["storyline_id"])
    feud.heat = min(100, (feud.heat or 0) + heat)
    return feud


def answer_rival(db: Session, world: WorldDB, fed: GameFederationDB, wrestler_id: str, write_in: bool) -> None:
    """Somebody else has taken an interest. Make a feud of it, or leave it out."""
    book = _all(db, world.id)
    couple = _couple(book, fed.id, wrestler_id)
    if not couple["rival"]:
        raise ValueError("Nobody has come between them.")
    if write_in:
        _feud(db, world, fed, "jealousy", couple["a"], couple["rival"], 10)
        couple["shine"] = min(100, couple["shine"] + 15)
    else:
        couple["shine"] = max(0, couple["shine"] + LEFT_OUT)
    couple["rival"], couple["rival_done"] = None, True
    world_notes.save(db, world.id, KEY, book)


def split(db: Session, world: WorldDB, fed: GameFederationDB, wrestler_id: str, turns: bool, log_event: Callable) -> None:
    """End it. With ``turns``, ``wrestler_id`` turns on the other one."""
    book = _all(db, world.id)
    couple = _couple(book, fed.id, wrestler_id)
    other_id = couple["b"] if couple["a"] == wrestler_id else couple["a"]
    who, other = db.get(GameWrestlerDB, wrestler_id), db.get(GameWrestlerDB, other_id)
    if turns:
        _feud(db, world, fed, "betrayal", other_id, wrestler_id, TURN_HEAT + couple["shine"] // 5)
        who.alignment = "heel"
        other.popularity = min(100, (other.popularity or 0) + 4)
        log_event("couple", f"{who.name} turned on {other.name}. The crowd can't believe it.", [wrestler_id, other_id], 6)
    else:
        log_event("couple", f"{who.name} and {other.name} have gone their separate ways, as friends.", [wrestler_id, other_id], 3)
    _over(book, fed.id, couple)
    world_notes.save(db, world.id, KEY, book)


def _seen(db: Session, fed_id: str, start: str, today: str) -> set:
    """Everyone who wrestled or talked on this promotion's shows in the last week."""
    shows = [s for (s,) in db.query(ShowDB.id).filter(ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True),
                                                      ShowDB.game_date >= start, ShowDB.game_date < today)]
    if not shows:
        return set()
    return {w for (w,) in db.query(MatchParticipantDB.wrestler_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).filter(ShowSegmentDB.show_id.in_(shows))} | {
        w for (w,) in db.query(PromoDB.wrestler_id).join(ShowSegmentDB, ShowSegmentDB.promo_id == PromoDB.id).filter(ShowSegmentDB.show_id.in_(shows))}


def _rival(world: WorldDB, roster: Dict[str, GameWrestlerDB], couple: Dict[str, Any], played: set, taken: set) -> Optional[str]:
    """The best known wrestler who could fight ``a`` over it, from the free half of the roster."""
    a = roster[couple["a"]]
    mixed = divisions.intergender(world)
    others = [w for w in roster.values() if w.id not in played | taken and not w.is_injured and divisions.can_face(a, w, mixed)]
    return min(others, key=lambda w: (-(w.popularity or 0), stable_key(w.id))).id if others else None


def weekly(db: Session, world: WorldDB, today: str, log_event: Callable, tell: Callable) -> List[str]:
    """Monday: who was on television together, who is getting stale and who has caught somebody's eye."""
    book = _all(db, world.id)
    lines: List[str] = []
    active = [k for k in sorted(book["now"]) if book["now"][k]]
    if not active:
        return lines
    start, played = (date.fromisoformat(today) - timedelta(days=7)).isoformat(), _played(db, world.id)
    for fed_id in active:
        fed = db.get(GameFederationDB, fed_id)
        roster, seen = (_roster(db, fed) if fed else {}), _seen(db, fed_id, start, today)
        taken = {c[k] for c in book["now"][fed_id] for k in ("a", "b")}
        for couple in list(book["now"][fed_id]):
            a, b = (roster.get(couple[k]) for k in ("a", "b"))
            if fed is None or a is None or b is None:
                _over(book, fed_id, couple)
                continue
            couple["weeks"] += 1
            if couple["weeks"] > FRESH_WEEKS:
                couple["shine"] += STALE
            elif {a.id, b.id} <= seen:
                couple["shine"] += SEEN
                for w in (a, b):
                    w.popularity = min(100, (w.popularity or 0) + POP)
            else:
                couple["shine"] += UNSEEN
            couple["shine"] = max(0, min(100, couple["shine"]))
            if couple["rival"] and couple["rival"] not in roster:
                couple["rival"] = None
            if couple["shine"] <= 0:
                _over(book, fed_id, couple)
                line = f"{a.name} and {b.name} have drifted apart, and nobody much noticed."
                log_event("couple", line, [a.id, b.id], 3)
                lines.append(line)
            elif couple["weeks"] >= couple["rival_week"] and not couple["rival_done"] and not couple["rival"]:
                couple["rival"] = _rival(world, roster, couple, played, taken)
                couple["rival_done"] = couple["rival"] is None
                if couple["rival"]:
                    tell(f"[COUPLE] {roster[couple['rival']].name} has eyes for {b.name}, and {a.name} has noticed. Write it in, or leave it out?",
                         federation_ids=[fed_id])
    world_notes.save(db, world.id, KEY, book)
    return lines


def _word(couple: Dict[str, Any]) -> str:
    if couple["weeks"] >= FRESH_WEEKS:
        return "The act is getting old."
    n = couple["shine"]
    return "The crowd adores them." if n >= 75 else "The crowd likes them." if n >= 45 else "The crowd is losing interest."


def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    mine = _all(db, world.id)["now"].get(fed.id, [])
    ids = {c[k] for c in mine for k in ("a", "b", "rival") if c[k]}
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids))) if ids else {}

    def who(wid: Optional[str]) -> Optional[Dict[str, str]]:
        return {"id": wid, "name": names.get(wid, "Somebody")} if wid else None
    free = sorted(_free(db, world, fed, mine).values(), key=lambda w: (w.name, w.id))
    return {"most": MOST, "couples": [{"a": who(c["a"]), "b": who(c["b"]), "since": c["since"], "weeks": c["weeks"], "word": _word(c), "rival": who(c["rival"])} for c in mine],
            "free": [{"id": w.id, "name": w.name} for w in free] if len(mine) < MOST else []}
