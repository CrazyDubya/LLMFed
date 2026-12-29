"""King and Queen of the Ring: a yearly bracket fought out on real shows.

On June 1 every AI promotion seeds its top names, by popularity, into a men's
bracket and a women's bracket (eight each, four if the roster is small). Their
bookers then put the bouts on their own cards, up to ``BOUTS_PER_SHOW`` a
night, and hold the final for a pay-per-view when one is close. A player's
promotion can enter from the Tournaments page any time in ``SEASON`` and books
the bouts itself, like any other bracket.

The winner gains ``CROWN_POPULARITY``. An injured entrant forfeits, as in any
tournament; one who has left the promotion is out too.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import List, Optional, Set

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import divisions, promoter_tournament_service as tournaments
from game_service.inter_federation_service import advance_game_date
from game_service.tournament_service import TournamentFormat, record_double_forfeit, record_match_result
from models.game_models import (
    ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, PPVEventDB, ShowDB, ShowSegmentDB, WorldDB,
)
from models.tournament_models import PromoterTournamentDB

CROWNS = {divisions.MALE: "King of the Ring", divisions.FEMALE: "Queen of the Ring"}
SEASON = ("06", "07")
SIZES = (8, 4)
CROWN_POPULARITY = 10
BOUTS_PER_SHOW = 2
FINAL_WAITS_DAYS = 28  # hold the final for a pay-per-view this close


def crown_name(gender: str, game_date: str) -> str:
    return f"{CROWNS[gender]} {game_date[:4]}"


def in_season(game_date: Optional[str]) -> bool:
    return bool(game_date) and str(game_date)[5:7] in SEASON


def _field(db: Session, federation_id: str, gender: str) -> List[GameWrestlerDB]:
    """The entrants, top seed first: the biggest names who can wrestle, or nobody if there are too few."""
    people = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(False),
    ).order_by(func.coalesce(GameWrestlerDB.popularity, 50).desc(), GameWrestlerDB.name, GameWrestlerDB.id).all()
    mine = [w for w in people if divisions.gender_of(w) == gender]
    size = next((n for n in SIZES if len(mine) >= n), 0)
    return mine[:size]


def find(db: Session, federation_id: str, gender: str, game_date: str) -> Optional[PromoterTournamentDB]:
    """This year's crown for this promotion and division, if it has started."""
    stakes = crown_name(gender, game_date)
    return next((t for t in db.query(PromoterTournamentDB).filter_by(federation_id=federation_id)
                 if t.bracket.get("stakes") == stakes), None)


def start(db: Session, world: WorldDB, federation_id: str, gender: str) -> PromoterTournamentDB:
    """Open this year's bracket for one division."""
    today = world.current_game_date
    if gender not in CROWNS:
        raise ValueError("Pick the men's or the women's bracket.")
    if not in_season(today):
        raise ValueError("King and Queen of the Ring are held in June and July.")
    if find(db, federation_id, gender, today):
        raise ValueError(f"You've already started {crown_name(gender, today)}.")
    field = _field(db, federation_id, gender)
    if not field:
        raise ValueError(f"You need at least {min(SIZES)} healthy wrestlers in that division.")
    name = crown_name(gender, today)
    tournament = tournaments.create_promoter_tournament(
        db, world.id, federation_id, name, TournamentFormat.SINGLE_ELIMINATION, [w.id for w in field])
    tournament.bracket = {**tournament.bracket, "stakes": name}
    db.flush()
    return tournament


def open_season(db: Session, world: WorldDB, log_event) -> List[str]:
    """June 1: every AI promotion seeds its brackets. Returns the day's lines."""
    lines = []
    for fed in db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True), GameFederationDB.is_npc.is_(True),
    ).order_by(GameFederationDB.name, GameFederationDB.id):
        for gender in CROWNS:
            try:
                bracket = start(db, world, fed.id, gender).bracket
            except ValueError:
                continue
            top = bracket["participants"][0]
            line = (f"{fed.short_name or fed.name} announces {bracket['name']}: {len(bracket['participants'])} "
                    f"entrants, with {top['name']} the top seed.")
            log_event("seasonal_event", line, [fed.id, top["wrestler_id"]], importance=6)
            lines.append(line)
    return lines


def view(db: Session, world: WorldDB, federation_id: str) -> dict:
    """What the Tournaments page offers: each crown, its likely field, and the bracket once it's running."""
    today = world.current_game_date or ""
    crowns = []
    if in_season(today):
        for gender in CROWNS:
            running = find(db, federation_id, gender, today)
            crowns.append({"gender": gender, "name": crown_name(gender, today),
                           "tournament_id": running.id if running else None,
                           "entrants": [] if running else [w.name for w in _field(db, federation_id, gender)]})
    return {"open": in_season(today), "crowns": crowns}


# -- booking the bouts -----------------------------------------------------------------

def _pay_per_view_soon(db: Session, show: ShowDB) -> bool:
    return db.query(PPVEventDB.id).filter(
        PPVEventDB.federation_id == show.federation_id, PPVEventDB.scheduled_date > show.game_date,
        PPVEventDB.scheduled_date <= advance_game_date(show.game_date, FINAL_WAITS_DAYS),
    ).first() is not None


def _signed(db: Session, federation_id: str, wrestler_ids: List[str]) -> Set[str]:
    return {row[0] for row in db.query(ContractDB.wrestler_id).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active",
        ContractDB.wrestler_id.in_(wrestler_ids), GameWrestlerDB.is_active.is_(True))}


def _drop_leavers(db: Session, world: WorldDB, tournament: PromoterTournamentDB) -> None:
    """Anyone who has left the promotion is out, and whoever they were due to face goes through."""
    bracket = tournaments._load_bracket(tournament)
    changed = True
    while changed:
        changed = False
        for bout in bracket.get_pending_matches():
            pair = [str(bout.participant_a_id), str(bout.participant_b_id)]
            here = _signed(db, tournament.federation_id, pair)
            if len(here) == 1:
                record_match_result(bracket, bout.match_id, next(iter(here)))
            elif not here:
                record_double_forfeit(bracket, bout.match_id)
            changed = changed or len(here) < 2
    fresh = asdict(bracket)
    if fresh != tournament.bracket:
        tournament.bracket = fresh
        if bracket.is_complete:
            crown(db, world, tournament)
        db.flush()


def book_bouts(db: Session, show: ShowDB) -> List[ShowSegmentDB]:
    """An AI promotion's booker puts its open crown bouts on this card. Returns the segments made."""
    if not in_season(show.game_date) and show.game_date[5:7] != "08":  # a late final may run into August
        return []
    world = db.get(WorldDB, show.world_id)
    ppv = show.show_type == "ppv"
    made: List[ShowSegmentDB] = []
    names = {crown_name(g, show.game_date) for g in CROWNS}
    running = [t for t in db.query(PromoterTournamentDB).filter_by(federation_id=show.federation_id)
               if t.bracket.get("stakes") in names and not t.bracket.get("is_complete")]
    running.sort(key=lambda t: t.bracket["name"])
    for tournament in running:
        _drop_leavers(db, world, tournament)
    for tournament in running:
        bracket = tournaments._load_bracket(tournament)
        final = max((m.round_number for m in bracket.matches), default=0)
        for bout in bracket.get_pending_matches():
            if len(made) >= BOUTS_PER_SHOW:
                return made
            is_final = bout.round_number == final
            # Pay-per-views take the final; TV takes the rest, and the final when no pay-per-view is near.
            if (ppv and not is_final) or (not ppv and is_final and _pay_per_view_soon(db, show)):
                continue
            try:
                with db.begin_nested():
                    tournaments.book_bout(db, show.world_id, show.federation_id, tournament.id, bout.match_id, show.id)
            except ValueError:  # already tried on this date, or the booking is refused: try the next show
                continue
            segment = db.query(ShowSegmentDB).filter_by(show_id=show.id).order_by(
                ShowSegmentDB.position.desc()).first()
            if segment is not None:
                made.append(segment)
    return made


# -- the crown -------------------------------------------------------------------------

def crown(db: Session, world: WorldDB, tournament: PromoterTournamentDB) -> None:
    """Called when a bracket finishes. Only a King or Queen of the Ring bracket does anything."""
    bracket = tournament.bracket
    stakes = bracket.get("stakes") or ""
    winner = db.get(GameWrestlerDB, bracket.get("winner_id")) if bracket.get("winner_id") else None
    if winner is None or not any(stakes.startswith(f"{name} ") for name in CROWNS.values()):
        return
    old = winner.popularity if winner.popularity is not None else 50
    winner.popularity = min(100, old + CROWN_POPULARITY)
    fed = db.get(GameFederationDB, tournament.federation_id)
    where = (fed.short_name or fed.name) if fed else "their promotion"
    db.add(GameNarrativeLogDB(
        world_id=world.id, game_date=world.current_game_date, tick=world.current_tick or 0,
        event_type="seasonal_event", involved_entities=[winner.id, tournament.federation_id], importance=8,
        description=f"{winner.name} is crowned {stakes} in {where}! (Popularity {old} to {winner.popularity})"))
    db.flush()

