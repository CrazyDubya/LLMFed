"""Book persisted elimination brackets onto federation show cards."""

from dataclasses import asdict

from sqlalchemy.orm import Session

from game_service.show_service import _book_match, lock_show_query
from game_service.tournament_service import (
    MatchStatus, TournamentBracket, TournamentFormat, TournamentMatch,
    TournamentParticipant, create_tournament, record_double_forfeit, record_match_result,
)
from game_service.world_service import lock_world_for_tick
from models.game_models import ContractDB, GameWrestlerDB, MatchDB, ShowDB
from models.tournament_models import PromoterTournamentDB, TournamentBoutBookingDB


def _load_bracket(tournament: PromoterTournamentDB) -> TournamentBracket:
    data = tournament.bracket
    return TournamentBracket(
        **{
            **data,
            "format": TournamentFormat(data["format"]),
            "participants": [TournamentParticipant(**p) for p in data["participants"]],
            "matches": [
                TournamentMatch(**{**m, "status": MatchStatus(m["status"])})
                for m in data["matches"]
            ],
        },
    )


def create_promoter_tournament(
    db: Session, world_id: str, federation_id: str, name: str,
    format: TournamentFormat, wrestler_ids: list[str],
) -> PromoterTournamentDB:
    if not name.strip() or len(name.strip()) > 100:
        raise ValueError("Tournament name must be 1 to 100 characters")
    if format not in (TournamentFormat.SINGLE_ELIMINATION, TournamentFormat.DOUBLE_ELIMINATION):
        raise ValueError("Tournament format must be single or double elimination")
    roster = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        GameWrestlerDB.id.in_(set(wrestler_ids)),
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active.is_(True),
        ContractDB.world_id == world_id,
        ContractDB.federation_id == federation_id,
        ContractDB.status == "active",
    ).all())
    if set(roster) != set(wrestler_ids):
        raise ValueError("Entrants must be active wrestlers on this federation's roster")
    bracket = create_tournament(name.strip(), format, wrestler_ids, wrestler_names=roster)
    tournament = PromoterTournamentDB(
        id=bracket.tournament_id, world_id=world_id, federation_id=federation_id, bracket=asdict(bracket),
    )
    db.add(tournament)
    db.flush()
    return tournament


def _tournaments(db: Session, world_id: str, federation_id: str):
    return db.query(PromoterTournamentDB).filter_by(world_id=world_id, federation_id=federation_id)


def get_tournament(
    db: Session, world_id: str, federation_id: str, tournament_id: str,
) -> PromoterTournamentDB | None:
    return _tournaments(db, world_id, federation_id).filter_by(id=tournament_id).one_or_none()


def list_tournaments(db: Session, world_id: str, federation_id: str, limit: int, offset: int) -> list[dict]:
    return [
        _load_bracket(t).to_dict()
        for t in _tournaments(db, world_id, federation_id).order_by(PromoterTournamentDB.id).offset(offset).limit(limit)
    ]


def tournament_view(db: Session, tournament: PromoterTournamentDB) -> dict:
    bracket = _load_bracket(tournament)
    latest = {}
    for booking, show in db.query(TournamentBoutBookingDB, ShowDB).join(
        ShowDB, ShowDB.id == TournamentBoutBookingDB.show_id,
    ).filter(
        TournamentBoutBookingDB.tournament_id == tournament.id,
        ShowDB.world_id == tournament.world_id,
        ShowDB.federation_id == tournament.federation_id,
    ).order_by(ShowDB.game_date):
        latest[booking.bout_id] = (booking, show)

    bouts = []
    for bout in bracket.matches:
        entry = asdict(bout)
        if bout.is_ready():
            entry["status"] = "ready"
        elif bout.status == MatchStatus.IN_PROGRESS:
            entry["status"] = "booked"
        elif bout.status == MatchStatus.PENDING:
            entry["status"] = "waiting"
        if bout.match_id in latest:
            booking, show = latest[bout.match_id]
            entry.update(
                match_result_id=booking.id, show_id=show.id, show_name=show.name,
                show_date=show.game_date, last_outcome=booking.outcome,
            )
        bouts.append(entry)
    return {
        **bracket.to_dict(), "federation_id": tournament.federation_id,
        "participants": [asdict(p) for p in bracket.participants], "bouts": bouts,
    }


def book_bout(
    db: Session, world_id: str, federation_id: str, tournament_id: str, bout_id: str, show_id: str,
) -> PromoterTournamentDB:
    world = lock_world_for_tick(db, world_id)
    if world is None:
        raise ValueError("Select a pending show from this federation")
    pending = db.query(ShowDB).filter_by(
        id=show_id, world_id=world_id, federation_id=federation_id, is_completed=False, is_canceled=False,
    )
    show = lock_show_query(pending).first()
    if not show or show.is_completed or show.is_canceled:
        raise ValueError("Select a pending show from this federation")
    if world.current_game_date and show.game_date < world.current_game_date:
        raise ValueError("Select a show on or after the current game date")
    tournament = _tournaments(db, world_id, federation_id).filter_by(
        id=tournament_id,
    ).populate_existing().with_for_update().one_or_none()
    if not tournament:
        raise ValueError("Tournament not found")
    bracket = _load_bracket(tournament)
    bout = next((m for m in bracket.matches if m.match_id == bout_id), None)
    if bracket.is_complete or bout is None or not bout.is_ready():
        raise ValueError("This bout is not ready to book")
    has_same_or_later_attempt = db.query(TournamentBoutBookingDB.id).join(
        ShowDB, ShowDB.id == TournamentBoutBookingDB.show_id,
    ).filter(
        TournamentBoutBookingDB.tournament_id == tournament_id,
        TournamentBoutBookingDB.bout_id == bout_id,
        ShowDB.world_id == world_id,
        ShowDB.federation_id == federation_id,
        ShowDB.game_date >= show.game_date,
    ).first()
    if has_same_or_later_attempt:
        raise ValueError("Rebook this bout on a later show")

    segment = _book_match(
        db, show, world_id, [bout.participant_a_id, bout.participant_b_id], allow_inactive=True,
    )
    db.add(TournamentBoutBookingDB(id=segment.match_id, tournament_id=tournament.id, show_id=show.id, bout_id=bout_id))
    bout.status = MatchStatus.IN_PROGRESS
    tournament.bracket = asdict(bracket)
    db.flush()
    return tournament


def bookings_for_show(db: Session, show: ShowDB) -> dict[str, TournamentBoutBookingDB]:
    return {
        booking.id: booking
        for booking in db.query(TournamentBoutBookingDB).join(
            PromoterTournamentDB, PromoterTournamentDB.id == TournamentBoutBookingDB.tournament_id,
        ).filter(
            TournamentBoutBookingDB.show_id == show.id,
            TournamentBoutBookingDB.outcome.is_(None),
            PromoterTournamentDB.world_id == show.world_id,
            PromoterTournamentDB.federation_id == show.federation_id,
        )
    }


def remove_bout_booking(db: Session, show: ShowDB, match_id: str) -> None:
    found = db.query(PromoterTournamentDB, TournamentBoutBookingDB).join(
        TournamentBoutBookingDB, TournamentBoutBookingDB.tournament_id == PromoterTournamentDB.id,
    ).filter(
        TournamentBoutBookingDB.id == match_id,
        TournamentBoutBookingDB.show_id == show.id,
        PromoterTournamentDB.world_id == show.world_id,
        PromoterTournamentDB.federation_id == show.federation_id,
    ).populate_existing().with_for_update(of=PromoterTournamentDB).one_or_none()
    if found is None:
        return
    tournament, booking = found
    if booking.outcome is None:
        bracket = _load_bracket(tournament)
        bout = next(m for m in bracket.matches if m.match_id == booking.bout_id)
        if bout.status == MatchStatus.IN_PROGRESS:
            bout.status = MatchStatus.PENDING
            tournament.bracket = asdict(bracket)
    db.delete(booking)
    db.flush()


def settle_bout(
    db: Session, show: ShowDB, booking: TournamentBoutBookingDB, match: MatchDB,
    unavailable_ids: frozenset[str] = frozenset(),
) -> None:
    tournament = _tournaments(db, show.world_id, show.federation_id).filter_by(
        id=booking.tournament_id,
    ).populate_existing().with_for_update().one()
    db.refresh(booking)
    bracket = _load_bracket(tournament)
    bout = next(m for m in bracket.matches if m.match_id == booking.bout_id)
    if booking.outcome is not None or bout.status != MatchStatus.IN_PROGRESS:
        return
    if unavailable_ids:
        available = {bout.participant_a_id, bout.participant_b_id} - unavailable_ids
        if available:
            record_match_result(bracket, bout.match_id, available.pop())
            booking.outcome = "forfeit"
        else:
            record_double_forfeit(bracket, bout.match_id)
            booking.outcome = "double_forfeit"
    elif match.is_completed and match.winner_id:
        record_match_result(bracket, bout.match_id, match.winner_id)
        booking.outcome = "decisive"
    else:
        bout.status = MatchStatus.PENDING
        booking.outcome = "draw" if match.is_completed else "did_not_run"
    tournament.bracket = asdict(bracket)
    db.flush()
