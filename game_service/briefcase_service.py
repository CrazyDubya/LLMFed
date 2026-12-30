"""Briefcases: a ladder match wins a title shot the holder cashes in whenever they choose.

A ladder match booked with the stipulation "Briefcase" puts a briefcase on the
line. The winner holds it for a year. Cashing in books a short title match
against the champion right after the champion's match on a card: mid-show on a
live night it runs next, and on a card that hasn't run it slots in behind the
champion's match. The champion has just wrestled, so the holder usually wins.

- The men and the women each have a briefcase: one out at a time, won at most
  once a year. A ladder match that mixes them counts for both.
- AI promotions put a briefcase ladder match on their first ordinary PPV of
  the year, and the other division's on the next one with enough wrestlers, and their holders pick the moment themselves: after the champion
  has a hard night, or before the year runs out.
- A player's holder cashes in only when the player says so.
- A briefcase that runs out unused, or whose holder leaves the promotion, is
  gone.

Nothing happens in a world until a briefcase match is booked, so existing
worlds play as before.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from game_service.divisions import FEMALE, MALE, MEN, OPEN as BOTH, WOMEN, gender_of
from models.game_models import (
    BrandRosterDB, BriefcaseDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB,
    MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)

BRIEFCASE_STIPULATION = "Briefcase"
CASH_IN_STIPULATION = "Briefcase cash-in"
HOLD_DAYS = 365
MIN_LADDER_SIZE = 3
NPC_LADDER_SIZE = 6
AI_BASE_CHANCE = 0.2
AI_TIRED_BONUS = 0.35  # champion's condition under 60 after the match
AI_NEW_CHAMP_BONUS = 0.3  # the belt just changed hands
AI_LAST_MONTH_DAYS = 30
HOLDER_WIN_CHANCE = 0.75
CASH_IN_MINUTES = 4

OPEN = ("held", "pending")
LABELS = {MEN: "men's briefcase", WOMEN: "women's briefcase", BOTH: "briefcase"}


class BriefcaseError(ValueError):
    """A briefcase step that can't happen; the message says why."""


def _d(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _days_left(case: BriefcaseDB, today: str) -> int:
    return (_d(case.expires_on) - _d(today)).days


def is_briefcase_match(match: Optional[MatchDB]) -> bool:
    return bool(match is not None and match.match_type == "ladder"
                and "briefcase" in (match.stipulation or "").lower()
                and (match.stipulation or "").strip().lower() != CASH_IN_STIPULATION.lower())


def is_cash_in(match: Optional[MatchDB]) -> bool:
    return bool(match is not None and (match.stipulation or "").strip().lower() == CASH_IN_STIPULATION.lower())


def division_for(wrestlers: Iterable) -> str:
    """Whose briefcase a ladder match with these wrestlers is for."""
    sides = {gender_of(w) for w in wrestlers} & {MALE, FEMALE}
    if len(sides) != 1:
        return BOTH
    return MEN if MALE in sides else WOMEN


def division_of(db: Session, case: BriefcaseDB) -> str:
    """The case's division; one won before cases had a division goes by its holder."""
    if case.division:
        return str(case.division)
    holder = db.get(GameWrestlerDB, case.holder_id)
    return division_for([holder] if holder is not None else [])


def _clash(one: str, other: str) -> bool:
    return one == other or BOTH in (one, other)


def all_active(db: Session, federation_id: str) -> List[BriefcaseDB]:
    return db.query(BriefcaseDB).filter(
        BriefcaseDB.federation_id == federation_id, BriefcaseDB.status.in_(OPEN),
    ).order_by(BriefcaseDB.won_on.desc(), BriefcaseDB.id).all()


def active(db: Session, federation_id: str, division: Optional[str] = None) -> Optional[BriefcaseDB]:
    """The briefcase that is out, in one division or in any."""
    return next((c for c in all_active(db, federation_id)
                 if division is None or _clash(division, division_of(db, c))), None)


def _won_this_year(db: Session, federation_id: str, today: str, division: str) -> bool:
    won = db.query(BriefcaseDB).filter(
        BriefcaseDB.federation_id == federation_id, BriefcaseDB.won_on.like(f"{str(today)[:4]}-%"),
    ).all()
    return any(_clash(division, division_of(db, c)) for c in won)


def _match_division(db: Session, match_id: str) -> str:
    return division_for(db.query(GameWrestlerDB).join(
        MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id,
    ).filter(MatchParticipantDB.match_id == match_id, MatchParticipantDB.role == "competitor").all())


def _briefcase_match_booked(
    db: Session, federation_id: str, division: str, exclude_match_id: Optional[str] = None,
) -> bool:
    query = db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id,
    ).filter(
        ShowDB.federation_id == federation_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        MatchDB.match_type == "ladder", MatchDB.is_completed.is_(False),
    )
    if exclude_match_id is not None:
        query = query.filter(MatchDB.id != exclude_match_id)
    rows = query.all()
    return any(is_briefcase_match(m) and _clash(division, _match_division(db, m.id)) for m in rows)


def can_contest(
    db: Session, federation_id: str, today: str, division: str, exclude_match_id: Optional[str] = None,
) -> Optional[str]:
    """Why this promotion can't put a division's briefcase on the line now, or None if it can."""
    label = LABELS[division]
    if active(db, federation_id, division) is not None:
        return f"The {label} is already out; it has to be cashed in or run out first"
    if _won_this_year(db, federation_id, today, division):
        return f"The {label} has already been won this year"
    if _briefcase_match_booked(db, federation_id, division, exclude_match_id=exclude_match_id):
        return f"A match for the {label} is already booked"
    return None


def check_booking(db: Session, show: ShowDB, match_type: str, stipulation: Optional[str],
                  wrestlers: List[GameWrestlerDB], is_title_match: bool,
                  exclude_match_id: Optional[str] = None) -> None:
    """Raise ValueError when a booked match would put a briefcase on the line it can't."""
    text = (stipulation or "").strip().lower()
    if text == CASH_IN_STIPULATION.lower():
        raise ValueError("Cash in a briefcase from the briefcase itself, not by booking a match")
    if "briefcase" not in text:
        return
    if match_type != "ladder":
        raise ValueError("A briefcase goes on the line in a ladder match")
    if is_title_match:
        raise ValueError("A briefcase ladder match can't also be a title match")
    if len(wrestlers) < MIN_LADDER_SIZE:
        raise ValueError(f"A briefcase ladder match needs at least {MIN_LADDER_SIZE} wrestlers")
    world = db.get(WorldDB, show.world_id)
    reason = can_contest(
        db, show.federation_id, show.game_date or (world.current_game_date if world else ""),
        division_for(wrestlers), exclude_match_id=exclude_match_id,
    )
    if reason:
        raise ValueError(reason)


def _holder_brand_id(db: Session, case: BriefcaseDB) -> Optional[str]:
    row = db.query(BrandRosterDB).filter(
        BrandRosterDB.federation_id == case.federation_id,
        BrandRosterDB.wrestler_id == case.holder_id,
    ).first()
    return row.brand_id if row is not None else None


def _brand_allows_title(holder_brand_id: Optional[str], champ: ChampionshipDB) -> bool:
    return not champ.brand_id or not holder_brand_id or champ.brand_id == holder_brand_id


def _check_brand(db: Session, show: ShowDB, case: BriefcaseDB, champ: ChampionshipDB) -> None:
    from game_service import brand_service
    try:
        brand_service.check_booking(db, show, [champ.current_holder_id, case.holder_id])
        brand_service.check_title(db, show, champ)
    except ValueError as e:
        raise BriefcaseError(str(e)) from e


def _brand_allows_show(db: Session, show: ShowDB, case: BriefcaseDB, champ: ChampionshipDB) -> bool:
    try:
        _check_brand(db, show, case, champ)
    except BriefcaseError:
        return False
    return True


def _target_title(db: Session, case: BriefcaseDB) -> Optional[ChampionshipDB]:
    """The briefcase's title, or the promotion's top singles title the holder can wrestle for."""
    from game_service import divisions
    holder = db.get(GameWrestlerDB, case.holder_id)
    holder_brand_id = _holder_brand_id(db, case)
    if case.championship_id:
        champ = db.get(ChampionshipDB, case.championship_id)
        if champ is not None and champ.is_active and _brand_allows_title(holder_brand_id, champ):
            return champ
    titles = db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == case.federation_id, ChampionshipDB.is_active.is_(True),
        ChampionshipDB.is_tag_team.is_not(True),
    ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.id).all()
    return next((t for t in titles
                 if _brand_allows_title(holder_brand_id, t)
                 and (holder is None or divisions.fits_title(holder, t))), None)


def award(db: Session, match: MatchDB, show: ShowDB, log_event: Callable) -> Optional[BriefcaseDB]:
    """Give the winner of a completed briefcase ladder match the briefcase."""
    if not is_briefcase_match(match) or not match.is_completed or not match.winner_id:
        return None
    division = _match_division(db, match.id)
    if active(db, show.federation_id, division) is not None:
        return None
    winner = db.get(GameWrestlerDB, match.winner_id)
    case = BriefcaseDB(
        world_id=show.world_id, federation_id=show.federation_id, holder_id=match.winner_id,
        won_match_id=match.id, won_on=str(show.game_date),
        expires_on=(_d(show.game_date) + timedelta(days=HOLD_DAYS)).isoformat(), status="held",
        division=division,
    )
    db.add(case)
    db.flush()
    title = _target_title(db, case)
    case.championship_id = title.id if title else None
    name = winner.name if winner else "The winner"
    line = f"{name} won the {LABELS[division]} at {show.name}" + (
        f" and can cash in for the {title.name} any time in the next year" if title else "")
    log_event("briefcase_won", line, [match.winner_id], importance=8)
    return case


def _holder_signed(db: Session, case: BriefcaseDB) -> bool:
    return db.query(ContractDB.id).filter(
        ContractDB.wrestler_id == case.holder_id, ContractDB.federation_id == case.federation_id,
        ContractDB.status == "active",
    ).first() is not None


def _champion_matches(db: Session, show: ShowDB, champion_id: str) -> List[ShowSegmentDB]:
    rows = db.query(ShowSegmentDB).join(MatchParticipantDB, MatchParticipantDB.match_id == ShowSegmentDB.match_id).filter(
        ShowSegmentDB.show_id == show.id, ShowSegmentDB.slot.is_(None), ShowSegmentDB.segment_type == "match",
        MatchParticipantDB.wrestler_id == champion_id, MatchParticipantDB.role == "competitor",
    ).order_by(ShowSegmentDB.position).all()
    return [s for s in rows if not is_cash_in(db.get(MatchDB, s.match_id))]


def _insert_after(db: Session, show: ShowDB, after: ShowSegmentDB) -> int:
    """Make room right after ``after`` and return the free position."""
    later = db.query(ShowSegmentDB).filter(
        ShowSegmentDB.show_id == show.id, ShowSegmentDB.position > after.position,
    ).order_by(ShowSegmentDB.position.desc()).all()
    for seg in later:
        seg.position += 1
    db.flush()
    return after.position + 1


def _book_cash_in(db: Session, world: WorldDB, show: ShowDB, case: BriefcaseDB,
                  champ: ChampionshipDB, after: ShowSegmentDB, holder_wins: bool) -> ShowSegmentDB:
    position = _insert_after(db, show, after)
    match = MatchDB(
        world_id=world.id, match_type="singles", stipulation=CASH_IN_STIPULATION, is_title_match=True,
        championship_id=champ.id, winner_id=case.holder_id if holder_wins else champ.current_holder_id,
        finish_type="pinfall",
    )
    db.add(match)
    db.flush()
    db.add(MatchParticipantDB(match_id=match.id, wrestler_id=champ.current_holder_id, role="competitor"))
    db.add(MatchParticipantDB(match_id=match.id, wrestler_id=case.holder_id, role="competitor"))
    seg = ShowSegmentDB(show_id=show.id, position=position, segment_type="match", match_id=match.id,
                        planned_duration_minutes=CASH_IN_MINUTES,
                        booked_by_federation_id=after.booked_by_federation_id)
    db.add(seg)
    case.status = "pending"
    case.championship_id = champ.id
    case.cash_in_show_id = show.id
    case.cash_in_match_id = match.id
    db.flush()
    return seg


def _available(db: Session, case: BriefcaseDB, champ: Optional[ChampionshipDB]) -> Optional[str]:
    holder = db.get(GameWrestlerDB, case.holder_id)
    if champ is None or not champ.current_holder_id:
        return "There's no champion to cash in on"
    if champ.current_holder_id == case.holder_id:
        return "The holder is already the champion"
    if holder is None or not holder.is_active or holder.is_injured:
        return f"{holder.name if holder else 'The holder'} can't wrestle tonight"
    if not _holder_signed(db, case):
        return "The holder isn't signed to this promotion any more"
    return None


def cash_in(db: Session, world: WorldDB, show: ShowDB, case: BriefcaseDB) -> ShowSegmentDB:
    """A player's cash-in on tonight's card, right after the champion's match.

    On a live night where the champion has already wrestled, the cash-in runs next.
    """
    from game_service import show_simulation_service as sim
    if case.status != "held":
        raise BriefcaseError("This briefcase has already been used or is gone")
    if show.federation_id != case.federation_id:
        raise BriefcaseError("Cash in on one of your own promotion's shows")
    if show.is_completed or show.is_canceled:
        raise BriefcaseError("This show has already run or was called off")
    if str(show.game_date) > str(case.expires_on):
        raise BriefcaseError("The briefcase runs out before this show")
    if str(show.game_date) < str(world.current_game_date):
        raise BriefcaseError("This show's date has passed")
    champ = _target_title(db, case)
    reason = _available(db, case, champ)
    if reason:
        raise BriefcaseError(reason)
    _check_brand(db, show, case, champ)
    champ_segs = _champion_matches(db, show, champ.current_holder_id)
    if not champ_segs:
        raise BriefcaseError(f"The {champ.name} champion isn't wrestling on this show")
    state = show.live_state or {}
    done = set(state.get("done", []))
    segments = sim.card_segments(db, show)
    holder_booked = [s for s in segments if s.segment_type == "match" and s.id not in done
                     and db.query(MatchParticipantDB.id).filter(
                         MatchParticipantDB.match_id == s.match_id,
                         MatchParticipantDB.wrestler_id == case.holder_id).first()]
    if holder_booked:
        raise BriefcaseError("The holder is still booked in a match tonight")
    unrun = [s for s in champ_segs if s.id not in done]
    if unrun:
        after = unrun[-1]
    else:
        ran = [s for s in segments if s.id in done]
        after = ran[-1] if ran else champ_segs[-1]
    holder_wins = _rng(world, show, case).random() < HOLDER_WIN_CHANCE
    return _book_cash_in(db, world, show, case, champ, after, holder_wins)


def _rng(world: WorldDB, show: ShowDB, case: BriefcaseDB) -> random.Random:
    """The result of a player's cash-in is fixed when it's called, on its own stream."""
    from game_service import rng
    seed = rng.world_seed(world)
    from models import ids
    base = rng.derive(seed, f"briefcase:{ids.stable_key(show.id)}:{ids.stable_key(case.id)}") if seed is not None else None
    return random.Random(base) if base is not None else random.Random()


def ai_after_match(db: Session, world: WorldDB, show: ShowDB, match: MatchDB,
                   segments: List[ShowSegmentDB], seg: ShowSegmentDB, log_event: Callable) -> bool:
    """After a match on an AI promotion's show, its briefcase holder may cash in.

    Draws from ``random`` only when an AI holder could cash in, so other worlds draw
    exactly as before. Returns True when a cash-in was added to the card.
    """
    if not match.is_completed or is_cash_in(match):
        return False
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is None or not fed.is_npc:
        return False
    return any(_ai_cash_in(db, world, show, match, seg, case, log_event)
               for case in all_active(db, fed.id) if case.status == "held")


def _ai_cash_in(db: Session, world: WorldDB, show: ShowDB, match: MatchDB, seg: ShowSegmentDB,
                case: BriefcaseDB, log_event: Callable) -> bool:
    champ = _target_title(db, case)
    if _available(db, case, champ) or str(show.game_date) > case.expires_on:
        return False
    if not _brand_allows_show(db, show, case, champ):
        return False
    in_match = {p.wrestler_id for p in db.query(MatchParticipantDB).filter(MatchParticipantDB.match_id == match.id)}
    if champ.current_holder_id not in in_match or case.holder_id in in_match:
        return False
    champion = db.get(GameWrestlerDB, champ.current_holder_id)
    chance = AI_BASE_CHANCE
    if champion is not None and (100 if champion.condition is None else champion.condition) < 60:
        chance += AI_TIRED_BONUS
    if match.is_title_match and match.championship_id == champ.id and champ.current_reign_start == str(show.game_date):
        chance += AI_NEW_CHAMP_BONUS
    if _days_left(case, show.game_date) <= AI_LAST_MONTH_DAYS:
        chance = 1.0
    if random.random() >= chance:
        return False
    holder_wins = random.random() < HOLDER_WIN_CHANCE
    _book_cash_in(db, world, show, case, champ, seg, holder_wins)
    holder = db.get(GameWrestlerDB, case.holder_id)
    log_event("briefcase_cash_in", f"{holder.name} cashed in the briefcase on {champion.name if champion else 'the champion'} at {show.name}",
              [case.holder_id, champ.current_holder_id], importance=8)
    return True


def settle(db: Session, match: MatchDB, show: ShowDB, log_event: Callable) -> None:
    """Close the briefcase once its cash-in match has run."""
    if not is_cash_in(match) or not match.is_completed:
        return
    case = db.query(BriefcaseDB).filter(BriefcaseDB.cash_in_match_id == match.id).first()
    if case is None or case.status != "pending":
        return
    case.status = "cashed"
    case.outcome = "won" if match.winner_id == case.holder_id else "lost"
    case.closed_on = str(show.game_date)
    if case.outcome == "lost":
        holder = db.get(GameWrestlerDB, case.holder_id)
        log_event("briefcase_failed", f"{holder.name if holder else 'The holder'} cashed in and came up short at {show.name}",
                  [case.holder_id], importance=6)


def after_show(db: Session, show: ShowDB) -> None:
    """A cash-in that didn't happen (the match was called off) leaves the briefcase with its holder."""
    for case in db.query(BriefcaseDB).filter(BriefcaseDB.cash_in_show_id == show.id, BriefcaseDB.status == "pending"):
        match = db.get(MatchDB, case.cash_in_match_id) if case.cash_in_match_id else None
        if match is None or not match.is_completed:
            case.status = "held"
            case.cash_in_show_id = None
            case.cash_in_match_id = None


def release(db: Session, match_id: str) -> None:
    """A cash-in taken off the card leaves the briefcase with its holder."""
    for case in db.query(BriefcaseDB).filter(BriefcaseDB.cash_in_match_id == match_id, BriefcaseDB.status == "pending"):
        case.status = "held"
        case.cash_in_show_id = None
        case.cash_in_match_id = None


def weekly(db: Session, world: WorldDB, notify: Optional[Callable[[str, List[str]], None]] = None) -> None:
    """Briefcases that ran out or whose holder left the promotion are gone."""
    today = world.current_game_date
    for case in db.query(BriefcaseDB).filter(BriefcaseDB.world_id == world.id, BriefcaseDB.status == "held").all():
        holder = db.get(GameWrestlerDB, case.holder_id)
        name = holder.name if holder else "The holder"
        if str(today) > case.expires_on:
            case.status, case.closed_on = "expired", today
            line = f"{name}'s briefcase ran out unused."
        elif not _holder_signed(db, case):
            case.status, case.closed_on = "vacated", today
            line = f"{name} left with the briefcase unused, so it's gone."
        else:
            continue
        if notify is not None:
            notify(line, [case.federation_id])


def npc_ladder(db: Session, show: ShowDB, fed: GameFederationDB, wrestlers: List[GameWrestlerDB]) -> List[GameWrestlerDB]:
    """Who an AI promotion puts in this PPV's briefcase ladder match, or nobody.

    One division a night, the one with more wrestlers free first.
    """
    if not fed.is_npc or show.show_type != "ppv":
        return []
    groups = {division: [w for w in wrestlers if division_for([w]) in (division, BOTH)] for division in (MEN, WOMEN)}
    for division in sorted(groups, key=lambda d: -len(groups[d])):
        if len(groups[division]) > MIN_LADDER_SIZE and can_contest(db, fed.id, str(show.game_date), division) is None:
            return groups[division][:NPC_LADDER_SIZE]
    return []


def serialize(db: Session, case: BriefcaseDB, today: str) -> Dict:
    holder = db.get(GameWrestlerDB, case.holder_id)
    champ = _target_title(db, case) if case.status in OPEN else (
        db.get(ChampionshipDB, case.championship_id) if case.championship_id else None)
    champion = db.get(GameWrestlerDB, champ.current_holder_id) if champ is not None and champ.current_holder_id else None
    return {
        "id": case.id, "status": case.status, "division": division_of(db, case), "holder_id": case.holder_id,
        "holder_name": holder.name if holder else None,
        "championship_id": champ.id if champ else None, "championship_name": champ.name if champ else None,
        "champion_id": champion.id if champion else None, "champion_name": champion.name if champion else None,
        "won_on": case.won_on, "expires_on": case.expires_on,
        "days_left": max(0, _days_left(case, today)) if case.status in OPEN else 0,
        "cash_in_show_id": case.cash_in_show_id, "outcome": case.outcome, "closed_on": case.closed_on,
    }


def for_federation(db: Session, federation_id: str, today: str) -> Dict:
    blocked = {division: can_contest(db, federation_id, today, division) for division in (MEN, WOMEN)}
    past = db.query(BriefcaseDB).filter(
        BriefcaseDB.federation_id == federation_id, BriefcaseDB.status.notin_(OPEN),
    ).order_by(BriefcaseDB.won_on.desc(), BriefcaseDB.id).limit(5).all()
    return {
        "briefcases": [serialize(db, c, today) for c in all_active(db, federation_id)],
        "divisions": [{"division": d, "can_contest": why is None, "blocked_by": why} for d, why in blocked.items()],
        "history": [serialize(db, c, today) for c in past],
    }


def cash_in_shows(db: Session, case: BriefcaseDB, world: WorldDB) -> List[Dict]:
    """Open shows where the holder could cash in: the champion is booked and the holder is free."""
    champ = _target_title(db, case)
    if case.status != "held" or _available(db, case, champ):
        return []
    shows = db.query(ShowDB).filter(
        ShowDB.federation_id == case.federation_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= world.current_game_date, ShowDB.game_date <= case.expires_on,
    ).order_by(ShowDB.game_date, ShowDB.id).all()
    eligible = []
    for s in shows:
        if _brand_allows_show(db, s, case, champ) and _champion_matches(db, s, champ.current_holder_id):
            eligible.append({"show_id": s.id, "show_name": s.name, "game_date": s.game_date,
                             "is_live": bool(s.live_state)})
            if len(eligible) == 10:
                break
    return eligible
