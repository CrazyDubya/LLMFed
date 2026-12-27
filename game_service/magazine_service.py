"""The monthly magazine: a cover story, a top ten, an interview and the letters page.

An issue comes out on the first of the month and never changes after that. All
of it is drawn from what anybody watching could have seen, on top of the
monthly summary (monthly_summary_service); no money, contracts or plans.

- **Cover:** the biggest new champion of the month, else the best match, else
  the best show.
- **Top ten:** everybody in every promotion on one list, by the points the
  promotion rankings use (rankings_service), with where they stood last month.
- **Interview:** the cover star, or the highest AI wrestler on the list. A
  wrestler somebody plays is never interviewed, so words aren't put in a
  player's mouth.
- **Letters:** three readers with something to say about real shows.

Written from templates, never by the AI. One note per issue; the newest
:data:`KEPT` are kept.
"""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import monthly_summary_service, rng, world_notes
from game_service.record_book import NOT_WRESTLING, Bout, _result
from game_service.rankings_service import POPULARITY_WEIGHT, WINDOW_DAYS, _parse, _tally
from models.core_models import WorldStateDB
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)

PREFIX = "magazine:"
TITLE = "Between the Ropes"
TOP, KEPT, LETTERS = 10, 24, 3

READERS = ("Dee, front row", "Marcus, section 112", "A tired parent of three", "Old Man Withers", "Priya, first-time writer",
           "The guy with the sign", "Jo, watching since the bingo halls", "Two sisters who disagree")
GOOD_SHOW = ("I've been going for years and {show} was the one I'll tell people about. More like that, {fed}.",
             "Whoever put {show} together, buy them dinner. I had no voice left on the way home.",
             "My brother doesn't even like wrestling. He's asked me twice when the next show is after {show}.")
BAD_SHOW = ("I paid for {show} and I'd like to talk about it. {fed} can do better than that and they know it.",
            "Somebody tell {fed} that {show} was two hours of my life. I left before the main event.",
            "I'm not angry about {show}. I'm just writing a letter.")
WANTS_TITLE = ("How does {name} not have a belt? Every week the building comes up for {name} and every week nothing.",
               "Put a title on {name}. That's the letter.",
               "I made my kid a {name} belt out of cardboard. It's the only one there is.")
GREAT_MATCH = ("I watched {names} three times. Pick any minute of it.",
               "{names}. Print that on the ticket and I'll be there.",
               "I'd stopped arguing about the best match of the year. Then {names} happened.")
QUIET = ("Longtime reader. Nothing to complain about this month, which worries me.",
         "Could you print the magazine bigger? My eyes aren't what they were.")

ANSWERS = {
    "face": {
        "champion": ("I looked for my family before I looked at the belt. Then I looked at the belt for about an hour.",
                     "It's heavier than it looks, and I'm not putting it down."),
        "match": ("We both had more to give and neither of us wanted to be the one who stopped.",
                  "You feel it when a crowd goes with you. I just tried to keep up with them."),
        "next": ("Whoever's next in line. That's how it should work, and it's how I'd want it.",
                 "Same as last month. Show up, work hard, thank the people who came."),
    },
    "heel": {
        "champion": ("I said I'd do it and nobody listened. Now they can read about it.",
                     "They booed the whole way through. It's the nicest thing they've ever done for me."),
        "match": ("One of us was very good. I'll let you work out which.",
                  "People keep telling me it was a great match. I was there. I know."),
        "next": ("Next? They should be asking who's brave enough.",
                 "A holiday, somewhere without any of my fans or yours."),
    },
    "tweener": {
        "champion": ("I didn't do it for them, and I didn't do it to them. I did it.",
                     "Ask me in a year if I still have it."),
        "match": ("It hurt. It was supposed to.", "I don't watch them back. I remember."),
        "next": ("Somebody will say something they shouldn't, and then I'll know.", "Work."),
    },
}
QUESTIONS = {
    "champion": "You won the {title} on {date}. What was the first minute like?",
    "match": "People are still talking about {match}. What do you remember?",
    "rank": "You're number {rank} on our list. Too high or too low?",
    "next": "What's next?",
}
RANK_ANSWERS = {"face": "The list is for you to argue about. I'll be in the gym.",
                "heel": "There's a misprint. There are {above} names above mine.", "tweener": "It's a list."}
TOP_HEEL = "Finally, a magazine that can count."


def _key(month: str) -> str:
    return f"{PREFIX}{month}"


def _rows(db: Session, world_id: str, start: str, end: str) -> List[Dict[str, Any]]:
    """One row per wrestler and match, the way the promotion rankings count them."""
    return [
        {"wrestler_id": wid, "match": Bout(match_id, rating), "result": _result(winner_id, is_winner), "date": game_date}
        for wid, role, is_winner, match_id, winner_id, rating, game_date in (
            db.query(MatchParticipantDB.wrestler_id, MatchParticipantDB.role, MatchParticipantDB.is_winner,
                     MatchDB.id, MatchDB.winner_id, MatchDB.match_rating, ShowDB.game_date)
            .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world_id, MatchDB.is_completed.is_(True), ShowDB.game_date > start,
                    ShowDB.game_date <= end))
        if role not in NOT_WRESTLING]


def _top(db: Session, world: WorldDB, end: str, before: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    today = _parse(end)
    assert today is not None
    rows = _rows(db, world.id, (today - timedelta(days=WINDOW_DAYS)).isoformat(), end)
    tally = _tally(rows, {r["wrestler_id"] for r in rows}, today)
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True), GameWrestlerDB.id.in_(tally))} if tally else {}
    homes = {wid: name for wid, name in db.query(ContractDB.wrestler_id, GameFederationDB.name).join(
        GameFederationDB, GameFederationDB.id == ContractDB.federation_id).filter(
        ContractDB.world_id == world.id, ContractDB.status == "active").order_by(ContractDB.start_date)}
    scored = sorted(((t["points"] + (people[wid].popularity or 0) * POPULARITY_WEIGHT, people[wid], t)
                     for wid, t in tally.items() if wid in people), key=lambda s: (-s[0], s[1].name, s[1].id))[:TOP]
    was = {r["wrestler_id"]: r["rank"] for r in (before or {}).get("top", [])}
    return [{"rank": i, "wrestler_id": w.id, "name": w.name, "federation": homes.get(w.id), "wins": t["wins"],
             "losses": t["losses"], "draws": t["draws"], "last": was.get(w.id)} for i, (_s, w, t) in enumerate(scored, 1)]


def _cover(db: Session, s: Dict[str, Any], top: List[Dict[str, Any]]) -> Dict[str, Any]:
    if s["title_changes"]:
        belts = {c.id: c.prestige or 0 for c in db.query(ChampionshipDB).filter(
            ChampionshipDB.id.in_([c["championship_id"] for c in s["title_changes"]]))}
        change = max(s["title_changes"], key=lambda c: (belts.get(c["championship_id"], 0), c["date"], c["title"]))
        return {"kind": "champion", "headline": change["new_champion"], "line": f"The new {change['title']} holder",
                "wrestler_id": change["wrestler_id"], "stars": None, "title": change["title"], "date": change["date"]}
    if s["best_match"]:
        m = s["best_match"]
        return {"kind": "match", "headline": " vs ".join(m["wrestlers"][:2]), "line": f"The match of the month, at {m['show']}",
                "wrestler_id": None, "stars": m["rating"], "title": None, "date": m["date"]}
    if s["top_shows"]:
        best = s["top_shows"][0]
        return {"kind": "show", "headline": best["name"], "line": f"{best['federation']} had the show of the month",
                "wrestler_id": None, "stars": best["rating"], "title": None, "date": best["date"]}
    return {"kind": "list", "headline": top[0]["name"], "line": "Number one on our list",
            "wrestler_id": top[0]["wrestler_id"], "stars": None, "title": None, "date": None}


def _interview(db: Session, s: Dict[str, Any], cover: Dict[str, Any], top: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    ids = [i for i in [cover["wrestler_id"], *(r["wrestler_id"] for r in top)] if i]
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids), GameWrestlerDB.is_npc.is_(True))}
    guest = next((people[i] for i in ids if i in people), None)
    if guest is None:
        return None
    side = guest.alignment if guest.alignment in ANSWERS else "tweener"
    asked = []
    if cover["kind"] == "champion" and cover["wrestler_id"] == guest.id:
        asked.append({"q": QUESTIONS["champion"].format(title=cover["title"], date=cover["date"]),
                      "a": random.choice(ANSWERS[side]["champion"])})
    if s["best_match"] and guest.name in s["best_match"]["wrestlers"]:
        asked.append({"q": QUESTIONS["match"].format(match=" vs ".join(s["best_match"]["wrestlers"][:2])),
                      "a": random.choice(ANSWERS[side]["match"])})
    rank = next((r["rank"] for r in top if r["wrestler_id"] == guest.id), None)
    if rank is not None:
        answer = TOP_HEEL if side == "heel" and rank == 1 else RANK_ANSWERS[side].format(above=rank - 1)
        asked.append({"q": QUESTIONS["rank"].format(rank=rank), "a": answer})
    asked.append({"q": QUESTIONS["next"], "a": random.choice(ANSWERS[side]["next"])})
    return {"wrestler_id": guest.id, "name": guest.name, "asked": asked}


def _letters(db: Session, world: WorldDB, s: Dict[str, Any], top: List[Dict[str, Any]], start: str, end: str) -> List[Dict[str, str]]:
    pool = []
    if s["top_shows"]:
        best = s["top_shows"][0]
        pool.append(random.choice(GOOD_SHOW).format(show=best["name"], fed=best["federation"]))
    worst = (db.query(ShowDB, GameFederationDB.name).join(GameFederationDB, GameFederationDB.id == ShowDB.federation_id)
             .filter(ShowDB.world_id == world.id, ShowDB.is_completed.is_(True), ShowDB.overall_rating < 2.5,
                     ShowDB.game_date >= start, ShowDB.game_date <= end)
             .order_by(ShowDB.overall_rating, ShowDB.game_date, ShowDB.name).first())
    if worst is not None:
        pool.append(random.choice(BAD_SHOW).format(show=worst[0].name, fed=worst[1]))
    if s["best_match"]:
        pool.append(random.choice(GREAT_MATCH).format(names=" vs ".join(s["best_match"]["wrestlers"][:2])))
    champions = {c for (c,) in db.query(ChampionshipDB.current_holder_id).filter(
        ChampionshipDB.world_id == world.id, ChampionshipDB.current_holder_id.isnot(None))}
    owed = next((r for r in top if r["wrestler_id"] not in champions), None)
    if owed is not None:
        pool.append(random.choice(WANTS_TITLE).format(name=owed["name"]))
    pool += list(QUIET)
    readers = random.sample(READERS, LETTERS)
    return [{"from": reader, "text": text} for reader, text in zip(readers, pool)]


def tick(db: Session, world: WorldDB, game_date: str) -> Optional[Dict[str, Any]]:
    """On the first of the month, put out last month's issue once."""
    if not game_date.endswith("-01"):
        return None
    month = monthly_summary_service.previous_month(game_date)
    if world_notes.load(db, world.id, _key(month)):
        return None
    s = monthly_summary_service.summary(db, world, month)
    if not s["shows"]:
        return None
    start, end = monthly_summary_service._bounds(month)
    before = world_notes.load(db, world.id, _key(monthly_summary_service.previous_month(start)))
    shelf = issues(db, world.id)
    last = int(world_notes.load(db, world.id, _key(shelf[0])).get("number") or 0) if shelf else 0
    with rng.seeded(rng.world_seed(world), f"magazine:{month}", world.id):
        top = _top(db, world, end, before)
        if not top and not s["top_shows"]:
            return None
        cover = _cover(db, s, top)
        issue = {
            "month": month, "title": TITLE, "number": last + 1,
            "cover": cover, "top": top, "interview": _interview(db, s, cover, top),
            "letters": _letters(db, world, s, top, start, end),
            "month_in_numbers": {"shows": s["shows"], "title_changes": len(s["title_changes"]), "signings": len(s["signings"])},
        }
    world_notes.save(db, world.id, _key(month), issue)
    for old in issues(db, world.id)[KEPT:]:
        db.query(WorldStateDB).filter_by(world_id=world.id, key=_key(old)).delete()
    return issue


def issues(db: Session, world_id: str) -> List[str]:
    """The months there's an issue for, newest first."""
    keys = db.query(WorldStateDB.key).filter(WorldStateDB.world_id == world_id, WorldStateDB.key.like(f"{PREFIX}%"))
    return sorted((k[len(PREFIX):] for (k,) in keys), reverse=True)


def read(db: Session, world_id: str, month: Optional[str] = None) -> Dict[str, Any]:
    """One issue, the newest unless you ask for another, and what's on the shelf."""
    shelf = issues(db, world_id)
    wanted = month if month in shelf else (shelf[0] if shelf and month is None else None)
    return {"months": shelf, "issue": world_notes.load(db, world_id, _key(wanted)) if wanted else None}
