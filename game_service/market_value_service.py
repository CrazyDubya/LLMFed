"""Market value index: one 0-100 number for what a wrestler is worth to buyers right now.

Four things go in, each pulling one way only:

* popularity (45%): more fans, more value;
* recent stars (30%): the average rating of their last 10 rated matches;
* age (15%): full marks from four years before their peak age up to the peak,
  less for the very green, and falling every year past the peak;
* demand (10%): rival promotions with a pending offer for them, up to three.

Same inputs, same number; raising popularity, stars or demand never lowers it,
and getting older past the peak never raises it.
"""
from __future__ import annotations

from typing import Dict, Iterable, Optional

from sqlalchemy.orm import Session

from models.game_models import (
    GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, TalentOfferDB,
)

WEIGHTS = {"popularity": 0.45, "stars": 0.30, "age": 0.15, "demand": 0.10}
RECENT_MATCHES = 10
NO_STARS = 2.5            # Untested in the ring: an average guess
PAST_PEAK_PER_YEAR = 6
GREEN_PER_YEAR = 3
PRIME_YEARS = 4
DEMAND_CAP = 3
BANDS = ((75, "Top draw"), (50, "Hot property"), (25, "Midcard money"), (0, "Bargain bin"))


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def age_score(age: Optional[int], peak_age: Optional[int]) -> float:
    age = int(age if age is not None else 25)
    peak = int(peak_age if peak_age is not None else 28)
    past = max(0, age - peak)
    green = max(0, (peak - PRIME_YEARS) - age)
    return _clamp(100.0 - PAST_PEAK_PER_YEAR * past - GREEN_PER_YEAR * green)


def index(popularity: Optional[float], avg_stars: Optional[float], age: Optional[int],
          peak_age: Optional[int], bidders: int) -> Dict:
    """The index and its parts, each part on 0-100."""
    parts = {
        "popularity": _clamp(float(popularity if popularity is not None else 50)),
        "stars": _clamp(float(avg_stars if avg_stars is not None else NO_STARS) / 5.0 * 100.0),
        "age": age_score(age, peak_age),
        "demand": _clamp(min(DEMAND_CAP, max(0, int(bidders))) / DEMAND_CAP * 100.0),
    }
    value = int(round(sum(parts[k] * w for k, w in WEIGHTS.items())))
    band = next(label for floor, label in BANDS if value >= floor)
    return {"index": value, "band": band, "parts": {k: round(v, 1) for k, v in parts.items()}}


def bidders(db: Session, wrestler_id: str) -> int:
    """Promotions with a pending offer for the wrestler."""
    rows = (db.query(TalentOfferDB.federation_id)
            .filter(TalentOfferDB.wrestler_id == wrestler_id, TalentOfferDB.status == "pending")
            .distinct().all())
    return len(rows)


def recent_stars(db: Session, wrestler_id: str) -> Optional[float]:
    rows = (db.query(MatchDB.match_rating)
            .join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id)
            .outerjoin(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .outerjoin(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchParticipantDB.wrestler_id == wrestler_id, MatchDB.is_completed.is_(True),
                    MatchDB.match_rating.isnot(None))
            .order_by(ShowDB.game_date.desc(), ShowSegmentDB.position.desc(), MatchDB.created_at.desc())
            .limit(RECENT_MATCHES).all())
    ratings = [r[0] for r in rows]
    return round(sum(ratings) / len(ratings), 2) if ratings else None


def for_wrestler(db: Session, wrestler: GameWrestlerDB, ratings: Optional[Iterable[float]] = None) -> Dict:
    """The index for one wrestler; pass their recent ratings if already read."""
    if ratings is not None:
        recent = list(ratings)[-RECENT_MATCHES:]
        avg = round(sum(recent) / len(recent), 2) if recent else None
    else:
        avg = recent_stars(db, wrestler.id)
    return index(wrestler.popularity, avg, wrestler.age, wrestler.peak_age, bidders(db, wrestler.id))
