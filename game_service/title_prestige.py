"""Title prestige: a belt's standing rises and falls with how it is treated.

Prestige (0-100, stored on ChampionshipDB) used to be fixed at creation. Now:

- A good defense raises it, a bad one lowers it. A defense in a PPV main
  event counts a little more, and a popular champion lifts the belt.
- A title change is neutral, but a reign that ends within two weeks is a
  "hot potato" change and costs the belt prestige.
- A belt that sits undefended for 30 days or more, or sits vacant, slowly
  loses prestige (checked weekly).

Prestige then feeds back: title matches for a prestigious belt rate a little
higher, and winning a prestigious belt is worth more popularity.
"""

from __future__ import annotations


from datetime import date
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def days_between(start: str, end: str) -> int:
    return (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days

PRESTIGE_MIN = 10
PRESTIGE_MAX = 100
HOT_POTATO_DAYS = 14
STALE_DAYS = 30


def label(prestige: int | None) -> str:
    """A word for how much a belt is worth, for screens."""
    p = 50 if prestige is None else prestige
    if p >= 85:
        return "legendary"
    if p >= 65:
        return "prestigious"
    if p >= 45:
        return "respected"
    if p >= 25:
        return "fading"
    return "a joke"


def _clamp(value: int) -> int:
    return max(PRESTIGE_MIN, min(PRESTIGE_MAX, value))


def defense_change(rating: float, champion_popularity: int, *, is_ppv: bool, is_main_event: bool) -> int:
    """How much a successful defense moves the belt's prestige."""
    if rating >= 4.0:
        delta = 3
    elif rating >= 3.0:
        delta = 1
    elif rating < 2.5:
        delta = -2
    else:
        delta = 0
    if delta > 0 and is_ppv and is_main_event:
        delta += 1
    if champion_popularity >= 70:
        delta += 1
    return delta


def change_delta(reign_days: int | None, rating: float, new_champion_popularity: int) -> int:
    """How much a title change moves the belt's prestige."""
    if reign_days is not None and reign_days < HOT_POTATO_DAYS:
        return -4
    if rating >= 3.5 and new_champion_popularity >= 60:
        return 2
    return 0


def apply(champ, delta: int) -> int:
    """Move a belt's prestige by delta, inside its limits. Returns the real change."""
    before = champ.prestige if champ.prestige is not None else 50
    champ.prestige = _clamp(before + delta)
    return champ.prestige - before


def rating_bonus(prestige: int | None, base_bonus: float) -> float:
    """A title match's rating bonus, scaled by the belt's prestige (50 = unchanged)."""
    p = 50 if prestige is None else prestige
    return round(base_bonus * (0.5 + p / 100), 3)


def win_popularity(prestige: int | None, base_bonus: int) -> int:
    """Popularity for winning a belt, scaled by its prestige (50 = unchanged)."""
    p = 50 if prestige is None else prestige
    return max(1, round(base_bonus * (0.5 + p / 100)))


async def weekly_drift(db: AsyncSession, world_id: str, game_date: str) -> list[tuple]:
    """Cost belts that sit undefended or vacant a point of prestige. Returns (title, change)."""
    from models.game_models import ChampionshipDB, MatchDB, ShowSegmentDB, ShowDB
    changed = []
    titles = list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.world_id == world_id, ChampionshipDB.is_active.is_(True)))).all())
    for title in titles:
        if title.current_holder_id is None:
            delta = apply(title, -1)
        else:
            last = (await db.execute(select(ShowDB.game_date).join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id).join(MatchDB, MatchDB.id == ShowSegmentDB.match_id).where(MatchDB.championship_id == title.id, MatchDB.is_completed.is_(True)).order_by(ShowDB.game_date.desc()))).first()
            since = last[0] if last else title.current_reign_start
            if not since or days_between(since, game_date) < STALE_DAYS:
                continue
            delta = apply(title, -1)
        if delta:
            changed.append((title, delta))
    return changed
