"""A crowdfunded card: name one to three dream matches and a target, and let fans pay for it up front.

The campaign runs four weeks. How much comes in each day depends on how many fans you have and how
much they want these matches: how big the names are, whether the two are feuding, and how long it is
since they last met. Make a match hotter while the campaign runs and more comes in. While someone
named is hurt, nobody pledges.

Reach the target when time is up and the money is yours, all of it, and you owe the card: every match
you promised, on one of your shows, within eight weeks. While someone named is hurt the deadline
waits. Break the promise and the money goes back, along with some of your good name. Miss the target
and nobody pays anything. One campaign at a time and one a half-year. Computer-run promotions don't
do this. The state is one note per world.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session, aliased

from game_service import fan_service, rng, world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, StorylineDB,
    StorylineParticipantDB, WorldDB,
)
from models.ids import stable_key

KEY = "crowdfund"
DAYS, DELIVER_DAYS, WAIT_DAYS = 28, 56, 182
MOST = 3
AIMS = {"modest": 0.6, "fair": 0.9, "bold": 1.3}      # the target, as a share of what fans look good for today
PER_FAN = 40.0                                        # dollars, for a match everybody wants
FEUD, FRESH_DAYS, STALE = 0.5, 365, 0.4               # what a feud adds, and what a match seen last week is worth
EXTRA = (1.0, 1.35, 1.6)                              # one, two or three matches
GOOD, POPULARITY, PRESTIGE, MOMENTUM = 3.5, 3, 2, 5
BROKEN_PRESTIGE, BROKEN_MOMENTUM = -4, -10


def _load(db: Session, world_id: str) -> Dict[str, Any]:
    return world_notes.load(db, world_id, KEY)


def _save(db: Session, world_id: str, fed_id: str, row: Dict[str, Any]) -> None:
    world_notes.save(db, world_id, KEY, {**_load(db, world_id), fed_id: row})


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=days)).isoformat()


def _roster(db: Session, fed_id: str) -> Dict[str, GameWrestlerDB]:
    return {w.id: w for w in db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True))}


def _met(db: Session, a: str, b: str):
    """Completed matches with these two on opposite sides, with their show."""
    one, two = aliased(MatchParticipantDB), aliased(MatchParticipantDB)
    return db.query(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).join(one, one.match_id == MatchDB.id).join(two, two.match_id == MatchDB.id).filter(
        one.wrestler_id == a, two.wrestler_id == b, one.role == "competitor", two.role == "competitor", MatchDB.is_completed.is_(True),
        or_(one.team.is_(None), two.team.is_(None), one.team != two.team))


def _feuding(db: Session, a: str, b: str) -> bool:
    one, two = aliased(StorylineParticipantDB), aliased(StorylineParticipantDB)
    return db.query(StorylineDB.id).join(one, one.storyline_id == StorylineDB.id).join(two, two.storyline_id == StorylineDB.id).filter(
        one.wrestler_id == a, two.wrestler_id == b, StorylineDB.status.notin_(("resolved", "abandoned"))).first() is not None


def appeal(db: Session, today: str, pair: Sequence[GameWrestlerDB]) -> float:
    """How much fans want to see this one: about 0.1 for two unknowns, over 1 for two stars in a feud."""
    a, b = pair
    names = ((a.popularity or 0) + (b.popularity or 0)) / 200
    last = max((s.game_date for _m, s in _met(db, a.id, b.id)), default=None)
    fresh = 1.0 if last is None else STALE + (1 - STALE) * min(1.0, max(0, (date.fromisoformat(today[:10]) - date.fromisoformat(last[:10])).days) / FRESH_DAYS)
    return names ** 1.5 * fresh * (1 + (FEUD if _feuding(db, a.id, b.id) else 0))


def worth(db: Session, fed: GameFederationDB, today: str, pairs: Sequence[Sequence[GameWrestlerDB]]) -> float:
    """What a four-week campaign for this card would raise as things stand."""
    fans = fan_service.fan_base_from_json(fed.fan_base_snapshot).total_population if fed.fan_base_snapshot else 10_000
    best = sum(appeal(db, today, p) for p in pairs) / len(pairs)
    return fans * PER_FAN * best * EXTRA[len(pairs) - 1]


def _pairs(db: Session, fed: GameFederationDB, matches: Sequence[Sequence[str]]) -> List[Tuple[GameWrestlerDB, GameWrestlerDB]]:
    from game_service import divisions

    if not 1 <= len(matches) <= MOST:
        raise ValueError(f"Promise one to {MOST} matches.")
    ids = [w for pair in matches for w in pair]
    if any(len(pair) != 2 for pair in matches) or len(set(ids)) != len(ids):
        raise ValueError("Two different wrestlers in each match, and nobody twice.")
    here = _roster(db, fed.id)
    if any(w not in here for w in ids):
        raise ValueError("Everyone on the card has to be signed to you.")
    pairs = [(here[a], here[b]) for a, b in matches]
    if not divisions.intergender(db.get(WorldDB, fed.world_id)) and any(divisions.FEMALE in (a.gender, b.gender) and divisions.MALE in (a.gender, b.gender) for a, b in pairs):
        raise ValueError("Men and women don't wrestle each other in this world.")
    return pairs


def quote(db: Session, world: WorldDB, fed: GameFederationDB, matches: Sequence[Sequence[str]]) -> Dict[str, int]:
    """The three targets on offer for this card today."""
    value = worth(db, fed, str(world.current_game_date), _pairs(db, fed, matches))
    return {aim: max(1000, int(round(value * share, -3))) for aim, share in AIMS.items()}


def start(db: Session, world: WorldDB, fed: GameFederationDB, matches: Sequence[Sequence[str]], aim: str) -> None:
    today = str(world.current_game_date)
    row = _load(db, world.id).get(fed.id) or {}
    if (row.get("now") or {}).get("status") in ("open", "owed"):
        raise ValueError("You already have one running.")
    if row.get("next", "") > today:
        raise ValueError(f"Fans need a break. You can ask again from {row['next']}.")
    if aim not in AIMS:
        raise ValueError("Pick a modest, fair or bold target.")
    pairs = _pairs(db, fed, matches)
    if any(w.is_injured for p in pairs for w in p):
        raise ValueError("Someone on that card is hurt.")
    target = quote(db, world, fed, matches)[aim]
    _save(db, world.id, fed.id, {**row, "next": _after(today, WAIT_DAYS), "now": {
        "status": "open", "matches": [{"a": a.id, "b": b.id} for a, b in pairs], "aim": aim, "target": target, "raised": 0, "backers": 0,
        "from": today, "until": _after(today, DAYS)}})


def _delivered(db: Session, fed_id: str, now: Dict[str, Any], today: str) -> Optional[Tuple[str, float]]:
    """The show that ran every promised match, and how good they were."""
    found: Dict[str, Dict[int, float]] = {}
    names = {}
    for n, pair in enumerate(now["matches"]):
        for match, show in _met(db, pair["a"], pair["b"]).filter(
                ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.game_date >= now["funded"], ShowDB.game_date <= today):
            found.setdefault(show.id, {})[n] = match.match_rating or 0
            names[show.id] = (show.game_date, show.name)
    done = sorted((names[s], sum(r.values()) / len(r)) for s, r in found.items() if len(r) == len(now["matches"]))
    return (done[0][0][1], done[0][1]) if done else None


def daily(db: Session, world: WorldDB, today: str, log_event: Callable, tell: Callable) -> None:
    """Today's pledges, and whoever's time is up. Runs after the day's shows."""
    book = _load(db, world.id)
    for fed_id in sorted(book):
        now, fed = dict(book[fed_id].get("now") or {}), db.get(GameFederationDB, fed_id)
        if fed is None or now.get("status") not in ("open", "owed"):
            continue
        here = _roster(db, fed_id)
        ids = [m[k] for m in now["matches"] for k in ("a", "b")]
        gone = [w for w in ids if w not in here]
        hurt = any(here[w].is_injured for w in ids if w in here)
        if now["status"] == "open":
            if gone:
                _close(now, "off", today, "Someone on the card left, so the campaign was called off. Nobody was charged.")
            else:
                _pledge(db, world, fed, now, here, hurt, today)
                if today >= now["until"]:
                    _time_is_up(fed, now, today, log_event)
        else:
            _owed(db, fed, now, here, ids, bool(gone), hurt, today, log_event)
        if now.get("line"):
            tell(f"[CROWDFUND] {now['line']}", federation_ids=[fed_id])
        note = {k: v for k, v in now.items() if k != "line"}
        _save(db, world.id, fed_id, {**book[fed_id], "now": note})


def _close(now: Dict[str, Any], status: str, today: str, line: str) -> None:
    now.update(status=status, closed=today, how=line, line=line)


def _pledge(db: Session, world: WorldDB, fed: GameFederationDB, now: Dict[str, Any], here: Dict[str, GameWrestlerDB], hurt: bool, today: str) -> None:
    if hurt:
        return
    dice = random.Random(f"{rng.world_seed(world)}:crowdfund:{stable_key(fed.id)}:{today}")
    value = worth(db, fed, today, [(here[m["a"]], here[m["b"]]) for m in now["matches"]])
    came = int(value / DAYS * dice.uniform(0.5, 1.5))
    now["raised"] += came
    now["backers"] += came // 45


def _time_is_up(fed: GameFederationDB, now: Dict[str, Any], today: str, log_event: Callable) -> None:
    if now["raised"] < now["target"]:
        _close(now, "missed", today, f"The campaign closed at ${now['raised']:,} of ${now['target']:,}. Nobody was charged.")
        return
    fed.budget = (fed.budget or 0) + now["raised"]
    now.update(status="owed", funded=today, by=_after(today, DELIVER_DAYS),
               line=f"Fans put up ${now['raised']:,}. You owe them the card by {_after(today, DELIVER_DAYS)}.")
    log_event("crowdfund", f"Fans paid ${now['raised']:,} to see {fed.name}'s dream card.", [fed.id], 6)


def _owed(db: Session, fed: GameFederationDB, now: Dict[str, Any], here: Dict[str, GameWrestlerDB], ids: List[str], gone: bool, hurt: bool,
          today: str, log_event: Callable) -> None:
    done = _delivered(db, fed.id, now, today)
    if done is not None:
        name, rating = done
        if rating >= GOOD:
            fed.prestige = min(100, (fed.prestige or 0) + PRESTIGE)
            fed.momentum = min(100, (50 if fed.momentum is None else fed.momentum) + MOMENTUM)
            for w in ids:
                if w in here:
                    here[w].popularity = min(100, (here[w].popularity or 0) + POPULARITY)
        _close(now, "delivered", today, f"{name} gave fans the card they paid for" + (". They loved it." if rating >= GOOD else "."))
        log_event("crowdfund", now["how"], [fed.id], 6)
    elif gone or today > now["by"]:
        fed.budget = (fed.budget or 0) - now["raised"]
        fed.prestige = max(0, (fed.prestige or 0) + BROKEN_PRESTIGE)
        fed.momentum = max(0, (50 if fed.momentum is None else fed.momentum) + BROKEN_MOMENTUM)
        _close(now, "broken", today, f"{fed.name} never ran the card fans paid for and gave back ${now['raised']:,}.")
        log_event("crowdfund", now["how"], [fed.id], 7)
    elif hurt:
        now["by"] = _after(now["by"], 1)


def view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    today = str(world.current_game_date)
    row = _load(db, world.id).get(fed.id) or {}
    now = row.get("now")
    out: Dict[str, Any] = {"now": None, "most": MOST, "days": DAYS, "deliver_days": DELIVER_DAYS,
                           "next": row["next"] if row.get("next", "") > today else None}
    here = _roster(db, fed.id)
    if now:
        ids = [m[k] for m in now["matches"] for k in ("a", "b")]
        names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids)))
        out["now"] = {**{k: now.get(k) for k in ("status", "target", "raised", "backers", "until", "by", "how")},
                      "matches": [f"{names.get(m['a'], 'Somebody')} against {names.get(m['b'], 'somebody')}" for m in now["matches"]],
                      "waiting": now["status"] in ("open", "owed") and any(here[w].is_injured for w in ids if w in here)}
    if not (now and now["status"] in ("open", "owed")) and not out["next"]:
        out["roster"] = [{"id": w.id, "name": w.name, "popularity": w.popularity or 0}
                         for w in sorted(here.values(), key=lambda w: (-(w.popularity or 0), w.name)) if not w.is_injured]
    return out
