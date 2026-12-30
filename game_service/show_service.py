"""
Show booking service - promoters build match cards for shows.

A promoter can:
 - Create a show on a future game date
 - Add match segments (pick competitors, stipulation, title on the line)
 - Add promo/backstage segments
 - Reorder the card
 - NPC federations auto-book via _npc_book_card()
"""

import random
import logging
from collections.abc import Iterable
from datetime import date

from sqlalchemy import and_, func, update
from sqlalchemy.orm import Query, Session, aliased, selectinload

from game_service import lookups
from game_service.lifecycle_constants import INTENT_MAX_MATCHES_PER_SHOW
from game_service.world_service import calculate_venue_cost, lock_world_for_tick
from models.game_models import (
    ShowDB, ShowPresetDB, ShowSegmentDB, MatchDB, MatchParticipantDB, MatchType,
    GameFederationDB, GameWrestlerDB, WrestlerStatsDB,
    ContractDB, ChampionshipDB, TagTeamDB, PromoDB,
    WorldDB, PPVEventDB,
)

logger = logging.getLogger(__name__)


def lock_show_query(query: Query[ShowDB]) -> Query[ShowDB]:
    """Lock matching shows through transaction end before reading their cards.

    SQLite ignores FOR UPDATE, so take its transaction-wide writer lock with
    an update that preserves the show's timestamp and all other data.
    """
    if query.session.get_bind(mapper=ShowDB).dialect.name == "sqlite":
        query.update({ShowDB.updated_at: ShowDB.updated_at}, synchronize_session=False)
    return query.with_for_update()


# ---------------------------------------------------------------------------
# Booking constants
# ---------------------------------------------------------------------------

MAX_STORYLINE_MATCHES_PER_SHOW = 2
TAG_TEAM_BOOKING_RATE = 0.30
CLIMAX_GIMMICK_RATE = 0.50
TRIPLE_THREAT_RATE = 0.15
HARDCORE_STIPULATION_RATE = 0.40
CROWN_JEWEL_TITLE_CHANGE_RATE = 0.40
REGULAR_PPV_TITLE_CHANGE_RATE = 0.25
FATAL_FOUR_WAY_RATE = 0.60
PLAYER_MATCH_WIN_RATE = 0.50
DARK_MATCH_WIN_RATE = 0.55
PROTECTION_BONUS = 30
FINISH_TYPE_WEIGHTS = [60, 15, 10, 15]  # pinfall, submission, count_out, DQ
FINISH_TYPES = ["pinfall", "submission", "count_out", "disqualification"]

VALID_MATCH_TYPES = tuple(mt.value for mt in MatchType)
VALID_MATCH_TYPE_SET = frozenset(VALID_MATCH_TYPES)

STANDARD_PARTICIPANT_COUNTS = {
    "singles": (2, "Singles", "two"),
    "triple_threat": (3, "Triple threat", "three"),
    "fatal_four_way": (4, "Fatal four way", "four"),
}

# Data-driven gimmick match configuration
GIMMICK_MATCH_CONFIG = {
    "Steel Cage": {"match_type": "cage", "finish": "pinfall"},
    "Ladder": {"match_type": "ladder", "finish": "stipulation"},
    "Tables": {"match_type": "tables", "finish": "stipulation"},
    "Hell in a Cell": {"match_type": "hell_in_a_cell", "finish": "pinfall"},
    "No DQ": {"match_type": "singles", "finish": "pinfall"},
    "Last Man Standing": {"match_type": "last_man_standing", "finish": "ten_count"},
    "Iron Man": {"match_type": "iron_man", "finish": "pinfall"},
}


def _get_next_segment_position(db: Session, show_id: str) -> int:
    """Append after the last segment, even when the card has gaps."""
    last_position = db.query(func.max(ShowSegmentDB.position)).filter_by(show_id=show_id).scalar()
    return max(last_position or 0, 0) + 1


def _require_free_segment_position(db: Session, show_id: str, position: int | None) -> None:
    if position is not None and db.query(ShowSegmentDB.id).filter_by(show_id=show_id, position=position).first():
        raise ValueError(f"Card position {position} is already taken on this show")


def _require_open_show(db: Session, show_id: str, *, action: str = "book", refresh: bool = True) -> ShowDB:
    query = db.query(ShowDB).filter(ShowDB.id == show_id)
    show = (query.populate_existing() if refresh else query).first()
    if not show:
        raise ValueError("Show not found")
    if show.is_completed:
        raise ValueError(f"Cannot {action} segments on a completed show")
    if show.is_canceled:
        raise ValueError(f"Cannot {action} segments on a canceled show")
    return show


def _require_editable_card(db: Session, show_id: str, *, action: str = "book") -> ShowDB:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise ValueError("Show not found")
    lock_world_for_tick(db, show.world_id)
    return _require_open_show(db, show_id, action=action)


def booked_segment_counts(db: Session, show_ids) -> dict[str, int]:
    """How many booked segments each show has. Empty preset slots don't count.

    A show with none is cancelled when its day comes, so the UI flags it.
    """
    ids = list(set(show_ids))
    if not ids:
        return {}
    rows = db.query(ShowSegmentDB.show_id, func.count()).filter(
        ShowSegmentDB.show_id.in_(ids),
        ShowSegmentDB.slot.is_(None),
    ).group_by(ShowSegmentDB.show_id).all()
    return {show_id: count for show_id, count in rows}


def lock_pending_show(db: Session, show_id: str) -> bool:
    """Serialize removal and simulation, including on SQLite."""
    return db.query(ShowDB).filter(
        ShowDB.id == show_id,
        ShowDB.is_completed.is_(False),
        ShowDB.is_canceled.is_(False),
    ).update({ShowDB.updated_at: ShowDB.updated_at}, synchronize_session=False) == 1


def _calculate_wrestler_score(wrestler, push_map, push_tiers, randomness=15):
    """Calculate a wrestler's booking score from push tier and popularity."""
    push = push_map.get(wrestler.id)
    tier_rank = push_tiers.index(push.push_tier) if push and push.push_tier in push_tiers else 2
    score = (5 - tier_rank) * 20 + wrestler.popularity + random.randint(-randomness, randomness)
    if push and push.protected:
        score += PROTECTION_BONUS
    return score


# The LLM booker's finish vocabulary, mapped to the simulator's.
_LLM_FINISHES = {
    "pinfall": "pinfall",
    "submission": "submission",
    "dq": "disqualification",
    "countout": "count_out",
    "ref_stoppage": "submission",
}
_NON_TITLE_FINISHES = ("count_out", "disqualification")


def _booker_finish(db: Session, show: ShowDB, contestants: list, winner, finish: str, *,
                   storyline=None, championship=None, keep_finish: bool = False):
    """Let the LLM booker pick the winner and finish of a storyline or title match.

    Only for singles matches between two NPC wrestlers, and only when the
    world's LLM policy allows ``match_finish``; otherwise the rule-based pick
    stands and no randomness is consumed. Returns ``(winner, finish, reasoning)``
    where ``reasoning`` is None unless the LLM answered. ``keep_finish`` keeps
    the given finish (for gimmick matches with a fixed finish).
    """
    from game_service import llm_policy

    if len(contestants) != 2 or any(getattr(w, "is_npc", True) is False for w in contestants):
        return winner, finish, None
    w1, w2 = contestants
    n1, n2 = (w1.name or "").strip(), (w2.name or "").strip()
    if not n1 or not n2 or n1.lower() in n2.lower() or n2.lower() in n1.lower():
        return winner, finish, None  # Names can't be told apart in the reply
    if not llm_policy.allowed("match_finish"):
        return winner, finish, None

    from game_service.character_agent import booker_decide_finish

    context = []
    if storyline is not None:
        context.append(
            f"Storyline: {storyline.name} ({storyline.storyline_type}, {storyline.status}, heat {storyline.heat})"
        )
    if championship is not None:
        holder = next((w for w in contestants if w.id == championship.current_holder_id), None)
        context.append(f"Title match for the {championship.name}"
                       + (f"; {holder.name} is the champion" if holder else "; the title is vacant"))
    decision = booker_decide_finish(
        db, show.federation_id, n1, n2,
        storyline_context=". ".join(context),
        is_ppv=show.show_type == "ppv",
        fallback_winner=winner.name,
    )
    if decision.get("decided_by") != "llm":
        return winner, finish, None
    picked = {n1: w1, n2: w2}.get((decision.get("winner") or "").strip(), winner)
    new_finish = finish if keep_finish else _LLM_FINISHES.get(decision.get("finish_type") or "", finish)
    if championship is not None and new_finish in _NON_TITLE_FINISHES:
        new_finish = "pinfall"  # Title matches end clean so the belt can change hands
    reasoning = (decision.get("reasoning") or "").strip() or None
    return picked, new_finish, reasoning


def _note_booker_reasoning(segment: ShowSegmentDB, reasoning) -> None:
    if reasoning:
        segment.notes = f"Booker: {reasoning}"[:1000]


def _get_available_wrestlers(db: Session, wrestler_ids: list):
    """Get active, non-injured wrestlers from a list of IDs."""
    return db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(wrestler_ids),
        GameWrestlerDB.is_active,
        GameWrestlerDB.is_injured.is_(False),
    ).all()


# ---------------------------------------------------------------------------
# Show management
# ---------------------------------------------------------------------------

def validate_show_date(game_date: str, current_game_date: str | None = None) -> str:
    """Validate a canonical YYYY-MM-DD show date not before current_game_date."""
    invalid_msg = "Invalid show date: expected a valid YYYY-MM-DD date"
    if not isinstance(game_date, str) or len(game_date) != 10:
        raise ValueError(invalid_msg)
    try:
        parsed = date.fromisoformat(game_date)
    except ValueError:
        raise ValueError(invalid_msg) from None
    if parsed.isoformat() != game_date:
        raise ValueError(invalid_msg)
    if current_game_date is not None:
        current = date.fromisoformat(current_game_date)
        if parsed < current:
            raise ValueError(
                f"Show date {game_date} cannot be before the current game date ({current_game_date})"
            )
    return game_date


def show_market_fields(show_type: str, region: str | None, capacity: int) -> dict:
    cost = calculate_venue_cost(region, capacity) if region is not None else None
    if show_type == "house_show":
        from game_service.house_shows import venue_cost
        cost = venue_cost(cost)
    return {} if show_type == "ppv" or region is None else {"region": region, "venue_cost": cost}


def create_show(db: Session, world_id: str, federation_id: str,
                name: str, show_type: str = "weekly",
                venue: str | None = "Arena", capacity: int = 5000,
                game_date: str = None, *, ppv_event: PPVEventDB | None = None,
                preset: ShowPresetDB | None = None, region: str | None = None,
                brand_id: str | None = None) -> ShowDB:
    """Create a new show for a federation."""
    world = db.get(WorldDB, world_id)
    current_game_date = world.current_game_date if world else None
    resolved_date = game_date if game_date is not None else (current_game_date or "2026-01-01")
    validate_show_date(resolved_date, current_game_date)
    from game_service import pact_service
    if show_type != "ppv" and pact_service.is_dark(db, federation_id, resolved_date):
        raise ValueError("You lost a bet: no weekly TV that week. A pay-per-view can still run.")
    from game_service import commission_service
    commission_service.check_booking(db, federation_id, region, show_type, current_game_date)
    show = ShowDB(
        world_id=world_id,
        federation_id=federation_id,
        name=name,
        show_type=show_type,
        venue=venue,
        capacity=capacity,
        game_date=resolved_date,
        brand_id=brand_id,
        **show_market_fields(show_type, region, capacity),
    )
    db.add(show)
    db.flush()
    if preset is not None:
        db.add_all(
            ShowSegmentDB(
                show_id=show.id, position=slot["position"], segment_type=slot["segment_type"],
                planned_duration_minutes=slot["planned_duration_minutes"],
                slot={"match_type": slot["match_type"]},
            )
            for slot in preset.slots
        )
        db.flush()
    if ppv_event is not None:
        ppv_event.show_id = show.id
        db.flush()
    else:
        link_ppv_show(db, show)
    return show


def link_ppv_show(db: Session, show: ShowDB) -> None:
    if show.show_type != "ppv":
        return
    event = db.query(PPVEventDB).filter_by(
        world_id=show.world_id, federation_id=show.federation_id, name=show.name,
        scheduled_date=show.game_date, show_id=None, is_completed=False,
    ).order_by(PPVEventDB.created_at, PPVEventDB.id).first()
    if event:
        event.show_id = show.id
        if event.brand_id and not show.brand_id:
            show.brand_id = event.brand_id  # a brand-only PPV keeps to its brand
        db.flush()


def create_ppv_show(db: Session, federation: GameFederationDB, event: PPVEventDB) -> ShowDB:
    from game_service.world_service import pick_venue

    capacity = event.capacity or 15000
    venue = event.venue or pick_venue(
        federation.home_region or "Northeast", capacity, db.get(WorldDB, event.world_id))
    return create_show(
        db, event.world_id, federation.id, event.name, "ppv",
        venue=venue, capacity=capacity, game_date=event.scheduled_date, ppv_event=event,
        brand_id=event.brand_id,
    )


def save_show_preset(db: Session, show: ShowDB) -> ShowPresetDB:
    rows = db.query(ShowSegmentDB, MatchDB.match_type).outerjoin(
        MatchDB, and_(MatchDB.id == ShowSegmentDB.match_id, MatchDB.world_id == show.world_id),
    ).filter(ShowSegmentDB.show_id == show.id).order_by(ShowSegmentDB.position, ShowSegmentDB.id).all()
    preset = ShowPresetDB(
        world_id=show.world_id, federation_id=show.federation_id,
        name=show.name, show_type=show.show_type, venue=show.venue, region=show.region, capacity=show.capacity,
        slots=[
            {
                "segment_type": segment.segment_type,
                "position": position,
                "planned_duration_minutes": segment.planned_duration_minutes,
                "match_type": segment.slot["match_type"] if segment.slot is not None else match_type,
            }
            for position, (segment, match_type) in enumerate(rows, 1)
        ],
    )
    db.add(preset)
    db.flush()
    return preset


def lock_open_show(db: Session, show_id: str) -> bool:
    """Serialize card reads and slot fills until the show transaction ends."""
    result = db.execute(
        update(ShowDB.__table__).where(
            ShowDB.id == show_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ).values(is_completed=ShowDB.is_completed, updated_at=ShowDB.updated_at)
    )
    return result.rowcount == 1


def _claim_card_slot(db: Session, show: ShowDB, slot_id: str, segment_type: str) -> tuple[ShowSegmentDB, dict]:
    if not lock_open_show(db, show.id):
        raise ValueError("Cannot book segments on a completed or canceled show")
    segment = db.query(ShowSegmentDB).filter(
        ShowSegmentDB.id == slot_id, ShowSegmentDB.show_id == show.id,
        ShowSegmentDB.segment_type == segment_type, ShowSegmentDB.slot.is_not(None),
    ).first()
    if segment is None:
        raise ValueError("No open slot of this type on the show")
    slot = segment.slot
    result = db.execute(
        update(ShowSegmentDB).where(
            ShowSegmentDB.id == segment.id, ShowSegmentDB.show_id == show.id,
            ShowSegmentDB.slot.is_not(None),
        ).values(slot=None)
    )
    if result.rowcount != 1:
        raise ValueError("No open slot of this type on the show")
    return segment, slot


# ---------------------------------------------------------------------------
# Match booking
# ---------------------------------------------------------------------------

def _normalize_match_type(match_type: str | MatchType) -> str:
    value = match_type.value if isinstance(match_type, MatchType) else match_type
    if value not in VALID_MATCH_TYPE_SET:
        raise ValueError(
            f"Unsupported match format; valid formats are: {', '.join(VALID_MATCH_TYPES)}"
        )
    return value


def _require_federation_roster(
    db: Session,
    show: ShowDB,
    wrestler_ids: Iterable[str],
    *,
    booked_by_federation_id: str | None = None,
) -> None:
    requested = {wid for wid in wrestler_ids if wid}
    if not requested:
        return
    federation_id = booked_by_federation_id or show.federation_id
    signed = {
        row[0]
        for row in db.query(ContractDB.wrestler_id).filter(
            ContractDB.world_id == show.world_id,
            ContractDB.federation_id == federation_id,
            ContractDB.wrestler_id.in_(requested),
            ContractDB.status == "active",
        ).all()
    }
    if len(signed) != len(requested):
        raise ValueError("All booked wrestlers must have an active contract with this federation")


def book_match(db: Session, show_id: str, world_id: str,
               wrestler_ids: list, match_type: str = "singles",
               stipulation: str = None, is_title_match: bool = False,
               championship_id: str = None,
               planned_winner_id: str = None,
               planned_finish: str = "pinfall",
               position: int = None,
               planned_duration_minutes: int | None = None,
               *, slot_id: str | None = None,
               title_federation_id: str | None = None,
               booked_by_federation_id: str | None = None) -> ShowSegmentDB:
    """Book a match segment on a show.

    title_federation_id lets the guest on a joint supershow defend its own titles.
    """
    show = _require_editable_card(db, show_id)
    segment = None
    if slot_id is not None:
        segment, slot = _claim_card_slot(db, show, slot_id, "match")
        match_type = slot["match_type"] or match_type
    match_type = _normalize_match_type(match_type)
    if match_type in STANDARD_PARTICIPANT_COUNTS:
        count, label, count_word = STANDARD_PARTICIPANT_COUNTS[match_type]
        if len(wrestler_ids) != count:
            raise ValueError(f"{label} matches require exactly {count_word} wrestlers")
    if segment is None:
        _require_free_segment_position(db, show_id, position)
    return _book_match(
        db, show, world_id, wrestler_ids, match_type, stipulation,
        is_title_match, championship_id, planned_winner_id, planned_finish,
        position, planned_duration_minutes, segment=segment,
        title_federation_id=title_federation_id,
        booked_by_federation_id=booked_by_federation_id,
    )


def _book_match(db: Session, show: ShowDB, world_id: str,
                wrestler_ids: list, match_type: str = "singles",
                stipulation: str = None, is_title_match: bool = False,
                championship_id: str = None,
                planned_winner_id: str = None,
                planned_finish: str = "pinfall",
                position: int = None,
                planned_duration_minutes: int | None = None,
                *, segment: ShowSegmentDB | None = None,
                allow_inactive: bool = False,
                title_federation_id: str | None = None,
                booked_by_federation_id: str | None = None,
                check_roster: bool = True) -> ShowSegmentDB:
    match_type = _normalize_match_type(match_type)
    show_id = show.id
    if is_title_match and not championship_id:
        raise ValueError("A championship is required for a title match")
    if championship_id:
        championship = db.query(ChampionshipDB).filter(
            ChampionshipDB.id == championship_id,
            ChampionshipDB.world_id == show.world_id,
            ChampionshipDB.federation_id == (title_federation_id or show.federation_id),
            ChampionshipDB.is_active.is_(True),
        ).first()
        if not championship:
            raise ValueError("Championship must be active and belong to the show's world and federation")

    from core_engine import match_rules
    if match_type == "tag_team" and len(wrestler_ids) != 4:
        raise ValueError("Tag team matches require exactly four wrestlers")
    match_rules.check_size(match_type, len(wrestler_ids))
    if (is_title_match or championship_id) and match_type in match_rules.NO_TITLES:
        raise ValueError(f"No title can be on the line in {match_rules.RULES[match_type]['label']}")
    teams = match_rules.team_numbers(match_type, len(wrestler_ids))

    if len(set(wrestler_ids)) != len(wrestler_ids):
        raise ValueError("Match participants must be distinct")
    wrestlers = {wid: w for wid, w in lookups.by_ids(db, GameWrestlerDB, wrestler_ids).items()
                 if w.world_id == world_id}
    missing = [wid for wid in wrestler_ids if wid not in wrestlers]
    if missing:
        raise ValueError(f"Wrestlers not found in this world: {', '.join(missing)}")
    if check_roster and not allow_inactive:
        _require_federation_roster(
            db, show, wrestler_ids, booked_by_federation_id=booked_by_federation_id,
        )
    from game_service import brand_service, briefcase_service, divisions, incident_service, stakes_service
    brand_service.check_booking(db, show, wrestler_ids)
    stakes_service.check_sides(db, world_id, show.game_date, wrestler_ids, teams)
    incident_service.check_booking(db, show.federation_id, wrestler_ids)
    brand_service.check_title(db, show, championship if championship_id else None)
    booked = [wrestlers[wid] for wid in wrestler_ids]
    briefcase_service.check_booking(db, show, match_type, stipulation, booked, is_title_match)
    if match_type == "mixed_tag":
        # A gimmick match: men and women share the ring even in a world that
        # keeps the divisions apart, as long as each team is a man and a woman.
        divisions.check_mixed_tag(booked)
    divisions.check_match(
        booked,
        match_type == "mixed_tag" or divisions.intergender(db.get(WorldDB, world_id)),
        championship if championship_id else None,
    )
    if not allow_inactive and any(not wrestler.is_active for wrestler in wrestlers.values()):
        raise ValueError("Match participants must be active")
    if planned_winner_id and planned_winner_id not in wrestlers:
        raise ValueError("Planned winner must be a match participant")

    # Creative control: a high-influence veteran booked to take a clean
    # loss may refuse it, forcing a non-decisive finish instead.
    if planned_winner_id:
        from game_service.politics_service import apply_politics_to_booking
        for loser_id in wrestler_ids:
            if loser_id == planned_winner_id:
                continue
            adjusted = apply_politics_to_booking(db, wrestlers[loser_id], planned_finish)
            if adjusted != planned_finish:
                planned_finish = adjusted
                break

    # Each match type allows only some finishes (an I Quit match can't end by pinfall)
    planned_finish = match_rules.finish_for(match_type, planned_finish)

    # Create match
    match = MatchDB(
        world_id=world_id,
        match_type=match_type,
        stipulation=stipulation,
        is_title_match=is_title_match,
        championship_id=championship_id,
        winner_id=planned_winner_id,
        finish_type=planned_finish,
    )
    db.add(match)
    db.flush()

    # Add participants
    for i, wid in enumerate(wrestler_ids):
        db.add(MatchParticipantDB(
            match_id=match.id,
            wrestler_id=wid,
            role="competitor",
            team=teams[i],
        ))

    if segment is None:
        if position is None:
            position = _get_next_segment_position(db, show_id)
        if planned_duration_minutes is None:
            planned_duration_minutes = 15 if match_type == "singles" else 20
        segment = ShowSegmentDB(
            show_id=show_id, position=position, segment_type="match",
            planned_duration_minutes=planned_duration_minutes,
        )
        db.add(segment)
    segment.match_id = match.id
    db.flush()
    return segment


def book_promo_segment(db: Session, show_id: str,
                       description: str = "Promo segment",
                       position: int = None,
                       wrestler_id: str = None,
                       target_wrestler_id: str = None,
                       world_id: str = None,
                       game_date: str = None,
                       promo_type: str = "in_ring",
                       *, slot_id: str | None = None, turn_wrestler_id: str | None = None,
                       turn_alignment: str | None = None,
                       booked_by_federation_id: str | None = None) -> ShowSegmentDB:
    """Book a promo segment, creating a PromoDB record when a wrestler is identified."""
    show = _require_editable_card(db, show_id)
    if slot_id is None:
        _require_free_segment_position(db, show_id, position)
    return _book_promo_segment(
        db, show, description, position, wrestler_id, target_wrestler_id,
        world_id, game_date, promo_type, slot_id=slot_id,
        turn_wrestler_id=turn_wrestler_id, turn_alignment=turn_alignment,
        booked_by_federation_id=booked_by_federation_id,
    )


def book_angle_segment(db: Session, show_id: str, kind: str, wrestler_id: str,
                       target_wrestler_id: str | None = None, *, description: str | None = None,
                       position: int | None = None,
                       booked_by_federation_id: str | None = None,
                       allow_unsigned_lead: bool = False, ends: str | None = None,
                       partners: list[str] | None = None, against: list[str] | None = None) -> ShowSegmentDB:
    """Book an angle onto an open card: up to six people where the kind allows a group."""
    from game_service import angle_service, brand_service
    show = _require_editable_card(db, show_id)
    _require_free_segment_position(db, show_id, position)
    angle_service.validate(kind, wrestler_id, target_wrestler_id)
    partners, against = list(partners or []), list(against or [])
    angle_service.check_group(db, kind, wrestler_id, target_wrestler_id, partners, against)
    ids = {wid for wid in (wrestler_id, target_wrestler_id, *partners, *against) if wid}
    wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == show.world_id, GameWrestlerDB.id.in_(ids),
    )}
    if len(wrestlers) != len(ids):
        raise ValueError("Wrestler not found in this world")
    federation_id = booked_by_federation_id or show.federation_id
    contract_ids = {wid for wid in ids if not (allow_unsigned_lead and wid == wrestler_id)}
    if contract_ids:
        signed_ids = {
            wid for (wid,) in db.query(ContractDB.wrestler_id).filter(
                ContractDB.world_id == show.world_id,
                ContractDB.federation_id == federation_id,
                ContractDB.wrestler_id.in_(contract_ids),
                ContractDB.status == "active",
            ).all()
        }
        if signed_ids != contract_ids:
            raise ValueError("Angle wrestlers must be on this federation's active roster")
    brand_service.check_booking(db, show, ids)
    if position is None:
        position = _get_next_segment_position(db, show.id)
    return angle_service.add_to_card(
        db, show, kind, wrestlers[wrestler_id],
        wrestlers.get(target_wrestler_id) if target_wrestler_id else None,
        position=position, description=description,
        booked_by_federation_id=booked_by_federation_id, ends=ends,
        partners=[wrestlers[wid] for wid in partners], against=[wrestlers[wid] for wid in against],
    )


def promo_turn_eligibility_error(
    db: Session, show: ShowDB, wrestler: GameWrestlerDB, alignment: str,
    *, booked_by_federation_id: str | None = None,
) -> str | None:
    if not wrestler.is_npc:
        return "Booked promo turns are for NPC wrestlers only"
    if wrestler.alignment == alignment:
        return "Wrestler already has that alignment"
    if db.query(ContractDB.id).filter_by(
        world_id=show.world_id, federation_id=booked_by_federation_id or show.federation_id,
        wrestler_id=wrestler.id, status="active",
    ).first() is None:
        return "Turn wrestler must be on this federation's roster"
    return None


def _book_promo_segment(db: Session, show: ShowDB,
                        description: str = "Promo segment",
                        position: int = None,
                        wrestler_id: str = None,
                        target_wrestler_id: str = None,
                        world_id: str = None,
                        game_date: str = None,
                        promo_type: str = "in_ring",
                        *, slot_id: str | None = None, turn_wrestler_id: str | None = None,
                        turn_alignment: str | None = None,
                        booked_by_federation_id: str | None = None,
                        check_roster: bool = True) -> ShowSegmentDB:
    if target_wrestler_id is not None:
        if not wrestler_id:
            raise ValueError("A promo target requires a speaker")
        if wrestler_id == target_wrestler_id:
            raise ValueError("Promo speaker and target must be different wrestlers")

    wrestler_ids = {wid for wid in (wrestler_id, target_wrestler_id) if wid is not None}
    if wrestler_ids:
        wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == show.world_id,
            GameWrestlerDB.id.in_(wrestler_ids),
        )}
        if len(wrestlers) != len(wrestler_ids):
            raise ValueError("Wrestler not found in this world")
        from game_service import brand_service
        brand_service.check_booking(db, show, wrestler_ids)

    if turn_wrestler_id is not None or turn_alignment is not None:
        if not turn_wrestler_id or turn_alignment is None:
            raise ValueError("A booked promo turn requires a wrestler and an alignment")
        if turn_alignment not in ("face", "heel"):
            raise ValueError("Turn alignment must be face or heel")
        if not wrestler_id or turn_wrestler_id not in wrestler_ids:
            raise ValueError("Turn wrestler must be the promo speaker or target")
        error = promo_turn_eligibility_error(
            db, show, wrestlers[turn_wrestler_id], turn_alignment, booked_by_federation_id=booked_by_federation_id,
        )
        if error:
            raise ValueError(error)

    if check_roster and wrestler_ids:
        _require_federation_roster(
            db, show, wrestler_ids, booked_by_federation_id=booked_by_federation_id,
        )

    segment = None
    if slot_id is not None:
        if not wrestler_id:
            raise ValueError("A promo slot requires a speaker")
        segment, _ = _claim_card_slot(db, show, slot_id, "promo")

    promo_id = None
    if wrestler_id:
        # Resolve world_id from show if not provided
        if not world_id:
            world_id = show.world_id
        promo = PromoDB(
            world_id=world_id,
            wrestler_id=wrestler_id,
            target_wrestler_id=target_wrestler_id,
            content=description,
            promo_type=promo_type,
            game_date=game_date or show.game_date,
        )
        db.add(promo)
        db.flush()
        promo_id = promo.id

    if segment is None:
        if position is None:
            position = _get_next_segment_position(db, show.id)
        segment = ShowSegmentDB(
            show_id=show.id, position=position, segment_type="promo", planned_duration_minutes=10,
        )
        db.add(segment)
    segment.promo_id = promo_id
    segment.promo_turn_wrestler_id = turn_wrestler_id
    segment.promo_turn_alignment = turn_alignment
    segment.booked_by_federation_id = booked_by_federation_id
    segment.description = description
    db.flush()
    return segment


def reorder_card(db: Session, show_id: str, segment_order: list):
    """Reorder segments on a show card.

    segment_order: list of segment IDs in desired order.
    """
    _require_editable_card(db, show_id, action="reorder")
    segments = db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show_id).all()
    segments_by_id = {segment.id: segment for segment in segments}
    if len(segment_order) != len(segments) or set(segment_order) != set(segments_by_id):
        raise ValueError("Segment order must contain every show segment exactly once")

    for i, seg_id in enumerate(segment_order):
        segments_by_id[seg_id].position = i + 1


def _revalidate_fulfilled_intents(
    db: Session, show: ShowDB, segment: ShowSegmentDB,
    wrestler_ids: list[str], is_title_match: bool, championship_id: str | None,
) -> None:
    """Keep fulfilled wrestler request links valid after a match is edited, or reopen them."""
    from models.game_models import WrestlerIntentDB
    fulfilled = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.federation_id == show.federation_id,
        WrestlerIntentDB.status == "fulfilled",
    ).all()
    participant_set = set(wrestler_ids)
    for intent in fulfilled:
        payload = dict(intent.payload or {})
        if payload.get("segment_id") != segment.id:
            continue
        still_valid = intent.wrestler_id in participant_set
        if still_valid and intent.target_wrestler_id:
            still_valid = intent.target_wrestler_id in participant_set
        if still_valid and intent.intent_type == "title_shot":
            still_valid = is_title_match and (
                not intent.championship_id or championship_id == intent.championship_id
            )
        if not still_valid:
            payload.pop("show_id", None)
            payload.pop("segment_id", None)
            intent.payload = payload
            intent.status = "granted"


def _update_match_segment(
    db: Session, show: ShowDB, segment: ShowSegmentDB, updates: dict, fields_set: set[str],
    *, title_federation_id: str | None = None,
) -> ShowSegmentDB:
    match = segment.match
    if match is None:
        raise ValueError("Match record not found for segment")
    current_parts = db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id,
    ).order_by(MatchParticipantDB.id).all()
    new_wrestler_ids = (
        list(updates["participant_ids"])
        if "participant_ids" in fields_set and updates.get("participant_ids") is not None
        else [p.wrestler_id for p in current_parts]
    )
    raw_match_type = (
        updates["match_type"]
        if "match_type" in fields_set and updates.get("match_type") is not None
        else match.match_type
    )
    new_match_type = _normalize_match_type(raw_match_type)
    new_stipulation = updates["stipulation"] if "stipulation" in fields_set else match.stipulation
    if "is_title_match" in fields_set and updates.get("is_title_match") is not None:
        new_is_title_match = bool(updates["is_title_match"])
    else:
        new_is_title_match = bool(match.is_title_match)
    if "championship_id" in fields_set:
        new_championship_id = updates["championship_id"]
        if new_championship_id is None and "is_title_match" not in fields_set:
            new_is_title_match = False
    else:
        new_championship_id = None if not new_is_title_match else match.championship_id
    if not new_is_title_match:
        new_championship_id = None
    new_planned_winner_id = (
        updates["planned_winner_id"] if "planned_winner_id" in fields_set else match.winner_id
    )
    new_planned_finish = (
        (updates["planned_finish"] or "pinfall")
        if "planned_finish" in fields_set
        else (match.finish_type or "pinfall")
    )

    if new_match_type in STANDARD_PARTICIPANT_COUNTS:
        count, label, count_word = STANDARD_PARTICIPANT_COUNTS[new_match_type]
        if len(new_wrestler_ids) != count:
            raise ValueError(f"{label} matches require exactly {count_word} wrestlers")
    if new_is_title_match and not new_championship_id:
        raise ValueError("A championship is required for a title match")
    championship = None
    if new_championship_id:
        championship = db.query(ChampionshipDB).filter(
            ChampionshipDB.id == new_championship_id,
            ChampionshipDB.world_id == show.world_id,
            ChampionshipDB.federation_id == (title_federation_id or segment.booked_by_federation_id or show.federation_id),
            ChampionshipDB.is_active.is_(True),
        ).first()
        if not championship:
            raise ValueError("Championship must be active and belong to the show's world and federation")

    from core_engine import match_rules
    if new_match_type == "tag_team" and len(new_wrestler_ids) != 4:
        raise ValueError("Tag team matches require exactly four wrestlers")
    match_rules.check_size(new_match_type, len(new_wrestler_ids))
    if (new_is_title_match or new_championship_id) and new_match_type in match_rules.NO_TITLES:
        raise ValueError(f"No title can be on the line in {match_rules.RULES[new_match_type]['label']}")
    teams = match_rules.team_numbers(new_match_type, len(new_wrestler_ids))

    if len(set(new_wrestler_ids)) != len(new_wrestler_ids):
        raise ValueError("Match participants must be distinct")
    wrestlers = {
        w.id: w for w in db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id.in_(new_wrestler_ids),
            GameWrestlerDB.world_id == show.world_id,
        )
    }
    missing = [wid for wid in new_wrestler_ids if wid not in wrestlers]
    if missing:
        raise ValueError(f"Wrestlers not found in this world: {', '.join(missing)}")
    from game_service import brand_service, briefcase_service, divisions, incident_service, stakes_service
    _require_federation_roster(db, show, new_wrestler_ids, booked_by_federation_id=segment.booked_by_federation_id)
    stakes_service.check_sides(db, show.world_id, show.game_date, new_wrestler_ids, teams)
    stakes = stakes_service.stakes_of(match)
    if stakes:
        sides: dict = {}
        for wid, team in zip(new_wrestler_ids, teams):
            sides.setdefault(wid if team is None else team, []).append(wid)
        stakes = stakes_service.validate_booking(db, stakes["kind"], new_wrestler_ids, sides)
    brand_service.check_booking(db, show, new_wrestler_ids)
    incident_service.check_booking(db, show.federation_id, new_wrestler_ids)
    brand_service.check_title(db, show, championship)
    booked = [wrestlers[wid] for wid in new_wrestler_ids]
    briefcase_service.check_booking(
        db, show, new_match_type, new_stipulation, booked, new_is_title_match,
        exclude_match_id=match.id,
    )
    if new_match_type == "mixed_tag":
        divisions.check_mixed_tag(booked)
    divisions.check_match(
        booked,
        new_match_type == "mixed_tag" or divisions.intergender(db.get(WorldDB, show.world_id)),
        championship,
    )
    if any(not wrestler.is_active for wrestler in wrestlers.values()):
        raise ValueError("Match participants must be active")
    if new_planned_winner_id and new_planned_winner_id not in wrestlers:
        raise ValueError("Planned winner must be a match participant")

    if new_planned_winner_id:
        from game_service.politics_service import apply_politics_to_booking
        for loser_id in new_wrestler_ids:
            if loser_id == new_planned_winner_id:
                continue
            adjusted = apply_politics_to_booking(db, wrestlers[loser_id], new_planned_finish)
            if adjusted != new_planned_finish:
                new_planned_finish = adjusted
                break

    new_planned_finish = match_rules.finish_for(new_match_type, new_planned_finish)

    if stakes:
        match.notes = {**(match.notes or {}), "stakes": stakes}
    match.match_type = new_match_type
    match.stipulation = new_stipulation
    match.is_title_match = new_is_title_match
    match.championship_id = new_championship_id
    match.winner_id = new_planned_winner_id
    match.finish_type = new_planned_finish

    for existing_part in current_parts:
        db.delete(existing_part)
    db.flush()
    for i, wid in enumerate(new_wrestler_ids):
        db.add(MatchParticipantDB(
            match_id=match.id,
            wrestler_id=wid,
            role="competitor",
            team=teams[i],
        ))
    if "planned_duration_minutes" in fields_set and updates.get("planned_duration_minutes") is not None:
        if updates["planned_duration_minutes"] < 5:
            raise ValueError("Match duration must be at least 5 minutes")
        segment.planned_duration_minutes = updates["planned_duration_minutes"]

    _revalidate_fulfilled_intents(db, show, segment, new_wrestler_ids, new_is_title_match, new_championship_id)
    db.flush()
    db.expire(match, ["participants"])
    return segment


def _update_promo_segment(
    db: Session, show: ShowDB, segment: ShowSegmentDB, updates: dict, fields_set: set[str],
) -> ShowSegmentDB:
    promo = segment.promo
    new_wrestler_id = (
        updates["wrestler_id"] if "wrestler_id" in fields_set else (promo.wrestler_id if promo else None)
    )
    new_target_id = (
        updates["target_wrestler_id"]
        if "target_wrestler_id" in fields_set
        else (promo.target_wrestler_id if promo else None)
    )
    new_promo_type = (
        updates["promo_type"]
        if "promo_type" in fields_set and updates.get("promo_type") is not None
        else (promo.promo_type if promo else "in_ring")
    )
    new_description = (
        updates["description"] if "description" in fields_set else segment.description
    )
    new_turn_wrestler_id = (
        updates["turn_wrestler_id"] if "turn_wrestler_id" in fields_set else segment.promo_turn_wrestler_id
    )
    new_turn_alignment = (
        updates["turn_alignment"] if "turn_alignment" in fields_set else segment.promo_turn_alignment
    )
    if "turn_wrestler_id" in fields_set and updates["turn_wrestler_id"] is None and "turn_alignment" not in fields_set:
        new_turn_alignment = None
    if "turn_alignment" in fields_set and updates["turn_alignment"] is None and "turn_wrestler_id" not in fields_set:
        new_turn_wrestler_id = None

    if new_target_id is not None:
        if not new_wrestler_id:
            raise ValueError("A promo target requires a speaker")
        if new_wrestler_id == new_target_id:
            raise ValueError("Promo speaker and target must be different wrestlers")

    wrestler_ids = {wid for wid in (new_wrestler_id, new_target_id) if wid is not None}
    wrestlers = {}
    if wrestler_ids:
        wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == show.world_id,
            GameWrestlerDB.id.in_(wrestler_ids),
        )}
        if len(wrestlers) != len(wrestler_ids):
            raise ValueError("Wrestler not found in this world")
        _require_federation_roster(db, show, wrestler_ids, booked_by_federation_id=segment.booked_by_federation_id)
        from game_service import brand_service
        brand_service.check_booking(db, show, wrestler_ids)

    if new_turn_wrestler_id is not None or new_turn_alignment is not None:
        if not new_turn_wrestler_id or new_turn_alignment is None:
            raise ValueError("A booked promo turn requires a wrestler and an alignment")
        if new_turn_alignment not in ("face", "heel"):
            raise ValueError("Turn alignment must be face or heel")
        if not new_wrestler_id or new_turn_wrestler_id not in wrestler_ids:
            raise ValueError("Turn wrestler must be the promo speaker or target")
        error = promo_turn_eligibility_error(
            db, show, wrestlers[new_turn_wrestler_id], new_turn_alignment,
            booked_by_federation_id=segment.booked_by_federation_id,
        )
        if error:
            raise ValueError(error)

    if new_wrestler_id:
        if promo is None:
            promo = PromoDB(
                world_id=show.world_id,
                wrestler_id=new_wrestler_id,
                target_wrestler_id=new_target_id,
                content=new_description or "Promo segment",
                promo_type=new_promo_type,
                game_date=show.game_date,
            )
            db.add(promo)
            db.flush()
            segment.promo_id = promo.id
        else:
            promo.wrestler_id = new_wrestler_id
            promo.target_wrestler_id = new_target_id
            promo.promo_type = new_promo_type
            if new_description is not None:
                promo.content = new_description
    segment.promo_turn_wrestler_id = new_turn_wrestler_id
    segment.promo_turn_alignment = new_turn_alignment
    if new_description is not None:
        segment.description = new_description
    if "planned_duration_minutes" in fields_set and updates.get("planned_duration_minutes") is not None:
        segment.planned_duration_minutes = updates["planned_duration_minutes"]
    db.flush()
    return segment


def _update_angle_segment(
    db: Session, show: ShowDB, segment: ShowSegmentDB, updates: dict, fields_set: set[str],
) -> ShowSegmentDB:
    from game_service import angle_service, brand_service, surprise_service

    existing_angle = dict(segment.angle or {})
    existing_kind = existing_angle.get("kind") or angle_service.KIND_FOR_SEGMENT.get(segment.segment_type, "interview")
    existing_surprise = existing_angle.get("surprise")

    new_kind = (
        updates["angle_kind"]
        if "angle_kind" in fields_set and updates.get("angle_kind") is not None
        else existing_kind
    )
    new_wrestler_id = (
        updates["wrestler_id"] if "wrestler_id" in fields_set else existing_angle.get("wrestler_id")
    )
    new_target_id = (
        updates["target_wrestler_id"] if "target_wrestler_id" in fields_set else existing_angle.get("target_wrestler_id")
    )
    new_surprise = (
        bool(updates["surprise"])
        if "surprise" in fields_set and updates.get("surprise") is not None
        else bool(existing_surprise)
    )
    new_description = updates["description"] if "description" in fields_set else None

    angle_service.validate(new_kind, new_wrestler_id, new_target_id)
    partners = updates.get("partners", existing_angle.get("partners")) or []
    against = updates.get("against", existing_angle.get("against")) or []
    ends = updates.get("ends", existing_angle.get("ends"))
    if new_surprise and (partners or against):
        raise ValueError("A surprise works with one arrival: book the group without it")
    angle_service.check_group(db, new_kind, new_wrestler_id, new_target_id, partners, against)
    ids = {wid for wid in (new_wrestler_id, new_target_id, *partners, *against) if wid}
    signed = ids - {new_wrestler_id} if new_surprise else ids
    _require_federation_roster(db, show, signed, booked_by_federation_id=segment.booked_by_federation_id)
    wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == show.world_id,
        GameWrestlerDB.id.in_(ids),
    )}
    if len(wrestlers) != len(ids):
        raise ValueError("Wrestler not found in this world")
    brand_service.check_booking(db, show, ids)

    lead = wrestlers[new_wrestler_id]
    target = wrestlers.get(new_target_id) if new_target_id else None
    if new_kind == "betrayal" and angle_service.shared_stable(db, lead.id, target.id) is None:
        raise ValueError("Betrayal requires two wrestlers from the same stable")
    if new_kind == "signing":
        from game_service import contract_signing_service
        if contract_signing_service.next_ppv(db, show) is None:
            raise ValueError("Schedule a pay-per-view after this show first: the signing books its match")
    new_angle_payload: dict = {
        **({"partners": partners} if partners else {}),
        **({"against": against} if against else {}),
        **({"ends": ends or "clean"} if new_kind == "signing" else {}),
        "kind": new_kind,
        "wrestler_id": new_wrestler_id,
        "target_wrestler_id": new_target_id,
    }

    if new_surprise:
        federation_id = segment.booked_by_federation_id or show.federation_id
        surprise_kind = surprise_service.kind_for(db, lead, federation_id, show.game_date)
        if surprise_kind is None:
            raise ValueError(surprise_service.why_not(db, lead, federation_id, show.game_date))
        if surprise_kind != "legend":
            _require_federation_roster(db, show, [lead.id], booked_by_federation_id=federation_id)
        world = db.get(WorldDB, show.world_id)
        lead_days = surprise_service.safe_days_between(world.current_game_date, show.game_date) if world else None
        if lead_days is not None and lead_days > surprise_service.MAX_LEAD_DAYS:
            raise ValueError(
                f"Book a surprise at most {surprise_service.MAX_LEAD_DAYS} days ahead; secrets don't keep longer."
            )
        if any(
            s.id != segment.id and (surprise_service.surprise_of(s) or {}).get("wrestler_id") == new_wrestler_id
            for s in surprise_service.planned(db, show.world_id)
        ):
            raise ValueError(f"{lead.name} is already a surprise on another card.")

        if isinstance(existing_surprise, dict) and existing_surprise.get("wrestler_id") == new_wrestler_id:
            surprise_meta = {
                **existing_surprise,
                "type": surprise_kind,
                "federation_id": federation_id,
            }
        else:
            surprise_meta = {
                "type": surprise_kind,
                "wrestler_id": new_wrestler_id,
                "federation_id": federation_id,
                "booked_on": world.current_game_date if world else show.game_date,
                "leaked_by": None,
                "leaked_on": None,
                "revealed": False,
            }
        new_angle_payload["surprise"] = surprise_meta
        segment.description = surprise_service.HIDDEN_DESCRIPTION
    else:
        if "description" in fields_set or existing_surprise or new_angle_payload != existing_angle:
            segment.description = (new_description or "").strip() or angle_service.describe(
                new_kind, lead, target, [wrestlers[w] for w in partners], [wrestlers[w] for w in against],
            )

    segment.segment_type = angle_service.SEGMENT_TYPE[new_kind]
    segment.angle = new_angle_payload
    if "planned_duration_minutes" in fields_set and updates.get("planned_duration_minutes") is not None:
        segment.planned_duration_minutes = updates["planned_duration_minutes"]
    db.flush()
    return segment


def update_segment(
    db: Session, show_id: str, segment_id: str, updates: dict, *,
    fields_set: set[str], title_federation_id: str | None = None,
) -> ShowSegmentDB | None:
    """Update an uncompleted match, promo, or angle segment in place, preserving position and ownership."""
    from game_service import angle_service

    show = _require_editable_card(db, show_id, action="edit")
    segment = db.query(ShowSegmentDB).filter_by(show_id=show_id, id=segment_id).populate_existing().first()
    if segment is None:
        return None
    if segment.slot is not None:
        raise ValueError("Fill an empty preset slot instead of editing it")
    match = segment.match
    if segment.is_completed or (match is not None and match.is_completed):
        raise ValueError("Cannot edit a completed segment")
    if match is not None and show.show_type == "ppv":
        db.refresh(show, ["live_state"])
        state = show.live_state or {}
        if segment.id in state.get("done", ()) and segment.id not in state.get("scratched_match_ids", ()):
            raise ValueError("Cannot edit a match that has already run")

    if segment.segment_type == "match":
        return _update_match_segment(
            db, show, segment, updates, fields_set, title_federation_id=title_federation_id,
        )
    if segment.segment_type == "promo":
        return _update_promo_segment(db, show, segment, updates, fields_set)
    if segment.segment_type in angle_service.ANGLE_SEGMENT_TYPES:
        return _update_angle_segment(db, show, segment, updates, fields_set)
    raise ValueError(f"Segment type '{segment.segment_type}' cannot be edited")


def remove_segment(db: Session, show_id: str, segment_id: str) -> bool:
    """Delete a booking and its linked records in the caller's transaction."""
    from game_service.promoter_tournament_service import remove_bout_booking

    if not lock_pending_show(db, show_id):
        _require_open_show(db, show_id, action="remove", refresh=True)

    segment = db.query(ShowSegmentDB).filter_by(show_id=show_id, id=segment_id).populate_existing().first()
    if segment is None:
        return False

    match, promo = segment.match, segment.promo
    if segment.is_completed or (match is not None and match.is_completed):
        raise ValueError("Cannot remove a completed segment")
    show = segment.show
    if match is not None and show.show_type == "ppv":
        db.refresh(show, ["live_state"])
        state = show.live_state or {}
        if segment.id in state.get("done", ()) and segment.id not in state.get("scratched_match_ids", ()):
            raise ValueError("Cannot remove a match that has already run")

    world_id = show.world_id
    if match is not None:
        from game_service import briefcase_service
        briefcase_service.release(db, match.id)
    db.delete(segment)
    db.flush()
    if match is not None and match.world_id == world_id:
        remove_bout_booking(db, segment.show, match.id)
        db.delete(match)
    if promo is not None and promo.world_id == world_id:
        db.delete(promo)
    return True


def get_show_card(db: Session, show_id: str) -> list:
    """Get all segments for a show in order."""
    return db.query(ShowSegmentDB).options(
        selectinload(ShowSegmentDB.match)
        .defer(MatchDB.simulation_log)
        .defer(MatchDB.commentary)
        .selectinload(MatchDB.participants)
        .selectinload(MatchParticipantDB.wrestler),
    ).filter(
        ShowSegmentDB.show_id == show_id,
    ).order_by(ShowSegmentDB.position).all()


def get_card_promo_people(
    db: Session, world_id: str, segments: list[ShowSegmentDB],
) -> dict[str, tuple[GameWrestlerDB, GameWrestlerDB | None]]:
    """Resolve speakers and optional targets for the card in a single query."""
    promo_ids = {s.promo_id for s in segments if s.segment_type == "promo" and s.promo_id}
    if not promo_ids:
        return {}

    speaker = aliased(GameWrestlerDB)
    target = aliased(GameWrestlerDB)
    return {
        promo_id: (speaker_wrestler, target_wrestler)
        for promo_id, speaker_wrestler, target_wrestler in db.query(PromoDB.id, speaker, target)
        .join(speaker, and_(speaker.id == PromoDB.wrestler_id, speaker.world_id == world_id))
        .outerjoin(target, and_(target.id == PromoDB.target_wrestler_id, target.world_id == world_id))
        .filter(PromoDB.id.in_(promo_ids), PromoDB.world_id == world_id)
    }


# ---------------------------------------------------------------------------
# NPC auto-booking
# ---------------------------------------------------------------------------

CARD_POSITIONS = ["opener", "midcard", "midcard", "semifinal", "main_event"]
PUSH_TIERS = ["main_event", "upper_midcard", "midcard", "lower_card", "jobber"]


def _sort_roster_by_style(db: Session, wrestlers: list, booking_style: str) -> list:
    """Sort wrestlers for card placement based on federation booking style."""
    stats_by_id = {
        s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(
            WrestlerStatsDB.wrestler_id.in_([w.id for w in wrestlers]),
        ).all()
    }

    if booking_style == "workrate":
        # Prioritize technical skill and psychology
        def score(w):
            stats = stats_by_id.get(w.id)
            if not stats:
                return 50
            return stats.technical + stats.psychology + stats.selling
        return sorted(wrestlers, key=score, reverse=True)
    elif booking_style == "entertainment":
        # Prioritize charisma and popularity
        def score(w):
            stats = stats_by_id.get(w.id)
            charisma = stats.charisma if stats else 50
            return charisma + w.popularity
        return sorted(wrestlers, key=score, reverse=True)
    elif booking_style == "hardcore":
        # Prioritize brawlers and toughness
        def score(w):
            stats = stats_by_id.get(w.id)
            if not stats:
                return 50
            return stats.brawling + stats.toughness + stats.power
        return sorted(wrestlers, key=score, reverse=True)
    else:
        # Default/storyline: prioritize popular wrestlers for main event
        return sorted(wrestlers, key=lambda w: w.popularity, reverse=True)


def _style_mix(booking_style) -> dict:
    """The card-mix odds for this booker style (game_service.booker_style_service)."""
    from game_service import booker_style_service as styles
    key = styles.style_for(booking_style)
    if key == styles.SPORTS_ENTERTAINMENT:
        # Read the module constants at call time so the standard card stays as it was.
        return {"climax_gimmick_rate": CLIMAX_GIMMICK_RATE, "tag_rate": TAG_TEAM_BOOKING_RATE,
                "triple_threat_rate": TRIPLE_THREAT_RATE, "stipulation_rate": 0.0,
                "finish_weights": FINISH_TYPE_WEIGHTS, "midcard_promo": True}
    return dict(styles.MIX[key])


def npc_book_card(db: Session, show: ShowDB, ppv_event=None, **_kwargs) -> list:
    """Auto-generate a match card for an NPC federation show.

    Uses federation's booking style (ai_personality) to influence card composition.
    When ppv_event is provided, books the PPV's planned card.
    When next_ppv is provided, weekly TV builds toward it.
    Returns list of created segments.
    """
    # Checked first (on the show passed in, no extra query), so a completed or
    # canceled show is refused even when there is no one available to book.
    if show.is_completed:
        raise ValueError("Cannot book segments on a completed show")
    if show.is_canceled:
        raise ValueError("Cannot book segments on a canceled show")
    fed = lookups.by_id(db, GameFederationDB, show.federation_id)
    if not fed:
        return []

    # Get booking style from federation personality
    personality = getattr(fed, 'ai_personality', None) or {}
    booking_style = personality.get("booking_style", "default") if isinstance(personality, dict) else "default"
    style_mix = _style_mix(booking_style)

    # Get roster
    contracts = db.query(ContractDB).join(GameWrestlerDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id,
        ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True),
    ).all()
    wrestler_ids = [c.wrestler_id for c in contracts]
    # A brand's show uses that brand's wrestlers (and anyone not on a brand yet).
    from game_service import brand_service
    allowed = brand_service.show_roster_ids(db, show)
    if allowed is not None:
        wrestler_ids = [wid for wid in wrestler_ids if wid in allowed]

    if len(wrestler_ids) < 2:
        return []

    # Get active, non-injured wrestlers
    wrestlers = _get_available_wrestlers(db, wrestler_ids)

    if len(wrestlers) < 2:
        return []

    # Sort by booking style for card placement (best wrestlers in main event)
    wrestlers = _sort_roster_by_style(db, wrestlers, booking_style)
    if fed.is_npc is False:
        # Two who refuse to work together stay off the same card until their promoter settles it.
        from game_service import incident_service
        wrestlers = incident_service.keep_apart(db, fed.id, wrestlers)
        if len(wrestlers) < 2:
            return []

    # Championships for potential title matches
    championships = brand_service.titles_for_show(show, db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == fed.id,
        ChampionshipDB.is_active,
    ).all())

    # Load push tiers for vision-aware booking
    from models.game_models import WrestlerPushDB
    push_map = {}
    pushes = db.query(WrestlerPushDB).filter(
        WrestlerPushDB.federation_id == fed.id,
    ).all()
    for p in pushes:
        push_map[p.wrestler_id] = p

    show = _require_open_show(db, show.id)
    from game_service import divisions
    mixed = divisions.intergender(db.get(WorldDB, show.world_id))

    # King and Queen of the Ring bouts go on first; the rest of the card is
    # booked around whoever is in them.
    crown_segments = []
    if fed.is_npc:
        from game_service import crown_service
        crown_segments = crown_service.book_bouts(db, show)
    in_bouts = {row[0] for row in db.query(MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id.in_([s.match_id for s in crown_segments]))} if crown_segments else set()
    if in_bouts:
        wrestlers = [w for w in wrestlers if w.id not in in_bouts]
        wrestler_ids = [wid for wid in wrestler_ids if wid not in in_bouts]

    # If this is a PPV with planned matches, book those first
    if ppv_event and (ppv_event.planned_main_event or ppv_event.planned_matches):
        segments = _book_ppv_card(db, show, fed, ppv_event, wrestlers, championships, push_map, booking_style)
        # The final sits just under the main event.
        order = [*segments[:-1], *crown_segments, *segments[-1:]]
        for spot, seg in enumerate(order, 1):
            seg.position = spot
        db.flush()
        segments = order
        _referees_by_importance(db, show)
        return segments

    segments = list(crown_segments)
    next_position = db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id).count() + 1 - len(segments)
    used = set()
    # Several booking sub-paths below each want a specific card slot (dark
    # match first, tag mid-card, climax storyline as main event, ...), but
    # request it independently of one another and of how many segments
    # already exist — hardcoding/auto-incrementing positions per sub-path
    # let two of them claim the same position. Track an intended priority
    # per segment here instead, and renumber everything in one pass once
    # the whole card is decided (see below, after the regular-match loop).
    card_priority: dict = {seg.id: 4_000 for seg in crown_segments}  # high on the card, under the main event

    # Storyline-aware booking: feuding wrestlers should face each other
    from game_service import storyline_service
    from models.game_models import StorylineDB
    active_storylines = db.query(StorylineDB).filter(
        StorylineDB.federation_id == fed.id,
        StorylineDB.status.in_(["active", "climax"]),
    ).order_by(StorylineDB.heat.desc()).all()

    storyline_matches_booked = 0
    casts = storyline_service.casts(db, [sl.id for sl in active_storylines])
    by_id = {w.id: w for w in wrestlers}
    for sl in active_storylines:
        if storyline_matches_booked >= MAX_STORYLINE_MATCHES_PER_SHOW:
            break  # Max 2 storyline matches per weekly show
        # Find available pairs from the storyline
        available = [wid for wid in casts.get(sl.id, [])
                     if wid in wrestler_ids and wid not in used]
        pair = next(((a, b) for i, a in enumerate(available) for b in available[i + 1:]
                     if a in by_id and b in by_id
                     and divisions.can_face(by_id[a], by_id[b], mixed)), None)
        if pair is not None:
            w1, w2 = by_id[pair[0]], by_id[pair[1]]
            if w1 and w2 and not w1.is_injured and not w2.is_injured:
                # Higher-heat storyline gets higher card position
                planned_winner = w1 if _calculate_wrestler_score(
                    w1, push_map, PUSH_TIERS) >= _calculate_wrestler_score(
                    w2, push_map, PUSH_TIERS) else w2
                # Climax storylines get gimmick finishes — more variety
                finish = "pinfall"
                stipulation = None
                match_type = "singles"
                if sl.status == "climax" and random.random() < style_mix["climax_gimmick_rate"]:
                    gimmick_choice = random.choices(
                        list(GIMMICK_MATCH_CONFIG.keys()),
                        weights=[20, 15, 15, 10, 20, 15, 5], k=1,
                    )[0]
                    stipulation = gimmick_choice
                    config = GIMMICK_MATCH_CONFIG[gimmick_choice]
                    match_type = config["match_type"]
                    finish = config["finish"]

                planned_winner, finish, reasoning = _booker_finish(
                    db, show, [w1, w2], planned_winner, finish,
                    storyline=sl, keep_finish=stipulation is not None,
                )
                seg = _book_match(
                    db, show, show.world_id,
                    position=next_position + len(segments),
                    wrestler_ids=[w1.id, w2.id],
                    match_type=match_type,
                    stipulation=stipulation,
                    planned_winner_id=planned_winner.id,
                    planned_finish=finish,
                    check_roster=False,
                )
                _note_booker_reasoning(seg, reasoning)
                segments.append(seg)
                # A hot climax storyline claims the main-event slot;
                # otherwise storylines sit just ahead of the regular card.
                is_main = sl.status == "climax"
                card_priority[seg.id] = 10_000 + storyline_matches_booked if is_main else 3 + storyline_matches_booked
                used.add(w1.id)
                used.add(w2.id)
                storyline_matches_booked += 1

    # Reserve granted requests before automatic tag matches consume their participants.
    booked_tag = False
    # Requests the booker granted (player match requests and open challenges,
    # agent challenges and title shots) get booked here, up to
    # INTENT_MAX_MATCHES_PER_SHOW per show and one per player per show.
    from game_service import intent_service
    world = lookups.by_id(db, WorldDB, show.world_id)
    if world is not None:
        intent_service.migrate_legacy_requests(db, world)
    player_match_booked = False
    intent_matches = 0
    champs_by_id = {c.id: c for c in championships}
    for intent in intent_service.granted_match_intents(db, fed.id):
        if intent_matches >= INTENT_MAX_MATCHES_PER_SHOW:
            break
        if intent.source == "player" and player_match_booked:
            continue
        requester = next((w for w in wrestlers if w.id == intent.wrestler_id and w.id not in used), None)
        if not requester or requester.is_injured:
            continue

        championship = None
        if intent.intent_type == "title_shot":
            championship = champs_by_id.get(intent.championship_id)
            if championship is None or championship.is_held_by(requester.id):
                intent.status = "denied"
                intent.resolved_date = show.game_date
                intent.resolution_note = "The title picture changed before the match"
                continue
            if not divisions.fits_title(requester, championship):
                intent.status = "denied"
                intent.resolved_date = show.game_date
                intent.resolution_note = "That title belongs to another division"
                continue
            if championship.is_tag_team:
                from game_service import tag_team_service
                req_team = tag_team_service.active_team_for(db, show.world_id, requester.id, fed.id)
                partner_id = tag_team_service.partner_of(req_team, requester.id) if req_team else None
                partner = next(
                    (w for w in wrestlers if w.id == partner_id and w.id not in used and not w.is_injured),
                    None,
                ) if partner_id else None
                if partner is None or not divisions.fits_title(partner, championship):
                    continue
                if championship.current_holder_id and championship.current_holder2_id:
                    def1 = next(
                        (w for w in wrestlers if w.id == championship.current_holder_id
                         and w.id not in used and not w.is_injured),
                        None,
                    )
                    def2 = next(
                        (w for w in wrestlers if w.id == championship.current_holder2_id
                         and w.id not in used and not w.is_injured),
                        None,
                    )
                    if not def1 or not def2 or len({requester.id, partner.id, def1.id, def2.id}) < 4:
                        continue
                    opp_pair = [def1, def2]
                elif championship.current_holder_id:
                    # A lone tag champion: don't book the belt without them in the match.
                    continue
                else:
                    opp_candidates = [
                        w for w in wrestlers
                        if w.id not in used and w.id not in (requester.id, partner.id)
                        and not w.is_injured and divisions.fits_title(w, championship)
                    ]
                    opp_pair = opp_candidates[:2] if len(opp_candidates) >= 2 else []
                if len(opp_pair) < 2 or not divisions.can_share_match([requester, partner, opp_pair[0], opp_pair[1]], mixed):
                    continue
                req_score = (
                    _calculate_wrestler_score(requester, push_map, PUSH_TIERS)
                    + _calculate_wrestler_score(partner, push_map, PUSH_TIERS)
                )
                opp_score = (
                    _calculate_wrestler_score(opp_pair[0], push_map, PUSH_TIERS)
                    + _calculate_wrestler_score(opp_pair[1], push_map, PUSH_TIERS)
                )
                if intent.source == "player":
                    planned_winner = requester if random.random() < PLAYER_MATCH_WIN_RATE else opp_pair[0]
                else:
                    planned_winner = requester if req_score >= opp_score else opp_pair[0]
                tag_quad = [requester.id, partner.id, opp_pair[0].id, opp_pair[1].id]
                seg = _book_match(
                    db, show, show.world_id,
                    position=next_position + len(segments),
                    wrestler_ids=tag_quad,
                    match_type="tag_team",
                    stipulation=(intent.payload or {}).get("stipulation"),
                    is_title_match=True,
                    championship_id=championship.id,
                    planned_winner_id=planned_winner.id,
                    planned_finish="pinfall",
                )
                segments.append(seg)
                card_priority[seg.id] = 1 if intent.source == "player" else 5_000
                if intent.source == "player":
                    player_match_booked = True
                booked_tag = True
                used.update(tag_quad)
                intent_matches += 1
                intent_service.mark_fulfilled(db, intent, show.game_date, show_id=show.id, segment_id=seg.id)
                continue

            holder_id = championship.current_holder_id
            opp = next((w for w in wrestlers if w.id == holder_id and w.id not in used), None) \
                if holder_id else None
            if holder_id and not opp:
                continue  # Champion unavailable this week; try the next show
            if opp is None:
                candidates = [w for w in wrestlers if w.id not in used and w.id != requester.id
                              and not w.is_injured and divisions.fits_title(w, championship)
                              and divisions.can_face(requester, w, mixed)]
                opp = max(candidates, key=lambda w: _calculate_wrestler_score(w, push_map, PUSH_TIERS)) \
                    if candidates else None
        elif intent.target_wrestler_id:
            opp = next((w for w in wrestlers if w.id == intent.target_wrestler_id and w.id not in used), None)
            if opp is not None and not divisions.can_face(requester, opp, mixed):
                intent.status = "denied"
                intent.resolved_date = show.game_date
                intent.resolution_note = "This world keeps men's and women's matches separate"
                continue
        else:
            candidates = [w for w in wrestlers if w.id not in used and w.id != requester.id
                          and not w.is_injured and divisions.can_face(requester, w, mixed)]
            opp = random.choice(candidates) if candidates else None
        if not opp or opp.is_injured:
            continue

        reasoning = None
        planned_finish = "pinfall"
        if intent.source == "player":
            planned_winner = requester if random.random() < PLAYER_MATCH_WIN_RATE else opp
        else:
            planned_winner = requester if _calculate_wrestler_score(
                requester, push_map, PUSH_TIERS) >= _calculate_wrestler_score(
                opp, push_map, PUSH_TIERS) else opp
            if championship is not None:
                planned_winner, planned_finish, reasoning = _booker_finish(
                    db, show, [requester, opp], planned_winner, planned_finish, championship=championship,
                )
        seg = _book_match(
            db, show, show.world_id,
            position=next_position + len(segments),
            wrestler_ids=[requester.id, opp.id],
            match_type="singles",
            stipulation=(intent.payload or {}).get("stipulation"),
            is_title_match=championship is not None,
            championship_id=championship.id if championship else None,
            planned_winner_id=planned_winner.id,
            planned_finish=planned_finish,
            check_roster=False,
        )
        _note_booker_reasoning(seg, reasoning)
        segments.append(seg)
        if intent.source == "player":
            card_priority[seg.id] = 1  # Opening match — gets the player on TV
            player_match_booked = True
        elif championship is not None:
            card_priority[seg.id] = 5_000  # Title shot: just before the main event
        else:
            card_priority[seg.id] = 50 + intent_matches
        used.add(requester.id)
        used.add(opp.id)
        intent_matches += 1
        intent_service.mark_fulfilled(db, intent, show.game_date, show_id=show.id, segment_id=seg.id)

    # Check for tag teams — book a tag match (or tag title match) if available
    tag_teams = db.query(TagTeamDB).filter(
        TagTeamDB.world_id == show.world_id,
        TagTeamDB.is_active,
        TagTeamDB.wrestler1_id.in_(wrestler_ids),
        TagTeamDB.wrestler2_id.in_(wrestler_ids),
    ).all()

    by_id = {w.id: w for w in wrestlers}
    tag_titles_already_booked = {
        getattr(s.match, "championship_id", None) for s in segments if getattr(s, "match", None)
    }
    # First, try to book an active tag team championship match if one is eligible
    active_tag_champs = [
        c for c in championships
        if c.is_tag_team and c.id not in tag_titles_already_booked
    ]
    for tag_champ in active_tag_champs:
        if booked_tag:
            break
        champ_pair: list[str] = []
        if tag_champ.current_holder_id and tag_champ.current_holder2_id:
            if (tag_champ.current_holder_id in by_id
                    and tag_champ.current_holder2_id in by_id
                    and tag_champ.current_holder_id not in used
                    and tag_champ.current_holder2_id not in used
                    and not by_id[tag_champ.current_holder_id].is_injured
                    and not by_id[tag_champ.current_holder2_id].is_injured):
                champ_pair = [tag_champ.current_holder_id, tag_champ.current_holder2_id]

        # Find eligible contender teams (both members available, uninjured, not overlapping champions)
        avail_teams = [
            t for t in tag_teams
            if t.wrestler1_id in by_id and t.wrestler2_id in by_id
            and t.wrestler1_id not in used and t.wrestler2_id not in used
            and not by_id[t.wrestler1_id].is_injured and not by_id[t.wrestler2_id].is_injured
            and divisions.title_open_to(tag_champ, [by_id[t.wrestler1_id], by_id[t.wrestler2_id]])
        ]
        chosen_quad: list[str] | None = None
        if champ_pair and divisions.title_open_to(tag_champ, [by_id[champ_pair[0]], by_id[champ_pair[1]]]):
            challengers = [
                t for t in avail_teams
                if not (set(champ_pair) & {t.wrestler1_id, t.wrestler2_id})
                and divisions.can_share_match(
                    [by_id[champ_pair[0]], by_id[champ_pair[1]], by_id[t.wrestler1_id], by_id[t.wrestler2_id]],
                    mixed,
                )
            ]
            if challengers:
                challenger = max(challengers, key=lambda t: (t.wins or 0, t.team_chemistry or 0))
                chosen_quad = [champ_pair[0], champ_pair[1], challenger.wrestler1_id, challenger.wrestler2_id]
        elif not tag_champ.current_holder_id and len(avail_teams) >= 2:
            # Vacant tag title: pick two non-overlapping compatible teams
            for idx, t1 in enumerate(avail_teams):
                for t2 in avail_teams[idx + 1:]:
                    quad = [t1.wrestler1_id, t1.wrestler2_id, t2.wrestler1_id, t2.wrestler2_id]
                    if len(set(quad)) == 4 and divisions.can_share_match([by_id[w] for w in quad], mixed):
                        chosen_quad = quad
                        break
                if chosen_quad:
                    break

        if chosen_quad:
            t1_score = (
                _calculate_wrestler_score(by_id[chosen_quad[0]], push_map, PUSH_TIERS)
                + _calculate_wrestler_score(by_id[chosen_quad[1]], push_map, PUSH_TIERS)
            )
            t2_score = (
                _calculate_wrestler_score(by_id[chosen_quad[2]], push_map, PUSH_TIERS)
                + _calculate_wrestler_score(by_id[chosen_quad[3]], push_map, PUSH_TIERS)
            )
            planned_winner = chosen_quad[0] if t1_score >= t2_score else chosen_quad[2]
            seg = _book_match(
                db, show, show.world_id,
                position=next_position + len(segments),
                wrestler_ids=chosen_quad,
                match_type="tag_team",
                is_title_match=True,
                championship_id=tag_champ.id,
                planned_winner_id=planned_winner,
                planned_finish="pinfall",
            )
            segments.append(seg)
            card_priority[seg.id] = 4_000  # Tag title match: upper midcard / co-main
            for wid in chosen_quad:
                used.add(wid)
            booked_tag = True
            break

    if not booked_tag and len(tag_teams) >= 2 and random.random() < style_mix["tag_rate"]:
        t1, t2 = random.sample(tag_teams, 2)
        tag_wrestlers = [t1.wrestler1_id, t1.wrestler2_id, t2.wrestler1_id, t2.wrestler2_id]
        # Ensure no overlap, and that all four may share a match
        tag_people = [w for w in wrestlers if w.id in set(tag_wrestlers) and w.id not in used]
        if len(set(tag_wrestlers)) == 4 and len(tag_people) == 4 \
                and divisions.can_share_match(tag_people, mixed):
            # Winner is the team with higher combined chemistry + popularity
            t1_score = t1.team_chemistry + random.randint(-10, 10)
            t2_score = t2.team_chemistry + random.randint(-10, 10)
            if t1_score >= t2_score:
                planned_winner = t1.wrestler1_id  # One of the winning team
            else:
                planned_winner = t2.wrestler1_id

            seg = _book_match(
                db, show, show.world_id,
                position=next_position + len(segments),
                wrestler_ids=tag_wrestlers,
                match_type="tag_team",
                planned_winner_id=planned_winner,
                planned_finish="pinfall",
                check_roster=False,
            )
            segments.append(seg)
            card_priority[seg.id] = 2  # Midcard
            for wid in tag_wrestlers:
                used.add(wid)
            booked_tag = True

    if not booked_tag:
        # Two players who team up shouldn't wait on a coin toss for a match together.
        from game_service import player_team_service
        four = player_team_service.booking_for(db, show, wrestlers, used, mixed)
        if four:
            seg = _book_match(db, show, show.world_id, position=next_position + len(segments), wrestler_ids=four,
                              match_type="tag_team")
            segments.append(seg)
            card_priority[seg.id] = 2
            used.update(four)
            booked_tag = True

    # Dark match: if any player wrestler (is_npc=False) is on the roster
    # and hasn't been booked this show, give them a dark match for exposure
    if not player_match_booked:
        for w in wrestlers:
            if not w.is_npc and w.id not in used and not w.is_injured:
                candidates = [o for o in wrestlers if o.id not in used and o.id != w.id and not o.is_injured
                              and divisions.can_face(w, o, mixed)]
                if candidates:
                    opp = random.choice(candidates)
                    seg = _book_match(
                        db, show, show.world_id,
                        position=next_position + len(segments),
                        wrestler_ids=[w.id, opp.id],
                        match_type="singles",
                        planned_winner_id=w.id if random.random() < DARK_MATCH_WIN_RATE else opp.id,
                        planned_finish="pinfall",
                        check_roster=False,
                    )
                    segments.append(seg)
                    card_priority[seg.id] = 0  # Dark match — before the card
                    used.add(w.id)
                    used.add(opp.id)
                break  # One dark match max

    num_matches = min(len(wrestlers) // 2, max(1, len(CARD_POSITIONS) - len(crown_segments)))
    if booked_tag:
        num_matches = max(1, num_matches - 1)  # Already booked one

    # Book singles matches — reverse order so best wrestlers get main event
    match_wrestlers = [w for w in wrestlers if w.id not in used]
    # Put lower-ranked first (they'll be openers), higher-ranked last (main event)
    match_wrestlers.reverse()

    triple_threat_booked = False
    titles_booked = {getattr(s.match, "championship_id", None) for s in segments if getattr(s, "match", None)}
    for i in range(num_matches):
        available = [w for w in match_wrestlers if w.id not in used]
        if len(available) < 2:
            break

        # 15% chance for a triple threat on weekly TV (once per show, not main event)
        actual_pos = i + (1 if booked_tag else 0)
        is_main_event_slot = (actual_pos == num_matches + (1 if booked_tag else 0) - 1)
        match_type = "singles"
        w1 = available[0]
        partners = divisions.compatible(w1, available[1:], mixed)
        if not partners:
            used.add(w1.id)  # nobody left in this division to face
            continue
        trio = None
        if len(partners) >= 2:
            trio = next(([w1, a, b] for i, a in enumerate(partners) for b in partners[i + 1:]
                         if divisions.can_share_match([w1, a, b], mixed)), None)
        if (not triple_threat_booked and not is_main_event_slot
                and trio is not None and random.random() < style_mix["triple_threat_rate"]):
            w1, w2, w3 = trio
            used.add(w1.id)
            used.add(w2.id)
            used.add(w3.id)
            match_type = "triple_threat"
            triple_threat_booked = True
            # Winner is the highest-pushed of the three
            all_w = [w1, w2, w3]
            planned_winner = max(all_w, key=lambda w: _calculate_wrestler_score(w, push_map, PUSH_TIERS))
            position = actual_pos + 1
            seg = _book_match(
                db, show, show.world_id,
                position=next_position + len(segments),
                wrestler_ids=[w1.id, w2.id, w3.id],
                match_type=match_type,
                planned_winner_id=planned_winner.id,
                planned_finish="pinfall",
                check_roster=False,
            )
            segments.append(seg)
            card_priority[seg.id] = 100 + position
            continue

        w2 = partners[0]
        used.add(w1.id)
        used.add(w2.id)

        # Determine winner (push-tier aware)
        planned_winner = w1 if _calculate_wrestler_score(
            w1, push_map, PUSH_TIERS) >= _calculate_wrestler_score(
            w2, push_map, PUSH_TIERS) else w2

        # Title match for main event if the belt is vacant or the champion is available
        is_title = False
        champ_id = None
        champ = None
        last_of_division = not any(
            divisions.can_face(a, b, mixed)
            for i, a in enumerate([w for w in available if w.id not in used])
            for b in [w for w in available if w.id not in used][i + 1:]
            if divisions.can_face(a, w1, mixed)
        )
        for candidate in championships:
            if candidate.id in titles_booked or candidate.is_tag_team:
                continue
            if not divisions.title_open_to(candidate, [w1, w2]):
                continue
            top_spot = is_main_event_slot or (
                divisions.division_of(candidate) != divisions.OPEN and last_of_division)
            if not top_spot:
                continue
            if candidate.current_holder_id is None or candidate.current_holder_id in (w1.id, w2.id):
                champ = candidate
                is_title = True
                champ_id = candidate.id
                titles_booked.add(candidate.id)
                break

        # A chaos booker puts stipulations on the undercard too
        stipulation = None
        if style_mix["stipulation_rate"] > 0 and random.random() < style_mix["stipulation_rate"]:
            stipulation = random.choice([
                "No DQ", "Falls Count Anywhere", "Street Fight", "Extreme Rules",
                "Tables", "Steel Cage", "Ladder",
            ])

        finish = random.choices(FINISH_TYPES, weights=style_mix["finish_weights"], k=1)[0]
        # Title matches almost always end clean
        if is_title and finish in ("count_out", "disqualification"):
            finish = "pinfall"
        reasoning = None
        if is_title:
            planned_winner, finish, reasoning = _booker_finish(
                db, show, [w1, w2], planned_winner, finish,
                championship=champ,
            )
        position = actual_pos + 1

        seg = _book_match(
            db, show, show.world_id,
            position=next_position + len(segments),
            wrestler_ids=[w1.id, w2.id],
            match_type="singles",
            stipulation=stipulation,
            is_title_match=is_title,
            championship_id=champ_id,
            planned_winner_id=planned_winner.id,
            planned_finish=finish,
            check_roster=False,
        )
        _note_booker_reasoning(seg, reasoning)
        segments.append(seg)
        card_priority[seg.id] = 100 + position

    # Finalize card order: renumber every match segment by its intended
    # priority (dark match, player match, tag, storyline/main-event, then
    # the regular card) so no two segments share a position — several of
    # the paths above requested a slot independently of one another.
    segments.sort(key=lambda s: card_priority.get(s.id, 500))
    for idx, seg in enumerate(segments):
        seg.position = idx + 1

    # Add a promo segment between matches
    total_segs = len(segments)
    if total_segs >= 3 and style_mix["midcard_promo"]:
        promo_pos = total_segs // 2 + 1
        # Make room for the promo rather than colliding with the match
        # already sitting at that position.
        for seg in segments:
            if seg.position >= promo_pos:
                seg.position += 1
        available = [w for w in wrestlers if w.id not in used]
        promo_wrestler = available[0] if available else max(wrestlers, key=lambda w: w.popularity, default=None)
        if promo_wrestler:
            _book_promo_segment(
                db, show,
                description=f"{promo_wrestler.name} addresses the crowd",
                position=promo_pos,
                wrestler_id=promo_wrestler.id,
                world_id=show.world_id,
                game_date=show.game_date,
                check_roster=False,
            )

    _npc_angle(db, show, segments, used)
    db.flush()
    _referees_by_importance(db, show)
    return segments


def _referees_by_importance(db: Session, show: ShowDB) -> None:
    """The AI's best referees work its main event and title matches (game_service.referee_service)."""
    from game_service import referee_service
    rows = (db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .filter(ShowSegmentDB.show_id == show.id).order_by(ShowSegmentDB.position).all())
    if referee_service.assign_by_importance(db, show, rows):
        db.flush()


def _npc_angle(db: Session, show: ShowDB, segments: list, used: set) -> None:
    """Put a backstage confrontation or attack for the hottest feud left off the matches just before the main event."""
    from game_service import angle_service
    from game_service import surprise_service
    if len(segments) < 3:
        return
    main = max(segments, key=lambda seg: seg.position)
    position = main.position
    pick = angle_service.npc_angle_for_card(db, show, set(used))
    if pick is not None:
        kind, a, b = pick
        from game_service import brand_service
        try:
            brand_service.check_booking(db, show, {a.id, b.id})
        except ValueError:
            pick = None
    main.position += 1
    db.flush()
    # Now and then the AI booker springs a debut or a return instead.
    if surprise_service.npc_surprise(db, show, set(used), position) is not None:
        return
    if pick is None:
        main.position -= 1
        db.flush()
        return
    # A stable doesn't leave its own alone out there.
    busy = {*used, a.id, b.id}
    partners = angle_service.company(db, a, busy)
    against = angle_service.company(db, b, busy | {w.id for w in partners})
    try:
        brand_service.check_booking(db, show, {w.id for w in (*partners, *against)})
    except ValueError:
        partners = against = []
    angle_service.add_to_card(db, show, kind, a, b, position=position, partners=partners, against=against)


def _book_ppv_card(db, show, fed, ppv_event, wrestlers, championships, push_map, booking_style):
    """Book a PPV card from the PPV event's planned matches.

    Uses planned_main_event and planned_matches from the PPV calendar,
    falling back to the regular booking logic for unplanned slots.
    """
    from game_service import briefcase_service, divisions
    mixed = divisions.intergender(db.get(WorldDB, show.world_id))
    segments = []
    used = set()
    wrestler_map = {w.id: w for w in wrestlers}
    position = 1

    def allowed(wids, title_id=None):
        people = [wrestler_map[wid] for wid in wids]
        if not divisions.can_share_match(people, mixed):
            return False
        champ = champs_by_id.get(title_id) if title_id else None
        return champ is None or divisions.title_open_to(champ, people)

    def available_wrestlers(planned):
        wids = planned.get("wrestler_ids", [])
        available = [wid for wid in wids if wid in wrestler_map and wid not in used
                     and not wrestler_map[wid].is_injured]
        if planned.get("match_type") == "tag_team":
            return available if len(wids) == len(set(available)) == 4 else []
        return available[:2]

    def pick_winner(wids):
        return max((wrestler_map[wid] for wid in wids), key=lambda w: _calculate_wrestler_score(w, push_map, PUSH_TIERS))

    vacant_title_ids = {champ.id for champ in championships if champ.current_holder_id is None}
    champs_by_id = {champ.id: champ for champ in championships}

    def title_id_for_match(planned):
        title_id = planned.get("title_id")
        if planned.get("for_vacant_title") and title_id not in vacant_title_ids:
            return None
        return title_id

    # Book planned undercard matches first
    for planned in (ppv_event.planned_matches or []):
        available = available_wrestlers(planned)
        if len(available) < 2:
            continue
        title_id = title_id_for_match(planned)
        if not allowed(available):
            continue
        if title_id and not allowed(available, title_id):
            title_id = None
        used.update(available)

        winner = pick_winner(available)
        finish, reasoning = "pinfall", None
        if title_id and planned.get("match_type", "singles") == "singles":
            winner, finish, reasoning = _booker_finish(
                db, show, [wrestler_map[wid] for wid in available], winner, finish,
                championship=champs_by_id.get(title_id),
            )
        seg = _book_match(
            db, show, show.world_id,
            wrestler_ids=available,
            match_type=planned.get("match_type", "singles"),
            is_title_match=bool(title_id),
            championship_id=title_id,
            planned_winner_id=winner.id,
            planned_finish=finish,
            position=position,
            check_roster=False,
        )
        _note_booker_reasoning(seg, reasoning)
        segments.append(seg)
        position += 1

    # Book the main event last (highest position)
    main_event = ppv_event.planned_main_event or {}
    me_available = available_wrestlers(main_event)

    if len(me_available) >= 2 and allowed(me_available):
        used.update(me_available)

        # Main event: champion usually retains at non-crown-jewel, 40% title change at crown jewel
        title_id = title_id_for_match(main_event)
        if title_id and not allowed(me_available, title_id):
            title_id = None
        champ = None
        if title_id:
            champ = lookups.by_id(db, ChampionshipDB, title_id)

        if champ and champ.current_holder_id in me_available:
            holder = wrestler_map[champ.current_holder_id]
            team_size = len(me_available) // 2
            opponent_index = team_size if me_available.index(holder.id) < team_size else 0
            challenger = wrestler_map[me_available[opponent_index]]
            if ppv_event.is_crown_jewel and random.random() < CROWN_JEWEL_TITLE_CHANGE_RATE:
                planned_winner = challenger  # Crown jewel title change!
            elif random.random() < REGULAR_PPV_TITLE_CHANGE_RATE:
                planned_winner = challenger  # Regular PPV title change
            else:
                planned_winner = holder  # Champion retains
        else:
            planned_winner = pick_winner(me_available)

        me_type = "tag_team" if main_event.get("match_type") == "tag_team" else "singles"
        finish, reasoning = "pinfall", None
        if title_id and me_type == "singles":
            planned_winner, finish, reasoning = _booker_finish(
                db, show, [wrestler_map[wid] for wid in me_available], planned_winner, finish,
                championship=champ or champs_by_id.get(title_id),
            )
        seg = _book_match(
            db, show, show.world_id,
            wrestler_ids=me_available,
            match_type=me_type,
            is_title_match=bool(title_id),
            championship_id=title_id,
            planned_winner_id=planned_winner.id,
            planned_finish=finish,
            position=position,
            check_roster=False,
        )
        _note_booker_reasoning(seg, reasoning)
        segments.append(seg)
        position += 1

    # Multi-person match for PPVs — fatal four way or battle royal
    remaining = [w for w in wrestlers if w.id not in used and not w.is_injured]

    is_crown_jewel = getattr(ppv_event, 'is_crown_jewel', False)
    group = divisions.largest_group(remaining, mixed)
    ladder = [] if is_crown_jewel else briefcase_service.npc_ladder(db, show, fed, remaining)
    if is_crown_jewel and len(group) >= 6:
        # Crown Jewel battle royal with 6-10 participants
        br_count = min(len(group), 10)
        br_wrestlers = group[:br_count]
        br_ids = [w.id for w in br_wrestlers]
        for wid in br_ids:
            used.add(wid)
        # Winner is most popular
        winner = max(br_wrestlers, key=lambda w: w.popularity + random.randint(-10, 10))
        seg = _book_match(
            db, show, show.world_id,
            wrestler_ids=br_ids,
            match_type="battle_royal",
            planned_winner_id=winner.id,
            planned_finish="last_person_standing",
            position=position,
            check_roster=False,
        )
        segments.append(seg)
        position += 1
        remaining = [w for w in remaining if w.id not in used]
    elif ladder:
        # The year's briefcase ladder match takes the multi-person slot
        ladder_ids = [w.id for w in ladder]
        used.update(ladder_ids)
        winner = max(ladder, key=lambda w: _calculate_wrestler_score(w, push_map, PUSH_TIERS))
        seg = _book_match(
            db, show, show.world_id,
            wrestler_ids=ladder_ids,
            match_type="ladder",
            stipulation=briefcase_service.BRIEFCASE_STIPULATION,
            planned_winner_id=winner.id,
            planned_finish="stipulation",
            position=position,
            planned_duration_minutes=20,
            check_roster=False,
        )
        segments.append(seg)
        position += 1
        remaining = [w for w in remaining if w.id not in used]
    elif len(group) >= 4:
        # Fatal four way on non-crown-jewel PPVs (60% chance)
        if random.random() < FATAL_FOUR_WAY_RATE:
            ffw = group[:4]
            ffw_ids = [w.id for w in ffw]
            for wid in ffw_ids:
                used.add(wid)
            winner = max(ffw, key=lambda w: w.popularity + random.randint(-10, 10))
            seg = _book_match(
                db, show, show.world_id,
                wrestler_ids=ffw_ids,
                match_type="fatal_four_way",
                planned_winner_id=winner.id,
                planned_finish="pinfall",
                position=position,
                check_roster=False,
            )
            segments.append(seg)
            position += 1
            remaining = [w for w in remaining if w.id not in used]

    # Fill remaining slots with singles matches
    pairs = []
    pool = list(remaining)
    while pool and len(pairs) < 2:
        w1 = pool.pop(0)
        w2 = divisions.first_opponent(w1, pool, mixed)
        if w2 is not None:
            pool.remove(w2)
            pairs.append((w1, w2))
    for w1, w2 in pairs:
        used.add(w1.id)
        used.add(w2.id)
        w1_score = w1.popularity + random.randint(-20, 20)
        w2_score = w2.popularity + random.randint(-20, 20)
        planned_winner = w1 if w1_score >= w2_score else w2

        seg = _book_match(
            db, show, show.world_id,
            wrestler_ids=[w1.id, w2.id],
            match_type="singles",
            planned_winner_id=planned_winner.id,
            planned_finish="pinfall",
            position=position,
            check_roster=False,
        )
        segments.append(seg)
        position += 1

    # Opening promo for PPV
    if wrestlers:
        top = sorted(wrestlers, key=lambda w: w.popularity, reverse=True)[0]
        _book_promo_segment(
            db, show,
            description=f"{top.name} opens {ppv_event.name} with a championship address",
            position=0,
            wrestler_id=top.id,
            world_id=show.world_id,
            game_date=show.game_date,
            check_roster=False,
        )

    db.flush()
    return segments
