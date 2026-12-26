"""Booking puzzle of the day: the same twelve wrestlers and the same problems for everyone.

Each day has its own roster and three things the night has to work around. Book five singles
matches and get a score out of 1,000: how good the matches are and how the show builds, how
many people the names pull in, and how many matches are good against bad. Everyone gets three
goes and the best counts.

The day alone decides everything, so the same card scores the same for anybody. Each match is
the real match engine, run a few times and averaged, in a sealed block that touches no world.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timezone
from functools import lru_cache
from itertools import combinations
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from core_engine.match_engine import MatchParticipantState, MatchSimulator
from game_service import name_pool, rng
from models.game_models import PlayerDB, PuzzleScoreDB, UserDB, WorldSpectatorDB

ROSTER, MATCHES, TRIES, RUNS = 12, 5, 3, 5
SKILLS = ("power", "technical", "aerial", "brawling", "submission")
MATCH_POINTS, CROWD_POINTS, STORY_POINTS = 600, 250, 30   # the last for each good-against-bad match
WEIGHTS = (0.1, 0.1, 0.1, 0.2, 0.5)                        # how much each match sells, opener first
BOARD = 25


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _dice(day: str, what: str) -> random.Random:
    return random.Random(f"puzzle:{day}:{what}")


@lru_cache(maxsize=16)
def puzzle(day: str) -> Dict[str, Any]:
    """The day's roster and its three rules."""
    r = _dice(day, "roster")
    gender = r.choice(("male", "female"))
    taken: set = set()
    roster = []
    for n in range(ROSTER):
        best = r.choice(SKILLS)
        stats = {k: r.randint(35, 70) for k in SKILLS}
        stats[best] = r.randint(70, 95)
        stats.update({k: r.randint(40, 90) for k in ("stamina", "toughness", "speed", "charisma", "psychology", "selling")})
        roster.append({"id": f"p{n + 1}", "name": name_pool.pick(gender, taken, r), "gender": gender, "best": best, "stats": stats,
                       "popularity": r.randint(25, 95), "alignment": r.choice(("face", "heel")),
                       "condition": r.choice((100, 100, 90, 75, 55)), "weight_kg": r.randint(75, 140) if gender == "male" else r.randint(52, 85)})
    return {"day": day, "roster": roster, "rules": _rules(day, roster)}


def _rules(day: str, roster: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One wrestler can't work, and two more rules out of five."""
    r = _dice(day, "rules")
    by_name = {w["id"]: w["name"] for w in roster}
    ranked = sorted(roster, key=lambda w: (-w["popularity"], w["id"]))
    star = r.choice(ranked[:3])["id"]
    rest = [w["id"] for w in roster if w["id"] != star]
    r.shuffle(rest)
    low = next(w["id"] for w in reversed(ranked) if w["id"] in rest and w["condition"] >= 60)
    a, b, c, d = [w for w in rest if w != low][:4]
    others = [
        {"kind": "main", "who": [low], "text": f"The network wants {by_name[low]} in the main event."},
        {"kind": "opener", "who": [a], "text": f"{by_name[a]} has a flight to catch and has to be in the opener."},
        {"kind": "apart", "who": [b, c], "text": f"{by_name[b]} and {by_name[c]} won't work with each other."},
        {"kind": "together", "who": [b, d], "text": f"{by_name[b]} against {by_name[d]} is on the poster, so it has to happen."},
        {"kind": "tired", "who": sorted(w["id"] for w in roster if w["condition"] < 60)[:2],
         "text": "The doctor won't let anyone below 60 condition into the last two matches."},
    ]
    picked = r.sample([o for o in others if o["who"]], 2)
    return [{"kind": "out", "who": [star], "text": f"{by_name[star]} is hurt and can't work tonight."}, *picked]


def broken(day: str, card: List[Tuple[str, str]]) -> Optional[str]:
    """Why this card can't run, or None."""
    game = puzzle(day)
    people = {w["id"]: w for w in game["roster"]}
    booked = [w for match in card for w in match]
    if len(card) != MATCHES or any(len(m) != 2 for m in card):
        return f"Book {MATCHES} singles matches."
    if any(w not in people for w in booked):
        return "Somebody on this card isn't on tonight's roster."
    if len(set(booked)) != len(booked):
        return "Nobody works twice on the same night."
    pairs = [set(m) for m in card]
    for rule in game["rules"]:
        kind, who = rule["kind"], set(rule["who"])
        bad = (kind == "out" and who & set(booked) or kind == "main" and not who <= pairs[-1]
               or kind == "opener" and not who <= pairs[0] or kind == "apart" and who in pairs
               or kind == "together" and who not in pairs
               or kind == "tired" and any(people[w]["condition"] < 60 for m in card[-2:] for w in m))
        if bad:
            return str(rule["text"])
    return None


@lru_cache(maxsize=2048)
def stars(day: str, a: str, b: str) -> float:
    """What these two average together, the same for everybody that day."""
    a, b = sorted((a, b))
    people = {w["id"]: w for w in puzzle(day)["roster"]}
    total = 0.0
    with rng.seeded(rng.derive(20_260_101, f"puzzle:{day}:{a}:{b}"), "matches"):
        for _ in range(RUNS):
            total += MatchSimulator().simulate([MatchParticipantState(
                wrestler_id=w["id"], name=w["name"], health=float(w["condition"]), stats=dict(w["stats"]),
                alignment=w["alignment"], weight_kg=w["weight_kg"]) for w in (people[a], people[b])]).match_rating
    return round(total / RUNS, 2)


def score(day: str, card: List[Tuple[str, str]]) -> Dict[str, Any]:
    from game_service.show_simulation_service import _calculate_card_psychology_bonus

    people = {w["id"]: w for w in puzzle(day)["roster"]}
    ratings = [stars(day, *m) for m in card]
    flow = _calculate_card_psychology_bonus(ratings)
    show = max(0.0, min(5.0, sum(ratings) / len(ratings) + flow))
    pull = sum(weight * sum(people[w]["popularity"] for w in m) / 2 for weight, m in zip(WEIGHTS, card))
    clashes = sum(people[a]["alignment"] != people[b]["alignment"] for a, b in card)
    parts = {"matches": round(show / 5 * MATCH_POINTS), "crowd": round(pull / 100 * CROWD_POINTS), "story": clashes * STORY_POINTS}
    return {"score": sum(parts.values()), "parts": parts, "ratings": ratings, "flow": flow}


@lru_cache(maxsize=8)
def best_found(day: str) -> Tuple[int, Tuple[Tuple[str, str], ...]]:
    """A strong card for the day, found by trying swaps from several starts. Not proven to be the best there is."""
    r = _dice(day, "search")
    ids = [w["id"] for w in puzzle(day)["roster"]]
    top: Tuple[int, Tuple[Tuple[str, str], ...]] = (0, ())
    for _ in range(12):
        order: List[str] = []
        for _ in range(4000):
            r.shuffle(ids)
            order = list(ids)
            if broken(day, _pairs(order)) is None:
                break
        else:
            continue
        here, moved = score(day, _pairs(order))["score"], True
        while moved:
            moved = False
            for i, j in combinations(range(ROSTER), 2):
                order[i], order[j] = order[j], order[i]
                there = score(day, _pairs(order))["score"] if broken(day, _pairs(order)) is None else -1
                if there > here:
                    here, moved = there, True
                else:
                    order[i], order[j] = order[j], order[i]
        if here > top[0]:
            top = (here, tuple(_pairs(order)))
    return top


def _pairs(order: List[str]) -> List[Tuple[str, str]]:
    return [(order[2 * i], order[2 * i + 1]) for i in range(MATCHES)]


def _mine(db: Session, user_id: str, day: str) -> List[PuzzleScoreDB]:
    return db.query(PuzzleScoreDB).filter_by(user_id=user_id, day=day).order_by(PuzzleScoreDB.attempt).all()


def play(db: Session, user_id: str, card: List[List[str]], day: Optional[str] = None) -> Dict[str, Any]:
    day = day or today()
    goes = _mine(db, user_id, day)
    if len(goes) >= TRIES:
        raise ValueError("You've had your three goes. There's a new puzzle tomorrow.")
    pairs = [(m[0], m[1]) if len(m) == 2 else tuple(m) for m in card]
    problem = broken(day, pairs)  # type: ignore[arg-type]
    if problem:
        raise ValueError(problem)
    result = score(day, pairs)  # type: ignore[arg-type]
    db.add(PuzzleScoreDB(user_id=user_id, day=day, attempt=len(goes) + 1, score=result["score"], card=[list(m) for m in card]))
    db.flush()
    return result


def _friends(db: Session, user_id: str) -> set:
    """Everybody who plays in or watches a world this person is in."""
    worlds = {w for (w,) in db.query(PlayerDB.world_id).filter(PlayerDB.user_id == user_id)} | {
        w for (w,) in db.query(WorldSpectatorDB.world_id).filter(WorldSpectatorDB.user_id == user_id)}
    return {user_id} | {u for (u,) in db.query(PlayerDB.user_id).filter(PlayerDB.world_id.in_(worlds))} | {
        u for (u,) in db.query(WorldSpectatorDB.user_id).filter(WorldSpectatorDB.world_id.in_(worlds))}


def view(db: Session, user_id: str, day: Optional[str] = None) -> Dict[str, Any]:
    day = day or today()
    game, goes = puzzle(day), _mine(db, user_id, day)
    friends = _friends(db, user_id)
    best: Dict[str, Tuple[int, int]] = {}
    for row in db.query(PuzzleScoreDB).filter(PuzzleScoreDB.day == day, PuzzleScoreDB.user_id.in_(friends)):
        old = best.get(row.user_id)
        if old is None or row.score > old[0]:
            best[row.user_id] = (row.score, row.attempt)
    names = {u.id: u.display_name or u.username for u in db.query(UserDB).filter(UserDB.id.in_(list(best)))} if best else {}
    board = sorted(({"name": names.get(u, "Someone"), "you": u == user_id, "score": s, "goes": n} for u, (s, n) in best.items()),
                   key=lambda x: (-x["score"], x["goes"], x["name"]))[:BOARD]
    done = len(goes) >= TRIES
    out = {"day": day, "matches": MATCHES, "left": TRIES - len(goes), "rules": [r["text"] for r in game["rules"]],
           "roster": [{**{k: w[k] for k in ("id", "name", "gender", "best", "popularity", "alignment", "condition", "weight_kg")},
                       "seed": rng.derive(7, f"{day}:{w['id']}") % 2**32} for w in game["roster"]],
           "goes": [{"score": g.score, "card": g.card, **{k: v for k, v in score(day, [tuple(m) for m in g.card]).items() if k != "score"}} for g in goes],
           "streak": _streak(db, user_id, day), "board": board, "best_found": None}
    if done:  # kept back until it can't help
        top, card = best_found(day)
        out["best_found"] = {"score": max(top, max(g.score for g in goes)), "card": [list(m) for m in card]}
    return out


def _streak(db: Session, user_id: str, day: str) -> int:
    """Days in a row with a card in, ending today or yesterday."""
    days = {d for (d,) in db.query(PuzzleScoreDB.day).filter(PuzzleScoreDB.user_id == user_id).distinct()}
    at = date.fromisoformat(day).toordinal()
    if day not in days:
        at -= 1
    n = 0
    while date.fromordinal(at - n).isoformat() in days:
        n += 1
    return n
