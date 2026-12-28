"""
Match Rating & Crowd Heat Calculations

Extracted from match_engine.py — pure calculation functions that compute
a match's star rating and crowd heat level from the list of spots and
match context.
"""

import random
from typing import Optional

from core_engine.match_constants import (
    VARIETY_BONUS_PER_TYPE, VARIETY_BONUS_CAP,
    NEAR_FALL_BONUS_WEIGHT, NEAR_FALL_BONUS_CAP,
    REVERSAL_BONUS_WEIGHT, REVERSAL_BONUS_CAP,
    LENGTH_BONUS_DIVISOR, LENGTH_BONUS_CAP, LENGTH_BONUS_MIN_TICKS,
    TITLE_MATCH_RATING_BONUS, RIVALRY_HEAT_RATING_DIVISOR,
    RIVALRY_HEAT_RATING_CAP, INTERFERENCE_RATING_PENALTY,
    SIGNATURE_BONUS_WEIGHT, SIGNATURE_BONUS_CAP,
    CAGE_CELL_STIP_BONUS, LADDER_TABLE_STIP_BONUS, GENERIC_STIP_BONUS,
    RATING_MIN, RATING_MAX, RATING_NOISE_MIN, RATING_NOISE_MAX,
    RIVALRY_HEAT_CROWD_FACTOR, CROWD_HEAT_MIN, CROWD_HEAT_MAX,
)


def calculate_rating(
    spots,
    is_title_match: bool,
    rivalry_heat: int,
    interference_happened: bool,
    stipulation: Optional[str],
    show_momentum: int,
    tick: int,
    participants,
    venue_capacity: Optional[int] = None,
    title_prestige: Optional[int] = None,
) -> float:
    """Calculate match star rating (0.0 - 5.0).

    Parameters
    ----------
    spots : list[MatchSpot]
        All spots generated during the match.
    is_title_match : bool
    rivalry_heat : int  (0-100)
    interference_happened : bool
    stipulation : str or None
    show_momentum : int
    tick : int  (total match ticks)
    participants : list[MatchParticipantState]
    venue_capacity : int or None
        The show's actual venue capacity, when known. show_momentum is a
        0-100 value, so scaling it by 100 (the historical approximation
        used when this isn't provided) tops out at 10,000 — never enough
        to reach the large_arena (10,001+) or stadium (25,001+) tiers.
    """
    from core_engine.match_engine import get_venue_tier, VENUE_ATMOSPHERE

    # Base: average of participants' psychology and selling
    avg_psychology = sum(p.stats.get("psychology", 50) for p in participants) / len(participants)
    avg_selling = sum(p.stats.get("selling", 50) for p in participants) / len(participants)

    base_quality = (avg_psychology + avg_selling) / 100  # 0-1 scale

    # Bonus for spot variety
    move_types_used = set(s.move_type for s in spots if not s.was_reversed)
    variety_bonus = min(len(move_types_used) * VARIETY_BONUS_PER_TYPE, VARIETY_BONUS_CAP)

    # Bonus for near falls
    near_falls = sum(1 for s in spots if s.is_near_fall)
    near_fall_bonus = min(near_falls * NEAR_FALL_BONUS_WEIGHT, NEAR_FALL_BONUS_CAP)

    # Bonus for reversals (back-and-forth action)
    reversals = sum(1 for s in spots if s.was_reversed)
    reversal_bonus = min(reversals * REVERSAL_BONUS_WEIGHT, REVERSAL_BONUS_CAP)

    # Match length bonus
    length_bonus = min(tick / LENGTH_BONUS_DIVISOR, LENGTH_BONUS_CAP) if tick > LENGTH_BONUS_MIN_TICKS else 0

    # Title match bonus
    title_bonus = 0
    if is_title_match:
        from game_service.title_prestige import rating_bonus
        title_bonus = rating_bonus(title_prestige, TITLE_MATCH_RATING_BONUS)

    # Rivalry heat bonus — hot feuds produce better matches
    rivalry_bonus = min(RIVALRY_HEAT_RATING_CAP, rivalry_heat / RIVALRY_HEAT_RATING_DIVISOR)

    # Interference penalty — cheating cheapens ratings slightly
    interference_penalty = INTERFERENCE_RATING_PENALTY if interference_happened else 0

    # Signature move bonus — fans love seeing signature spots
    sig_spots = sum(1 for s in spots if "Signature" in s.description or "signature" in s.description)
    sig_bonus = min(sig_spots * SIGNATURE_BONUS_WEIGHT, SIGNATURE_BONUS_CAP)

    # Stipulation bonus — gimmick matches get a bump for spectacle
    stip_bonus = 0.0
    stip = (stipulation or "").lower()
    if "cage" in stip or "cell" in stip:
        stip_bonus = CAGE_CELL_STIP_BONUS
    elif "ladder" in stip or "table" in stip:
        stip_bonus = LADDER_TABLE_STIP_BONUS
    elif stip and stip not in ("", "standard"):
        stip_bonus = GENERIC_STIP_BONUS

    # Venue atmosphere bonus — use the real capacity when the caller has
    # it; otherwise fall back to the show_momentum approximation (which
    # can only ever reach the "arena" tier, never large_arena/stadium).
    venue_tier = get_venue_tier(venue_capacity if venue_capacity is not None else show_momentum * 100)
    venue_mod = VENUE_ATMOSPHERE.get(venue_tier, {}).get("rating_mod", 0)

    rating = ((base_quality * 2.5) + variety_bonus + near_fall_bonus +
              reversal_bonus + length_bonus + title_bonus + rivalry_bonus +
              interference_penalty + sig_bonus + stip_bonus + venue_mod)
    rating = min(RATING_MAX, max(RATING_MIN, rating + random.uniform(RATING_NOISE_MIN, RATING_NOISE_MAX)))
    return round(rating, 1)


def calculate_heat(spots, show_momentum: int, rivalry_heat: int) -> int:
    """Calculate final crowd heat level.

    Parameters
    ----------
    spots : list[MatchSpot]
    show_momentum : int
    rivalry_heat : int
    """
    # Start from show momentum (crowd energy carried from prior segments)
    base = show_momentum
    # Rivalry heat gives a crowd bonus — fans care about these two
    base += int(rivalry_heat * RIVALRY_HEAT_CROWD_FACTOR)
    for spot in spots:
        base += spot.heat_change
    return max(CROWD_HEAT_MIN, min(CROWD_HEAT_MAX, base))


# -- Length sweet spot ----------------------------------------------------------------------

SWEET_SPOT_MIN, SWEET_SPOT_MAX = 5, 60


def sweet_spot_minutes(stats_list, *, main_event: bool = False, conditions=None) -> dict:
    """A suggested length for a match between these wrestlers, from their stamina and styles.

    ``stats_list`` holds each wrestler's stats (objects or dicts with stamina,
    technical, psychology, brawling, aerial, speed). Fit workers go longer, good
    technicians and storytellers can fill time, a pair of brawlers is best kept
    short and sharp, as are high-flyers, and anyone worn down shortens it. A main
    event gets five more minutes. Always 5 to 60 minutes.
    """
    def get(s, key):
        value = s.get(key) if isinstance(s, dict) else getattr(s, key, None)
        return 50 if value is None else value

    if not stats_list:
        return {"minutes": 12, "reasons": []}
    n = len(stats_list)
    stamina = sum(get(s, "stamina") for s in stats_list) / n
    craft = sum((get(s, "technical") + get(s, "psychology")) / 2 for s in stats_list) / n
    minutes = 8 + stamina * 0.2 + (craft - 50) * 0.1
    reasons = []
    if stamina >= 70:
        reasons.append("both have the gas tank for a long one" if n == 2 else "everyone is in shape")
    elif stamina <= 35:
        reasons.append("stamina is short")
    if craft >= 70:
        reasons.append("good enough workers to fill the time")

    def style(s):
        name, value = max((("brawler", get(s, "brawling")), ("flyer", (get(s, "aerial") + get(s, "speed")) / 2),
                           ("technical", get(s, "technical"))), key=lambda kv: kv[1])
        return name if value >= 65 else None

    styles = [style(s) for s in stats_list]
    if styles.count("brawler") == n:
        minutes -= 3
        reasons.append("brawlers are best kept short and sharp")
    elif styles.count("flyer") == n:
        minutes -= 2
        reasons.append("high-flyers burn out fast")
    if conditions and min(c if c is not None else 100 for c in conditions) < 60:
        minutes -= 4
        reasons.append("someone is worn down")
    if main_event:
        minutes += 5
        reasons.append("it's the main event")
    return {"minutes": int(max(SWEET_SPOT_MIN, min(SWEET_SPOT_MAX, round(minutes)))), "reasons": reasons}
