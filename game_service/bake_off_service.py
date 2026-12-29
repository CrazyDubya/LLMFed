"""The booker bake-off: the same promotion, the same quarter, a different AI booker each time.

Each booker gets a private copy of the world in its own in-memory database, so
nothing it does touches the real one. Every copy starts from today and plays 13
weeks on one shared seed, which isn't the world's own: the bookers are compared
fairly, and nobody finds out what their real quarter holds. The AI writer is
switched off throughout, so a bake-off costs nothing.

One bake-off runs at a time on a server, a day at a time, so a real day never
waits for more than one of its days. The finished scoreboard is kept with the
world until the next one.
"""
from __future__ import annotations

import gzip
import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from game_service import llm_policy, rng
from models.db_models import Base
from models.game_models import (
    BookingVisionDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PPVEventDB, ShowDB,
    ShowSegmentDB, WorldDB, WorldStateDB, WrestlerPushDB,
)

logger = logging.getLogger(__name__)

BOOKERS: Dict[str, Dict[str, str]] = {
    "workrate": {"label": "The purist", "blurb": "Pushes the best in the ring. Clean finishes, few gimmicks."},
    "entertainment": {"label": "The entertainer", "blurb": "Pushes whoever can talk and has the crowd."},
    "storyline": {"label": "The storyteller", "blurb": "Puts the biggest names in the biggest spots."},
    "hardcore": {"label": "The chaos booker", "blurb": "Pushes the brawlers. Gimmick matches and messy finishes."},
}
DAYS = 91
RUNNING, DONE, STOPPED, FAILED = "running", "done", "stopped", "failed"
MEASURES = ("rating", "fans", "money", "prestige", "popularity")


class BakeOffError(ValueError):
    pass


@dataclass
class Job:
    world_id: str
    federation_id: str
    bookers: List[str]
    started_on: str
    days_total: int
    days_done: int = 0
    status: str = RUNNING
    now: Optional[str] = None
    stop_requested: bool = False
    finished: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"status": self.status, "bookers": self.bookers, "started_on": self.started_on, "now": self.now,
                "days_done": self.days_done, "days_total": self.days_total}


_guard = threading.Lock()
_latest: Dict[str, Job] = {}
_running: Optional[Job] = None


def _key(federation_id: str) -> str:
    return f"bake_off:{federation_id}"


def current(federation_id: str) -> Optional[Job]:
    with _guard:
        return _latest.get(federation_id)


def _roster(db: Session, fed_id: str) -> List[GameWrestlerDB]:
    return db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed_id, ContractDB.status == "active").all()


def _popularity(db: Session, fed_id: str) -> float:
    people = _roster(db, fed_id)
    return sum(w.popularity or 0 for w in people) / len(people) if people else 0.0


def _best_match(db: Session, fed_id: str, since: str) -> Optional[Dict[str, Any]]:
    row = db.query(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.game_date > since,
        MatchDB.match_rating.isnot(None)).order_by(MatchDB.match_rating.desc(), ShowDB.game_date).first()
    if row is None:
        return None
    match, show = row
    names = [n for (n,) in db.query(GameWrestlerDB.name).join(
        MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id).filter(
        MatchParticipantDB.match_id == match.id).order_by(MatchParticipantDB.id).limit(4)]
    return {"who": " vs ".join(names), "stars": round(match.match_rating, 2), "show": show.name}


def _play(data: bytes, federation_id: str, booker: str, seed: int, days: int, job: Job) -> Optional[Dict[str, Any]]:
    """One booker's quarter in a copy of the world. None when the bake-off was stopped."""
    from game_service.snapshot_service import SEED_ALTERNATE, restore_snapshot
    from game_service.timeline_service import lineage_of
    from game_service.world_ticker import WorldTicker

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        Base.metadata.create_all(engine)
        with sessionmaker(bind=engine, autoflush=False)() as db:
            world_id = restore_snapshot(db, data, create_new_world=True, seed_mode=SEED_ALTERNATE, seed=seed)["world_id"]
            world = db.get(WorldDB, world_id)
            assert world is not None  # just made
            fed_id = ((lineage_of(world) or {}).get("id_map") or {})["game_federations"]
            origin = _origin_id(data, federation_id)
            fed = db.get(GameFederationDB, fed_id[origin])
            assert fed is not None
            _hand_over(db, fed, booker, seed)
            start, before = str(world.current_game_date), (float(fed.budget or 0), fed.prestige or 0)
            popularity = _popularity(db, str(fed.id))
            db.commit()
            ticker = WorldTicker(db, world_id)
            for _ in range(days):
                if job.stop_requested:
                    return None
                ticker.tick(1)
                job.days_done += 1
            db.expire_all()
            shows = db.query(ShowDB).filter(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True),
                                            ShowDB.game_date > start).all()
            rated = [s.overall_rating for s in shows if s.overall_rating is not None]
            return {
                "booker": booker, "label": BOOKERS[booker]["label"], "shows": len(shows),
                "rating": round(sum(rated) / len(rated), 2) if rated else 0.0,
                "fans": sum(s.attendance or 0 for s in shows),
                "money": round(float(fed.budget or 0) - before[0]), "prestige": (fed.prestige or 0) - before[1],
                "popularity": round(_popularity(db, str(fed.id)) - popularity, 1),
                "best_match": _best_match(db, str(fed.id), start),
            }
    finally:
        engine.dispose()


def _hand_over(db: Session, fed: GameFederationDB, booker: str, seed: int) -> None:
    """The new booker tears up the plan they found and draws up their own."""
    from game_service.booking_vision_service import generate_federation_vision
    fed.ai_personality = {**(fed.ai_personality or {}), "booking_style": booker}
    db.query(BookingVisionDB).filter(BookingVisionDB.federation_id == fed.id).delete()
    db.query(WrestlerPushDB).filter(WrestlerPushDB.federation_id == fed.id).delete()
    for event in db.query(PPVEventDB).filter(PPVEventDB.federation_id == fed.id, PPVEventDB.is_completed.isnot(True)):
        event.planned_main_event, event.planned_matches = {}, []
    with rng.seeded(seed, f"bake_off:{booker}"):
        generate_federation_vision(db, fed, _roster(db, str(fed.id)))


def _origin_id(data: bytes, federation_id: str) -> str:
    """The id a copy's lineage knows this promotion by: a branch's lineage starts at its first world."""
    lineage = (json.loads(gzip.decompress(data))["world"].get("world_config") or {}).get("lineage") or {}
    mine = (lineage.get("id_map") or {}).get("game_federations") or {}
    return next((origin for origin, here in mine.items() if here == federation_id), federation_id)


def rank(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Best first: a booker scores a point for every booker they beat on each measure."""
    for row in rows:
        row["points"] = sum(row[m] > other[m] for other in rows if other is not row for m in MEASURES)
        row["best_at"] = [m for m in MEASURES if all(row[m] > other[m] for other in rows if other is not row)]
    return sorted(rows, key=lambda r: (-r["points"], -r["rating"], list(BOOKERS).index(r["booker"])))


def _work(job: Job, data: bytes, sessions: sessionmaker, seed: int, days: int) -> None:
    global _running
    rows: List[Dict[str, Any]] = []
    try:
        with llm_policy.offline():
            for booker in job.bookers:
                job.now = BOOKERS[booker]["label"]
                row = _play(data, job.federation_id, booker, seed, days, job)
                if row is None:
                    job.status = STOPPED
                    return
                rows.append(row)
        with sessions() as db:
            if db.get(GameFederationDB, job.federation_id) is not None:
                _save(db, job, rank(rows), days)
                db.commit()
        job.status = DONE
    except Exception:
        logger.exception("The bake-off for %s failed", job.federation_id)
        job.status = FAILED
    finally:
        job.now = None
        with _guard:
            _running = None
        job.finished.set()


def _save(db: Session, job: Job, rows: List[Dict[str, Any]], days: int) -> None:
    value = {"started_on": job.started_on, "weeks": days // 7, "rows": rows}
    kept = db.query(WorldStateDB).filter_by(world_id=job.world_id, key=_key(job.federation_id)).first()
    if kept is None:
        db.add(WorldStateDB(world_id=job.world_id, key=_key(job.federation_id), value=value))
    else:
        kept.value = value


def start(db: Session, world: WorldDB, fed: GameFederationDB, bookers: Optional[List[str]] = None,
          days: Optional[int] = None) -> Job:
    """Copy the world as it is and set the bookers going in the background."""
    global _running
    from game_service.snapshot_service import create_snapshot
    chosen = [b for b in BOOKERS if bookers is None or b in bookers]
    if len(chosen) < 2:
        raise BakeOffError("Pick at least two bookers to compare")
    days = days or DAYS
    job = Job(str(world.id), str(fed.id), chosen, str(world.current_game_date), days * len(chosen))
    with _guard:
        if _running is not None:
            raise BakeOffError("A bake-off is already running. Try again when it's done.")
        _running = job
    try:
        data = create_snapshot(db, str(world.id))["data"]
    except Exception:
        with _guard:
            _running = None
        raise
    with _guard:
        _latest[str(fed.id)] = job
    sessions = sessionmaker(bind=db.get_bind(), autoflush=False)
    threading.Thread(target=_work, args=(job, data, sessions, rng.new_seed(), days), daemon=True,
                     name="bake-off").start()
    return job


def stop(federation_id: str) -> None:
    job = current(federation_id)
    if job is None or job.status != RUNNING:
        raise BakeOffError("No bake-off is running")
    job.stop_requested = True


def view(db: Session, fed: GameFederationDB) -> Dict[str, Any]:
    job = current(str(fed.id))
    kept = db.query(WorldStateDB).filter_by(world_id=fed.world_id, key=_key(str(fed.id))).first()
    return {
        "federation_id": fed.id, "weeks": DAYS // 7,
        "bookers": [{"key": k, **v} for k, v in BOOKERS.items()],
        "job": job.to_dict() if job is not None else None,
        "result": kept.value if kept is not None else None,
    }
