"""What a free agent wants a week.

The price goes by popularity, at the rate starter rosters are paid, so somebody
at 50 costs $2,000 and nobody signs for less than the lowest wage in the game.
It's the same for a click on the Free Agents screen, a remote agent and the
autopilot. A promoter may offer more, which decides it when two of them want
the same person.
"""

from __future__ import annotations

from typing import Optional

from game_service.salary_calculator import MIN_SALARY
from game_service.seat_roster_service import SALARY_PER_POINT
from models.game_models import GameWrestlerDB


def of(wrestler: GameWrestlerDB) -> float:
    popularity = 50 if wrestler.popularity is None else wrestler.popularity
    return max(float(MIN_SALARY), float(popularity) * SALARY_PER_POINT)


def refusal(wrestler: GameWrestlerDB, salary: float) -> Optional[str]:
    """Why this free agent won't sign for ``salary`` a week, or None if they will."""
    if not wrestler.is_active:
        return f"{wrestler.name} isn't wrestling, so they can't be signed"
    price = of(wrestler)
    if salary < price:
        return f"{wrestler.name} wants at least ${price:,.0f} a week"
    return None
