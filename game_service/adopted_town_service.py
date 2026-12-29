"""Adopted home towns: keep delivering in one market and it claims you as its own.

Once a week the game looks at the last year of matches in each region. A
wrestler with at least :data:`MATCHES` matches there averaging
:data:`AVERAGE` stars can be adopted, unless they come from there anyway. A
crowd has room for :data:`PER_REGION` at a time, best first, so it means
something. From then on that crowd greets them like a hometown star: the same
pop, the same lift to the match, and no turning on them when they're pushed
too soon.

Everybody has one adopted home at a time. It lasts as long as they keep
coming back: a year without a match there, or a retirement, and the place is
free again.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Set

from sqlalchemy.orm import Session

from core_engine.crowd import home_region
from game_service import crowd_memory_service, world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)

KEY = "adopted_towns"
MATCHES, AVERAGE, PER_REGION = 8, 4.0, 2
WINDOW_DAYS = 365


def adopted(db: Session, world_id: str) -> Dict[str, Dict[str, str]]:
    """wrestler id -> {"region", "since"}."""
    return world_notes.load(db, world_id, KEY)


def home_for(db: Session, wrestler: GameWrestlerDB) -> Optional[Dict[str, str]]:
    return adopted(db, wrestler.world_id).get(wrestler.id)


def ids_at(db: Session, show: ShowDB) -> Set[str]:
    """Everyone this show's crowd has adopted."""
    region = crowd_memory_service.market_of(show, db.get(GameFederationDB, show.federation_id))
    return {wid for wid, home in adopted(db, show.world_id).items() if home["region"] == region} if region else set()


def favorites(db: Session, federation_id: str, world_id: str) -> Dict[str, List[str]]:
    """region -> names on this roster its crowd has adopted."""
    homes = adopted(db, world_id)
    if not homes:
        return {}
    out: Dict[str, List[str]] = defaultdict(list)
    for wid, name in (db.query(GameWrestlerDB.id, GameWrestlerDB.name)
                      .join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
                      .filter(ContractDB.federation_id == federation_id, ContractDB.status == "active",
                              GameWrestlerDB.id.in_(homes)).order_by(GameWrestlerDB.name)):
        out[homes[wid]["region"]].append(name)
    return dict(out)


class _Venue(NamedTuple):
    """What ``market_of`` reads from a show, without loading a year of them."""
    show_type: Optional[str]
    region: Optional[str]
    federation_id: str


def weekly(db: Session, world: WorldDB, today: str, log_event: Callable) -> List[str]:
    """Mondays: who has earned a new home."""
    if date.fromisoformat(today).weekday() != 0:
        return []
    since = (date.fromisoformat(today) - timedelta(days=WINDOW_DAYS)).isoformat()
    ratings: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    feds = {f.id: f for f in db.query(GameFederationDB).filter_by(world_id=world.id)}
    rows = (db.query(MatchParticipantDB.wrestler_id, MatchDB.match_rating,
                     ShowDB.show_type, ShowDB.region, ShowDB.federation_id)
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(ShowDB.world_id == world.id, ShowDB.is_completed.is_(True), ShowDB.game_date >= since,
                    MatchParticipantDB.role == "competitor", MatchDB.match_rating.is_not(None)))
    for wid, rating, *venue in rows:
        show = _Venue(*venue)
        region = crowd_memory_service.market_of(show, feds.get(show.federation_id))
        if region:
            ratings[wid][region].append(rating)
    homes: Dict[str, Any] = adopted(db, world.id)
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(set(ratings) | set(homes)), GameWrestlerDB.is_active.is_(True))} if ratings or homes else {}
    kept = {wid: home for wid, home in homes.items() if wid in people and home["region"] in ratings.get(wid, {})}
    taken = Counter(home["region"] for home in kept.values())
    worth = sorted(((-sum(r) / len(r), wid, region) for wid, by_region in ratings.items() for region, r in by_region.items()
                    if wid in people and len(r) >= MATCHES and sum(r) / len(r) >= AVERAGE))
    lines = []
    for _average, wid, region in worth:
        w = people[wid]
        if wid in kept or taken[region] >= PER_REGION or region == home_region(w.hometown):
            continue
        kept[wid] = {"region": region, "since": today}
        taken[region] += 1
        line = f"The {region} crowd has adopted {w.name} as one of its own."
        log_event("adopted_town", line, [wid], 5)
        lines.append(line)
    if kept != homes:
        world_notes.save(db, world.id, KEY, kept)
    return lines
