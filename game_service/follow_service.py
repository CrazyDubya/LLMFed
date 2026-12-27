"""Follow wrestlers: a person's list, with where each one stands and alerts when that changes.

Anyone who plays in or watches a world may follow up to 25 of its wrestlers.
The list shows each one's promotion, titles, injury, last match and contract
end (the end date only to whoever can read that promotion's books).

Once a day the world's ticker compares each followed wrestler with how they
looked at the last check and writes one bell alert (kind ``follow``) per
change: a new promotion or no promotion, a title won or lost, hurt or back,
retired. A person can switch the kind off in their alert settings. Nothing
here is world state, so snapshots skip it like the bell inbox.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from game_service import notification_service
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, WorldDB, WrestlerFollowDB,
)

LIMIT = 25


class FollowError(ValueError):
    """A follow that can't be made."""


def _states(db: Session, wrestler_ids: Iterable[str]) -> Dict[str, Dict]:
    ids = list(dict.fromkeys(wrestler_ids))
    if not ids:
        return {}
    wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids))}
    feds: Dict[str, Dict] = {}
    for c in (db.query(ContractDB).filter(ContractDB.wrestler_id.in_(ids), ContractDB.status == "active")
              .order_by(ContractDB.start_date)):
        feds[c.wrestler_id] = {"federation_id": c.federation_id, "contract_ends": c.end_date}
    titles: Dict[str, List[str]] = {}
    for t in (db.query(ChampionshipDB).filter(ChampionshipDB.current_holder_id.in_(ids))
              .order_by(ChampionshipDB.name)):
        titles.setdefault(t.current_holder_id, []).append(t.id)
    out = {}
    for wid in ids:
        w = wrestlers.get(wid)
        if w is None:
            continue
        out[wid] = {
            "federation_id": feds.get(wid, {}).get("federation_id"),
            "contract_ends": feds.get(wid, {}).get("contract_ends"),
            "titles": titles.get(wid, []),
            "injured": bool(w.is_injured),
            "active": w.is_active is not False,
        }
    return out


def _changes(name: str, before: Dict, after: Dict, fed_names: Dict[str, str],
             title_names: Dict[str, str]) -> List[str]:
    lines = []
    if before.get("active", True) and not after["active"]:
        return [f"{name} has retired."]
    if not before.get("active", True) and after["active"]:
        lines.append(f"{name} is back in action.")
    old_fed, new_fed = before.get("federation_id"), after["federation_id"]
    if new_fed != old_fed:
        if new_fed:
            lines.append(f"{name} signed with {fed_names.get(new_fed, 'a new promotion')}.")
        else:
            lines.append(f"{name} is a free agent.")
    old_t, new_t = set(before.get("titles") or []), set(after["titles"])
    for t in sorted(new_t - old_t, key=lambda x: title_names.get(x, "")):
        lines.append(f"{name} won the {title_names.get(t, 'title')}.")
    for t in sorted(old_t - new_t, key=lambda x: title_names.get(x, "")):
        lines.append(f"{name} lost the {title_names.get(t, 'title')}.")
    if after["injured"] and not before.get("injured"):
        lines.append(f"{name} is hurt.")
    elif before.get("injured") and not after["injured"] and after["active"]:
        lines.append(f"{name} is cleared to wrestle again.")
    return lines


def _names(db: Session, states: Iterable[Dict]) -> tuple:
    fed_ids, title_ids = set(), set()
    for s in states:
        if s.get("federation_id"):
            fed_ids.add(s["federation_id"])
        title_ids.update(s.get("titles") or [])
    feds = {f.id: f.name for f in db.query(GameFederationDB.id, GameFederationDB.name)
            .filter(GameFederationDB.id.in_(fed_ids))} if fed_ids else {}
    titles = {t.id: t.name for t in db.query(ChampionshipDB.id, ChampionshipDB.name)
              .filter(ChampionshipDB.id.in_(title_ids))} if title_ids else {}
    return feds, titles


def follow(db: Session, user_id: str, wrestler: GameWrestlerDB) -> WrestlerFollowDB:
    row = db.query(WrestlerFollowDB).filter_by(user_id=user_id, wrestler_id=wrestler.id).first()
    if row is not None:
        return row
    count = db.query(WrestlerFollowDB).filter_by(user_id=user_id, world_id=wrestler.world_id).count()
    if count >= LIMIT:
        raise FollowError(f"You can follow up to {LIMIT} wrestlers in a world. Unfollow one first.")
    row = WrestlerFollowDB(user_id=user_id, world_id=wrestler.world_id, wrestler_id=wrestler.id,
                           last_state=_states(db, [wrestler.id]).get(wrestler.id))
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.query(WrestlerFollowDB).filter_by(user_id=user_id, wrestler_id=wrestler.id).first()
        if existing is None:
            raise
        return existing
    return row


def unfollow(db: Session, user_id: str, wrestler_id: str) -> bool:
    n = db.query(WrestlerFollowDB).filter_by(user_id=user_id, wrestler_id=wrestler_id).delete()
    db.flush()
    return n > 0


def is_following(db: Session, user_id: str, wrestler_id: str) -> bool:
    return db.query(WrestlerFollowDB.id).filter_by(user_id=user_id, wrestler_id=wrestler_id).first() is not None


def _last_matches(db: Session, wrestler_ids: List[str]) -> Dict[str, Dict]:
    out: Dict[str, Dict] = {}
    for wid in wrestler_ids:
        hit = (db.query(MatchParticipantDB, MatchDB, ShowDB)
               .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
               .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
               .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
               .filter(MatchParticipantDB.wrestler_id == wid, MatchParticipantDB.role == "competitor",
                       MatchDB.is_completed.is_(True), ShowDB.is_completed.is_(True))
               .order_by(ShowDB.game_date.desc(), ShowSegmentDB.position.desc()).first())
        if hit is None:
            continue
        p, m, s = hit
        someone_won = db.query(MatchParticipantDB.id).filter(
            MatchParticipantDB.match_id == m.id, MatchParticipantDB.is_winner.is_(True)).first() is not None
        out[wid] = {"date": s.game_date, "show": s.name, "show_id": s.id,
                    "result": "won" if p.is_winner else ("lost" if someone_won else "drew"),
                    "rating": m.match_rating}
    return out


def view(db: Session, user_id: str, world_id: str,
         can_see_books: Callable[[Optional[str]], bool] = lambda _fid: False) -> Dict:
    follows = (db.query(WrestlerFollowDB).filter_by(user_id=user_id, world_id=world_id)
               .order_by(WrestlerFollowDB.created_at, WrestlerFollowDB.id).all())
    ids = [f.wrestler_id for f in follows]
    states = _states(db, ids)
    fed_names, title_names = _names(db, states.values())
    last = _last_matches(db, ids)
    names = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids))} if ids else {}
    rows = []
    for f in follows:
        st, w = states.get(f.wrestler_id), names.get(f.wrestler_id)
        if st is None or w is None:
            continue
        rows.append({
            "wrestler_id": w.id, "name": w.name, "popularity": w.popularity,
            "promotion": fed_names.get(st["federation_id"]) if st["federation_id"] else None,
            "titles": [title_names.get(t, "Title") for t in st["titles"]],
            "injured": st["injured"], "active": st["active"],
            "contract_ends": st["contract_ends"] if can_see_books(st["federation_id"]) else None,
            "last_match": last.get(w.id),
        })
    return {"world_id": world_id, "limit": LIMIT, "following": rows}


def tick(db: Session, world: WorldDB, game_date: str) -> int:
    """Alert followers to what changed since the last check. Returns how many alerts went out."""
    follows = db.query(WrestlerFollowDB).filter_by(world_id=world.id).all()
    if not follows:
        return 0
    states = _states(db, [f.wrestler_id for f in follows])
    everything = list(states.values()) + [f.last_state for f in follows if f.last_state]
    fed_names, title_names = _names(db, everything)
    names = {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name)
             .filter(GameWrestlerDB.id.in_(list(states)))}
    sent = 0
    for f in follows:
        after = states.get(f.wrestler_id)
        if after is None:
            continue
        before = f.last_state
        if before is None:
            f.last_state = after
            continue
        lines = _changes(names.get(f.wrestler_id, "A wrestler you follow"), before, after, fed_names, title_names)
        if lines:
            row = notification_service.notify(
                db, f.user_id, "follow", lines[0], " ".join(lines[1:]), world_id=world.id,
                link=f"/wrestlers/{f.wrestler_id}", key=f"follow:{f.id}:{game_date}")
            if row is not None:
                sent += 1
        if after != before:
            f.last_state = after
    db.flush()
    return sent
