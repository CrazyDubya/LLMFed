"""Fantasy teams: five wrestlers for the year, scored from what really happens to them.

Anyone who plays in or watches a world can draft one team a year. The five together can't be more
popular than the cap, so a team can't be all stars. Nobody picks a wrestler whose results they
decide: a promoter leaves out their own roster, and a wrestler's player leaves out themselves.
Each pick scores from the day after it was made. One wrestler can be swapped every four weeks.

Three pundits who live in the game draft against the first team of the year, so there is always
someone to beat. On January 1 the best team wins the year and everyone starts again.

Teams are one note per world. Points are worked out from the matches each time, never stored.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from game_service import world_notes
from models.game_models import (
    ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PlayerDB, ShowDB,
    ShowSegmentDB, UserDB, WorldDB,
)
from models.ids import stable_key

KEY = "fantasy"
SIZE = 5
CAP = 275                 # popularity for all five together
SWAP_DAYS = 28
LAST_DRAFT = "12-01"
WIN, APPEARANCE, CLASSIC, TITLE = 3, 1, 2, 10
CLASSIC_STARS = 4.0
CHAMPIONS_KEPT = 20
PUNDITS = {"pundit:stats": "The Statistician", "pundit:heart": "The Romantic", "pundit:insider": "The Insider"}


def _book(db: Session, world: WorldDB) -> Dict[str, Any]:
    book = world_notes.load(db, world.id, KEY)
    year = str(world.current_game_date)[:4]
    return book if book.get("year") == year else {"year": year, "teams": {}, "champions": book.get("champions", [])}


def _pool(db: Session, world: WorldDB) -> List[Dict[str, Any]]:
    """Everyone under contract, most popular first."""
    rows = db.query(GameWrestlerDB, GameFederationDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).join(
        GameFederationDB, GameFederationDB.id == ContractDB.federation_id).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True), ContractDB.status == "active").all()
    seen: Dict[str, Dict[str, Any]] = {}
    for w, f in rows:
        seen.setdefault(w.id, {"id": w.id, "name": w.name, "price": w.popularity or 0, "promotion": f.short_name or f.name,
                               "promotion_id": f.id, "hurt": bool(w.is_injured)})
    return sorted(seen.values(), key=lambda r: (-r["price"], r["name"], r["id"]))


def _off_limits(db: Session, world: WorldDB, user_id: str) -> tuple[set, set]:
    """(wrestlers, promotions) whose results this person decides."""
    mine = db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.user_id == user_id, PlayerDB.is_active.is_(True)).all()
    return ({p.wrestler_id for p in mine if p.wrestler_id},
            {p.federation_id for p in mine if p.federation_id and p.player_type == "promoter"})


def _choices(db: Session, world: WorldDB, user_id: str) -> List[Dict[str, Any]]:
    wrestlers, promotions = _off_limits(db, world, user_id)
    return [r for r in _pool(db, world) if r["id"] not in wrestlers and r["promotion_id"] not in promotions]


def _fill(rows: Iterable[Dict[str, Any]], pool: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Five from ``rows`` in order that still leave room under the cap for the cheapest that would fill the team."""
    cheap = sorted(r["price"] for r in pool)
    team: List[Dict[str, Any]] = []
    for r in rows:
        spent = sum(t["price"] for t in team) + r["price"]
        if len(team) < SIZE and spent + sum(cheap[:SIZE - len(team) - 1]) <= CAP:
            team.append(r)
    return team


def _pundits(db: Session, world: WorldDB, pool: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """How each pundit drafts: by record, by heart, and by who is about to break through."""
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_([r["id"] for r in pool]))}
    fit = [r for r in pool if not r["hurt"]] or pool
    return {
        "pundit:stats": _fill(sorted(fit, key=lambda r: (-(people[r["id"]].win_streak or 0), -r["price"], stable_key(r["id"]))), fit),
        "pundit:heart": _fill(sorted(fit, key=lambda r: (people[r["id"]].alignment != "face", r["price"], stable_key(r["id"]))), fit),
        "pundit:insider": _fill(sorted(fit, key=lambda r: (abs(r["price"] - CAP / SIZE), stable_key(r["id"]))), fit),
    }


def _slots(rows: List[Dict[str, Any]], today: str) -> List[Dict[str, Any]]:
    return [{"w": r["id"], "from": today, "to": None, "price": r["price"]} for r in rows]


def draft(db: Session, world: WorldDB, user_id: str, wrestler_ids: List[str], name: Optional[str] = None) -> None:
    today, book = str(world.current_game_date), _book(db, world)
    if user_id in book["teams"]:
        raise ValueError("You have a team for this year. You can swap one wrestler every four weeks.")
    if today[5:] >= LAST_DRAFT:
        raise ValueError("It's too late in the year to draft. The next draft opens on January 1.")
    if len(wrestler_ids) != SIZE or len(set(wrestler_ids)) != SIZE:
        raise ValueError(f"Pick {SIZE} different wrestlers.")
    choices = {r["id"]: r for r in _choices(db, world, user_id)}
    if any(w not in choices for w in wrestler_ids):
        raise ValueError("Pick wrestlers under contract, and none whose results you decide.")
    rows = [choices[w] for w in wrestler_ids]
    if sum(r["price"] for r in rows) > CAP:
        raise ValueError(f"Those five come to {sum(r['price'] for r in rows)} popularity. The cap is {CAP}.")
    if not book["teams"]:
        for pundit, picks in _pundits(db, world, _pool(db, world)).items():
            book["teams"][pundit] = {"name": PUNDITS[pundit], "slots": _slots(picks, today), "swapped": None}
    book["teams"][user_id] = {"name": " ".join((name or "").split())[:40], "slots": _slots(rows, today), "swapped": None}
    world_notes.save(db, world.id, KEY, book)


def swap(db: Session, world: WorldDB, user_id: str, out: str, into: str) -> None:
    today, book = str(world.current_game_date), _book(db, world)
    team = book["teams"].get(user_id)
    if team is None:
        raise ValueError("Draft a team first.")
    again = _next_swap(team)
    if again and today < again:
        raise ValueError(f"You can swap again from {again}.")
    current = [s for s in team["slots"] if s["to"] is None]
    leaving = next((s for s in current if s["w"] == out), None)
    if leaving is None:
        raise ValueError("They aren't on your team.")
    if any(s["w"] == into for s in current):
        raise ValueError("They're on your team already.")
    row = next((r for r in _choices(db, world, user_id) if r["id"] == into), None)
    if row is None:
        raise ValueError("Pick a wrestler under contract, and not one whose results you decide.")
    total = sum(s["price"] for s in current) - leaving["price"] + row["price"]
    if total > CAP:
        raise ValueError(f"That would make {total} popularity. The cap is {CAP}.")
    leaving["to"] = today
    team["slots"] += _slots([row], today)
    team["swapped"] = today
    world_notes.save(db, world.id, KEY, book)


def _next_swap(team: Dict[str, Any]) -> Optional[str]:
    return (date.fromisoformat(team["swapped"]) + timedelta(days=SWAP_DAYS)).isoformat() if team.get("swapped") else None


def _happened(db: Session, world: WorldDB, year: str, wrestlers: set) -> Dict[str, List[tuple]]:
    """What each wrestler has earned this year, as (day, points)."""
    out: Dict[str, List[tuple]] = {w: [] for w in wrestlers}
    if not wrestlers:
        return out
    first, last = f"{year}-01-01", f"{year}-12-31"
    for wid, won, rating, day in db.query(
            MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner, MatchDB.match_rating, ShowDB.game_date).join(
            MatchDB, MatchDB.id == MatchParticipantDB.match_id).join(
            ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
            MatchDB.world_id == world.id, MatchDB.is_completed.is_(True), MatchParticipantDB.role == "competitor",
            MatchParticipantDB.wrestler_id.in_(wrestlers), ShowDB.game_date >= first, ShowDB.game_date <= last):
        out[wid].append((day, (WIN if won else APPEARANCE) + (CLASSIC if (rating or 0) >= CLASSIC_STARS else 0)))
    for wid, day in db.query(ChampionshipHistoryDB.wrestler_id, ChampionshipHistoryDB.reign_start).filter(
            ChampionshipHistoryDB.wrestler_id.in_(wrestlers), ChampionshipHistoryDB.reign_start >= first,
            ChampionshipHistoryDB.reign_start <= last):
        out[wid].append((day, TITLE))
    return out


def standings(db: Session, world: WorldDB, book: Dict[str, Any]) -> List[Dict[str, Any]]:
    teams = book["teams"]
    everyone = {s["w"] for t in teams.values() for s in t["slots"]}
    earned = _happened(db, world, book["year"], everyone)
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(everyone))) if everyone else {}
    users = {u.id: u.display_name or u.username for u in db.query(UserDB).filter(UserDB.id.in_(list(teams)))} if teams else {}
    rows = []
    for owner, team in teams.items():
        picks = [{"id": s["w"], "name": names.get(s["w"], "Unknown"), "left": s["to"], "price": s["price"],
                  "points": sum(p for day, p in earned[s["w"]] if day > s["from"] and (s["to"] is None or day <= s["to"]))}
                 for s in team["slots"]]
        rows.append({"owner": owner, "name": team["name"] or f"{users.get(owner, 'A player')}'s five", "pundit": owner in PUNDITS,
                     "points": sum(p["points"] for p in picks), "picks": picks})
    return sorted(rows, key=lambda r: (-r["points"], r["pundit"], r["name"]))


def new_year(db: Session, world: WorldDB, today: str, log_event: Callable) -> List[str]:
    """On January 1, crown last year's best team and clear the board."""
    if not today.endswith("-01-01"):
        return []
    book = world_notes.load(db, world.id, KEY)
    if not book.get("teams") or book["year"] == today[:4]:
        return []
    best = standings(db, world, book)[0]
    kept = [{"year": book["year"], "name": best["name"], "points": best["points"]}, *book.get("champions", [])][:CHAMPIONS_KEPT]
    world_notes.save(db, world.id, KEY, {"year": today[:4], "teams": {}, "champions": kept})
    line = f"{best['name']} won the {book['year']} fantasy league with {best['points']} points."
    log_event("fantasy_champion", line, [], 4)
    return [line]


def view(db: Session, world: WorldDB, user_id: str) -> Dict[str, Any]:
    book = _book(db, world)
    today, team = str(world.current_game_date), book["teams"].get(user_id)
    board = [{**{k: v for k, v in row.items() if k != "owner"}, "you": row["owner"] == user_id} for row in standings(db, world, book)]
    may_pick = today[5:] < LAST_DRAFT if team is None else (_next_swap(team) or "") <= today
    return {"year": book["year"], "size": SIZE, "cap": CAP, "drafted": team is not None, "can_pick": may_pick,
            "next_swap": _next_swap(team) if team else None, "board": board, "champions": book["champions"],
            "choices": [{k: r[k] for k in ("id", "name", "price", "promotion", "hurt")} for r in _choices(db, world, user_id)] if may_pick else [],
            "scoring": {"win": WIN, "appearance": APPEARANCE, "classic": CLASSIC, "title": TITLE}}
