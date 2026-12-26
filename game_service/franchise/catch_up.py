"""What happened while the owners were away: one chapter for each season that went by.

A chapter has a public part anyone in the world may read (awards, champions,
how the promotions ranked) and a private part for each player's franchise (its
money, its people, and the decisions that shaped its year). The private parts
never leave :func:`game_service.franchise.skips.view`, which gives each player
only their own.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.orm import Session

from game_service.franchise import guidance as guidance_service
from game_service.franchise import plans
from models.franchise_models import FranchiseDecisionDB
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, SeasonAwardDB, ShowDB,
    StorylineDB, WorldDB,
)

TOP_DECISIONS = 10
A_KIND = 2  # no more than this many of one kind, so a chapter isn't ten signings


def _shaping(rows: List[FranchiseDecisionDB]) -> List[FranchiseDecisionDB]:
    """The calls that shaped the year: the biggest, a spread of kinds, in the order they were made."""
    picked, kinds = [], {}
    for row in rows:
        if kinds.get(row.kind, 0) < A_KIND and len(picked) < TOP_DECISIONS:
            picked.append(row)
            kinds[row.kind] = kinds.get(row.kind, 0) + 1
    return sorted(picked, key=lambda r: (r.tick, r.seq))


def _shows(db: Session, federation_id: str, start: str, end: str) -> List[ShowDB]:
    return db.query(ShowDB).filter(
        ShowDB.federation_id == federation_id, ShowDB.is_completed.is_(True), ShowDB.game_date >= start,
        ShowDB.game_date <= end, ShowDB.show_type != "house_show").all()


def _average(shows: List[ShowDB]) -> Any:
    rated = [s.overall_rating for s in shows if s.overall_rating is not None]
    return round(sum(rated) / len(rated), 2) if rated else None


def seats(db: Session, world_id: str) -> List[PlayerDB]:
    """The players who run a promotion here."""
    return db.query(PlayerDB).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.federation_id.isnot(None),
    ).order_by(PlayerDB.created_at, PlayerDB.id).all()


def standing(db: Session, fed: GameFederationDB) -> Dict[str, Any]:
    roster = {w: n for w, n in db.query(GameWrestlerDB.id, GameWrestlerDB.name).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active")}
    return {"budget": round(fed.budget or 0), "prestige": fed.prestige or 0, "roster": dict(sorted(roster.items()))}


def public_part(db: Session, world: WorldDB, start: str, end: str) -> Dict[str, Any]:
    from game_service.season_service import award_lines
    awards = db.query(SeasonAwardDB).filter_by(world_id=world.id, year=int(start[:4]), status="awarded").all()
    table = []
    for fed in db.query(GameFederationDB).filter(
            GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True)).order_by(GameFederationDB.id):
        shows = _shows(db, fed.id, start, end)
        table.append({"federation_id": fed.id, "name": fed.name, "prestige": fed.prestige or 0, "shows": len(shows),
                      "average_rating": _average(shows)})
    table.sort(key=lambda r: (-r["prestige"], -(r["average_rating"] or 0), r["name"]))
    champions = [{"title": title, "holder": holder} for title, holder in db.query(
        ChampionshipDB.name, GameWrestlerDB.name).outerjoin(
        GameWrestlerDB, GameWrestlerDB.id == ChampionshipDB.current_holder_id).filter(
        ChampionshipDB.world_id == world.id, ChampionshipDB.is_active.is_(True)).order_by(
        ChampionshipDB.name, ChampionshipDB.id)]
    return {"awards": award_lines(awards), "promotions": table, "champions": champions}


def _titles_won(db: Session, federation_id: str, start: str, end: str) -> List[str]:
    rows = db.query(ChampionshipHistoryDB.reign_start, GameWrestlerDB.name, ChampionshipDB.name).join(
        ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id).join(
        GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id).filter(
        ChampionshipDB.federation_id == federation_id, ChampionshipHistoryDB.reign_start >= start,
        ChampionshipHistoryDB.reign_start <= end).order_by(
        ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id).all()
    return [f"{name} won the {title} on {day}." for day, name, title in rows]


def private_part(db: Session, fed: GameFederationDB, before: Dict[str, Any], start: str, end: str) -> Dict[str, Any]:
    now = standing(db, fed)
    shows = _shows(db, fed.id, start, end)
    old, new = before.get("roster") or {}, now["roster"]
    decisions = db.query(FranchiseDecisionDB).filter(
        FranchiseDecisionDB.federation_id == fed.id, FranchiseDecisionDB.game_date >= start,
        FranchiseDecisionDB.game_date <= end, FranchiseDecisionDB.status.in_(("done", "left")),
        FranchiseDecisionDB.weight >= 2,
    ).order_by(FranchiseDecisionDB.weight.desc(), FranchiseDecisionDB.tick, FranchiseDecisionDB.seq).all()
    feud = db.query(StorylineDB).filter(
        StorylineDB.federation_id == fed.id, StorylineDB.start_date >= start, StorylineDB.start_date <= end,
    ).order_by(StorylineDB.heat.desc(), StorylineDB.id).first()
    best = max(shows, key=lambda s: (s.overall_rating or 0, s.game_date), default=None)
    row = guidance_service.row(db, fed.id)
    plan = plans.current(row.memory if row else None, int(start[:4]))
    return {
        "budget": [before.get("budget", 0), now["budget"]], "prestige": [before.get("prestige", 0), now["prestige"]],
        "plan": plans.PLANS[plan]["label"] if plan else None,
        "shows": len(shows), "average_rating": _average(shows),
        "best_show": {"name": best.name, "date": best.game_date, "rating": best.overall_rating} if best else None,
        "biggest_feud": feud.name if feud is not None else None,
        "titles": _titles_won(db, fed.id, start, end),
        "joined": [n for i, n in new.items() if i not in old], "left": [n for i, n in old.items() if i not in new],
        # Copied here because old routine decisions are dropped in time.
        "decisions": [{"date": d.game_date, "headline": d.headline, "reason": d.reason, "outcome": d.outcome,
                       "source": d.source} for d in _shaping(decisions)],
        "decisions_made": len(decisions),
    }


def chapter(db: Session, world: WorldDB, before: Dict[str, Dict[str, Any]], start: str, end: str) -> Dict[str, Any]:
    """The season from ``start`` to ``end``. ``before`` is where each franchise stood when it began."""
    feds = [db.get(GameFederationDB, p.federation_id) for p in seats(db, world.id)]
    return {
        "year": int(start[:4]), "start": start, "end": end, "public": public_part(db, world, start, end),
        "private": {f.id: private_part(db, f, before.get(f.id) or {}, start, end) for f in feds if f is not None},
    }
