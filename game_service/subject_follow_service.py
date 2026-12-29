"""Follow a promotion or a title, beside the wrestlers in ``follow_service``.

Anyone who plays in or watches a world may follow up to 10 of its promotions
and titles. Once a day the ticker compares each with how it looked at the last
check and writes at most one bell alert for each (kind ``follow``):

* a promotion: the shows it ran and how they rated, who joined, who left, and
  its titles changing hands;
* a title: won, defended, vacated or retired.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from game_service import notification_service
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, ShowDB, ShowSegmentDB, SubjectFollowDB,
    WorldDB,
)

LIMIT = 10
PROMOTION, TITLE = "promotion", "title"
MODELS: Dict[str, Any] = {PROMOTION: GameFederationDB, TITLE: ChampionshipDB}
NAMES_SHOWN = 4


class SubjectFollowError(ValueError):
    """A follow that can't be made."""


def _names(db: Session, ids) -> Dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids))}


def _state(db: Session, kind: str, subject: Any, today: str) -> Dict[str, Any]:
    if kind == TITLE:
        return {"checked": today, "holder": subject.current_holder_id, "active": subject.is_active is not False}
    roster = {wid for (wid,) in db.query(ContractDB.wrestler_id).filter(
        ContractDB.federation_id == subject.id, ContractDB.status == "active")}
    titles = db.query(ChampionshipDB.id, ChampionshipDB.current_holder_id).filter(
        ChampionshipDB.federation_id == subject.id, ChampionshipDB.is_active.is_(True))
    return {"checked": today, "roster": sorted(roster), "titles": {tid: holder for tid, holder in titles},
            "active": subject.is_active is not False}


def _list(names: List[str]) -> str:
    shown = names[:NAMES_SHOWN]
    more = len(names) - len(shown)
    if more:
        return f"{', '.join(shown)} and {more} more"
    return " and ".join([", ".join(shown[:-1]), shown[-1]]) if len(shown) > 1 else shown[0]


def _promotion_changes(db: Session, fed: GameFederationDB, before: Dict, after: Dict) -> List[str]:
    if before.get("active") and not after["active"]:
        return [f"{fed.name} has closed."]
    lines = []
    for show in db.query(ShowDB).filter(
            ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True),
            ShowDB.game_date > before["checked"], ShowDB.game_date <= after["checked"]).order_by(ShowDB.game_date, ShowDB.id):
        rated = f": {show.overall_rating:.1f} stars" if show.overall_rating is not None else ""
        lines.append(f"{fed.name} ran {show.name}{rated}.")
    old, new = set(before.get("roster") or []), set(after["roster"])
    old_titles, new_titles = before.get("titles") or {}, after["titles"]
    changed = {t: h for t, h in new_titles.items() if t in old_titles and old_titles[t] != h}
    who = _names(db, [*(old ^ new), *changed.values()])
    names = {t.id: t.name for t in db.query(ChampionshipDB.id, ChampionshipDB.name).filter(
        ChampionshipDB.id.in_(list(changed)))} if changed else {}
    for title_id in sorted(changed, key=lambda t: names.get(t, "")):
        holder = changed[title_id]
        title = names.get(title_id, "title")
        lines.append(f"{who.get(holder, 'Someone')} won the {title}." if holder else f"The {title} is vacant.")
    joined, left = sorted(who[w] for w in new - old if w in who), sorted(who[w] for w in old - new if w in who)
    if joined:
        lines.append(f"{fed.name} signed {_list(joined)}.")
    if left:
        lines.append(f"{_list(left)} left {fed.name}.")
    return lines


def _title_changes(db: Session, title: ChampionshipDB, before: Dict, after: Dict) -> List[str]:
    if before.get("active") and not after["active"]:
        return [f"The {title.name} has been retired."]
    holder, was = after["holder"], before.get("holder")
    who = _names(db, [holder, was])
    lines = []
    if holder != was:
        if holder:
            over = f" from {who[was]}" if was in who else ""
            lines.append(f"{who.get(holder, 'Someone')} won the {title.name}{over}.")
        else:
            lines.append(f"The {title.name} is vacant.")
    for match, show in (
            db.query(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.championship_id == title.id, MatchDB.is_title_match.is_(True), MatchDB.is_completed.is_(True),
                    ShowDB.game_date > before["checked"], ShowDB.game_date <= after["checked"])
            .order_by(ShowDB.game_date, ShowSegmentDB.position)):
        if holder and holder == was and match.winner_id == holder:
            rated = f" ({match.match_rating:.1f} stars)" if match.match_rating is not None else ""
            lines.append(f"{who.get(holder, 'The champion')} kept the {title.name} at {show.name}{rated}.")
    return lines


def _subject(db: Session, world_id: str, kind: str, subject_id: str) -> Any:
    row = db.get(MODELS[kind], subject_id) if kind in MODELS else None
    return row if row is not None and row.world_id == world_id else None


def follow(db: Session, user_id: str, world: WorldDB, kind: str, subject_id: str) -> SubjectFollowDB:
    subject = _subject(db, str(world.id), kind, subject_id)
    if subject is None or subject.is_active is False:
        raise SubjectFollowError("That promotion or title isn't in this world")
    mine = db.query(SubjectFollowDB).filter_by(user_id=user_id, world_id=world.id)
    row = mine.filter_by(kind=kind, subject_id=subject_id).first()
    if row is not None:
        return row
    if mine.count() >= LIMIT:
        raise SubjectFollowError(f"You can follow up to {LIMIT} promotions and titles in a world. Unfollow one first.")
    row = SubjectFollowDB(user_id=user_id, world_id=world.id, kind=kind, subject_id=subject_id,
                          last_state=_state(db, kind, subject, str(world.current_game_date)))
    db.add(row)
    db.flush()
    return row


def unfollow(db: Session, user_id: str, world_id: str, kind: str, subject_id: str) -> None:
    db.query(SubjectFollowDB).filter_by(user_id=user_id, world_id=world_id, kind=kind, subject_id=subject_id).delete()
    db.flush()


def view(db: Session, user_id: str, world_id: str) -> Dict[str, Any]:
    """What you follow with where it stands, and everything in the world you could."""
    feds = {f.id: f for f in db.query(GameFederationDB).filter_by(world_id=world_id)}
    titles = {t.id: t for t in db.query(ChampionshipDB).filter_by(world_id=world_id)}
    holders = _names(db, [t.current_holder_id for t in titles.values()])

    def row(kind: str, sid: str) -> Optional[Dict[str, Any]]:
        if kind == PROMOTION and sid in feds:
            last = db.query(ShowDB).filter(ShowDB.federation_id == sid, ShowDB.is_completed.is_(True)).order_by(
                ShowDB.game_date.desc(), ShowDB.id.desc()).first()
            about = "no shows yet" if last is None else f"last ran {last.name}, {last.game_date}" + (
                f" ({last.overall_rating:.2f}★)" if last.overall_rating is not None else "")
            return {"kind": kind, "id": sid, "name": feds[sid].name, "about": about}
        if kind == TITLE and sid in titles:
            t = titles[sid]
            about = "retired" if t.is_active is False else (
                f"held by {holders.get(t.current_holder_id, 'someone')}" if t.current_holder_id else "vacant")
            return {"kind": kind, "id": sid, "name": t.name, "about": about}
        return None

    mine = db.query(SubjectFollowDB).filter_by(user_id=user_id, world_id=world_id).order_by(
        SubjectFollowDB.created_at, SubjectFollowDB.id).all()
    chosen = {(f.kind, f.subject_id) for f in mine}
    options = [(PROMOTION, f.id, f.name) for f in feds.values() if f.is_active is not False] + [
        (TITLE, t.id, t.name) for t in titles.values() if t.is_active is not False]
    return {
        "limit": LIMIT,
        "following": [r for r in (row(str(f.kind), str(f.subject_id)) for f in mine) if r is not None],
        "options": [{"kind": k, "id": i, "name": n} for k, i, n in sorted(options, key=lambda o: (o[0], o[2], o[1]))
                    if (k, i) not in chosen],
    }


def tick(db: Session, world: WorldDB, game_date: str) -> int:
    """Alert followers to what happened since the last check. Returns how many alerts went out."""
    sent = 0
    news: Dict[Tuple[str, str, str], List[str]] = {}
    states: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for f in db.query(SubjectFollowDB).filter_by(world_id=world.id).order_by(SubjectFollowDB.id).all():
        kind, sid = str(f.kind), str(f.subject_id)
        subject = _subject(db, str(world.id), kind, sid)
        if subject is None:
            continue
        if (kind, sid) not in states:
            states[(kind, sid)] = _state(db, kind, subject, game_date)
        after, before = states[(kind, sid)], f.last_state or {}
        f.last_state = after
        if not before or before["checked"] >= game_date:
            continue  # a new follow, or the world went back in time
        key = (kind, sid, before["checked"])
        if key not in news:
            news[key] = (_title_changes if kind == TITLE else _promotion_changes)(db, subject, before, after)
        lines = news[key]
        if lines and notification_service.notify(
                db, f.user_id, "follow", lines[0], " ".join(lines[1:]), world_id=world.id,
                key=f"follow:{f.id}:{game_date}") is not None:
            sent += 1
    db.flush()
    return sent
