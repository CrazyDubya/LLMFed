"""Stats, records and wrestler pages.

A wrestler page: record, streaks, title history, best matches, rivals and
on-screen allies. A world's record book: longest reigns, best-rated matches,
longest win streaks and most wins. Both are read-only, drawn from completed
matches and title history, and leave out anything backstage (real-life
relationships, contracts, money).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Collection, Dict, List, NamedTuple, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from core_engine import move_names
from game_service.ticker_query_helpers import get_wrestler_names
from game_service.dates import safe_days_between
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, ShowDB, ShowSegmentDB, StorylineDB, StorylineParticipantDB,
    WrestlerRelationshipDB,
)

BEST_MATCHES = 5
RIVALS = 3
ALLIES = 5
RECORDS = 10
ALLY_KINDS = ("allies", "tag_partners")
NOT_WRESTLING = ("manager", "referee", "enforcer")


class Bout(NamedTuple):
    """The two things a record needs from a match, without its move-by-move log."""
    id: str
    match_rating: Optional[float]


def _result(winner_id: Optional[str], is_winner: Optional[bool]) -> str:
    if is_winner:
        return "win"
    return "draw" if winner_id is None else "loss"


def _matches(db: Session, world_id: str, wrestler_id: Optional[str] = None, *,
             since: Optional[str] = None, among: Optional[Collection[str]] = None) -> List[dict]:
    """Completed matches with their date and show, oldest first, one row per participant.

    Reads only the columns it hands out: a match's log is most of its row, and a world a few years old
    has thousands of matches. ``since`` leaves out matches on or before that date, and any with no date;
    ``among`` leaves out everyone but these wrestlers.
    """
    q = (db.query(MatchParticipantDB.wrestler_id, MatchParticipantDB.role, MatchParticipantDB.is_winner,
                  MatchDB.id, MatchDB.winner_id, MatchDB.match_rating, MatchDB.created_at,
                  ShowDB.game_date, ShowDB.name)
         .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
         .outerjoin(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
         .outerjoin(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
         .filter(MatchDB.world_id == world_id, MatchDB.is_completed.is_(True)))
    if wrestler_id:
        q = q.filter(MatchParticipantDB.wrestler_id == wrestler_id)
    if among is not None:
        q = q.filter(MatchParticipantDB.wrestler_id.in_(among))
    if since is not None:
        q = q.filter(ShowDB.game_date > since)
    rows = [{
        "wrestler_id": wid, "match": Bout(match_id, rating), "result": _result(winner_id, is_winner),
        "date": game_date, "show": show, "order": game_date or "", "created": created,
    } for wid, role, is_winner, match_id, winner_id, rating, created, game_date, show in q
        if role not in NOT_WRESTLING]
    rows.sort(key=lambda r: (r["order"], r["created"] or 0, r["match"].id))
    return rows


def results_by_wrestler(db: Session, world_id: str) -> Dict[str, List[str]]:
    """Every wrestler's results in the world, oldest first."""
    out: Dict[str, List[str]] = defaultdict(list)
    for wid, role, is_winner, drawn in (
            db.query(MatchParticipantDB.wrestler_id, MatchParticipantDB.role, MatchParticipantDB.is_winner,
                     MatchDB.winner_id.is_(None))
            .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
            .outerjoin(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .outerjoin(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchDB.world_id == world_id, MatchDB.is_completed.is_(True))
            .order_by(func.coalesce(ShowDB.game_date, ""), MatchDB.created_at, MatchDB.id)):
        if role not in NOT_WRESTLING:
            out[wid].append("win" if is_winner else "draw" if drawn else "loss")
    return dict(out)


def _streaks(results: List[str]) -> dict:
    """Current streak (win/loss/draw and how long) and the longest win streak."""
    longest = run = 0
    for result in results:
        run = run + 1 if result == "win" else 0
        longest = max(longest, run)
    current = {"kind": None, "count": 0}
    if results:
        last = results[-1]
        count = 0
        for result in reversed(results):
            if result != last:
                break
            count += 1
        current = {"kind": last, "count": count}
    return {"current": current, "longest_win": longest, "active_win": run}


def _opponents(db: Session, match_ids) -> Dict[str, List[str]]:
    by_match: Dict[str, List[str]] = defaultdict(list)
    if not match_ids:
        return by_match
    for match_id, wid, role in (
            db.query(MatchParticipantDB.match_id, MatchParticipantDB.wrestler_id, MatchParticipantDB.role)
            .filter(MatchParticipantDB.match_id.in_(match_ids)).order_by(MatchParticipantDB.id)):
        if role not in NOT_WRESTLING:
            by_match[match_id].append(wid)
    return by_match


def wrestler_page(db: Session, wrestler: GameWrestlerDB, today: Optional[str]) -> Dict:
    rows = _matches(db, wrestler.world_id, wrestler.id)
    results = [r["result"] for r in rows]
    wins, losses, draws = results.count("win"), results.count("loss"), results.count("draw")
    rated = [r["match"].match_rating for r in rows if r["match"].match_rating]
    streaks = _streaks(results)

    match_ids = [r["match"].id for r in rows]
    cast = _opponents(db, match_ids)
    rel_rows = db.query(WrestlerRelationshipDB).filter(
        WrestlerRelationshipDB.world_id == wrestler.world_id,
        (WrestlerRelationshipDB.wrestler1_id == wrestler.id) | (WrestlerRelationshipDB.wrestler2_id == wrestler.id),
    ).all()
    reigns = (db.query(ChampionshipHistoryDB, ChampionshipDB)
              .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
              .filter(ChampionshipHistoryDB.wrestler_id == wrestler.id)
              .order_by(ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc()).all())
    feud_ids = [p.storyline_id for p in db.query(StorylineParticipantDB)
                .filter(StorylineParticipantDB.wrestler_id == wrestler.id).all()]
    feuds = db.query(StorylineDB).filter(StorylineDB.id.in_(feud_ids)).all() if feud_ids else []
    feud_people = defaultdict(list)
    if feud_ids:
        for p in db.query(StorylineParticipantDB).filter(StorylineParticipantDB.storyline_id.in_(feud_ids)).all():
            feud_people[p.storyline_id].append(p.wrestler_id)

    others = {wid for ids in cast.values() for wid in ids}
    others |= {r.wrestler1_id for r in rel_rows} | {r.wrestler2_id for r in rel_rows}
    others |= {wid for ids in feud_people.values() for wid in ids}
    names = get_wrestler_names(db, others | {wrestler.id})

    # Head to head against everyone they've faced.
    h2h: Dict[str, Dict[str, int]] = defaultdict(lambda: {"wins": 0, "losses": 0, "draws": 0})
    for r in rows:
        for wid in cast.get(r["match"].id, []):
            if wid != wrestler.id:
                h2h[wid][{"win": "wins", "loss": "losses", "draw": "draws"}[r["result"]]] += 1

    best = sorted((r for r in rows if r["match"].match_rating), key=lambda r: -r["match"].match_rating)[:BEST_MATCHES]
    best_rows = [{
        "match_id": r["match"].id, "rating": r["match"].match_rating, "result": r["result"],
        "opponents": [names.get(w, "Unknown") for w in cast.get(r["match"].id, []) if w != wrestler.id],
        "show": r["show"], "date": r["date"],
    } for r in best]

    def other(rel):
        return rel.wrestler2_id if rel.wrestler1_id == wrestler.id else rel.wrestler1_id

    rivals = sorted((r for r in rel_rows if (r.rivalry_heat or 0) > 0),
                    key=lambda r: (-(r.rivalry_heat or 0), names.get(other(r), "")))[:RIVALS]
    rival_rows = [{
        "wrestler_id": other(r), "wrestler": names.get(other(r), "Unknown"), "rivalry_heat": r.rivalry_heat,
        "matches": r.matches_together or 0, "chemistry": round(r.chemistry_score or 0.0, 2),
        "record": dict(h2h.get(other(r), {"wins": 0, "losses": 0, "draws": 0})),
    } for r in rivals]
    allies = [{
        "wrestler_id": other(r), "wrestler": names.get(other(r), "Unknown"), "kind": r.kayfabe_alignment,
        "matches": r.matches_together or 0,
    } for r in rel_rows if r.kayfabe_alignment in ALLY_KINDS][:ALLIES]

    title_rows = [{
        "championship_id": title.id, "title": title.name, "reign_start": reign.reign_start,
        "reign_end": reign.reign_end, "days": safe_days_between(reign.reign_start, reign.reign_end or today),
        "defenses": reign.defenses or 0, "current": reign.reign_end is None,
    } for reign, title in reigns]

    feud_rows = [{
        "storyline_id": s.id, "name": s.name, "status": s.status, "heat": s.heat,
        "against": [names.get(w, "Unknown") for w in feud_people[s.id] if w != wrestler.id],
    } for s in sorted(feuds, key=lambda s: (s.status in ("resolved", "abandoned"), -(s.heat or 0)))]

    from game_service import adopted_town_service, intent_service, market_value_service, promo_craft_service, second_career_service
    fed_id = intent_service.active_federation_id(db, wrestler.world_id, wrestler.id)
    fed = db.get(GameFederationDB, fed_id) if fed_id else None
    total = len(results)
    return {
        "wrestler_id": wrestler.id, "world_id": wrestler.world_id, "name": wrestler.name,
        "alignment": wrestler.alignment, "popularity": wrestler.popularity, "hometown": wrestler.hometown,
        "adopted_home": adopted_town_service.home_for(db, wrestler),
        "second_career": second_career_service.of(db, wrestler),
        "height_cm": wrestler.height_cm, "weight_kg": wrestler.weight_kg, "portrait": wrestler.portrait,
        "federation": fed.name if fed else None, "federation_id": fed.id if fed else None,
        "is_injured": bool(wrestler.is_injured),
        "finisher": move_names.finisher_name(wrestler.finisher_name, wrestler.name, wrestler.finisher_type),
        "signatures": [s[0] for s in (wrestler.signature_moves or []) if isinstance(s, (list, tuple)) and s],
        "is_hall_of_famer": bool(wrestler.is_hall_of_famer),
        "promo_craft": promo_craft_service.progress(wrestler.stats),
        "market_value": market_value_service.for_wrestler(db, wrestler, rated),
        "record": {
            "matches": total, "wins": wins, "losses": losses, "draws": draws,
            "win_rate": round(wins / total, 3) if total else 0.0,
            "avg_rating": round(sum(rated) / len(rated), 2) if rated else None,
            "current_streak": streaks["current"], "longest_win_streak": streaks["longest_win"],
        },
        "titles": title_rows,
        "best_matches": best_rows,
        "rivals": rival_rows,
        "allies": allies,
        "storylines": feud_rows,
    }


def record_book(db: Session, world_id: str, today: Optional[str]) -> Dict:
    rows = _matches(db, world_id)
    by_wrestler: Dict[str, List[str]] = defaultdict(list)
    for r in rows:
        by_wrestler[r["wrestler_id"]].append(r["result"])

    reigns = (db.query(ChampionshipHistoryDB, ChampionshipDB)
              .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
              .filter(ChampionshipDB.world_id == world_id).all())
    reign_rows = [(reign, title, safe_days_between(reign.reign_start, reign.reign_end or today))
                  for reign, title in reigns]
    reign_rows = sorted((r for r in reign_rows if r[2] is not None), key=lambda r: -r[2])[:RECORDS]

    matches = {}
    for r in rows:
        if r["match"].match_rating:
            matches.setdefault(r["match"].id, r)
    best = sorted(matches.values(), key=lambda r: -r["match"].match_rating)[:RECORDS]
    cast = _opponents(db, [r["match"].id for r in best])

    streaks = {wid: _streaks(results) for wid, results in by_wrestler.items()}
    top_streaks = sorted((wid for wid in streaks if streaks[wid]["longest_win"] > 0),
                         key=lambda wid: -streaks[wid]["longest_win"])[:RECORDS]
    wins = {wid: results.count("win") for wid, results in by_wrestler.items()}
    top_wins = sorted((wid for wid in wins if wins[wid] > 0), key=lambda wid: -wins[wid])[:RECORDS]

    names = get_wrestler_names(db, set(top_streaks) | set(top_wins) | {r.wrestler_id for r, _, _ in reign_rows}
                               | {wid for ids in cast.values() for wid in ids})
    return {
        "world_id": world_id,
        "longest_reigns": [{
            "wrestler_id": reign.wrestler_id, "wrestler": names.get(reign.wrestler_id, "Unknown"),
            "championship_id": title.id, "title": title.name, "days": days,
            "defenses": reign.defenses or 0, "current": reign.reign_end is None,
        } for reign, title, days in reign_rows],
        "best_matches": [{
            "match_id": r["match"].id, "rating": r["match"].match_rating,
            "wrestlers": [{"id": w, "name": names.get(w, "Unknown")} for w in cast.get(r["match"].id, [])],
            "show": r["show"], "date": r["date"],
        } for r in best],
        "win_streaks": [{
            "wrestler_id": wid, "wrestler": names.get(wid, "Unknown"),
            "streak": streaks[wid]["longest_win"],
            "active": streaks[wid]["active_win"] == streaks[wid]["longest_win"],
        } for wid in top_streaks],
        "most_wins": [{
            "wrestler_id": wid, "wrestler": names.get(wid, "Unknown"), "wins": wins[wid],
            "matches": len(by_wrestler[wid]),
        } for wid in top_wins],
    }
