"""The writers' room: up to three writers on the payroll, each with a taste of their own.

Every Monday each writer pitches one feud between two people on your roster. What they pitch
follows their taste: the kind of story they like and the kind of wrestler they like to write for.
Take it and the feud starts, laid out on your calendar, hotter for a better writer. Bin it, or let it
sit for a week, and they feel it.

A writer has spirits. Being used lifts them, being binned or ignored lowers them, and every week
without a break wears them down, faster after six in a row. A week off brings them back. When
their spirits run out they quit, and they won't be back.

Who is looking for work changes each quarter. The state is one note per world. Computer-run
promotions write their own feuds already and don't hire.
"""
from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import feud_template_service, name_pool, rng, world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, StorylineDB, StorylineParticipantDB, WorldDB, WrestlerStatsDB,
)
from models.ids import stable_key

KEY = "writers_room"
MOST, LOOKING = 3, 4
BASE_WAGE, SKILL_WAGE = 300, 200          # a week, plus this for each point of skill (1 to 5)
START, TAKEN, BINNED, IGNORED = 70, 10, -12, -6
WEEK, TIRED_WEEK, REST = -3, -9, 25
STRAIGHT = 6                              # weeks in a row before they tire
HEAT = 4                                  # extra heat on a feud for each point of skill
STORIES = {"revenge": "grudges", "jealousy": "jealousy", "underdog": "underdogs", "betrayal": "betrayals"}
LIKES = {"names": "your biggest names", "young": "young talent", "talkers": "people who can talk", "workers": "people who can wrestle"}


def _quarter(day: str) -> str:
    return f"{day[:4]}-{(int(day[5:7]) - 1) // 3 + 1}"


def _room(book: Dict[str, Any], fed_id: str) -> Dict[str, Any]:
    room = book.get(fed_id) or {}
    return {"staff": list(room.get("staff", [])), "pitches": list(room.get("pitches", [])), "gone": list(room.get("gone", []))}


def _save(db: Session, world: WorldDB, fed_id: str, room: Dict[str, Any]) -> None:
    book = world_notes.load(db, world.id, KEY)
    book[fed_id] = room
    world_notes.save(db, world.id, KEY, book)


def wage(writer: Dict[str, Any]) -> int:
    return BASE_WAGE + SKILL_WAGE * int(writer["skill"])


def looking(world: WorldDB, fed: GameFederationDB, room: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Who would take the job this quarter. The same people however often it's asked."""
    quarter = _quarter(str(world.current_game_date))
    dice = random.Random(f"{rng.world_seed(world)}:writers:{stable_key(fed.id)}:{quarter}")
    taken: set = set()
    out = []
    for n in range(LOOKING):
        gender = dice.choice(("male", "female"))
        out.append({"id": f"{quarter}-{n + 1}", "name": name_pool.pick(gender, taken, dice), "skill": dice.randint(1, 5),
                    "story": dice.choice(sorted(STORIES)), "likes": dice.choice(sorted(LIKES))})
    here = {w["id"] for w in room["staff"]} | set(room["gone"])
    return [w for w in out if w["id"] not in here]


def hire(db: Session, world: WorldDB, fed: GameFederationDB, writer_id: str) -> None:
    room = _room(world_notes.load(db, world.id, KEY), fed.id)
    if len(room["staff"]) >= MOST:
        raise ValueError(f"The room holds {MOST} writers.")
    writer = next((w for w in looking(world, fed, room) if w["id"] == writer_id), None)
    if writer is None:
        raise ValueError("They aren't looking for work.")
    room["staff"].append({**writer, "spirits": START, "straight": 0, "resting": False, "since": world.current_game_date})
    _save(db, world, fed.id, room)


def _writer(room: Dict[str, Any], writer_id: str) -> Dict[str, Any]:
    writer = next((w for w in room["staff"] if w["id"] == writer_id), None)
    if writer is None:
        raise ValueError("They don't work for you.")
    return writer


def let_go(db: Session, world: WorldDB, fed: GameFederationDB, writer_id: str) -> None:
    room = _room(world_notes.load(db, world.id, KEY), fed.id)
    _writer(room, writer_id)
    _leaves(room, writer_id)
    _save(db, world, fed.id, room)


def _leaves(room: Dict[str, Any], writer_id: str) -> None:
    room["staff"] = [w for w in room["staff"] if w["id"] != writer_id]
    room["pitches"] = [p for p in room["pitches"] if p["writer_id"] != writer_id]
    room["gone"] = [*room["gone"], writer_id][-40:]


def rest(db: Session, world: WorldDB, fed: GameFederationDB, writer_id: str, resting: bool) -> None:
    """Give a writer next week off, or change your mind."""
    room = _room(world_notes.load(db, world.id, KEY), fed.id)
    _writer(room, writer_id)["resting"] = resting
    _save(db, world, fed.id, room)


def _mood(writer: Dict[str, Any], by: int) -> None:
    writer["spirits"] = max(0, min(100, int(writer["spirits"]) + by))


def decide(db: Session, world: WorldDB, fed: GameFederationDB, pitch_id: str, take: bool) -> Optional[str]:
    """Take a pitch, which starts the feud, or bin it. Returns the feud's id if one started."""
    room = _room(world_notes.load(db, world.id, KEY), fed.id)
    pitch = next((p for p in room["pitches"] if p["id"] == pitch_id), None)
    if pitch is None:
        raise ValueError("That pitch isn't on the table any more.")
    writer = _writer(room, pitch["writer_id"])
    started = None
    if take:
        made = feud_template_service.start(db, world, fed, pitch["story"], pitch["a"], pitch["b"])
        started = str(made["storyline_id"])
        feud = db.get(StorylineDB, started)
        feud.heat = min(100, (feud.heat or 0) + (0 if writer["straight"] > STRAIGHT else HEAT * int(writer["skill"])))
        feud.ai_notes = {**(feud.ai_notes or {}), "written_by": writer["name"]}
    _mood(writer, TAKEN if take else BINNED)
    room["pitches"] = [p for p in room["pitches"] if p["id"] != pitch_id]
    _save(db, world, fed.id, room)
    return started


def _free(db: Session, world: WorldDB, fed: GameFederationDB) -> List[Dict[str, Any]]:
    """Signed, fit and not in a feud already, with what a writer looks at."""
    busy = {w for (w,) in db.query(StorylineParticipantDB.wrestler_id).join(
        StorylineDB, StorylineDB.id == StorylineParticipantDB.storyline_id).filter(
        StorylineDB.world_id == world.id, StorylineDB.status.notin_(("resolved", "abandoned")))}
    rows = db.query(GameWrestlerDB, WrestlerStatsDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).join(
        WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.is_injured.is_(False)).order_by(GameWrestlerDB.id).all()
    return [{"id": w.id, "name": w.name, "gender": w.gender, "side": w.alignment, "names": w.popularity or 0, "young": 100 - 2 * (w.age or 30),
             "talkers": (s.charisma or 0) + (s.mic_skill or 0), "workers": (s.technical or 0) + (s.psychology or 0)}
            for w, s in rows if w.id not in busy]


def _pitch(world: WorldDB, fed: GameFederationDB, writer: Dict[str, Any], free: List[Dict[str, Any]], today: str) -> Optional[Dict[str, Any]]:
    """Their favourite kind of story for somebody they'd like to write for, against whoever suits it."""
    from game_service import divisions

    mixed = divisions.intergender(world)
    dice = random.Random(f"{rng.world_seed(world)}:pitch:{stable_key(fed.id)}:{writer['id']}:{today}")
    liked = sorted(free, key=lambda w: (-w[writer["likes"]], stable_key(w["id"])))[:5]
    dice.shuffle(liked)
    for lead in liked:
        others = [w for w in free if w["id"] != lead["id"] and (mixed or w["gender"] == lead["gender"])]
        if writer["story"] == "underdog":
            others = [w for w in others if w["names"] > lead["names"]]
        better = [w for w in others if (w["side"] == lead["side"]) == (writer["story"] == "betrayal")] or others
        if better:
            foe = min(better, key=lambda w: (abs(w["names"] - lead["names"]), stable_key(w["id"])))
            return {"id": f"{writer['id']}:{today}", "writer_id": writer["id"], "story": writer["story"], "on": today,
                    "a": lead["id"], "b": foe["id"]}
    return None


def weekly(db: Session, world: WorldDB, today: str, tell: Callable) -> None:
    """Monday: wages, spirits, who has had enough, and this week's pitches."""
    book = world_notes.load(db, world.id, KEY)
    for fed_id in sorted(book):
        fed, room = db.get(GameFederationDB, fed_id), _room(book, fed_id)
        if fed is None or not room["staff"]:
            continue
        fed.budget = (fed.budget or 0) - sum(wage(w) for w in room["staff"])
        for writer in room["staff"]:
            if any(p["writer_id"] == writer["id"] for p in room["pitches"]):
                _mood(writer, IGNORED)
            if writer["resting"]:
                writer["straight"] = 0
                _mood(writer, REST)
            else:
                writer["straight"] += 1
                _mood(writer, TIRED_WEEK if writer["straight"] > STRAIGHT else WEEK)
        room["pitches"] = []
        for writer in [w for w in room["staff"] if w["spirits"] <= 0]:
            _leaves(room, writer["id"])
            tell(f"[WRITERS] {writer['name']} has quit the writers' room.", federation_ids=[fed_id])
        free = _free(db, world, fed)
        for writer in room["staff"]:
            pitch = None if writer["resting"] else _pitch(world, fed, writer, free, today)
            writer["resting"] = False
            if pitch:
                room["pitches"].append(pitch)
                free = [w for w in free if w["id"] not in (pitch["a"], pitch["b"])]
        if room["pitches"]:
            n = len(room["pitches"])
            tell(f"[WRITERS] {n} {'pitch is' if n == 1 else 'pitches are'} waiting in the writers' room.", federation_ids=[fed_id])
        _save(db, world, fed_id, room)


def _spirits(writer: Dict[str, Any]) -> str:
    n = writer["spirits"]
    return "in great form" if n >= 80 else "happy" if n >= 55 else "flat" if n >= 30 else "close to quitting"


def _card(writer: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": writer["id"], "name": writer["name"], "skill": writer["skill"], "wage": wage(writer),
            "taste": f"Likes {STORIES[writer['story']]} and writing for {LIKES[writer['likes']]}"}


def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    room = _room(world_notes.load(db, world.id, KEY), fed.id)
    ids = {p[k] for p in room["pitches"] for k in ("a", "b")}
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids))) if ids else {}
    by_id = {w["id"]: w["name"] for w in room["staff"]}
    pitches = []
    for p in room["pitches"]:
        story = feud_template_service.TEMPLATES[p["story"]]
        who = {"a": names.get(p["a"], "Somebody"), "b": names.get(p["b"], "somebody")}
        pitches.append({"id": p["id"], "writer": by_id.get(p["writer_id"], "A writer"), "kind": story["label"], "title": f"{who['a']} against {who['b']}",
                        "beats": [text.format(**who) for _seg, text, _lead in story["beats"]]})
    return {"most": MOST, "pitches": pitches, "looking": [_card(w) for w in looking(world, fed, room)],
            "staff": [{**_card(w), "spirits": _spirits(w), "tired": w["straight"] >= STRAIGHT, "resting": w["resting"], "straight": w["straight"]} for w in room["staff"]]}
