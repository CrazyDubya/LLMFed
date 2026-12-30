"""Seasons: a calendar for the year, year-end awards everyone votes on, and challenges with trophies.

The year has fixed beats: the new year on Jan 1, the Hall of Fame ballot on
Mar 1 and its induction on Apr 1,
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

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB,
    HallOfFameDB, MatchDB, MatchParticipantDB, PlayerDB, PPVEventDB, PromoBattleDB,
    SeasonAwardDB, SeasonAwardVoteDB, SeasonChallengeDB, ShowDB, ShowSegmentDB,
    StorylineDB, StorylineParticipantDB, WorldDB,
)
from game_service.divisions import FEMALE, NON_BINARY, gender_of
from models.ids import stable_key

NOMINEES = 5
BLOC_POINTS = (5, 4, 3, 2, 1)  # a bloc's ballot: 15 points across its top five
MAX_CHALLENGES = 3
RISING_STAR_MAX_AGE = 27

CATEGORIES: List[Tuple[str, str]] = [
    ("wrestler_men", "Men's Wrestler of the Year"),
    ("wrestler_women", "Women's Wrestler of the Year"),
    ("match", "Match of the Year"),
    ("feud", "Feud of the Year"),
    ("show", "Show of the Year"),
    ("rising_men", "Men's Rising Star"),
    ("rising_women", "Women's Rising Star"),
    ("promotion", "Promotion of the Year"),
]
# Before the divisions had their own, everyone shared one list: past years still show these
SHARED = {"wrestler": "Wrestler of the Year", "rising_star": "Rising Star"}
SPLIT_FROM = {"wrestler_men": "wrestler", "wrestler_women": "wrestler",
              "rising_men": "rising_star", "rising_women": "rising_star"}
HALL_OF_FAME = "hall_of_fame"  # a ballot like the awards', decided on Apr 1
CATEGORY_NAMES = {HALL_OF_FAME: "Hall of Fame", **SHARED, **dict(CATEGORIES)}
ORDER = {c: i for i, c in enumerate([HALL_OF_FAME, *SHARED, *(c for c, _name in CATEGORIES)])}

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


def _names(db: Session, ids) -> Dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {w.id: w.name for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).all()}


def _fed_names(db: Session, world_id: str) -> Dict[str, str]:
    return {f.id: (f.short_name or f.name) for f in
            db.query(GameFederationDB).filter(GameFederationDB.world_id == world_id).all()}


def _match_rows(db: Session, world_id: str, start: str, end: str):
    return (db.query(MatchDB, ShowDB)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world_id, MatchDB.is_completed, MatchDB.match_rating.isnot(None),
                    ShowDB.game_date >= start, ShowDB.game_date <= end)
            .all())


def _wins(db: Session, world_id: str, start: str, end: str) -> Dict[str, int]:
    rows = (db.query(MatchParticipantDB.wrestler_id, func.count(MatchParticipantDB.id))
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world_id, MatchDB.is_completed, MatchParticipantDB.is_winner,
                    ShowDB.game_date >= start, ShowDB.game_date <= end)
            .group_by(MatchParticipantDB.wrestler_id).all())
    return {wid: n for wid, n in rows}


# ---------------------------------------------------------------------------
# Nominees: each comes with a writers' score and a fans' score
# ---------------------------------------------------------------------------

Candidate = Dict  # {"id", "label", "detail", "writers", "fans"}


def _wrestler_candidates(db: Session, world: WorldDB, start: str, end: str) -> List[Candidate]:
    """Everyone who worked a rated match this year, with the gender and age the lists are split by."""
    wins = _wins(db, world.id, start, end)
    ratings: Dict[str, List[float]] = {}
    for wrestler_id, rating in (
            db.query(MatchParticipantDB.wrestler_id, MatchDB.match_rating)
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world.id, MatchDB.is_completed, MatchDB.match_rating.isnot(None),
                    ShowDB.game_date >= start, ShowDB.game_date <= end)
            .order_by(MatchParticipantDB.id)):
        ratings.setdefault(wrestler_id, []).append(rating)
    out = []
    for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active).all():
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
            "gender": gender_of(w), "age": w.age,
        })
    return out


def _on_list(category: str, c: Candidate) -> bool:
    if c["gender"] != NON_BINARY and (c["gender"] == FEMALE) != category.endswith("_women"):
        return False
    return category.startswith("wrestler") or (c["age"] is not None and c["age"] <= RISING_STAR_MAX_AGE)


def _match_candidates(db: Session, world: WorldDB, start: str, end: str) -> List[Candidate]:
    rows = _match_rows(db, world.id, start, end)
    ids = set()
    parts: Dict[str, List[str]] = {}
    for match, _show in rows:
        pids = [p.wrestler_id for p in db.query(MatchParticipantDB)
                .filter(MatchParticipantDB.match_id == match.id).order_by(MatchParticipantDB.id).all()]
        parts[match.id] = pids
        ids.update(pids)
    names = _names(db, ids)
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


def _feud_candidates(db: Session, world: WorldDB, start: str, end: str) -> List[Candidate]:
    stories = db.query(StorylineDB).filter(StorylineDB.world_id == world.id).all()
    out = []
    for s in stories:
        began = s.start_date or start
        ended = s.end_date
        if began > end or (ended and ended < start):
            continue
        names = [n for n in _names(db, [p.wrestler_id for p in db.query(StorylineParticipantDB)
                                         .filter(StorylineParticipantDB.storyline_id == s.id).all()]).values()]
        out.append({
            "id": s.id, "label": s.name,
            "detail": (" vs ".join(sorted(names)[:4]) + ", " if names else "") + f"{s.heat or 0} heat",
            "writers": float(s.heat or 0) + (10 if ended and ended <= end else 0),
            "fans": float(s.heat or 0),
        })
    return out


def _show_candidates(db: Session, world: WorldDB, start: str, end: str) -> List[Candidate]:
    shows = db.query(ShowDB).filter(
        ShowDB.world_id == world.id, ShowDB.is_completed, ShowDB.overall_rating.isnot(None),
        ShowDB.game_date >= start, ShowDB.game_date <= end,
    ).all()
    feds = _fed_names(db, world.id)
    return [{
        "id": s.id, "label": f"{s.name} ({feds.get(s.federation_id, 'Unknown')})",
        "detail": f"{s.overall_rating:.1f} stars, {s.attendance or 0:,} fans on {s.game_date}",
        "writers": s.overall_rating * 20,
        "fans": float(s.attendance or 0) / 100,
    } for s in shows]


def _promotion_candidates(db: Session, world: WorldDB, start: str, end: str) -> List[Candidate]:
    out = []
    for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id,
                                               GameFederationDB.is_active).all():
        shows = db.query(ShowDB).filter(ShowDB.federation_id == f.id, ShowDB.is_completed,
                                        ShowDB.overall_rating.isnot(None),
                                        ShowDB.game_date >= start, ShowDB.game_date <= end).all()
        avg = sum(s.overall_rating for s in shows) / len(shows) if shows else 0
        out.append({
            "id": f.id, "label": f.name,
            "detail": f"{len(shows)} shows, {avg:.1f}-star average, momentum {f.momentum or 0}",
            "writers": avg * 15 + (f.prestige or 0) * 0.3 + (f.momentum or 0) * 0.3,
            "fans": float(f.momentum or 0) + (f.fanbase_loyalty or 0) * 0.5,
        })
    return out


def _candidates(db: Session, world: WorldDB, category: str, start: str, end: str) -> List[Candidate]:
    if category == "match":
        return _match_candidates(db, world, start, end)
    if category == "feud":
        return _feud_candidates(db, world, start, end)
    if category == "show":
        return _show_candidates(db, world, start, end)
    if category == "promotion":
        return _promotion_candidates(db, world, start, end)
    return []


def nominate(db: Session, world: WorldDB, game_date: str) -> List[SeasonAwardDB]:
    """Name each award's nominees for the year from what has happened so far. Idempotent.

    A non-binary wrestler can be on either division's list, but not both.
    """
    year = year_of(game_date)
    start, end = _bounds(year, game_date)
    made: List[SeasonAwardDB] = []
    have = {c for (c,) in db.query(SeasonAwardDB.category).filter_by(world_id=world.id, year=year)}
    people: Optional[List[Candidate]] = None
    named: Dict[str, set] = {}
    for category, _name in CATEGORIES:
        shared = SPLIT_FROM.get(category)
        if category in have or shared in have:
            continue
        if shared:
            if people is None:
                people = _wrestler_candidates(db, world, start, end)
            taken = named.setdefault(shared, set())
            cands = [c for c in people if c["id"] not in taken and _on_list(category, c)]
        else:
            cands = _candidates(db, world, category, start, end)
        cands.sort(key=lambda c: (-c["writers"], stable_key(c["id"])))
        top = cands[:NOMINEES]
        if not top:
            continue
        if shared:
            named[shared].update(c["id"] for c in top)
        award = SeasonAwardDB(
            world_id=world.id, year=year, category=category, status="nominated",
            nominees=[{"id": c["id"], "label": c["label"], "detail": c["detail"],
                       "writers": round(c["writers"], 3), "fans": round(c["fans"], 3)} for c in top],
            nominated_date=game_date,
        )
        db.add(award)
        made.append(award)
    db.flush()
    return made


def name_ballot(db: Session, world: WorldDB, game_date: str) -> Optional[SeasonAwardDB]:
    """The year's Hall of Fame shortlist: the retired with the biggest careers. Idempotent."""
    from game_service.wrestler_lifecycle_service import hall_of_fame_eligible
    year = year_of(game_date)
    ballot = db.query(SeasonAwardDB).filter_by(world_id=world.id, year=year, category=HALL_OF_FAME).first()
    if ballot is not None:
        return ballot
    short = hall_of_fame_eligible(db, world.id)[:NOMINEES]
    if not short:
        return None
    ballot = SeasonAwardDB(
        world_id=world.id, year=year, category=HALL_OF_FAME, status="nominated", nominated_date=game_date,
        nominees=[{"id": w.id, "label": w.name, "writers": float(w.legacy_score or 0), "fans": float(w.popularity or 0),
                   "detail": f"legacy {w.legacy_score}, {w.experience_years or 0} years in the ring"} for w in short],
    )
    db.add(ballot)
    db.flush()
    return ballot


def decide_ballot(db: Session, world: WorldDB, game_date: str) -> Optional[str]:
    """Count the Hall of Fame ballot and return who goes in. Names the shortlist first if Mar 1 was missed."""
    ballot = name_ballot(db, world, game_date)
    if ballot is None or ballot.status != "nominated":
        return None
    return _decide(db, world, ballot, game_date)


def _decide(db: Session, world: WorldDB, award: SeasonAwardDB, game_date: str) -> Optional[str]:
    t = tally(db, world, award)
    if not t:
        return None
    winner = max(t, key=lambda i: (t[i]["total"], t[i]["writers"], t[i]["people"], stable_key(i)))
    award.tally = t
    award.winner_id = winner
    award.winner_label = next((n["label"] for n in award.nominees if n["id"] == winner), None)
    award.status = "awarded"
    award.awarded_date = game_date
    return winner


def _bloc(scores: Dict[str, float]) -> Dict[str, int]:
    ranked = sorted(scores, key=lambda k: (-scores[k], stable_key(k)))
    return {k: BLOC_POINTS[i] if i < len(BLOC_POINTS) else 0 for i, k in enumerate(ranked)}


def tally(db: Session, world: WorldDB, award: SeasonAwardDB) -> Dict[str, Dict[str, float]]:
    """The three blocs' points for each nominee."""
    noms = award.nominees or []
    ids = [n["id"] for n in noms]
    writers = _bloc({n["id"]: n.get("writers", 0) * (0.85 + 0.3 * _noise(
        world, f"awards:{award.year}:{award.category}:{stable_key(n['id'])}")) for n in noms})
    fans = _bloc({n["id"]: n.get("fans", 0) for n in noms})
    votes = db.query(SeasonAwardVoteDB).filter(SeasonAwardVoteDB.award_id == award.id).all()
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


def announce(db: Session, world: WorldDB, game_date: str) -> List[SeasonAwardDB]:
    """Decide every award still open for the year. Names nominees first if Dec 1 was missed."""
    year = year_of(game_date)
    nominate(db, world, game_date)
    done = []
    for award in db.query(SeasonAwardDB).filter_by(world_id=world.id, year=year, status="nominated").all():
        if award.category != HALL_OF_FAME and _decide(db, world, award, game_date):
            done.append(award)
    db.flush()
    return done


def award_lines(awards: List[SeasonAwardDB]) -> List[str]:
    lines = []
    for a in sorted(awards, key=lambda a: ORDER.get(a.category, 99)):
        detail = next((n.get("detail") for n in a.nominees if n["id"] == a.winner_id), "")
        lines.append(f"{CATEGORY_NAMES.get(a.category, a.category)}: {a.winner_label}"
                     + (f" ({detail})" if detail else ""))
    return lines


def vote(db: Session, world: WorldDB, user_id: str, award_id: str, nominee_id: str) -> SeasonAwardVoteDB:
    award = db.query(SeasonAwardDB).filter_by(id=award_id, world_id=world.id).first()
    if award is None:
        raise SeasonError("Award not found")
    if award.status != "nominated":
        raise SeasonError("Voting for this award has closed")
    if nominee_id not in {n["id"] for n in award.nominees or []}:
        raise SeasonError("Nominee not found")
    row = db.query(SeasonAwardVoteDB).filter_by(award_id=award.id, user_id=user_id).first()
    if row is None:
        row = SeasonAwardVoteDB(world_id=world.id, award_id=award.id, user_id=user_id, nominee_id=nominee_id)
        db.add(row)
    else:
        row.nominee_id = nominee_id
    db.flush()
    return row


# ---------------------------------------------------------------------------
# Challenges
# ---------------------------------------------------------------------------

def _roster(db: Session, federation_id: str) -> List[str]:
    return [c.wrestler_id for c in db.query(ContractDB).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active").all()]


def _shows_since(db: Session, ch: SeasonChallengeDB, upto: str):
    return db.query(ShowDB).filter(
        ShowDB.federation_id == ch.federation_id, ShowDB.is_completed,
        ShowDB.game_date >= ch.picked_date, ShowDB.game_date <= upto,
        ShowDB.game_date <= f"{ch.year}-12-31",
    ).all()


def _progress(db: Session, ch: SeasonChallengeDB, fed: GameFederationDB, today: str) -> int:
    key = ch.key
    if key in ("four_star_show", "sellout", "ten_shows"):
        shows = _shows_since(db, ch, today)
        if key == "four_star_show":
            return int(any((s.overall_rating or 0) >= 4.0 for s in shows))
        if key == "sellout":
            return int(any(s.attendance and s.capacity and s.attendance >= s.capacity for s in shows))
        return len(shows)
    if key == "new_champion":
        return int(db.query(ChampionshipHistoryDB)
                   .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
                   .filter(ChampionshipDB.federation_id == ch.federation_id,
                           ChampionshipHistoryDB.reign_start >= ch.picked_date,
                           ChampionshipHistoryDB.reign_start <= today).count() > 0)
    if key == "promo_wins":
        roster = _roster(db, ch.federation_id)
        if not roster:
            return 0
        return db.query(PromoBattleDB).filter(
            PromoBattleDB.world_id == ch.world_id, PromoBattleDB.winner_wrestler_id.in_(roster),
            PromoBattleDB.game_date >= ch.picked_date, PromoBattleDB.game_date <= today,
        ).count()
    if key == "hot_feud":
        best = db.query(func.max(StorylineDB.heat)).filter(
            StorylineDB.federation_id == ch.federation_id, StorylineDB.status == "active").scalar()
        return int(best or 0)
    if key == "grow_budget":
        return max(0, int((fed.budget or 0) - float((ch.baseline or {}).get("budget", 0))))
    return 0


def pick_challenge(db: Session, world: WorldDB, federation_id: str, key: str) -> SeasonChallengeDB:
    if key not in CHALLENGES:
        raise SeasonError("Challenge not found")
    today = world.current_game_date
    year = year_of(today)
    fed = db.get(GameFederationDB, federation_id)
    if fed is None or fed.world_id != world.id:
        raise SeasonError("Promotion not found")
    if today.endswith("-12-31"):
        raise SeasonError("The season ends today; pick challenges for next year tomorrow")
    mine = db.query(SeasonChallengeDB).filter_by(world_id=world.id, federation_id=federation_id, year=year).all()
    if any(c.key == key for c in mine):
        raise SeasonError("You already took on that challenge this year")
    if len([c for c in mine if c.status != "dropped"]) >= MAX_CHALLENGES:
        raise SeasonError(f"You can take on {MAX_CHALLENGES} challenges a year")
    ch = SeasonChallengeDB(
        world_id=world.id, federation_id=federation_id, year=year, key=key, status="active",
        target=CHALLENGES[key]["target"], baseline={"budget": fed.budget or 0}, picked_date=today,
    )
    db.add(ch)
    db.flush()
    return ch


def drop_challenge(db: Session, world: WorldDB, federation_id: str, challenge_id: str) -> None:
    ch = db.query(SeasonChallengeDB).filter_by(id=challenge_id, world_id=world.id,
                                                federation_id=federation_id).first()
    if ch is None:
        raise SeasonError("Challenge not found")
    if ch.status != "active":
        raise SeasonError("Only an open challenge can be dropped")
    db.delete(ch)
    db.flush()


def check_challenges(db: Session, world: WorldDB, game_date: str,
                     log_event: Optional[Callable] = None) -> List[SeasonChallengeDB]:
    """Update open challenges; met ones become trophies, and on Dec 31 the rest are missed."""
    from game_service import sandbox_service
    if sandbox_service.since(world):
        return []
    finished = []
    feds = {}
    for ch in db.query(SeasonChallengeDB).filter_by(world_id=world.id, status="active").all():
        fed = feds.get(ch.federation_id) or db.get(GameFederationDB, ch.federation_id)
        feds[ch.federation_id] = fed
        if fed is None:
            continue
        upto = min(game_date, f"{ch.year}-12-31")
        ch.progress = _progress(db, ch, fed, upto)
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
    db.flush()
    return finished


# ---------------------------------------------------------------------------
# What a person sees
# ---------------------------------------------------------------------------

def _calendar(db: Session, world: WorldDB, year: int, federation_id: Optional[str]) -> List[Dict]:
    beats = [
        (f"{year}-01-01", "New year: wrestlers age a year and PPV calendars roll over"),
        (f"{year}-03-01", "Hall of Fame shortlist named; voting opens"),
        (f"{year}-04-01", "Hall of Fame induction"),
        (f"{year}-06-01", "King of the Ring"),
        (f"{year}-12-01", "Award nominees named; voting opens"),
        (f"{year}-12-31", "Year-end awards and the season recap"),
    ]
    out = [{"date": d, "label": label, "kind": "season"} for d, label in beats]
    feds = _fed_names(db, world.id)
    for p in db.query(PPVEventDB).filter(
            PPVEventDB.world_id == world.id,
            PPVEventDB.scheduled_date >= f"{year}-01-01", PPVEventDB.scheduled_date <= f"{year}-12-31").all():
        if federation_id and p.federation_id != federation_id and not p.is_crown_jewel:
            continue
        out.append({"date": p.scheduled_date, "label": f"{p.name} ({feds.get(p.federation_id, 'Unknown')})",
                    "kind": "ppv", "yours": p.federation_id == federation_id})
    today = world.current_game_date or ""
    for row in out:
        row["past"] = row["date"] < today
    out.sort(key=lambda r: (r["date"], r["label"]))
    return out


def _votes(db: Session, awards: List[SeasonAwardDB], user_id: Optional[str]) -> Dict[str, str]:
    """award id -> who this user voted for."""
    if not user_id or not awards:
        return {}
    return dict(db.query(SeasonAwardVoteDB.award_id, SeasonAwardVoteDB.nominee_id).filter(
        SeasonAwardVoteDB.award_id.in_([a.id for a in awards]), SeasonAwardVoteDB.user_id == user_id).all())


def _award_view(award: SeasonAwardDB, votes: Dict[str, str]) -> Dict:
    mine = votes.get(award.id)
    shown_tally = award.tally if award.status == "awarded" else None
    return {
        "award_id": award.id, "category": award.category,
        "name": CATEGORY_NAMES.get(award.category, award.category),
        "status": award.status, "voting_open": award.status == "nominated",
        "nominees": [{"id": n["id"], "label": n["label"], "detail": n.get("detail")} for n in award.nominees or []],
        "winner_id": award.winner_id, "winner_label": award.winner_label,
        "tally": shown_tally, "your_vote": mine,
    }


def _recap(db: Session, world: WorldDB, year: int) -> Dict:
    start, end = _bounds(year)
    shows = db.query(ShowDB).filter(ShowDB.world_id == world.id, ShowDB.is_completed,
                                    ShowDB.game_date >= start, ShowDB.game_date <= end).all()
    changes = (db.query(ChampionshipHistoryDB)
               .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
               .filter(ChampionshipDB.world_id == world.id,
                       ChampionshipHistoryDB.reign_start >= start, ChampionshipHistoryDB.reign_start <= end).count())
    hof = db.query(HallOfFameDB).filter(HallOfFameDB.world_id == world.id,
                                        HallOfFameDB.inducted_date >= start, HallOfFameDB.inducted_date <= end).all()
    hof_names = _names(db, [h.wrestler_id for h in hof])
    awards = db.query(SeasonAwardDB).filter_by(world_id=world.id, year=year, status="awarded").all()
    rated = [s.overall_rating for s in shows if s.overall_rating is not None]
    return {
        "year": year,
        "shows": len(shows),
        "average_rating": round(sum(rated) / len(rated), 2) if rated else None,
        "fans": sum(s.attendance or 0 for s in shows),
        "title_changes": changes,
        "hall_of_fame": [hof_names.get(h.wrestler_id, "Unknown") for h in hof],
        "winners": award_lines([a for a in awards if a.category != HALL_OF_FAME]),
    }


def view(db: Session, world: WorldDB, user_id: Optional[str], federation_id: Optional[str],
         year: Optional[int] = None) -> Dict:
    today = world.current_game_date
    current = year_of(today)
    year = year or current
    awards = db.query(SeasonAwardDB).filter_by(world_id=world.id, year=year).all()
    awards.sort(key=lambda a: ORDER.get(a.category, 99))

    challenges = None
    trophies: List[Dict] = []
    if federation_id:
        fed = db.get(GameFederationDB, federation_id)
        mine = db.query(SeasonChallengeDB).filter_by(world_id=world.id, federation_id=federation_id).all()
        this_year = [c for c in mine if c.year == current]
        for c in this_year:
            if c.status == "active" and fed is not None:
                c.progress = _progress(db, c, fed, today)  # fresh on read; the ticker makes it a trophy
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
        roster = set(_roster(db, federation_id))
        for a in db.query(SeasonAwardDB).filter_by(world_id=world.id, status="awarded").all():
            ours = (a.winner_id == federation_id or a.winner_id in roster
                    or (a.category == "show" and db.query(ShowDB).filter_by(
                        id=a.winner_id, federation_id=federation_id).first() is not None))
            if ours:
                trophies.append({"year": a.year, "title": f"{CATEGORY_NAMES.get(a.category)}: {a.winner_label}",
                                 "date": a.awarded_date})

    hof = db.query(HallOfFameDB).filter(HallOfFameDB.world_id == world.id).order_by(
        HallOfFameDB.inducted_date.desc()).all()
    hof_names = _names(db, [h.wrestler_id for h in hof])
    years = sorted({a.year for a in db.query(SeasonAwardDB).filter_by(world_id=world.id, status="awarded").all()},
                   reverse=True)
    votes = _votes(db, awards, user_id)
    return {
        "year": year, "current_year": current, "today": today,
        "calendar": _calendar(db, world, year, federation_id),
        "awards": [_award_view(a, votes) for a in awards],
        "challenges": challenges,
        "trophies": trophies,
        "hall_of_fame": [{"name": hof_names.get(h.wrestler_id, "Unknown"), "date": h.inducted_date,
                          "legacy_score": h.legacy_score} for h in hof],
        "past_years": [_recap(db, world, y) for y in years],
    }


def promoter_federation(db: Session, world_id: str, user_id: str) -> Optional[str]:
    p = db.query(PlayerDB).filter(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id,
                                  PlayerDB.is_active, PlayerDB.player_type == "promoter").first()
    return p.federation_id if p else None
