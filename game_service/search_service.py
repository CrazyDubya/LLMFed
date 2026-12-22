"""World search: find a wrestler, promotion, title, show, feud or stable by name.

Search covers what anyone watching the world could already see: names of
wrestlers (active and retired), promotions, titles, shows, storylines and
stables. Real names, contracts and money are not searched. Matching is
case-insensitive on part of the name; names that start with the words typed
come first, then shorter names. Each kind returns at most eight results,
each with where to open it in the app when it has a page.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import (
    ChampionshipDB, GameFederationDB, GameWrestlerDB, ShowDB, StableDB, StorylineDB,
)

MIN_LENGTH = 2
MAX_LENGTH = 60
PER_KIND = 8
KINDS = ("wrestler", "promotion", "title", "show", "storyline", "stable")


class SearchError(ValueError):
    """A query too long to search."""


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like(column, q: str):
    return func.lower(column).like(f"%{_escape(q.lower())}%", escape="\\")


def _rank(name: str, q: str):
    low = (name or "").lower()
    return (0 if low.startswith(q) else 1 if f" {q}" in low else 2, len(low), low)


async def search(db: AsyncSession, world_id: str, query: str) -> Dict:
    q = " ".join((query or "").split())
    if len(q) < MIN_LENGTH:
        return {"world_id": world_id, "query": q, "results": [], "kinds": list(KINDS),
                "hint": f"Type at least {MIN_LENGTH} letters."}
    if len(q) > MAX_LENGTH:
        raise SearchError(f"Keep it under {MAX_LENGTH} letters.")
    ql = q.lower()
    feds = {f.id: f for f in (await db.scalars(
        select(GameFederationDB).where(GameFederationDB.world_id == world_id)
    )).all()}
    out: List[Dict] = []

    def take(rows, build) -> None:
        picked = sorted(rows, key=lambda r: _rank(r.name, ql))[:PER_KIND]
        out.extend(build(r) for r in picked)

    take(
        list((await db.scalars(
            select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id, _like(GameWrestlerDB.name, q))
        )).all()),
        lambda w: {"kind": "wrestler", "id": w.id, "label": w.name,
                   "detail": "retired" if w.is_active is False else (w.hometown or None),
                   "path": f"/wrestlers/{w.id}"},
    )
    take(
        [f for f in feds.values() if ql in (f.name or "").lower() or ql in (f.short_name or "").lower()],
        lambda f: {"kind": "promotion", "id": f.id, "label": f.name, "detail": f.short_name, "path": None},
    )
    take(
        list((await db.scalars(
            select(ChampionshipDB).where(ChampionshipDB.world_id == world_id, _like(ChampionshipDB.name, q))
        )).all()),
        lambda t: {"kind": "title", "id": t.id, "label": t.name,
                   "detail": getattr(feds.get(t.federation_id), "name", None), "path": f"/titles/{t.id}"},
    )
    take(
        list((await db.scalars(
            select(ShowDB).where(ShowDB.world_id == world_id, _like(ShowDB.name, q))
        )).all()),
        lambda s: {"kind": "show", "id": s.id, "label": s.name,
                   "detail": f"{s.game_date}{'' if s.is_completed else ', upcoming'}",
                   "path": f"/show/{s.id}/page"},
    )
    take(
        list((await db.scalars(
            select(StorylineDB).where(StorylineDB.world_id == world_id, _like(StorylineDB.name, q))
        )).all()),
        lambda st: {"kind": "storyline", "id": st.id, "label": st.name, "detail": st.status,
                    "path": f"/feuds/{st.id}"},
    )
    take(
        list((await db.scalars(
            select(StableDB).where(
                StableDB.world_id == world_id,
                _like(StableDB.name, q) | _like(StableDB.short_name, q),
            )
        )).all()),
        lambda st: {"kind": "stable", "id": st.id, "label": st.name,
                    "detail": getattr(feds.get(st.federation_id), "name", None), "path": None},
    )
    return {"world_id": world_id, "query": q, "results": out, "kinds": list(KINDS), "hint": None}
