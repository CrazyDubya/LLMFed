"""Monthly world summary: what happened last month, for anyone watching the world.

Built only from what the world already shows in public: show ratings and
results, match ratings, title changes and who signed where. Nothing private
goes in: no money, budgets, offers, salaries, planned finishes or AI notes.

On the first of each month a news item sums up the month before; the same
summary can be read for any past month.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB, WorldNewsDB,
)

TOP_SHOWS = 3
RENEWAL_GAP_DAYS = 7
NEWS_CATEGORY = "monthly"


class SummaryError(ValueError):
    pass


def _bounds(month: str) -> tuple:
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise SummaryError("Month is YYYY-MM.")
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first.isoformat(), (nxt - timedelta(days=1)).isoformat()


def previous_month(day: str) -> str:
    return (date.fromisoformat(day[:10]).replace(day=1) - timedelta(days=1)).isoformat()[:7]


def summary(db: Session, world: WorldDB, month: str) -> Dict:
    start, end = _bounds(month)
    feds = {f.id: f.name for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id)}
    shows = (db.query(ShowDB)
             .filter(ShowDB.world_id == world.id, ShowDB.is_completed.is_(True), ShowDB.is_canceled.is_(False),
                     ShowDB.game_date >= start, ShowDB.game_date <= end)
             .order_by(ShowDB.game_date, ShowDB.name).all())
    rated = sorted((s for s in shows if s.overall_rating is not None),
                   key=lambda s: (-s.overall_rating, s.game_date, s.name))
    top_shows = [{"show_id": s.id, "name": s.name, "federation": feds.get(s.federation_id), "date": s.game_date,
                  "rating": round(s.overall_rating, 1), "show_type": s.show_type} for s in rated[:TOP_SHOWS]]

    best_match = None
    row = (db.query(MatchDB, ShowDB)
           .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
           .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
           .filter(MatchDB.world_id == world.id, MatchDB.is_completed.is_(True), MatchDB.match_rating.isnot(None),
                   ShowDB.game_date >= start, ShowDB.game_date <= end)
           .order_by(MatchDB.match_rating.desc(), ShowDB.game_date, MatchDB.created_at).first())
    if row is not None:
        match, show = row
        names = [n for (n,) in db.query(GameWrestlerDB.name)
                 .join(MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id)
                 .filter(MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")
                 .order_by(MatchParticipantDB.team, GameWrestlerDB.name)]
        best_match = {"match_id": match.id, "rating": round(match.match_rating, 2), "wrestlers": names,
                      "show": show.name, "date": show.game_date}

    changes = (db.query(ChampionshipHistoryDB, ChampionshipDB, GameWrestlerDB)
               .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
               .join(GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id)
               .filter(ChampionshipDB.world_id == world.id,
                       ChampionshipHistoryDB.reign_start >= start, ChampionshipHistoryDB.reign_start <= end)
               .order_by(ChampionshipHistoryDB.reign_start, ChampionshipDB.name).all())
    title_changes = [{"title": c.name, "championship_id": c.id, "new_champion": w.name, "wrestler_id": w.id,
                      "date": h.reign_start, "federation": feds.get(c.federation_id)} for h, c, w in changes]

    signings = []
    contracts = (db.query(ContractDB, GameWrestlerDB)
                 .join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                 .filter(ContractDB.world_id == world.id, ContractDB.start_date >= start,
                         ContractDB.start_date <= end, ContractDB.loan_deal_id.is_(None))
                 .order_by(ContractDB.start_date, GameWrestlerDB.name).all())
    earlier: Dict[tuple, List[tuple]] = {}
    for wid, fed_id, began, ended in db.query(
        ContractDB.wrestler_id, ContractDB.federation_id, ContractDB.start_date, ContractDB.end_date,
    ).filter(ContractDB.wrestler_id.in_({w.id for _, w in contracts})):
        earlier.setdefault((wid, fed_id), []).append((began, ended))
    for contract, wrestler in contracts:
        cutoff = (date.fromisoformat(contract.start_date[:10]) - timedelta(days=RENEWAL_GAP_DAYS)).isoformat()
        renewed = any(began and ended and began < contract.start_date and ended >= cutoff
                      for began, ended in earlier[(wrestler.id, contract.federation_id)])
        if not renewed:
            signings.append({"wrestler": wrestler.name, "wrestler_id": wrestler.id,
                             "federation": feds.get(contract.federation_id), "date": contract.start_date})
    from game_service import feud_of_month_service
    return {"world_id": world.id, "month": month, "shows": len(shows), "top_shows": top_shows,
            "best_match": best_match, "title_changes": title_changes, "signings": signings,
            "feud_of_the_month": feud_of_month_service.named(world, month)}


def headline(month: str) -> str:
    return f"THE MONTH IN WRESTLING: {date.fromisoformat(f'{month}-01').strftime('%B %Y')}"


def text(s: Dict) -> str:
    parts: List[str] = [f"{s['shows']} show(s) ran."]
    if s["top_shows"]:
        best = s["top_shows"][0]
        parts.append(f"Show of the month: {best['federation']}'s {best['name']} ({best['rating']:.1f} stars).")
    if s["best_match"]:
        m = s["best_match"]
        parts.append(f"Match of the month: {' vs '.join(m['wrestlers'])} at {m['show']} ({m['rating']:.2f} stars).")
    if s.get("feud_of_the_month"):
        f = s["feud_of_the_month"]
        parts.append(f"Feud of the month: {f['name']} ({' and '.join(f['wrestlers'])}).")
    if s["title_changes"]:
        parts.append("New champions: " + "; ".join(f"{c['new_champion']} ({c['title']})"
                                                   for c in s["title_changes"]) + ".")
    if s["signings"]:
        parts.append("Signings: " + "; ".join(f"{x['wrestler']} to {x['federation']}" for x in s["signings"][:10])
                     + (f", and {len(s['signings']) - 10} more." if len(s["signings"]) > 10 else "."))
    return " ".join(parts)


def tick(db: Session, world: WorldDB, game_date: str) -> Optional[WorldNewsDB]:
    """On the first of the month, post last month's summary once."""
    if not game_date.endswith("-01"):
        return None
    month = previous_month(game_date)
    head = headline(month)
    if db.query(WorldNewsDB.id).filter(WorldNewsDB.world_id == world.id, WorldNewsDB.category == NEWS_CATEGORY,
                                       WorldNewsDB.headline == head).first():
        return None
    s = summary(db, world, month)
    if not s["shows"] and not s["signings"] and not s["title_changes"]:
        return None
    news = WorldNewsDB(world_id=world.id, headline=head, body=text(s), category=NEWS_CATEGORY,
                       game_date=game_date, is_kayfabe=False, source="Monthly Review", related_entities=[])
    db.add(news)
    db.flush()
    return news
