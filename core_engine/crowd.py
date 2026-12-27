"""The crowd has opinions: who they cheer, who they boo and what bores them.

Before this, a match's crowd reaction was "pop" over 60 heat and "mixed"
otherwise, and spot-level crowd lines were picked at random. Now a live crowd
reads the people in front of it:

- Popularity: a popular face is cheered and a popular heel is booed, and both
  are good for the match. An unknown on either side gets little reaction.
- Hometown: a wrestler working in their home region gets a big reaction,
  even a heel, because a crowd won't boo its own.
- Repetition: the same singles pairing three or more times in 30 days bores
  the crowd. Each repeat beyond the second cools the crowd and costs rating.
- Decider: when a singles pairing has met twice and each has one win, the
  third meeting is a decider. The crowd is up for it (a heat and rating bonus,
  and that night's repeat cooling is waived). After that the series is no
  longer level, so the bonus comes once and later repeats cool as before.
- Rejection (a taste call for the user): a face pushed in a main event or a
  title match with low popularity can be booed out of the building. That
  costs them popularity and nudges them toward a heel turn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache

from sqlalchemy.orm import Session
from models.defaults import unless_none

REPEAT_WINDOW_DAYS = 30
REPEAT_FREE = 2              # the first two meetings in the window are fine
REPEAT_HEAT_COST = 8
REPEAT_RATING_COST = 0.15
REPEAT_RATING_CAP = 0.45
DECIDER_HEAT = 12
DECIDER_RATING = 0.15
HOMETOWN_HEAT = 10
HOMETOWN_RATING = 0.1
STAR_POPULARITY = 70
STAR_HEAT = 6
UNKNOWN_POPULARITY = 30
UNKNOWN_HEAT = -5

# Taste call: whether the crowd may turn on a face the promotion is pushing.
REJECTION_ENABLED = True
REJECTION_POPULARITY = 35
REJECTION_POPULARITY_COST = 3
REJECTION_MOMENTUM = -10

_STATE_REGIONS = {
    "Northeast": "ME NH VT MA RI CT NY NJ PA DE MD DC",
    "Southeast": "VA WV NC SC GA FL AL MS TN KY AR LA",
    "Midwest": "OH MI IN IL WI MN IA MO ND SD NE KS",
    "Southwest": "TX OK NM AZ",
    "West Coast": "CA OR WA NV UT CO ID MT WY AK HI",
}
_REGION_BY_STATE = {st: region for region, states in _STATE_REGIONS.items() for st in states.split()}


@dataclass
class CrowdRead:
    reaction: str = "mixed"          # pop, heat, mixed, silence, rejected
    heat_delta: int = 0
    rating_delta: float = 0.0
    notes: list[str] = field(default_factory=list)
    hometown_ids: list[str] = field(default_factory=list)
    rejected_id: str | None = None
    repeat_count: int = 0
    decider: bool = False


def home_region(hometown: str | None) -> str | None:
    """The region a hometown like "Chicago, IL" belongs to, if it can be told."""
    if not hometown:
        return None
    tail = hometown.rsplit(",", 1)[-1].strip().upper()
    if tail in _REGION_BY_STATE:
        return _REGION_BY_STATE[tail]
    if "," in hometown:
        return "International"
    return None


def is_hometown(wrestler, show) -> bool:
    if show is None or not wrestler.hometown:
        return False
    town = wrestler.hometown.split(",")[0].strip().lower()
    venue = (show.venue or "").lower()
    if town and venue and town in venue:
        return True
    region = home_region(wrestler.hometown)
    return bool(region and show.region and region == show.region)


def repeat_count(db: Session, match, wrestler_ids: list[str], game_date: str | None, met: dict | None = None) -> int:
    """How often this exact singles pairing ran in the last 30 days, before this match."""
    if len(wrestler_ids) != 2 or not game_date:
        return 0
    from models.game_models import ShowDB, ShowSegmentDB
    met = earlier_meetings(db, match, *wrestler_ids) if met is None else met
    if not met:
        return 0
    start = (date.fromisoformat(game_date[:10]) - timedelta(days=REPEAT_WINDOW_DAYS)).isoformat()
    return len({mid for (mid,) in db.query(ShowSegmentDB.match_id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id,
    ).filter(ShowSegmentDB.match_id.in_(met), ShowDB.game_date >= start, ShowDB.game_date <= game_date)})


@cache
def _earlier_meetings():
    """The statement behind ``earlier_meetings``, built once: every match asks it."""
    from sqlalchemy import bindparam, select
    from sqlalchemy.orm import aliased

    from models.game_models import MatchDB, MatchParticipantDB
    one, two, other = (aliased(MatchParticipantDB) for _ in range(3))
    a, b = bindparam("a"), bindparam("b")
    return select(MatchDB.id, MatchDB.winner_id).select_from(one).join(
        two, (two.match_id == one.match_id) & (two.wrestler_id == b) & (two.role == "competitor"),
    ).join(MatchDB, MatchDB.id == one.match_id).where(
        one.wrestler_id == a, one.role == "competitor",
        MatchDB.world_id == bindparam("world_id"), MatchDB.id != bindparam("match_id"), MatchDB.is_completed.is_(True),
        ~select(other.id).where(
            other.match_id == one.match_id, other.role == "competitor", other.wrestler_id.notin_((a, b))).exists(),
    )


def earlier_meetings(db: Session, match, a: str, b: str) -> dict:
    """match id -> winner id, for every other completed match between exactly these two."""
    return {mid: winner for mid, winner in db.execute(
        _earlier_meetings(), {"a": a, "b": b, "world_id": match.world_id, "match_id": match.id})}


def series_tally(db: Session, match, wrestler_ids: list[str], met: dict | None = None) -> dict:
    """Every earlier completed singles meeting of this pair in the world: who won how many."""
    tally = {"meetings": 0, "wins": {wid: 0 for wid in wrestler_ids}, "draws": 0}
    if len(wrestler_ids) != 2:
        return tally
    met = earlier_meetings(db, match, *wrestler_ids) if met is None else met
    for winner in met.values():
        tally["meetings"] += 1
        if winner in tally["wins"]:
            tally["wins"][winner] += 1
        else:
            tally["draws"] += 1
    return tally


def is_decider(tally: dict) -> bool:
    return tally["meetings"] == 2 and tally["draws"] == 0 and sorted(tally["wins"].values()) == [1, 1]


def read(db: Session, match, wrestlers: list, show, *, is_main_event: bool,
         game_date: str | None) -> CrowdRead:
    """What this crowd thinks of this match, before the bell."""
    out = CrowdRead()
    if not wrestlers:
        return out

    adopted = getattr(match, "_adopted_ids", None) or ()  # set by the show from adopted_town_service
    for w in wrestlers:
        pop = w.popularity if w.popularity is not None else 50
        born = is_hometown(w, show)
        if born or w.id in adopted:
            out.heat_delta += HOMETOWN_HEAT
            out.rating_delta += HOMETOWN_RATING
            out.hometown_ids.append(w.id)
            out.notes.append(f"The hometown crowd explodes for {w.name}!" if born
                             else f"They're not from here, but this crowd has adopted {w.name} and lets them know it!")
        elif pop >= STAR_POPULARITY:
            out.heat_delta += STAR_HEAT
            out.notes.append(
                f"The crowd is loudly behind {w.name}." if w.alignment != "heel"
                else f"The crowd can't stand {w.name}, and lets them hear it.")
        elif pop < UNKNOWN_POPULARITY:
            out.heat_delta += UNKNOWN_HEAT

    pair = [w.id for w in wrestlers]
    met = earlier_meetings(db, match, *pair) if len(pair) == 2 else None
    out.repeat_count = repeat_count(db, match, pair, game_date, met)
    stale = max(0, out.repeat_count - (REPEAT_FREE - 1))
    if len(wrestlers) == 2 and is_decider(series_tally(db, match, pair, met)):
        out.decider = True
        stale = 0
        out.heat_delta += DECIDER_HEAT
        out.rating_delta += DECIDER_RATING
        out.notes.append(f"It's one win apiece between {wrestlers[0].name} and {wrestlers[1].name}. "
                         "Tonight decides it.")
    if stale:
        out.heat_delta -= REPEAT_HEAT_COST * stale
        out.rating_delta -= min(REPEAT_RATING_CAP, REPEAT_RATING_COST * stale)
        out.notes.append(f"The crowd has seen this one {out.repeat_count} times this month.")

    pushed = is_main_event or bool(match.is_title_match)
    if REJECTION_ENABLED and pushed:
        for w in wrestlers:
            pop = w.popularity if w.popularity is not None else 50
            if w.alignment == "face" and pop < REJECTION_POPULARITY and w.id not in out.hometown_ids:
                out.rejected_id = w.id
                out.notes.append(f"The crowd turns on {w.name}, booing them out of the building.")
                break

    if out.rejected_id:
        out.reaction = "rejected"
    elif stale and out.heat_delta < 0:
        out.reaction = "silence"
    elif out.heat_delta >= HOMETOWN_HEAT or any(
            (w.popularity or 0) >= STAR_POPULARITY and w.alignment != "heel" for w in wrestlers):
        out.reaction = "pop"
    elif any((w.popularity or 0) >= STAR_POPULARITY and w.alignment == "heel" for w in wrestlers):
        out.reaction = "heat"
    out.rating_delta = round(out.rating_delta, 2)
    return out


def apply_rejection(db: Session, crowd: CrowdRead) -> None:
    """A rejected face loses a little popularity and leans toward a heel turn."""
    if not crowd.rejected_id:
        return
    from models.game_models import GameWrestlerDB
    w = db.get(GameWrestlerDB, crowd.rejected_id)
    if w is None:
        return
    w.popularity = max(0, unless_none(w.popularity, 50) - REJECTION_POPULARITY_COST)
    w.alignment_momentum = max(-100, (w.alignment_momentum or 0) + REJECTION_MOMENTUM)
