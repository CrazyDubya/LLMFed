"""Win a contract: nine hopefuls, eight weeks, and one deal at the end of it.

A promoter puts on a weekly contest for newcomers. Week one is a challenge like
every other week (:data:`CHALLENGES`, never the same one twice): each hopeful is
scored on what it tests plus how they do on the day. The bottom two go to the
vote. A week later the vote closes, one goes home and the next challenge starts.

- **The fans** lean toward whoever talks best and is better liked.
- **Watchers** (anyone else in the world, playing or only watching) have one
  vote each a week. Each moves the result by :data:`VOTE`, up to :data:`VOTES_MOST`.
- **The promoter** has no vote, but can overrule it once in the whole contest.

Every week on air makes the ones still in it better known. The last one left
signs for a year. The next two are free agents anyone can sign; the rest go
back to their day jobs. It costs :data:`WEEKLY` a week and draws attention, and
a promotion can run one a year. The state is a per-world note.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, List

from sqlalchemy.orm import Session

from game_service import league_rules, rng, world_notes
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB, WrestlerStatsDB
from models.ids import stable_key

KEY = "contests"
HOPEFULS, DAYS, WEEKLY = 9, 7, 1500.0
SALARY, DEAL_DAYS, AGAIN_DAYS = 800.0, 364, 364
VOTE, VOTES_MOST = 0.1, 0.4
NAME_LIMIT = 60
CHALLENGES = [
    ("Carry the ring in", "strength and staying power", ("power", "stamina")),
    ("Two minutes on the mic", "talking", ("mic_skill", "charisma")),
    ("Learn a match by lunchtime", "ring sense", ("technical", "psychology")),
    ("Off the top rope", "flying", ("aerial", "speed")),
    ("Make it look like it hurt", "selling", ("selling", "toughness")),
    ("Tell the crowd who you are", "character", ("charisma", "psychology")),
    ("Five more laps", "conditioning", ("stamina", "speed")),
    ("The first real match", "the whole job", ("technical", "stamina", "selling")),
]


class ContestError(ValueError):
    """Can't be done; the text says why."""


def _all(db: Session, world_id: str) -> Dict[str, Dict[str, Any]]:
    return {fid: dict(c) for fid, c in world_notes.load(db, world_id, KEY).items()}


def _after(day: str, days: int) -> str:
    from game_service.inter_federation_service import advance_game_date
    return advance_game_date(day, days)


def _hopeful(contest: Dict[str, Any], wrestler_id: str) -> Dict[str, Any]:
    return next(h for h in contest["hopefuls"] if h["id"] == wrestler_id)


def start(db: Session, world: WorldDB, fed: GameFederationDB, name: str, log_event: Callable) -> None:
    """Open the doors. The first challenge is today."""
    from game_service import name_pool
    from game_service.rookie_draft_service import newcomer

    contests, today = _all(db, world.id), world.current_game_date
    old = contests.get(fed.id)
    if old and old["status"] == "on":
        raise ContestError("Your contest is already on the air.")
    if old and _after(old["started"], AGAIN_DAYS) > today:
        raise ContestError(f"One contest a year. The next can start on {_after(old['started'], AGAIN_DAYS)}.")
    title = " ".join(name.split())[:NAME_LIMIT] or "Win a Contract"
    if (fed.budget or 0) < WEEKLY * HOPEFULS:
        raise ContestError(f"You need ${WEEKLY * HOPEFULS:,.0f} in the bank to see it through.")
    league_rules.check(db, world, fed.id, add_wrestlers=1, add_salary=SALARY)
    with rng.seeded(rng.world_seed(world), f"contest:{stable_key(fed.id)}:{today}", world.id):
        taken = name_pool.taken_in_world(db, world.id)
        people = [newcomer(db, world, int(today[:4]), taken) for _ in range(HOPEFULS)]
        challenges = random.sample(range(len(CHALLENGES)), len(CHALLENGES))
    db.flush()
    contest = {
        "title": title, "started": today, "status": "on", "week": 0, "challenges": challenges, "saved": False, "winner": None,
        "hopefuls": [{"id": p["id"], "name": p["name"], "age": p["age"], "style": p["style"], "out": None} for p in people],
        "bottom": [], "votes": {}, "save": None, "scores": {}, "story": [], "closes": today,
    }
    log_event("contest", f"{fed.name} opens {title}: {HOPEFULS} hopefuls, one contract.", [fed.id, *(p["id"] for p in people)], 6)
    _challenge(db, world, fed, contest, today)
    contests[fed.id] = contest
    world_notes.save(db, world.id, KEY, contests)


def _challenge(db: Session, world: WorldDB, fed: GameFederationDB, contest: Dict[str, Any], today: str) -> None:
    """This week's challenge: score everybody left and put the bottom two up for the vote."""
    contest["week"] += 1
    fed.budget = (fed.budget or 0) - WEEKLY
    title, _tests, wanted = CHALLENGES[contest["challenges"][contest["week"] - 1]]
    left = [h["id"] for h in contest["hopefuls"] if h["out"] is None]
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(left))}
    with rng.seeded(rng.world_seed(world), f"contest:{stable_key(fed.id)}:{contest['started']}:{contest['week']}", world.id):
        rolls = {wid: random.randint(-12, 12) for wid in left}
    scores = {wid: max(1, min(100, round(sum(getattr(stats[wid], s) or 0 for s in wanted) / len(wanted)) + rolls[wid]))
              for wid in left}
    ranked = sorted(left, key=lambda wid: (-scores[wid], left.index(wid)))
    contest.update(scores=scores, bottom=ranked[-2:], votes={}, save=None, closes=_after(today, DAYS))
    best = _hopeful(contest, ranked[0])["name"]
    contest["story"] = [f"Week {contest['week']}, {title}: {best} was the best of them."] + contest["story"]


def _open_contest(contests: Dict[str, Dict[str, Any]], federation_id: str) -> Dict[str, Any]:
    contest = contests.get(federation_id)
    if contest is None or contest["status"] != "on":
        raise ContestError("There's no contest on right now.")
    return contest


def vote(db: Session, world: WorldDB, federation_id: str, user_id: str, wrestler_id: str) -> None:
    """A watcher's vote to keep one of the bottom two. Voting again changes it."""
    contests = _all(db, world.id)
    contest = _open_contest(contests, federation_id)
    if wrestler_id not in contest["bottom"]:
        raise ContestError("Only the bottom two are up for the vote.")
    contest["votes"] = {**contest["votes"], user_id: wrestler_id}
    world_notes.save(db, world.id, KEY, contests)


def overrule(db: Session, world: WorldDB, federation_id: str, wrestler_id: str) -> None:
    """The promoter keeps one of the bottom two, whatever the vote says. Once a contest."""
    contests = _all(db, world.id)
    contest = _open_contest(contests, federation_id)
    if contest["saved"]:
        raise ContestError("You've already overruled the vote once.")
    if wrestler_id not in contest["bottom"]:
        raise ContestError("Only the bottom two are up for the vote.")
    contest.update(saved=True, save=wrestler_id)
    world_notes.save(db, world.id, KEY, contests)


def _keep(db: Session, world: WorldDB, federation_id: str, contest: Dict[str, Any]) -> str:
    """Who of the bottom two stays."""
    if contest["save"]:
        return contest["save"]
    a, b = contest["bottom"]
    liked = {wid: (db.get(GameWrestlerDB, wid).popularity or 0) + (s.charisma or 0) for wid, s in
             ((s.wrestler_id, s) for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_([a, b])))}
    with rng.seeded(rng.world_seed(world), f"contest_vote:{stable_key(federation_id)}:{contest['started']}:{contest['week']}", world.id):
        for_a = 0.5 + (liked[a] - liked[b]) / 200 + random.uniform(-0.15, 0.15)
    pull = sum(VOTE if wid == a else -VOTE for wid in contest["votes"].values() if wid in (a, b))
    return a if for_a + max(-VOTES_MOST, min(VOTES_MOST, pull)) >= 0.5 else b


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private: Callable) -> List[str]:
    """Close the votes that are due and move those contests on a week."""
    contests, lines = _all(db, world.id), []
    due = [fid for fid, c in contests.items() if c["status"] == "on" and c["closes"] <= today]
    for fid in sorted(due, key=stable_key):
        fed = db.get(GameFederationDB, fid)
        contest = contests[fid]
        if fed is None or not fed.is_active:
            contest["status"] = "over"
            continue
        keeps = _keep(db, world, fid, contest)
        gone = next(w for w in contest["bottom"] if w != keeps)
        _hopeful(contest, gone)["out"] = contest["week"]
        how = f"{fed.name} overruled the vote. " if contest["save"] else ""
        line = f"{contest['title']}: {how}{_hopeful(contest, gone)['name']} goes home in week {contest['week']}."
        left = [h["id"] for h in contest["hopefuls"] if h["out"] is None]
        for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(left)):
            w.popularity = min(100, (w.popularity or 0) + 3)
        fed.momentum = min(100, (50 if fed.momentum is None else fed.momentum) + 1)
        contest["story"] = [line.split(": ", 1)[1]] + contest["story"]
        log_event("contest", line, [gone, fid], 4)
        if len(left) == 1:
            line = _finish(db, world, fed, contest, left[0], today, log_event, private)
        else:
            _challenge(db, world, fed, contest, today)
        lines.append(line)
    if due:
        world_notes.save(db, world.id, KEY, contests)
    return lines


def _finish(db: Session, world: WorldDB, fed: GameFederationDB, contest: Dict[str, Any], winner_id: str, today: str,
            log_event: Callable, private: Callable) -> str:
    winner = db.get(GameWrestlerDB, winner_id)
    contest.update(status="over", winner=winner_id, bottom=[], scores={}, votes={})
    for h in contest["hopefuls"]:
        if h["out"] is None or h["out"] >= contest["week"] - 1:
            w = db.get(GameWrestlerDB, h["id"])
            w.is_active, w.debut_date = True, today
    winner.popularity = min(100, (winner.popularity or 0) + 5)
    try:
        league_rules.check(db, world, fed.id, add_wrestlers=1, add_salary=SALARY)
    except league_rules.LeagueRuleError as e:
        private(f"{winner.name} won {contest['title']}, but there's no room for them. {e}", federation_ids=[fed.id])
        line = f"{winner.name} wins {contest['title']}, but {fed.name} has no room. They're a free agent."
    else:
        db.add(ContractDB(world_id=world.id, wrestler_id=winner_id, federation_id=fed.id, salary_weekly=SALARY,
                          start_date=today, end_date=_after(today, DEAL_DAYS), is_exclusive=True))
        line = f"{winner.name} wins {contest['title']} and signs with {fed.name}."
    contest["story"] = [line] + contest["story"]
    log_event("talent_signing", line, [winner_id, fed.id], 7)
    db.flush()
    return line


def view(db: Session, world: WorldDB, user_id: str) -> List[Dict[str, Any]]:
    """Every contest that's on, or the last each promotion ran, with your own vote."""
    out = []
    contests = _all(db, world.id)
    feds = {f.id: f for f in db.query(GameFederationDB).filter(GameFederationDB.id.in_(contests))} if contests else {}
    for fid, c in contests.items():
        if fid not in feds:
            continue
        live = c["status"] == "on"
        challenge = CHALLENGES[c["challenges"][c["week"] - 1]]
        out.append({
            "federation_id": fid, "federation": feds[fid].name, "title": c["title"], "status": c["status"],
            "week": c["week"], "closes": c["closes"] if live else None, "started": c["started"],
            "challenge": {"name": challenge[0], "tests": challenge[1]} if live else None,
            "bottom": c["bottom"], "your_vote": c["votes"].get(user_id), "saved": c["saved"], "save": c["save"],
            "winner": c["winner"], "story": c["story"][:16], "again": _after(c["started"], AGAIN_DAYS),
            "hopefuls": sorted(({**h, "score": c["scores"].get(h["id"])} for h in c["hopefuls"]),
                               key=lambda h: (h["out"] is not None, -(h["out"] or 0), -(h["score"] or 0), h["name"])),
        })
    return sorted(out, key=lambda c: (c["status"] != "on", c["federation"]))
