"""Pages to share: one show (with its poster), and one title's history.

Everything here is read-only and drawn from the world as it stands. A show
that hasn't run shows its card and poster, never its planned finishes.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service.dates import safe_days_between
from game_service import show_storytelling
from game_service.live_show_service import _segment_title, competitors_by_match
from game_service.ticker_query_helpers import get_wrestler_names
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB,
)

UNDERCARD_ON_POSTER = 5
CLASSIC = 4.75       # stars that earn a match its own card
DEBUTS = 3           # at most this many debut cards a night


def _status(show: ShowDB) -> str:
    if show.is_canceled:
        return "canceled"
    if show.is_completed:
        return "completed"
    return "upcoming"


def _moments(db: Session, show: ShowDB, rows: List[Dict], title_changes: List[Dict], people: Dict[str, str]) -> List[Dict]:
    """What a finished show leaves worth keeping: new champions, classics and first nights."""
    out = [{"key": f"title-{t['championship_id']}", "kind": "title", "badge": "New champion",
            "headline": t["new_champion"], "line": t["championship"], "stars": None} for t in title_changes]
    for r in sorted((r for r in rows if r["type"] == "match" and (r.get("rating") or 0) >= CLASSIC),
                    key=lambda r: (-r["rating"], r["position"])):
        out.append({"key": f"classic-{r['segment_id']}", "kind": "classic",
                    "badge": "Five-star match" if r["rating"] >= 5 else "Match of the night",
                    "headline": " vs ".join(r["names"][:2]) if len(r["names"]) <= 2 else r["title"],
                    "line": f"{' & '.join(r['winners'])} won" if r.get("winners") else "Nobody blinked",
                    "stars": r["rating"]})
    before = {w for (w,) in db.query(MatchParticipantDB.wrestler_id).distinct()
              .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id)
              .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
              .filter(ShowDB.federation_id == show.federation_id, ShowDB.is_completed.is_(True),
                      ShowDB.game_date < show.game_date)}
    if before:  # on a promotion's first night everybody is new
        new = db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(set(people) - before)).order_by(
            GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).limit(DEBUTS)
        out += [{"key": f"debut-{w.id}", "kind": "debut", "badge": "Debut", "headline": w.name,
                 "line": f"From {w.hometown}" if w.hometown else "First night in the building", "stars": None} for w in new]
    return out


def show_page(db: Session, show: ShowDB) -> Dict:
    fed = db.get(GameFederationDB, show.federation_id)
    status = _status(show)
    played = status == "completed"
    segments = (db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id)
                .order_by(ShowSegmentDB.position, ShowSegmentDB.id).all())
    matches = {m.id: m for m in db.query(MatchDB).filter(
        MatchDB.id.in_([s.match_id for s in segments if s.match_id])).all()} if segments else {}
    parts = competitors_by_match(db, matches)
    people = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_({p.wrestler_id for ps in parts.values() for p in ps}))} if parts else {}
    names = {wid: w.name for wid, w in people.items()}
    titles = {c.id: c.name for c in db.query(ChampionshipDB).filter(
        ChampionshipDB.id.in_([m.championship_id for m in matches.values() if m.championship_id])).all()} \
        if matches else {}

    fan_mix = show_storytelling.fan_mix_for(db, show) if played else None
    rows: List[Dict] = []
    for seg in segments:
        m = matches.get(seg.match_id) if seg.match_id else None
        row = {
            "segment_id": seg.id, "position": seg.position, "type": seg.segment_type,
            "title": _segment_title(db, seg, names),
            "championship_id": m.championship_id if m and m.is_title_match else None,
            "championship": titles.get(m.championship_id) if m and m.is_title_match else None,
            "names": [names.get(p.wrestler_id, "Unknown") for p in parts.get(m.id, [])] if m else [],
            "faces": [people[p.wrestler_id].portrait for p in parts.get(m.id, []) if p.wrestler_id in people] if m else [],
        }
        winner_name = None
        stakes = (m.notes or {}).get("stakes") if m is not None and isinstance(m.notes, dict) else None
        if isinstance(stakes, dict):
            row["stakes"] = stakes.get("label")
        if played:
            row["rating"] = (m.match_rating if m else seg.rating)
            if m:
                winner_parts = [p for p in parts.get(m.id, []) if p.is_winner]
                winners = [names.get(p.wrestler_id, "Unknown") for p in winner_parts]
                row["winners"] = winners
                row["winner_ids"] = [p.wrestler_id for p in winner_parts]
                row["finish"] = m.finish_description
                winner_name = names.get(m.winner_id) if m.winner_id else (winners[0] if winners else None)
                if isinstance(stakes, dict) and stakes.get("result"):
                    row["stakes_result"] = stakes["result"]
                controversy = (m.notes or {}).get("controversy") if isinstance(m.notes, dict) else None
                if isinstance(controversy, dict) and controversy.get("text"):
                    row["controversy"] = controversy["text"]
        row.update(show_storytelling.segment_storytelling(
            seg, m, completed=played, winner_name=winner_name, fan_mix=fan_mix,
        ))
        rows.append(row)

    match_rows = [r for r in rows if r["type"] == "match"]
    main = match_rows[-1] if match_rows else None
    title_changes: List[Dict] = []
    star = None
    if played:
        reigns = (db.query(ChampionshipHistoryDB, ChampionshipDB)
                  .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
                  .filter(ChampionshipDB.federation_id == show.federation_id,
                          ChampionshipHistoryDB.reign_start == show.game_date).all())
        champ_names = get_wrestler_names(db, [r.wrestler_id for r, _c in reigns])
        for reign, champ in reigns:
            title_changes.append({
                "championship_id": champ.id,
                "championship": champ.name,
                "new_champion": champ_names.get(reign.wrestler_id, "Unknown"),
                "new_champion_id": reign.wrestler_id,
            })
        rated = [r for r in match_rows if r.get("rating") is not None and r.get("winners")]
        if rated:
            best = max(rated, key=lambda r: (r["rating"], -r["position"]))
            star = {
                "names": best["winners"],
                "wrestler_ids": best["winner_ids"],
                "match": best["title"],
                "rating": best["rating"],
            }

    story = show_storytelling.show_storytelling(db, show)
    return {
        "show_id": show.id, "world_id": show.world_id, "name": show.name,
        "federation": (fed.name if fed else None), "federation_short": (fed.short_name if fed else None),
        "game_date": show.game_date, "venue": show.venue, "capacity": show.capacity,
        "show_type": show.show_type, "status": status,
        "overall_rating": show.overall_rating if played else None,
        "attendance": show.attendance if played else None,
        "segments": rows, "title_changes": title_changes, "star_of_the_night": star,
        "moments": _moments(db, show, rows, title_changes, names) if played else [],
        "poster": {
            "headline": show.name,
            "federation": (fed.short_name or fed.name) if fed else None,
            "date": show.game_date, "venue": show.venue,
            "main_event": main["names"] if main else [],
            "main_event_faces": main["faces"] if main else [],
            "main_event_title": main["championship"] if main else None,
            "undercard": [r["title"] for r in match_rows[:-1]][:UNDERCARD_ON_POSTER],
            "result": (" & ".join(main["winners"]) + " won") if played and main and main.get("winners") else None,
        },
        **story,
    }


def title_page(db: Session, championship: ChampionshipDB, today: Optional[str]) -> Dict:
    fed = db.get(GameFederationDB, championship.federation_id)
    reigns = (db.query(ChampionshipHistoryDB).filter(ChampionshipHistoryDB.championship_id == championship.id)
              .order_by(ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc()).all())
    names = get_wrestler_names(db, [r.wrestler_id for r in reigns] + [championship.current_holder_id])
    rows = []
    counts: Dict[str, int] = {}
    for r in reigns:
        counts[r.wrestler_id] = counts.get(r.wrestler_id, 0) + 1
        rows.append({
            "wrestler_id": r.wrestler_id, "wrestler": names.get(r.wrestler_id, "Unknown"),
            "reign_start": r.reign_start, "reign_end": r.reign_end,
            "days": safe_days_between(r.reign_start, r.reign_end or today), "current": r.reign_end is None,
            "defenses": r.defenses or 0, "how_won": r.how_won,
        })
    longest = max((r for r in rows if r["days"] is not None), key=lambda r: r["days"], default=None)
    most = max(counts.items(), key=lambda kv: (kv[1], names.get(kv[0], "")), default=None)
    return {
        "championship_id": championship.id, "world_id": championship.world_id, "name": championship.name,
        "federation": fed.name if fed else None, "prestige": championship.prestige,
        "is_active": bool(championship.is_active),
        "current_holder": names.get(championship.current_holder_id) if championship.current_holder_id else None,
        "reigns": rows,
        "longest_reign": {"wrestler": longest["wrestler"], "days": longest["days"]} if longest else None,
        "most_reigns": {"wrestler": names.get(most[0], "Unknown"), "count": most[1]} if most and most[1] > 1 else None,
    }
