"""Seasons: a calendar for the year, year-end awards everyone votes on, and challenges with trophies.

The year has fixed beats: the new year on Jan 1, the Hall of Fame on Apr 1,
King of the Ring on Jun 1, award nominations on Dec 1 and the awards on Dec 31.
Each award is decided by three blocs that weigh the same: the writers (a ballot
built from the year's numbers, no LLM call), the fans (what the crowds and
popularity say), and the people in the world (players and watchers, one vote
each). With nobody voting, the writers and fans decide.

A promoter can take on up to three challenges a year. Progress counts from the
day it was picked; met, it's a trophy, and anything still open on Dec 31 is
missed.
"""

from __future__ import annotations

import hashlib
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB,
    HallOfFameDB, MatchDB, MatchParticipantDB, PlayerDB, PPVEventDB, PromoBattleDB,
    SeasonAwardDB, SeasonAwardVoteDB, SeasonChallengeDB, ShowDB, ShowSegmentDB,
    StorylineDB, StorylineParticipantDB, WorldDB,
)
from models.ids import stable_key

NOMINEES = 5
BLOC_POINTS = (5, 4, 3, 2, 1)  # a bloc's ballot: 15 points across its top five
MAX_CHALLENGES = 3
RISING_STAR_MAX_AGE = 27

CATEGORIES: List[Tuple[str, str]] = [
    ("wrestler", "Wrestler of the Year"),
    ("match", "Match of the Year"),
    ("feud", "Feud of the Year"),
    ("show", "Show of the Year"),
    ("rising_star", "Rising Star"),
    ("promotion", "Promotion of the Year"),
]
CATEGORY_NAMES = dict(CATEGORIES)

CHALLENGES: Dict[str, Dict] = {
    "four_star_show": {"title": "Run a 4-star show", "target": 1,
                       "detail": "Any of your shows rated 4 stars or better."},
    "sellout": {"title": "Sell out a show", "target": 1,
                "detail": "Fill a building to capacity."},
    "new_champion": {"title": "Crown a new champion", "target": 1,
                     "detail": "A title of yours changes hands."},
    "ten_shows": {"title": "Run 10 shows", "target": 10,
                  "detail": "Ten of your shows go on."},
    "promo_wins": {"title": "Win 3 promo battles", "target": 3,
                   "detail": "Your wrestlers win three promo battles."},
    "hot_feud": {"title": "Build a feud to 90 heat", "target": 90,
                 "detail": "One of your storylines reaches 90 heat."},
    "grow_budget": {"title": "Grow the budget by $50,000", "target": 50000,
                    "detail": "Finish $50,000 above where you were when you picked this."},
}


class SeasonError(ValueError):
    pass


def year_of(date: Optional[str]) -> int:
    return int((date or "2000-01-01")[:4])


def _bounds(year: int, upto: Optional[str] = None) -> Tuple[str, str]:
    return f"{year}-01-01", upto or f"{year}-12-31"


def _noise(world: WorldDB, label: str) -> float:
    """A stable 0..1 number for a writer's taste, the same in a replay branch."""
    from game_service import rng
    seed = rng.world_seed(world)
    base = str(seed) if seed is not None else stable_key(world.id)
    digest = hashlib.sha256(f"{base}:{label}".encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") / 0xFFFFFFFF


async def _names(db: AsyncSession, ids) -> Dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {w.id: w.name for w in list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(ids)))).all())}


async def _fed_names(db: AsyncSession, world_id: str) -> Dict[str, str]:
    return {f.id: (f.short_name or f.name) for f in
            list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world_id))).all())}


async def _match_rows(db: AsyncSession, world_id: str, start: str, end: str):
    return (list((await db.execute(select(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(MatchDB.world_id == world_id, MatchDB.is_completed, MatchDB.match_rating.isnot(None), ShowDB.game_date >= start, ShowDB.game_date <= end))).all()))


async def _wins(db: AsyncSession, world_id: str, start: str, end: str) -> Dict[str, int]:
    rows = (list((await db.execute(select(MatchParticipantDB.wrestler_id, func.count(MatchParticipantDB.id)).join(MatchDB, MatchDB.id == MatchParticipantDB.match_id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(MatchDB.world_id == world_id, MatchDB.is_completed, MatchParticipantDB.is_winner, ShowDB.game_date >= start, ShowDB.game_date <= end).group_by(MatchParticipantDB.wrestler_id))).all()))
    return {wid: n for wid, n in rows}


# ---------------------------------------------------------------------------
# Nominees: each comes with a writers' score and a fans' score
# ---------------------------------------------------------------------------

Candidate = Dict  # {"id", "label", "detail", "writers", "fans"}


async def _wrestler_candidates(db: AsyncSession, world: WorldDB, start: str, end: str,
                         max_age: Optional[int] = None) -> List[Candidate]:
    wins = await _wins(db, world.id, start, end)
    ratings: Dict[str, List[float]] = {}
    for match, _show in await _match_rows(db, world.id, start, end):
        for p in list((await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match.id))).all()):
            ratings.setdefault(p.wrestler_id, []).append(match.match_rating)
    stmt = select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active)
    if max_age is not None:
        stmt = stmt.where(GameWrestlerDB.age <= max_age)
    out = []
    for w in (await db.scalars(stmt)).all():
        rs = ratings.get(w.id, [])
        if not rs:
            continue  # didn't work a rated match this year
        avg = sum(rs) / len(rs)
        n = wins.get(w.id, 0)
        out.append({
            "id": w.id, "label": w.name,
            "detail": f"{n} wins, {avg:.1f}-star average",
            "writers": avg * 10 + n * 2 + (w.popularity or 0) * 0.2,
            "fans": float(w.popularity or 0),
        })
    return out


async def _match_candidates(db: AsyncSession, world: WorldDB, start: str, end: str) -> List[Candidate]:
    rows = await _match_rows(db, world.id, start, end)
    ids = set()
    parts: Dict[str, List[str]] = {}
    for match, _show in rows:
        pids = [p.wrestler_id for p in list((await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match.id).order_by(MatchParticipantDB.id))).all())]
        parts[match.id] = pids
        ids.update(pids)
    names = await _names(db, ids)
    out = []
    for match, show in rows:
        who = " vs ".join(names.get(p, "Unknown") for p in parts[match.id]) or "A match"
        crowd = (show.attendance or 0) / max(1, show.capacity or 1)
        out.append({
            "id": match.id, "label": who,
            "detail": f"{match.match_rating:.1f} stars at {show.name} ({show.game_date})",
            "writers": match.match_rating * 20,
            "fans": match.match_rating * 10 + crowd * 20,
        })
    return out


async def _feud_candidates(db: AsyncSession, world: WorldDB, start: str, end: str) -> List[Candidate]:
    stories = list((await db.scalars(select(StorylineDB).where(StorylineDB.world_id == world.id))).all())
    out = []
    for s in stories:
        began = s.start_date or start
        ended = s.end_date
        if began > end or (ended and ended < start):
            continue
        names = [n for n in (await _names(db, [p.wrestler_id for p in list((await db.scalars(select(StorylineParticipantDB).where(StorylineParticipantDB.storyline_id == s.id))).all())])).values()]
        out.append({
            "id": s.id, "label": s.name,
            "detail": (" vs ".join(sorted(names)[:4]) + ", " if names else "") + f"{s.heat or 0} heat",
            "writers": float(s.heat or 0) + (10 if ended and ended <= end else 0),
            "fans": float(s.heat or 0),
        })
    return out


async def _show_candidates(db: AsyncSession, world: WorldDB, start: str, end: str) -> List[Candidate]:
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world.id, ShowDB.is_completed, ShowDB.overall_rating.isnot(None), ShowDB.game_date >= start, ShowDB.game_date <= end))).all())
    feds = await _fed_names(db, world.id)
    return [{
        "id": s.id, "label": f"{s.name} ({feds.get(s.federation_id, 'Unknown')})",
        "detail": f"{s.overall_rating:.1f} stars, {s.attendance or 0:,} fans on {s.game_date}",
        "writers": s.overall_rating * 20,
        "fans": float(s.attendance or 0) / 100,
    } for s in shows]


async def _promotion_candidates(db: AsyncSession, world: WorldDB, start: str, end: str) -> List[Candidate]:
    out = []
    for f in list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world.id, GameFederationDB.is_active))).all()):
        shows = list((await db.scalars(select(ShowDB).where(ShowDB.federation_id == f.id, ShowDB.is_completed, ShowDB.overall_rating.isnot(None), ShowDB.game_date >= start, ShowDB.game_date <= end))).all())
        avg = sum(s.overall_rating for s in shows) / len(shows) if shows else 0
        out.append({
            "id": f.id, "label": f.name,
            "detail": f"{len(shows)} shows, {avg:.1f}-star average, momentum {f.momentum or 0}",
            "writers": avg * 15 + (f.prestige or 0) * 0.3 + (f.momentum or 0) * 0.3,
            "fans": float(f.momentum or 0) + (f.fanbase_loyalty or 0) * 0.5,
        })
    return out


async def _candidates(db: AsyncSession, world: WorldDB, category: str, start: str, end: str) -> List[Candidate]:
    if category == "wrestler":
        return await _wrestler_candidates(db, world, start, end)
    if category == "rising_star":
        return await _wrestler_candidates(db, world, start, end, max_age=RISING_STAR_MAX_AGE)
    if category == "match":
        return await _match_candidates(db, world, start, end)
    if category == "feud":
        return await _feud_candidates(db, world, start, end)
    if category == "show":
        return await _show_candidates(db, world, start, end)
    if category == "promotion":
        return await _promotion_candidates(db, world, start, end)
    return []


async def nominate(db: AsyncSession, world: WorldDB, game_date: str) -> List[SeasonAwardDB]:
    """Name each award's nominees for the year from what has happened so far. Idempotent."""
    year = year_of(game_date)
    start, end = _bounds(year, game_date)
    made = []
    for category, _name in CATEGORIES:
        if (await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, year=year, category=category))).first():
            continue
        cands = await _candidates(db, world, category, start, end)
        cands.sort(key=lambda c: (-c["writers"], stable_key(c["id"])))
        top = cands[:NOMINEES]
        if not top:
            continue
        award = SeasonAwardDB(
            world_id=world.id, year=year, category=category, status="nominated",
            nominees=[{"id": c["id"], "label": c["label"], "detail": c["detail"],
                       "writers": round(c["writers"], 3), "fans": round(c["fans"], 3)} for c in top],
            nominated_date=game_date,
        )
        db.add(award)
        made.append(award)
    await db.flush()
    return made


def _bloc(scores: Dict[str, float]) -> Dict[str, int]:
    ranked = sorted(scores, key=lambda k: (-scores[k], stable_key(k)))
    return {k: BLOC_POINTS[i] if i < len(BLOC_POINTS) else 0 for i, k in enumerate(ranked)}


async def tally(db: AsyncSession, world: WorldDB, award: SeasonAwardDB) -> Dict[str, Dict[str, float]]:
    """The three blocs' points for each nominee."""
    noms = award.nominees or []
    ids = [n["id"] for n in noms]
    writers = _bloc({n["id"]: n.get("writers", 0) * (0.85 + 0.3 * _noise(
        world, f"awards:{award.year}:{award.category}:{stable_key(n['id'])}")) for n in noms})
    fans = _bloc({n["id"]: n.get("fans", 0) for n in noms})
    votes = list((await db.scalars(select(SeasonAwardVoteDB).where(SeasonAwardVoteDB.award_id == award.id))).all())
    counted = [v for v in votes if v.nominee_id in ids]
    people = {i: 0.0 for i in ids}
    if counted:
        for v in counted:
            people[v.nominee_id] += sum(BLOC_POINTS) / len(counted)
    out = {}
    for i in ids:
        total = writers[i] + fans[i] + people[i]
        out[i] = {"writers": writers[i], "fans": fans[i], "people": round(people[i], 2),
                  "votes": sum(1 for v in counted if v.nominee_id == i), "total": round(total, 2)}
    return out


async def announce(db: AsyncSession, world: WorldDB, game_date: str) -> List[SeasonAwardDB]:
    """Decide every award still open for the year. Names nominees first if Dec 1 was missed."""
    year = year_of(game_date)
    await nominate(db, world, game_date)
    done = []
    for award in list((await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, year=year, status="nominated"))).all()):
        t = await tally(db, world, award)
        if not t:
            continue
        winner = max(t, key=lambda i: (t[i]["total"], t[i]["writers"], t[i]["people"], stable_key(i)))
        award.tally = t
        award.winner_id = winner
        award.winner_label = next((n["label"] for n in award.nominees if n["id"] == winner), None)
        award.status = "awarded"
        award.awarded_date = game_date
        done.append(award)
    await db.flush()
    return done


def award_lines(awards: List[SeasonAwardDB]) -> List[str]:
    order = {c: i for i, (c, _n) in enumerate(CATEGORIES)}
    lines = []
    for a in sorted(awards, key=lambda a: order.get(a.category, 99)):
        detail = next((n.get("detail") for n in a.nominees if n["id"] == a.winner_id), "")
        lines.append(f"{CATEGORY_NAMES.get(a.category, a.category)}: {a.winner_label}"
                     + (f" ({detail})" if detail else ""))
    return lines


async def vote(db: AsyncSession, world: WorldDB, user_id: str, award_id: str, nominee_id: str) -> SeasonAwardVoteDB:
    award = (await db.scalars(select(SeasonAwardDB).filter_by(id=award_id, world_id=world.id))).first()
    if award is None:
        raise SeasonError("Award not found")
    if award.status != "nominated":
        raise SeasonError("Voting for this award has closed")
    if nominee_id not in {n["id"] for n in award.nominees or []}:
        raise SeasonError("Nominee not found")
    row = (await db.scalars(select(SeasonAwardVoteDB).filter_by(award_id=award.id, user_id=user_id))).first()
    if row is None:
        row = SeasonAwardVoteDB(world_id=world.id, award_id=award.id, user_id=user_id, nominee_id=nominee_id)
        db.add(row)
    else:
        row.nominee_id = nominee_id
    await db.flush()
    return row


# ---------------------------------------------------------------------------
# Challenges
# ---------------------------------------------------------------------------

async def _roster(db: AsyncSession, federation_id: str) -> List[str]:
    return [c.wrestler_id for c in list((await db.scalars(select(ContractDB).where(ContractDB.federation_id == federation_id, ContractDB.status == "active"))).all())]


async def _shows_since(db: AsyncSession, ch: SeasonChallengeDB, upto: str):
    return list((await db.scalars(select(ShowDB).where(ShowDB.federation_id == ch.federation_id, ShowDB.is_completed, ShowDB.game_date >= ch.picked_date, ShowDB.game_date <= upto, ShowDB.game_date <= f"{ch.year}-12-31"))).all())


async def _progress(db: AsyncSession, ch: SeasonChallengeDB, fed: GameFederationDB, today: str) -> int:
    key = ch.key
    if key in ("four_star_show", "sellout", "ten_shows"):
        shows = await _shows_since(db, ch, today)
        if key == "four_star_show":
            return int(any((s.overall_rating or 0) >= 4.0 for s in shows))
        if key == "sellout":
            return int(any(s.attendance and s.capacity and s.attendance >= s.capacity for s in shows))
        return len(shows)
    if key == "new_champion":
        return int((await db.scalar(select(func.count()).select_from(select(ChampionshipHistoryDB).join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id).where(ChampionshipDB.federation_id == ch.federation_id, ChampionshipHistoryDB.reign_start >= ch.picked_date, ChampionshipHistoryDB.reign_start <= today).subquery())) or 0) > 0)
    if key == "promo_wins":
        roster = await _roster(db, ch.federation_id)
        if not roster:
            return 0
        return (await db.scalar(select(func.count()).select_from(PromoBattleDB).where(PromoBattleDB.world_id == ch.world_id, PromoBattleDB.winner_wrestler_id.in_(roster), PromoBattleDB.game_date >= ch.picked_date, PromoBattleDB.game_date <= today)) or 0)
    if key == "hot_feud":
        best = await db.scalar(select(func.max(StorylineDB.heat)).where(StorylineDB.federation_id == ch.federation_id, StorylineDB.status == "active"))
        return int(best or 0)
    if key == "grow_budget":
        return max(0, int((fed.budget or 0) - float((ch.baseline or {}).get("budget", 0))))
    return 0


async def pick_challenge(db: AsyncSession, world: WorldDB, federation_id: str, key: str) -> SeasonChallengeDB:
    if key not in CHALLENGES:
        raise SeasonError("Challenge not found")
    today = world.current_game_date
    year = year_of(today)
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None or fed.world_id != world.id:
        raise SeasonError("Promotion not found")
    if today.endswith("-12-31"):
        raise SeasonError("The season ends today; pick challenges for next year tomorrow")
    mine = list((await db.scalars(select(SeasonChallengeDB).filter_by(world_id=world.id, federation_id=federation_id, year=year))).all())
    if any(c.key == key for c in mine):
        raise SeasonError("You already took on that challenge this year")
    if len([c for c in mine if c.status != "dropped"]) >= MAX_CHALLENGES:
        raise SeasonError(f"You can take on {MAX_CHALLENGES} challenges a year")
    ch = SeasonChallengeDB(
        world_id=world.id, federation_id=federation_id, year=year, key=key, status="active",
        target=CHALLENGES[key]["target"], baseline={"budget": fed.budget or 0}, picked_date=today,
    )
    db.add(ch)
    await db.flush()
    return ch


async def drop_challenge(db: AsyncSession, world: WorldDB, federation_id: str, challenge_id: str) -> None:
    ch = (await db.scalars(select(SeasonChallengeDB).filter_by(id=challenge_id, world_id=world.id, federation_id=federation_id))).first()
    if ch is None:
        raise SeasonError("Challenge not found")
    if ch.status != "active":
        raise SeasonError("Only an open challenge can be dropped")
    await db.delete(ch)
    await db.flush()


async def check_challenges(db: AsyncSession, world: WorldDB, game_date: str,
                     log_event: Optional[Callable] = None) -> List[SeasonChallengeDB]:
    """Update open challenges; met ones become trophies, and on Dec 31 the rest are missed."""
    finished = []
    feds = {}
    for ch in list((await db.scalars(select(SeasonChallengeDB).filter_by(world_id=world.id, status="active"))).all()):
        fed = feds.get(ch.federation_id) or await db.get(GameFederationDB, ch.federation_id)
        feds[ch.federation_id] = fed
        if fed is None:
            continue
        upto = min(game_date, f"{ch.year}-12-31")
        ch.progress = await _progress(db, ch, fed, upto)
        if ch.progress >= ch.target:
            ch.status = "completed"
            ch.completed_date = upto
            finished.append(ch)
            if log_event:
                log_event("season_trophy",
                          f"TROPHY: {fed.short_name or fed.name} met the challenge \"{CHALLENGES[ch.key]['title']}\".",
                          [fed.id], 7)
        elif game_date >= f"{ch.year}-12-31":
            ch.status = "missed"
    await db.flush()
    return finished


# ---------------------------------------------------------------------------
# What a person sees
# ---------------------------------------------------------------------------

async def _calendar(db: AsyncSession, world: WorldDB, year: int, federation_id: Optional[str]) -> List[Dict]:
    beats = [
        (f"{year}-01-01", "New year: wrestlers age a year and PPV calendars roll over"),
        (f"{year}-04-01", "Hall of Fame induction"),
        (f"{year}-06-01", "King of the Ring"),
        (f"{year}-12-01", "Award nominees named; voting opens"),
        (f"{year}-12-31", "Year-end awards and the season recap"),
    ]
    out = [{"date": d, "label": label, "kind": "season"} for d, label in beats]
    feds = await _fed_names(db, world.id)
    for p in list((await db.scalars(select(PPVEventDB).where(PPVEventDB.world_id == world.id, PPVEventDB.scheduled_date >= f"{year}-01-01", PPVEventDB.scheduled_date <= f"{year}-12-31"))).all()):
        if federation_id and p.federation_id != federation_id and not p.is_crown_jewel:
            continue
        out.append({"date": p.scheduled_date, "label": f"{p.name} ({feds.get(p.federation_id, 'Unknown')})",
                    "kind": "ppv", "yours": p.federation_id == federation_id})
    today = world.current_game_date or ""
    for row in out:
        row["past"] = row["date"] < today
    out.sort(key=lambda r: (r["date"], r["label"]))
    return out


async def _award_view(db: AsyncSession, world: WorldDB, award: SeasonAwardDB, user_id: Optional[str]) -> Dict:
    mine = None
    if user_id:
        v = (await db.scalars(select(SeasonAwardVoteDB).filter_by(award_id=award.id, user_id=user_id))).first()
        mine = v.nominee_id if v else None
    shown_tally = award.tally if award.status == "awarded" else None
    return {
        "award_id": award.id, "category": award.category,
        "name": CATEGORY_NAMES.get(award.category, award.category),
        "status": award.status, "voting_open": award.status == "nominated",
        "nominees": [{"id": n["id"], "label": n["label"], "detail": n.get("detail")} for n in award.nominees or []],
        "winner_id": award.winner_id, "winner_label": award.winner_label,
        "tally": shown_tally, "your_vote": mine,
    }


async def _recap(db: AsyncSession, world: WorldDB, year: int) -> Dict:
    start, end = _bounds(year)
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world.id, ShowDB.is_completed, ShowDB.game_date >= start, ShowDB.game_date <= end))).all())
    changes = ((await db.scalar(select(func.count()).select_from(select(ChampionshipHistoryDB).join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id).where(ChampionshipDB.world_id == world.id, ChampionshipHistoryDB.reign_start >= start, ChampionshipHistoryDB.reign_start <= end).subquery())) or 0))
    hof = list((await db.scalars(select(HallOfFameDB).where(HallOfFameDB.world_id == world.id, HallOfFameDB.inducted_date >= start, HallOfFameDB.inducted_date <= end))).all())
    hof_names = await _names(db, [h.wrestler_id for h in hof])
    awards = list((await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, year=year, status="awarded"))).all())
    rated = [s.overall_rating for s in shows if s.overall_rating is not None]
    return {
        "year": year,
        "shows": len(shows),
        "average_rating": round(sum(rated) / len(rated), 2) if rated else None,
        "fans": sum(s.attendance or 0 for s in shows),
        "title_changes": changes,
        "hall_of_fame": [hof_names.get(h.wrestler_id, "Unknown") for h in hof],
        "winners": award_lines(awards),
    }


async def view(db: AsyncSession, world: WorldDB, user_id: Optional[str], federation_id: Optional[str],
         year: Optional[int] = None) -> Dict:
    today = world.current_game_date
    current = year_of(today)
    year = year or current
    awards = list((await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, year=year))).all())
    order = {c: i for i, (c, _n) in enumerate(CATEGORIES)}
    awards.sort(key=lambda a: order.get(a.category, 99))

    challenges = None
    trophies: List[Dict] = []
    if federation_id:
        fed = await db.get(GameFederationDB, federation_id)
        mine = list((await db.scalars(select(SeasonChallengeDB).filter_by(world_id=world.id, federation_id=federation_id))).all())
        this_year = [c for c in mine if c.year == current]
        for c in this_year:
            if c.status == "active" and fed is not None:
                c.progress = await _progress(db, c, fed, today)  # fresh on read; the ticker makes it a trophy
        taken = {c.key for c in this_year}
        challenges = {
            "year": current,
            "picks_left": max(0, MAX_CHALLENGES - len(this_year)),
            "mine": [{"challenge_id": c.id, "key": c.key, "title": CHALLENGES[c.key]["title"],
                      "detail": CHALLENGES[c.key]["detail"], "status": c.status,
                      "progress": min(c.progress, c.target), "target": c.target,
                      "picked_date": c.picked_date, "completed_date": c.completed_date}
                     for c in sorted(this_year, key=lambda c: (c.picked_date, c.key))],
            "catalogue": [{"key": k, "title": v["title"], "detail": v["detail"], "taken": k in taken}
                          for k, v in CHALLENGES.items()],
        }
        trophies = [{"year": c.year, "title": CHALLENGES[c.key]["title"], "date": c.completed_date}
                    for c in sorted(mine, key=lambda c: (c.completed_date or "", c.key)) if c.status == "completed"]
        roster = set(await _roster(db, federation_id))
        for a in list((await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, status="awarded"))).all()):
            ours = (a.winner_id == federation_id or a.winner_id in roster
                    or (a.category == "show" and (await db.scalars(select(ShowDB).filter_by(id=a.winner_id, federation_id=federation_id))).first() is not None))
            if ours:
                trophies.append({"year": a.year, "title": f"{CATEGORY_NAMES.get(a.category)}: {a.winner_label}",
                                 "date": a.awarded_date})

    hof = list((await db.scalars(select(HallOfFameDB).where(HallOfFameDB.world_id == world.id).order_by(HallOfFameDB.inducted_date.desc()))).all())
    hof_names = await _names(db, [h.wrestler_id for h in hof])
    years = sorted({a.year for a in list((await db.scalars(select(SeasonAwardDB).filter_by(world_id=world.id, status="awarded"))).all())},
                   reverse=True)
    return {
        "year": year, "current_year": current, "today": today,
        "calendar": await _calendar(db, world, year, federation_id),
        "awards": [await _award_view(db, world, a, user_id) for a in awards],
        "challenges": challenges,
        "trophies": trophies,
        "hall_of_fame": [{"name": hof_names.get(h.wrestler_id, "Unknown"), "date": h.inducted_date,
                          "legacy_score": h.legacy_score} for h in hof],
        "past_years": [await _recap(db, world, y) for y in years],
    }


async def promoter_federation(db: AsyncSession, world_id: str, user_id: str) -> Optional[str]:
    p = (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id, PlayerDB.is_active, PlayerDB.player_type == "promoter"))).first()
    return p.federation_id if p else None
