"""The Cup: once a year every promotion sends two men and two women, and one of them hosts.

* **Aug 15:** the host is named, whoever hosted longest ago. Every promotion enters
  its two biggest names in each division. A promoter who plays can change theirs until
  the draw.
* **Aug 31:** the draw. Two people from one promotion never meet in the first round.
* **September:** one night a week on Saturdays, on the host's own show, until both
  divisions have a winner. A draw is fought again the next week, and anyone hurt or
  retired forfeits.

The host keeps the gates. Each winner gains popularity and their promotion gains prestige
and momentum. The brackets are ordinary tournaments on the host's books, so booking,
forfeits and show pages all work; the rest of the state sits in one world record.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import divisions
from game_service import promoter_tournament_service as tournaments
from game_service.tournament_service import TournamentBracket, TournamentFormat, create_tournament
from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, ShowDB, WorldDB, WorldNewsDB, WorldStateDB,
)
from models.tournament_models import PromoterTournamentDB

KEY = "the_cup"
ANNOUNCED, DRAWN = "-08-15", "-08-31"
EACH = 2
MIN_PROMOTIONS = 2
SATURDAY = 5
NOTICE_DAYS = 4
LAST_MONTH = "11"
CAPACITY = 15_000
CUPS = {divisions.MALE: "men", divisions.FEMALE: "women"}
POPULARITY, PRESTIGE, MOMENTUM, HOST_PRESTIGE = 10, 3, 5, 1


class CupError(ValueError):
    pass


def _row(db: Session, world_id: str) -> Optional[WorldStateDB]:
    return db.query(WorldStateDB).filter_by(world_id=world_id, key=KEY).first()


def _save(db: Session, world_id: str, value: Dict[str, Any]) -> None:
    row = _row(db, world_id)
    if row is None:
        db.add(WorldStateDB(world_id=world_id, key=KEY, value=value))
    else:
        row.value = value
    db.flush()


def state(db: Session, world_id: str) -> Dict[str, Any]:
    row = _row(db, world_id)
    return dict(row.value or {}) if row is not None else {}


def _name(fed: Optional[GameFederationDB]) -> str:
    return str(fed.short_name or fed.name) if fed is not None else "A promotion"


def _promotions(db: Session, world_id: str) -> List[GameFederationDB]:
    return db.query(GameFederationDB).filter(GameFederationDB.world_id == world_id, GameFederationDB.is_active.is_(True)
                                             ).order_by(GameFederationDB.name, GameFederationDB.id).all()


def _available(db: Session, federation_id: str, gender: str) -> List[GameWrestlerDB]:
    """Who a promotion could send, biggest names first. People on loan go with whoever has them."""
    people = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.isnot(True),
    ).order_by(func.coalesce(GameWrestlerDB.popularity, 50).desc(), GameWrestlerDB.name, GameWrestlerDB.id).all()
    return [w for w in people if divisions.gender_of(w) == gender]


def _entrants(db: Session, federation_id: str, gender: str, picked: List[str]) -> List[GameWrestlerDB]:
    """The promoter's picks who can still go, topped up with the next biggest names."""
    pool = _available(db, federation_id, gender)
    chosen = [w for w in pool if w.id in picked]
    return (chosen + [w for w in pool if w.id not in picked])[:EACH]


# -- the year --------------------------------------------------------------------------

def _host(db: Session, world_id: str, past: List[Dict[str, Any]]) -> Optional[GameFederationDB]:
    """Whoever hosted longest ago; a promotion that never has goes first, the most prestigious of those."""
    last = {h["host_id"]: h["year"] for h in past}
    feds = [f for f in _promotions(db, world_id) if any(len(_available(db, str(f.id), g)) >= EACH for g in CUPS)]
    if len(feds) < MIN_PROMOTIONS:
        return None
    return min(feds, key=lambda f: (last.get(f.id, 0), -(f.prestige or 0), f.name, f.id))


def announce(db: Session, world: WorldDB, today: str, log_event: Callable, private_event: Callable) -> List[str]:
    saved = state(db, str(world.id))
    host = _host(db, str(world.id), saved.get("past") or [])
    if host is None:
        return []
    _save(db, str(world.id), {"past": saved.get("past") or [], "year": int(today[:4]), "host_id": host.id,
                              "picks": {}, "brackets": {}, "nights": [], "stage": "entries"})
    line = f"{_name(host)} will host The Cup {today[:4]}. Every promotion sends two men and two women."
    log_event("seasonal_event", line, [host.id], importance=7)
    db.add(WorldNewsDB(world_id=world.id, headline=line[:200], body="The draw is on August 31, and the first night is a week later.",
                       category="business", game_date=today, is_kayfabe=True, source="The Cup", related_entities=[host.id]))
    private_event("[SEASON] Pick your two men and two women for The Cup on the Tournaments page by August 31.",
                  federation_ids=[f.id for f in _promotions(db, str(world.id)) if not f.is_npc])
    return [line]


def enter(db: Session, world: WorldDB, federation_id: str, gender: str, wrestler_ids: List[str]) -> None:
    """A promoter's own picks for one division, any time before the draw."""
    saved = state(db, str(world.id))
    if saved.get("stage") != "entries":
        raise CupError("Entries for The Cup are open from August 15 to 31.")
    if gender not in CUPS:
        raise CupError("Pick the men's or the women's cup.")
    pool = {str(w.id) for w in _available(db, federation_id, gender)}
    picked = list(dict.fromkeys(wrestler_ids))
    if len(picked) > EACH or not set(picked) <= pool:
        raise CupError(f"Pick up to {EACH} healthy wrestlers of yours in that division.")
    picks = {**(saved.get("picks") or {})}
    picks[federation_id] = {**(picks.get(federation_id) or {}), CUPS[gender]: picked}
    _save(db, str(world.id), {**saved, "picks": picks})


def _draw(name: str, teams: Dict[str, List[GameWrestlerDB]]) -> TournamentBracket:
    """Seed by popularity, turning the second names round until no first-round pair share a promotion."""
    home = {str(w.id): fed for fed, people in teams.items() for w in people}
    names = {str(w.id): str(w.name) for people in teams.values() for w in people}

    def ranked(slot: int) -> List[str]:
        found = [people[slot] for people in teams.values() if len(people) > slot]
        return [str(w.id) for w in sorted(found, key=lambda w: (-unless_none(w.popularity, 50), w.name, w.id))]

    first, second = ranked(0), ranked(1)
    bracket = create_tournament(name, TournamentFormat.SINGLE_ELIMINATION, first + second, wrestler_names=names)
    for turn in range(1, len(second)):
        if not any(m.participant_a_id and m.participant_b_id and home[str(m.participant_a_id)] == home[str(m.participant_b_id)]
                   for m in bracket.matches if m.round_number == 1):
            break
        bracket = create_tournament(name, TournamentFormat.SINGLE_ELIMINATION, first + second[turn:] + second[:turn],
                                    wrestler_names=names)
    return bracket


def draw(db: Session, world: WorldDB, today: str, log_event: Callable) -> List[str]:
    saved = state(db, str(world.id))
    if saved.get("stage") != "entries" or saved.get("year") != int(today[:4]):
        return []
    host = db.get(GameFederationDB, saved["host_id"])
    brackets, homes = {}, {}
    for gender, key in CUPS.items():
        teams = {str(f.id): _entrants(db, str(f.id), gender, ((saved.get("picks") or {}).get(str(f.id)) or {}).get(key) or [])
                 for f in _promotions(db, str(world.id))}
        teams = {fed: people for fed, people in teams.items() if people}
        if len(teams) < MIN_PROMOTIONS:
            continue
        bracket = _draw(f"The Cup {today[:4]}: {key.capitalize()}", teams)
        row = PromoterTournamentDB(id=bracket.tournament_id, world_id=world.id, federation_id=host.id, bracket=asdict(bracket))
        db.add(row)
        brackets[key] = row.id
        homes.update({str(w.id): fed for fed, people in teams.items() for w in people})
    if not brackets:
        _save(db, str(world.id), {**saved, "stage": "over"})
        return []
    db.flush()
    _save(db, str(world.id), {**saved, "brackets": brackets, "homes": homes, "stage": "running"})
    _next_night(db, world, today)
    line = f"The draw for The Cup is out: {len(homes)} entrants from {len(set(homes.values()))} promotions."
    log_event("seasonal_event", line, [host.id], importance=6)
    return [line]


def _open_bouts(db: Session, saved: Dict[str, Any]) -> List[tuple]:
    out: List[tuple] = []
    for key in sorted(saved.get("brackets") or {}):
        row = db.get(PromoterTournamentDB, saved["brackets"][key])
        if row is not None:
            out.extend((row, bout.match_id) for bout in tournaments._load_bracket(row).get_pending_matches())
    return out


def _next_night(db: Session, world: WorldDB, today: str) -> Optional[ShowDB]:
    """The next Saturday's show, with every bout that's ready on it."""
    from game_service import show_service
    from game_service.world_service import pick_venue
    saved = state(db, str(world.id))
    host = db.get(GameFederationDB, saved["host_id"])
    bouts = _open_bouts(db, saved)
    if host is None or not host.is_active or not bouts:
        return None
    day = date.fromisoformat(today) + timedelta(days=NOTICE_DAYS)
    day += timedelta(days=(SATURDAY - day.weekday()) % 7)
    number = len(saved["nights"]) + 1
    show = show_service.create_show(
        db, str(world.id), str(host.id), name=f"The Cup {saved['year']}: Night {number}", show_type="special",
        venue=pick_venue(host.home_region or "Northeast", CAPACITY, world), capacity=CAPACITY, game_date=day.isoformat())
    for row, bout_id in bouts:
        tournaments.book_bout(db, str(world.id), str(host.id), str(row.id), bout_id, str(show.id))
    _save(db, str(world.id), {**saved, "nights": [*saved["nights"], show.id]})
    return show


def _finish(db: Session, world: WorldDB, saved: Dict[str, Any], today: str, log_event: Callable) -> List[str]:
    lines, winners = [], {}
    host = db.get(GameFederationDB, saved["host_id"])
    for key, tournament_id in sorted(saved["brackets"].items()):
        row = db.get(PromoterTournamentDB, tournament_id)
        winner = db.get(GameWrestlerDB, row.bracket.get("winner_id")) if row and row.bracket.get("winner_id") else None
        if winner is None:
            continue
        fed = db.get(GameFederationDB, (saved.get("homes") or {}).get(str(winner.id)))
        winner.popularity = min(100, (50 if winner.popularity is None else winner.popularity) + POPULARITY)
        if fed is not None:
            fed.prestige = min(100, (fed.prestige or 0) + PRESTIGE)
            fed.momentum = min(100, (50 if fed.momentum is None else fed.momentum) + MOMENTUM)
        winners[key] = {"wrestler_id": winner.id, "name": winner.name, "federation": _name(fed)}
        line = f"{winner.name} of {_name(fed)} wins The Cup {saved['year']} ({key})."
        log_event("season_trophy", f"TROPHY: {line}", [winner.id, *([fed.id] if fed else [])], importance=9)
        db.add(WorldNewsDB(world_id=world.id, headline=line[:200], body=f"{_name(host)} hosted, and every promotion sent its best.",
                           category="championship", game_date=today, is_kayfabe=True, source="The Cup",
                           related_entities=[winner.id]))
        lines.append(line)
    if host is not None:
        host.prestige = min(100, (host.prestige or 0) + HOST_PRESTIGE)
    past = [*(saved.get("past") or []), {"year": saved["year"], "host_id": saved["host_id"], "host": _name(host),
                                         "winners": winners}]
    _save(db, str(world.id), {**saved, "past": past, "stage": "over"})
    return lines


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private_event: Callable) -> List[str]:
    """After the day's shows: the announcement, the draw, the next night and the winners."""
    if today.endswith(ANNOUNCED):
        return announce(db, world, today, log_event, private_event)
    if today.endswith(DRAWN):
        return draw(db, world, today, log_event)
    if not "09" <= today[5:7] <= LAST_MONTH:
        return []
    saved = state(db, str(world.id))
    if saved.get("stage") != "running" or saved.get("year") != int(today[:4]):
        return []
    night = db.get(ShowDB, saved["nights"][-1]) if saved["nights"] else None
    if night is not None and not night.is_completed and not night.is_canceled and night.game_date >= today:
        return []
    rows = [db.get(PromoterTournamentDB, t) for t in saved["brackets"].values()]
    if all(r is None or r.bracket.get("is_complete") for r in rows):
        return _finish(db, world, saved, today, log_event)
    if _next_night(db, world, today) is None:   # the host is gone, or nothing can be booked
        return _finish(db, world, saved, today, log_event)
    return []


# -- the page --------------------------------------------------------------------------

def view(db: Session, world: WorldDB, federation_id: Optional[str] = None) -> Dict[str, Any]:
    """The Cup as everyone sees it, plus this promotion's own entries while they're open."""
    saved = state(db, str(world.id))
    feds = {str(f.id): _name(f) for f in db.query(GameFederationDB).filter_by(world_id=world.id)}
    out: Dict[str, Any] = {"year": saved.get("year"), "stage": saved.get("stage"), "host": feds.get(saved.get("host_id", "")),
                           "past": list(reversed(saved.get("past") or [])), "brackets": [], "nights": [], "entries": None}
    if saved.get("stage") == "running" or (saved.get("stage") == "over" and saved.get("year") == int(str(world.current_game_date)[:4])):
        homes = saved.get("homes") or {}
        for key in sorted(saved.get("brackets") or {}):
            row = db.get(PromoterTournamentDB, saved["brackets"][key])
            if row is None:
                continue
            bracket = tournaments._load_bracket(row)
            names = {str(p.wrestler_id): {"name": p.name, "federation": feds.get(homes.get(str(p.wrestler_id), ""), "")}
                     for p in bracket.participants}
            out["brackets"].append({
                "key": key, "name": bracket.name, "winner": names.get(str(bracket.winner_id)),
                "rounds": [{"round": r, "bouts": [
                    {"a": names.get(str(m.participant_a_id)), "b": names.get(str(m.participant_b_id)),
                     "winner": (names.get(str(m.winner_id)) or {}).get("name")}
                    for m in bracket.matches if m.round_number == r]}
                    for r in sorted({m.round_number for m in bracket.matches})]})
        out["nights"] = [{"show_id": s.id, "name": s.name, "date": s.game_date, "done": bool(s.is_completed)}
                         for s in (db.get(ShowDB, sid) for sid in saved.get("nights") or []) if s is not None]
    if saved.get("stage") == "entries" and federation_id:
        picks = (saved.get("picks") or {}).get(federation_id) or {}
        out["entries"] = [{"gender": gender, "key": key,
                           "chosen": [str(w.id) for w in _entrants(db, federation_id, gender, picks.get(key) or [])],
                           "roster": [{"wrestler_id": w.id, "name": w.name} for w in _available(db, federation_id, gender)]}
                          for gender, key in CUPS.items()]
    return out
