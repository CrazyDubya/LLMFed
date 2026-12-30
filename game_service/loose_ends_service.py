"""Loose ends: what the crowd is still waiting for.

Nothing here is stored. It reads a promotion's recent shows and open promises and
lists the stories that were started and then dropped:

- an attack, a betrayal or a call-out that the other side never answered;
- a feud that's still running but hasn't been seen for three weeks;
- a title shot or a match promised backstage and not yet booked;
- a briefcase nobody has cashed in;
- a belt that has been vacant for two weeks.

Each says how long it has waited and, when a coming card already settles it, which
one. After a quarter the crowd has forgotten, so older ones drop off. Things that
happened on TV and in public records only, apart from the promoter's own promises.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, FrozenSet, List, NamedTuple, Optional, Set

from sqlalchemy.orm import Session

from game_service import briefcase_service
from models.game_models import (
    BackstageTalkDB, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB,
    MatchParticipantDB, PromoDB, ShowDB, ShowSegmentDB, StorylineDB, WorldDB,
)

FORGOTTEN_DAYS = 91
ANSWER_DAYS = 7
FEUD_DAYS = 21
CASE_DAYS = 28
VACANT_DAYS = 14
MAX_ITEMS = 12
RUNNING = ("brewing", "active", "climax")
PROVOKES = {"attack": "{a} attacked {b}", "betrayal": "{a} turned on {b}", "interview": "{a} called out {b}",
            "backstage": "{a} confronted {b}"}


class Moment(NamedTuple):
    """One segment: who was in it and, when someone started something, who did it to whom."""
    day: str
    position: int
    show: ShowDB
    people: FrozenSet[str]
    kind: Optional[str] = None
    by: Optional[str] = None
    to: Optional[str] = None


def _ago(today: str, day: str) -> int:
    return (date.fromisoformat(today) - date.fromisoformat(day[:10])).days


def _moments(db: Session, fed_id: str, today: str, done: bool) -> List[Moment]:
    query = db.query(ShowSegmentDB, ShowDB).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(done))
    if done:
        since = date.fromordinal(date.fromisoformat(today).toordinal() - FORGOTTEN_DAYS).isoformat()
        query = query.filter(ShowDB.game_date >= since)
    else:
        query = query.filter(ShowDB.game_date >= today, ShowDB.is_canceled.isnot(True))
    rows = query.order_by(ShowDB.game_date, ShowDB.id, ShowSegmentDB.position).all()

    matches: Dict[str, Set[str]] = {}
    ids = [seg.match_id for seg, _ in rows if seg.match_id]
    for match_id, wrestler_id in db.query(MatchParticipantDB.match_id, MatchParticipantDB.wrestler_id).filter(
            MatchParticipantDB.match_id.in_(ids)):
        matches.setdefault(match_id, set()).add(wrestler_id)
    promos = {p.id: p for p in db.query(PromoDB).filter(PromoDB.id.in_([s.promo_id for s, _ in rows if s.promo_id]))}

    out = []
    for seg, show in rows:
        base = (show.game_date, seg.position, show)
        if seg.match_id:
            out.append(Moment(*base, frozenset(matches.get(seg.match_id, ()))))
        elif seg.promo_id in promos:
            promo = promos[seg.promo_id]
            to = promo.target_wrestler_id
            out.append(Moment(*base, frozenset(filter(None, (promo.wrestler_id, to))),
                              "interview" if to else None, promo.wrestler_id, to))
        elif seg.angle:
            cast = seg.angle
            by, to = cast.get("wrestler_id"), cast.get("target_wrestler_id")
            people = frozenset(filter(None, (by, to, *(cast.get("partners") or []), *(cast.get("against") or []))))
            out.append(Moment(*base, people, cast.get("kind") if to else None, by, to))
    return out


def _roster(db: Session, fed_id: str) -> Dict[str, str]:
    return dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True)))


def _unanswered(past: List[Moment], names: Dict[str, str], today: str) -> Dict[FrozenSet[str], Dict[str, Any]]:
    """The last thing between two people, when one of them did it to the other and that was the end of it."""
    last: Dict[FrozenSet[str], Moment] = {}
    for moment in past:
        if moment.kind in PROVOKES and moment.by in names and moment.to in names:
            last[frozenset((moment.by, moment.to))] = moment
    found = {}
    for pair, m in last.items():
        later = (x for x in past if (x.day, x.position) > (m.day, m.position))
        by, to = names[m.by or ""], names[m.to or ""]
        if _ago(today, m.day) < ANSWER_DAYS or any(pair <= x.people for x in later):
            continue
        what = PROVOKES[m.kind or ""].format(a=by, b=to)
        found[pair] = {"kind": "unanswered", "text": f"{what} at {m.show.name}, and {to} never answered.",
                       "since": m.day, "people": [m.to, m.by]}
    return found


def _stopped_feuds(db: Session, fed: GameFederationDB, past: List[Moment], names: Dict[str, str], today: str,
                   skip: Set[FrozenSet[str]]) -> List[Dict[str, Any]]:
    out = []
    for feud in db.query(StorylineDB).filter(StorylineDB.federation_id == fed.id, StorylineDB.status.in_(RUNNING),
                                             StorylineDB.start_date.isnot(None)).order_by(StorylineDB.id):
        people = [p.wrestler_id for p in sorted(feud.participants, key=lambda p: p.id or 0)][:2]
        pair = frozenset(people)
        if len(pair) != 2 or pair in skip or not pair <= names.keys():
            continue
        seen = max([m.day for m in past if pair <= m.people], default=feud.start_date)
        since = max(seen, feud.start_date)
        if _ago(today, since) >= FEUD_DAYS:
            out.append({"kind": "feud", "text": f"{feud.name} is still running, but the two haven't been on a show "
                                                "together since.", "since": since, "people": people})
    return out


def _promises(db: Session, fed: GameFederationDB, names: Dict[str, str]) -> List[Dict[str, Any]]:
    rows = db.query(BackstageTalkDB).filter(BackstageTalkDB.federation_id == fed.id,
                                            BackstageTalkDB.promise_status == "open").order_by(BackstageTalkDB.id)
    return [{"kind": "promise", "text": f"You promised {names[t.wrestler_id]} "
                                        f"{'a title shot' if t.promise_kind == 'title_shot' else 'a match'} "
                                        f"by {t.promise_deadline}.",
             "since": t.talk_date, "people": [t.wrestler_id]} for t in rows if t.wrestler_id in names]


def _cases(db: Session, fed: GameFederationDB, names: Dict[str, str], today: str) -> List[Dict[str, Any]]:
    return [{"kind": "briefcase", "text": f"{names[c.holder_id]} still has the briefcase. It runs out on {c.expires_on}.",
             "since": c.won_on, "people": [c.holder_id]}
            for c in briefcase_service.all_active(db, fed.id)
            if c.holder_id in names and _ago(today, c.won_on) >= CASE_DAYS]


def _vacancies(db: Session, fed: GameFederationDB, today: str) -> List[Dict[str, Any]]:
    out = []
    for title in db.query(ChampionshipDB).filter(
            ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
            ChampionshipDB.current_holder_id.is_(None)).order_by(ChampionshipDB.id):
        ends = [end for (end,) in db.query(ChampionshipHistoryDB.reign_end).filter(
            ChampionshipHistoryDB.championship_id == title.id) if end]
        if ends and _ago(today, max(ends)) >= VACANT_DAYS:
            out.append({"kind": "vacant", "text": f"The {title.name} has no champion.", "since": max(ends), "people": []})
    return out


def _booked(item: Dict[str, Any], coming: List[Moment]) -> Optional[str]:
    """The next card that settles a story between two people."""
    if item["kind"] not in ("unanswered", "feud"):
        return None
    pair = set(item["people"])
    return next((f"{m.show.name} on {m.day}" for m in coming if pair <= m.people), None)


def build(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    """Everything still open, longest wait first; what's already booked goes last."""
    today = world.current_game_date
    names = _roster(db, fed.id)
    past, coming = _moments(db, fed.id, today, True), _moments(db, fed.id, today, False)
    unanswered = _unanswered(past, names, today)
    found = [*unanswered.values(), *_stopped_feuds(db, fed, past, names, today, set(unanswered)),
             *_promises(db, fed, names), *_cases(db, fed, names, today), *_vacancies(db, fed, today)]
    items = [{**item, "days": _ago(today, item["since"]), "booked": _booked(item, coming),
              "people": [{"wrestler_id": wid, "name": names[wid]} for wid in item["people"]]} for item in found]
    items = [i for i in items if i["kind"] in ("promise", "briefcase") or i["days"] <= FORGOTTEN_DAYS]
    items.sort(key=lambda i: (i["booked"] is not None, -i["days"], i["text"]))
    return {"federation_id": fed.id, "items": items[:MAX_ITEMS], "more": max(0, len(items) - MAX_ITEMS)}
