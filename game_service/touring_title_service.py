"""The touring champion: several promotions share one title, and whoever holds it visits each in turn.

A promoter starts the tour, names the title and asks others in. Computer-run promotions answer at
once and join unless they can't stand you; people get an invitation. Every three weeks the champion
turns up at the next promotion on the list, whichever they visited longest ago, and defends against
that promotion's challenger on its next show. The host pays the champion's promotion for the visit.

The title belongs to whichever promotion has the champion. That promotion can also book it at home, and it is
an ordinary title everywhere else in the game: reigns, prestige, defenses and history all work.
When the holder leaves for a promotion outside the tour, or theirs quits it, the title is vacant and
the next stop fills it. One tour to a world. The state is one note; the title is a normal row.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import divisions, world_notes
from game_service.show_service import _book_match, remove_segment
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, WorldDB,
)
from models.ids import stable_key

KEY = "touring_title"
EVERY, LOOK_AHEAD = 21, 14
TURN_DAYS = 10
FEE, FEE_PER_NAME = 1_000, 100
JOIN_REGARD = -20
KEPT = 30
DIVISIONS = ("men", "women", "open")


def _load(db: Session, world_id: str) -> Dict[str, Any]:
    return world_notes.load(db, world_id, KEY)


def _title(db: Session, note: Dict[str, Any]) -> Optional[ChampionshipDB]:
    title = db.get(ChampionshipDB, note["title_id"]) if note.get("title_id") else None
    return title if title is not None and title.is_active else None


def check_free(db: Session, title: ChampionshipDB, verb: str) -> None:
    """A shared title isn't one promoter's to change. Called where titles are edited, retired and unified."""
    if title is not None and _load(db, title.world_id).get("title_id") == title.id:
        raise ValueError(f"The {title.name} belongs to the whole tour, so you can't {verb} it.")


def _feds(db: Session, note: Dict[str, Any]) -> List[GameFederationDB]:
    found = [db.get(GameFederationDB, f) for f in note.get("members", [])]
    return [f for f in found if f is not None and f.is_active]


def _roster(db: Session, fed_id: str, title: ChampionshipDB) -> List[GameWrestlerDB]:
    """Everyone fit who may hold the title, biggest names first."""
    rows = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.is_injured.isnot(True)).all()
    return sorted({w.id: w for w in rows if divisions.fits_title(w, title)}.values(), key=lambda w: (-(w.popularity or 0), stable_key(w.id)))


# -- who is in ------------------------------------------------------------------------

def start(db: Session, world: WorldDB, fed: GameFederationDB, name: str, division: str, invite: List[str]) -> Dict[str, List[str]]:
    """Found the tour. Returns who joined, who said no and who has an invitation."""
    note = _load(db, world.id)
    if _title(db, note) is not None:
        raise ValueError("This world already has a touring champion.")
    name = " ".join((name or "").split())
    if not 3 <= len(name) <= 60:
        raise ValueError("Give the title a name of 3 to 60 characters.")
    if division not in DIVISIONS:
        raise ValueError("The title is for men, women or everyone.")
    asked = [db.get(GameFederationDB, f) for f in dict.fromkeys(invite) if f != fed.id]
    if not asked or any(f is None or f.world_id != world.id or not f.is_active for f in asked):
        raise ValueError("Ask at least one other promotion in this world.")
    if db.query(ChampionshipDB.id).filter(ChampionshipDB.world_id == world.id, ChampionshipDB.name.ilike(name), ChampionshipDB.is_active.is_(True)).first():
        raise ValueError("There's already a title by that name.")
    said: Dict[str, List[str]] = {"joined": [], "refused": [], "invited": []}
    members, invited = [fed.id], []
    for other in asked:
        if other.is_npc:
            yes = _regard(db, other, fed) >= JOIN_REGARD
            said["joined" if yes else "refused"].append(other.name)
            members += [other.id] if yes else []
        else:
            invited.append(other.id)
            said["invited"].append(other.name)
    if len(members) + len(invited) < 2:
        raise ValueError("Nobody you asked wants to be in it.")
    title = ChampionshipDB(world_id=world.id, federation_id=fed.id, name=name, division=division, prestige=50, defenses=0)
    db.add(title)
    db.flush()
    world_notes.save(db, world.id, KEY, {"title_id": title.id, "members": members, "invited": invited, "visited": {}, "met": {}, "challengers": {},
                                         "next": _after(str(world.current_game_date), 7), "stop": None, "past": []})
    return said


def _regard(db: Session, ai: GameFederationDB, other: GameFederationDB) -> int:
    from game_service import ai_deal_service
    return ai_deal_service._regard(db, ai, other.id)


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=days)).isoformat()


def _running(db: Session, world: WorldDB) -> Dict[str, Any]:
    note = _load(db, world.id)
    if _title(db, note) is None:
        raise ValueError("There's no touring champion in this world.")
    return note


def join(db: Session, world: WorldDB, fed: GameFederationDB) -> None:
    note = _running(db, world)
    if fed.id in note["members"]:
        raise ValueError("You're already on the tour.")
    note.update(members=[*note["members"], fed.id], invited=[f for f in note["invited"] if f != fed.id])
    world_notes.save(db, world.id, KEY, note)


def leave(db: Session, world: WorldDB, fed: GameFederationDB) -> None:
    """Quit the tour, or turn the invitation down. A champion of yours gives the title up."""
    note = _running(db, world)
    if fed.id in note["invited"]:
        note["invited"] = [f for f in note["invited"] if f != fed.id]
    elif fed.id in note["members"]:
        note["members"] = [f for f in note["members"] if f != fed.id]
    else:
        raise ValueError("You aren't on the tour.")
    _call_off(db, note)
    _settle_home(db, world, note, str(world.current_game_date))
    world_notes.save(db, world.id, KEY, note)


def choose(db: Session, world: WorldDB, fed: GameFederationDB, wrestler_id: Optional[str]) -> None:
    """Who meets the champion when they come to you. None leaves it to your biggest name."""
    note = _running(db, world)
    if fed.id not in note["members"]:
        raise ValueError("You aren't on the tour.")
    if (note.get("stop") or {}).get("host") == fed.id:
        raise ValueError("That match is on your card already.")
    title = _title(db, note)
    if wrestler_id and title is not None and wrestler_id not in {w.id for w in _roster(db, fed.id, title)}:
        raise ValueError("Pick someone fit, signed to you, who can hold this title.")
    picks = {k: v for k, v in note["challengers"].items() if k != fed.id}
    note["challengers"] = {**picks, fed.id: wrestler_id} if wrestler_id else picks
    world_notes.save(db, world.id, KEY, note)


# -- where the title lives --------------------------------------------------------------

def _home(db: Session, wrestler_id: str) -> Optional[str]:
    row = db.query(ContractDB.federation_id).filter_by(wrestler_id=wrestler_id, status="active").first()
    return str(row[0]) if row else None


def _settle_home(db: Session, world: WorldDB, note: Dict[str, Any], today: str) -> Optional[str]:
    """Move the title to its champion's promotion, or vacate it. Returns the name of a champion who lost it that way."""
    title = _title(db, note)
    members = [f.id for f in _feds(db, note)]
    if title is None or not members:
        return None
    lost = None
    if title.current_holder_id:
        home = _home(db, title.current_holder_id)
        if home in members:
            title.federation_id, title.brand_id = home, None
            db.flush()      # the card is booked by a query on where the title lives
            return None
        lost = getattr(db.get(GameWrestlerDB, title.current_holder_id), "name", "The champion")
        for reign in db.query(ChampionshipHistoryDB).filter_by(championship_id=title.id, reign_end=None):
            reign.reign_end, reign.how_lost, reign.defenses = today, "vacated", title.defenses or 0
        title.current_holder_id, title.current_reign_start, title.defenses = None, None, 0
        title.current_holder2_id = title.current_holder_team_id = None
    if title.federation_id not in members:
        title.federation_id = members[0]
    db.flush()
    return lost


# -- the road --------------------------------------------------------------------------

def _booked(db: Session, note: Dict[str, Any]) -> Optional[tuple]:
    """The stop's match, its segment and its show, while they still stand."""
    stop = note.get("stop")
    if not stop:
        return None
    return db.query(MatchDB, ShowSegmentDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(MatchDB.id == stop["match_id"]).first()


def _call_off(db: Session, note: Dict[str, Any]) -> None:
    """Take a stop that hasn't happened off its card."""
    found = _booked(db, note)
    if found is not None and not found[0].is_completed and not found[2].live_state:
        remove_segment(db, found[2].id, found[1].id)
        db.flush()
    note["stop"] = None


def _people(db: Session, match_id: str) -> List[str]:
    return [w for (w,) in db.query(MatchParticipantDB.wrestler_id).filter_by(match_id=match_id, role="competitor")]


def before_shows(db: Session, world: WorldDB, yesterday: str, today: str, log_event: Callable, tell: Callable) -> List[str]:
    """Settle the last stop, and put the next one on a card. Runs once today's cards are made and before they run."""
    note = _load(db, world.id)
    title = _title(db, note)
    if title is None:
        return []
    lines: List[str] = []
    found = _booked(db, note)
    if note.get("stop") and (found is None or found[0].is_completed or found[2].is_canceled or found[2].is_completed):
        lines += _stop_over(db, world, note, title, found, today, log_event)
    lost = _settle_home(db, world, note, today)
    if lost:
        line = f"{lost} is no longer with a promotion on the tour, so the {title.name} is vacant."
        log_event("title_vacated", line, [title.id], 7)
        lines.append(line)
    booked = _booked(db, note)
    if booked is not None:
        match, _segment, show = booked
        people = _people(db, match.id)
        fit = {w.id for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(people), GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.isnot(True))}
        if not show.live_state and (len(fit) < len(people) or (title.current_holder_id and title.current_holder_id not in people)):
            _call_off(db, note)   # hurt, or the title changed hands at home: line up somebody else
    if not note.get("stop") and today >= note["next"]:
        lines += _next_stop(db, world, note, title, yesterday, today, log_event, tell)
    world_notes.save(db, world.id, KEY, note)
    return lines


def _stop_over(db: Session, world: WorldDB, note: Dict[str, Any], title: ChampionshipDB, found: Optional[tuple], today: str, log_event: Callable) -> List[str]:
    stop, note["stop"] = note["stop"], None
    if found is None or not found[0].is_completed:
        return []       # the promoter took it off, or the show never ran: the champion tries again
    match, _segment, show = found
    host, payee = db.get(GameFederationDB, stop["host"]), db.get(GameFederationDB, stop.get("champion_fed") or "")
    if host is not None and payee is not None:
        host.budget = (host.budget or 0) - stop["fee"]
        payee.budget = (payee.budget or 0) + stop["fee"]
    winner = db.get(GameWrestlerDB, title.current_holder_id) if title.current_holder_id else None
    changed = bool(winner is not None and winner.id != stop.get("champion"))
    note["visited"] = {**note["visited"], stop["host"]: str(show.game_date)}
    note["turn"] = None
    note["met"] = {**note["met"], stop["host"]: stop["challenger"]}
    note["next"] = _after(str(show.game_date), EVERY)
    note["challengers"] = {k: v for k, v in note["challengers"].items() if k != stop["host"]}
    note["past"] = [{"on": show.game_date, "show": show.name, "host": host.name if host else "", "match": stop["billing"], "rating": match.match_rating,
                     "champion": winner.name if winner else None, "changed": changed}, *note["past"]][:KEPT]
    if not changed or winner is None:
        return []
    home = db.get(GameFederationDB, _home(db, winner.id) or "")
    line = f"{winner.name} takes the {title.name}" + (f" for {home.name}." if home is not None else ".")
    log_event("touring_title", line, [winner.id, title.id], 8)
    return [line]


def _next_stop(db: Session, world: WorldDB, note: Dict[str, Any], title: ChampionshipDB, yesterday: str, today: str, log_event: Callable, tell: Callable) -> List[str]:
    members = _feds(db, note)
    champion = db.get(GameWrestlerDB, title.current_holder_id) if title.current_holder_id else None
    if champion is not None and (champion.is_injured or not champion.is_active):
        return []
    away = _home(db, champion.id) if champion is not None else None
    hosts = sorted((f for f in members if f.id != away), key=lambda f: (note["visited"].get(f.id, ""), f.name, stable_key(f.id)))
    if hosts and (note.get("turn") or {}).get("host") == hosts[0].id and today >= _after(note["turn"]["from"], TURN_DAYS):
        note["visited"] = {**note["visited"], hosts[0].id: today}       # they put nothing on: back of the queue
        hosts = [*hosts[1:], hosts[0]]
    if hosts and (note.get("turn") or {}).get("host") != hosts[0].id:
        note["turn"] = {"host": hosts[0].id, "from": today}
    hosts = hosts[:1]
    for host in hosts:
        show = _show(db, host, yesterday, today)
        if show is None:
            continue
        home = [w for w in _roster(db, host.id, title) if champion is None or divisions.can_face(w, champion, divisions.intergender(world))]
        fresh = [w for w in home if w.id != note["met"].get(host.id)] or home       # not the one from last time
        chosen = [w for w in home if w.id == note["challengers"].get(host.id)] or fresh[:1]
        visitor = champion
        if visitor is None and chosen:    # vacant: the biggest name from the promotions that aren't hosting
            others = sorted((w for f in members if f.id != host.id for w in _roster(db, f.id, title)[:3]
                             if divisions.can_face(w, chosen[0], divisions.intergender(world))), key=lambda w: (-(w.popularity or 0), stable_key(w.id)))
            visitor = next((w for w in others if not _busy(db, w.id, show)), None)
        if not chosen or visitor is None or _busy(db, visitor.id, show):
            continue
        _make_way(db, host, show, chosen[0].id)
        payee = _home(db, visitor.id)
        try:
            segment = _book_match(db, show, world.id, [visitor.id, chosen[0].id], is_title_match=True, championship_id=title.id,
                                  title_federation_id=title.federation_id, planned_duration_minutes=20, check_roster=False)
        except ValueError:
            continue
        billing = f"{visitor.name} against {chosen[0].name}"
        note["stop"] = {"match_id": segment.match_id, "host": host.id, "champion": champion.id if champion else None, "champion_fed": payee,
                        "challenger": chosen[0].id, "fee": FEE + FEE_PER_NAME * (visitor.popularity or 0), "billing": billing}
        what = "defends" if champion is not None else "fights for"
        if not host.is_npc:
            tell(f"[TOUR] The {title.name} comes to {show.name} on {show.game_date}: {billing}. It's on your card.", federation_ids=[host.id])
        line = f"{visitor.name} {what} the {title.name} against {chosen[0].name} on {host.name}'s {show.name}."
        log_event("touring_title", line, [visitor.id, chosen[0].id, title.id], 6)
        return [line]
    return []


def _show(db: Session, host: GameFederationDB, yesterday: str, today: str) -> Optional[ShowDB]:
    """The host's next open show. A computer-run promotion books on the day, so only a card it has already made counts."""
    rows = db.query(ShowDB).filter(
        ShowDB.federation_id == host.id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= (yesterday if host.is_npc else today), ShowDB.game_date <= (today if host.is_npc else _after(today, LOOK_AHEAD)),
    ).order_by(ShowDB.game_date, ShowDB.id).all()
    for show in rows:
        ready = not host.is_npc or db.query(ShowSegmentDB.id).filter(ShowSegmentDB.show_id == show.id, ShowSegmentDB.match_id.isnot(None)).first()
        if ready and not show.live_state:
            return show
    return None


def _busy(db: Session, wrestler_id: str, show: ShowDB) -> bool:
    """Already booked somewhere that day."""
    return db.query(MatchParticipantDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(MatchParticipantDB.wrestler_id == wrestler_id, ShowDB.game_date == show.game_date,
                                                           ShowDB.is_canceled.is_(False)).first() is not None


def _make_way(db: Session, host: GameFederationDB, show: ShowDB, wrestler_id: str) -> None:
    """On a computer-run card, the challenger's ordinary match makes way for this one."""
    if not host.is_npc:
        return
    for segment, match in db.query(ShowSegmentDB, MatchDB).join(MatchDB, MatchDB.id == ShowSegmentDB.match_id).join(
            MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id).filter(
            ShowSegmentDB.show_id == show.id, MatchParticipantDB.wrestler_id == wrestler_id, MatchDB.match_type == "singles",
            MatchDB.is_title_match.isnot(True), MatchDB.is_completed.isnot(True)).all():
        remove_segment(db, show.id, segment.id)
    db.flush()


# -- the page --------------------------------------------------------------------------

def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    note = _load(db, world.id)
    title = _title(db, note)
    if title is None:
        others = db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True), GameFederationDB.id != fed.id)
        return {"tour": None, "promotions": [{"id": f.id, "name": f.name, "played": not f.is_npc} for f in others.order_by(GameFederationDB.name, GameFederationDB.id)]}
    members, holder = _feds(db, note), db.get(GameWrestlerDB, title.current_holder_id) if title.current_holder_id else None
    names = {f.id: f.name for f in members}
    found = _booked(db, note)
    mine = fed.id in note["members"]
    out: Dict[str, Any] = {
        "name": title.name, "title_id": title.id, "champion": holder.name if holder else None, "since": title.current_reign_start, "defenses": title.defenses or 0,
        "home": names.get(title.federation_id) if holder else None, "members": sorted(names.values()), "member": mine, "invited": fed.id in note["invited"],
        "next": note["next"], "past": note["past"][:8],
        "stop": {"show": found[2].name, "show_id": found[2].id, "on": found[2].game_date, "host": names.get(note["stop"]["host"], ""), "match": note["stop"]["billing"]} if found else None}
    if mine:
        out["roster"] = [{"id": w.id, "name": w.name} for w in _roster(db, fed.id, title) if w.id != title.current_holder_id]
        out["challenger"] = note["challengers"].get(fed.id)
        out["can_choose"] = (note.get("stop") or {}).get("host") != fed.id
    return {"tour": out, "promotions": []}
