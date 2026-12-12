"""
Show simulation service — extracted from WorldTicker._simulate_show.

Contains all logic for simulating a single show: match simulation,
promo evaluation, card psychology, viewership, and news generation.
"""

import threading
import logging
import random
from typing import Callable, List

from sqlalchemy.orm import Session

from models.game_models import (
    GameFederationDB, GameWrestlerDB, WrestlerStatsDB,
    ShowDB, ShowSegmentDB, MatchDB, MatchParticipantDB,
    PromoDB, WorldDB, GameNarrativeLogDB,
)
from game_service import llm_policy
from game_service.inter_federation_service import grow_show_market
from game_service.manager_service import RingsideManagers, attempt_manager_interference
from game_service.promoter_tournament_service import bookings_for_show, settle_bout
from game_service.wrestler_lifecycle_service import recover_injury

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Service registry — replaces per-module globals with a single
# dict + accessor.  Tests can call ``_service_registry.clear()``
# to reset state between runs.
# ------------------------------------------------------------------


_service_registry: dict = {}
_service_lock = threading.Lock()

_SERVICE_LOADERS = {
    "match_engine": lambda: __import__("core_engine.match_engine", fromlist=["match_engine"]),
    "show_service": lambda: __import__("game_service.show_service", fromlist=["show_service"]),
    "storyline_service": lambda: __import__("game_service.storyline_service", fromlist=["storyline_service"]),
    "match_aftermath": lambda: __import__("core_engine.match_aftermath", fromlist=["match_aftermath"]),
    "news_service": lambda: __import__("game_service.news_service", fromlist=["news_service"]),
    "viewership_service": lambda: __import__("game_service.viewership_service", fromlist=["viewership_service"]),
    "stable_service": lambda: __import__("game_service.stable_service", fromlist=["stable_service"]),
}


def _get_service(name: str):
    """Thread-safe lazy service accessor with double-checked locking."""
    if name not in _service_registry:
        with _service_lock:
            if name not in _service_registry:
                loader = _SERVICE_LOADERS.get(name)
                if loader is None:
                    raise ValueError(f"Unknown service: {name}")
                _service_registry[name] = loader()
    return _service_registry[name]


def _get_match_engine():
    return _get_service("match_engine")


def _get_show_service():
    return _get_service("show_service")


def _get_storyline_service():
    return _get_service("storyline_service")


def _get_match_aftermath():
    return _get_service("match_aftermath")


def _get_news_service():
    return _get_service("news_service")


def _get_viewership_service():
    return _get_service("viewership_service")


def _get_stable_service():
    return _get_service("stable_service")


# ------------------------------------------------------------------
# Public entry point
# ------------------------------------------------------------------

def simulate_show(
    db: Session,
    show: ShowDB,
    world: WorldDB,
    log_event: Callable,
) -> dict:
    """Simulate a single show, running each match through the match engine.

    Parameters
    ----------
    db : Session
        Active database session.
    show : ShowDB
        The show to simulate (must be pending).
    world : WorldDB
        The current world.
    log_event : callable
        ``log_event(event_type, description, involved, importance)`` callback
        for recording narrative events.

    Returns
    -------
    dict with ``attendance``, ``overall_rating``, ``events`` list.
    """
    if not _get_show_service().lock_open_show(db, show.id):
        return {"attendance": show.attendance, "overall_rating": show.overall_rating, "events": []}

    segments = db.query(ShowSegmentDB).filter(
        ShowSegmentDB.show_id == show.id,
        ShowSegmentDB.slot.is_(None),
    ).order_by(ShowSegmentDB.position).all()
    if not segments:
        return _cancel_show(show, log_event, "nothing booked", [])

    me = _get_match_engine()
    sl_svc = _get_storyline_service()
    aftermath = _get_match_aftermath()

    fed = db.query(GameFederationDB).filter(
        GameFederationDB.id == show.federation_id,
        GameFederationDB.world_id == show.world_id,
    ).first()

    prestige_factor = (fed.prestige if fed else 50) / 100

    match_segments = [s for s in segments if s.segment_type == "match" and s.match_id]
    total_segments = len(match_segments)
    tournament_bookings = bookings_for_show(db, show) if match_segments else {}

    match_ratings: List[float] = []
    promo_ratings: list[tuple[ShowSegmentDB, float]] = []
    title_changes: list[GameNarrativeLogDB] = []
    alignment_turns: list[GameNarrativeLogDB] = []
    events: List[str] = []
    scratched_matches = 0
    waiting_for_match = show.show_type == "ppv" and bool(match_segments)
    pending_promo_turns: list[ShowSegmentDB] = []

    def play_promo_turn(seg: ShowSegmentDB) -> None:
        turn = _simulate_promo_turn(db, seg, show)
        if turn is not None:
            alignment_turns.append(turn)
            seg.promo_turn_result = turn.description

    def play_pending_promo_turns() -> None:
        nonlocal waiting_for_match
        waiting_for_match = False
        for promo in pending_promo_turns:
            play_promo_turn(promo)
        pending_promo_turns.clear()

    # Show momentum flows between segments — hot crowd carries forward
    show_momentum = 50  # Neutral start

    for seg in segments:
        if seg.segment_type == "match" and seg.match_id:
            show_momentum, seg_events, title_change, scratched = _simulate_match_segment(
                db, seg, show, world, match_segments, total_segments,
                match_ratings, show_momentum, me, sl_svc, aftermath, log_event,
                tournament_bookings.get(seg.match_id), alignment_turns=alignment_turns,
                before_match=play_pending_promo_turns if waiting_for_match else None,
            )
            if scratched:
                scratched_matches += 1
            events.extend(seg_events)
            if title_change is not None:
                title_changes.append(title_change)
        elif seg.segment_type == "promo" and not seg.is_completed:
            if waiting_for_match:
                pending_promo_turns.append(seg)
            else:
                play_promo_turn(seg)
            promo_rating = _evaluate_promo_segment(db, seg, show)
            promo_ratings.append((seg, promo_rating))
            # Good promos build show momentum
            if promo_rating >= 3.5:
                show_momentum = min(80, show_momentum + 4)
            elif promo_rating < 2.0:
                show_momentum = max(30, show_momentum - 3)

    if show.show_type == "ppv" and total_segments and scratched_matches == total_segments:
        return _cancel_show(show, log_event, "all matches scratched", events)

    for seg, promo_rating in promo_ratings:
        seg.is_completed = True
        seg.rating = promo_rating

    # The booth calls PPV and title matches as they happen; the rest are
    # called the first time someone watches them.
    _call_key_matches(db, show, fed, match_segments, world)

    # Calculate show overall rating
    show.is_completed = True
    card_bonus = _calculate_card_psychology_bonus(match_ratings)

    if match_ratings:
        show.overall_rating = round(
            sum(match_ratings) / len(match_ratings) + card_bonus, 1
        )
    else:
        show.overall_rating = round(2.5 * prestige_factor, 1)

    # --- Viewership model ---
    vs = _get_viewership_service()
    draw_context = vs.load_show_draw_context(db, show)
    card_draw = vs.calculate_card_draw(db, show, draw_context)

    # Attendance & gate revenue
    attendance, ticket_price, gate = vs.calculate_attendance(
        db, show, fed, card_draw,
    )
    show.attendance = attendance
    show.gate_revenue = gate

    # TV rating (weekly shows only)
    if show.show_type == "weekly" and fed:
        show.tv_rating = vs.calculate_tv_rating(db, show, fed, draw_context)

    # The weekly economy settles show proceeds against the budget.
    if fed:
        fed.weekly_revenue += gate
        if show.show_type == "ppv":
            ppv_buys = vs.calculate_ppv_buys(db, show, fed, card_draw)
            show.ppv_buys = ppv_buys
            fed.weekly_revenue += ppv_buys * 49.99
        else:
            if show.venue_cost and show.venue_cost > 0:
                fed.weekly_revenue -= show.venue_cost
            if show.region:
                grow_show_market(fed, show.region, show.overall_rating, attendance / (show.capacity or 5000))

    # Dynamic prestige adjustment based on show performance
    if fed:
        vs.update_federation_fanbase(db, fed, show)

    # Granular fan-segment tracking (casual/hardcore/family/smark/lapsed):
    # satisfaction, churn, and merch revenue by demographic.
    if fed and fed.fan_base_snapshot and fed.fan_base_snapshot.get("segments"):
        try:
            from game_service import fan_service
            fan_base = fan_service.fan_base_from_json(fed.fan_base_snapshot)
            avg_quality = sum(match_ratings) / len(match_ratings) if match_ratings else 2.5
            impact = fan_service.process_show_impact(fan_base, {
                "match_quality": avg_quality,
                "storyline_quality": 50,
                "star_power": card_draw,
                "spectacle": 70 if show.show_type == "ppv" else 40,
                "surprise": 30,
            })
            fed.fan_base_snapshot = fan_service.fan_base_to_json(fan_base)
            fed.weekly_revenue += impact["merch_revenue_this_show"]
            show.audience_impact = {
                "merch_revenue": impact["merch_revenue_this_show"],
                "segments": {
                    name: {
                        "population_delta": change["population_delta"],
                        "satisfaction_delta": change["satisfaction_delta"],
                    }
                    for name, change in impact["changes"].items()
                },
            }
        except Exception as e:
            logger.warning("Fan base tracking failed for show %s: %s", show.id, e)

    # Update wrestler draw ratings for everyone on the card
    for seg in segments:
        if seg.segment_type == "match" and seg.match_id:
            participants = draw_context.participants[seg.match_id]
            for p in participants:
                new_draw = vs.calculate_wrestler_draw(db, p.wrestler_id, draw_context)
                wrestler = draw_context.wrestlers.get(p.wrestler_id)
                if wrestler:
                    wrestler.draw_rating = round(new_draw, 1)

    # Generate news from show results
    try:
        news_svc = _get_news_service()
        news_svc.generate_show_news(
            db, show, match_ratings, fed, title_changes=title_changes, alignment_turns=alignment_turns,
        )
    except Exception as e:
        logger.error("News generation failed for show %s: %s", show.id, e, exc_info=True)

    # What the fans thought, and letters for player wrestlers after big matches
    try:
        from game_service import fan_voice_service
        fan_voice_service.write_fan_reviews(db, show, fed)
        fan_voice_service.write_fan_mail(db, show)
    except Exception as e:
        logger.warning("Fan voice failed for show %s: %s", show.id, e)

    log_event(
        "show",
        f"{show.name} drew {attendance} fans, TV: {show.tv_rating} (Rating: {show.overall_rating})",
        [show.federation_id],
        importance=6,
    )
    events.append(f"Show completed: {show.name} ({attendance} attendance, TV: {show.tv_rating})")

    return {
        "attendance": attendance,
        "overall_rating": show.overall_rating,
        "events": events,
    }


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _cancel_show(show: ShowDB, log_event: Callable, reason: str, events: list[str]) -> dict:
    show.is_canceled = True
    show.attendance = 0
    show.gate_revenue = 0
    if show.show_type == "ppv":
        show.ppv_buys = 0
    event = f"Show canceled: {show.name} ({reason})"
    log_event("show", event, [show.federation_id])
    return {"attendance": 0, "overall_rating": None, "events": [*events, event]}


def _call_key_matches(db, show, fed, match_segments, world) -> None:
    """Write commentary for this show's PPV and title matches. Never fails the show."""
    from game_service import commentary_service

    for seg in match_segments:
        match = db.query(MatchDB).filter(
            MatchDB.id == seg.match_id, MatchDB.world_id == world.id,
        ).first()
        if not match or not match.is_completed or match.commentary:
            continue
        if not commentary_service.wants_eager_commentary(show, match):
            continue
        try:
            commentary_service.ensure_commentary(db, match, show=show, fed=fed)
        except Exception as e:
            logger.warning("Commentary failed for match %s: %s", match.id, e)


def _simulate_match_segment(
    db, seg, show, world, match_segments, total_segments,
    match_ratings, show_momentum, me, sl_svc, aftermath, log_event, tournament_booking=None,
    *, alignment_turns, before_match=None,
) -> tuple[int, list[str], GameNarrativeLogDB | None, bool]:
    """Return updated momentum, events, any title change, and whether the match was scratched."""
    events: List[str] = []
    match = db.query(MatchDB).filter(
        MatchDB.id == seg.match_id, MatchDB.world_id == world.id,
    ).first()
    if not match or match.is_completed:
        if before_match is not None:
            before_match()
        if match and tournament_booking:
            settle_bout(db, show, tournament_booking, match)
        return show_momentum, events, None, False

    competitors = db.query(GameWrestlerDB).join(
        MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        MatchParticipantDB.match_id == match.id,
        MatchParticipantDB.role == "competitor",
        GameWrestlerDB.world_id == world.id,
    ).order_by(MatchParticipantDB.id).all()
    for wrestler in competitors:
        if recover_injury(wrestler, show.game_date):
            events.append(f"{wrestler.name} returns from injury")
    inactive = [w for w in competitors if not w.is_active]
    unavailable = inactive or [w for w in competitors if w.is_injured]
    if unavailable:
        match.winner_id = None
        match.finish_type = None
        names = ", ".join(w.name for w in unavailable)
        verb = "is" if len(unavailable) == 1 else "are"
        reason = "inactive" if inactive else "injured"
        description = f"Match cancelled at {show.name}: {names} {verb} {reason}."
        log_event("match_cancelled", description, [w.id for w in competitors], importance=5)
        events.append(description)
        if tournament_booking:
            settle_bout(db, show, tournament_booking, match, frozenset(
                w.id for w in competitors if not w.is_active or w.is_injured
            ))
        return show_momentum, events, None, True

    if before_match is not None:
        before_match()

    # Determine card position from segment index
    match_idx = match_segments.index(seg)
    if show.show_type == "ppv" and total_segments == 1:
        card_position = "main_event"
    elif match_idx == 0:
        card_position = "opener"
    elif match_idx == total_segments - 1:
        card_position = "main_event"
    elif match_idx == total_segments - 2 and total_segments > 2:
        card_position = "semifinal"
    else:
        card_position = "midcard"
    match.card_position = card_position
    match.game_date = show.game_date

    # Pass show momentum to match engine
    match._show_momentum = show_momentum

    # Manager interference: a manager at ringside may tip the match early —
    # a successful attempt gives their client a momentum boost, a caught
    # attempt is just narrative color.
    ringside_managers = RingsideManagers(db)
    try:
        interference_boosts = {}
        for wrestler in competitors:
            wid = wrestler.id
            _, manager = ringside_managers.resolve(wid)
            outcome = attempt_manager_interference(manager)
            if outcome.get("description"):
                events.append(outcome["description"])
            if outcome.get("success"):
                interference_boosts[wid] = 15
        match._manager_interference = interference_boosts
    except Exception as e:
        logger.debug("Manager interference check skipped: %s", e)

    title_change = None
    try:
        result = me.simulate_match_from_db(
            db, match, game_date=show.game_date, ringside_managers=ringside_managers,
        )
        seg.is_completed = True
        seg.rating = result.match_rating
        seg.crowd_reaction = "pop" if result.crowd_heat > 60 else "mixed"
        seg.actual_duration_minutes = result.duration_ticks
        match_ratings.append(result.match_rating)

        # Update show momentum from this match's crowd heat
        # Good matches lift the crowd, bad ones cool them
        if result.crowd_heat > 60:
            show_momentum = min(80, show_momentum + 5)
        elif result.crowd_heat < 35:
            show_momentum = max(30, show_momentum - 5)

        # Process post-match consequences
        title_change = aftermath.process_match_aftermath(db, match, show.game_date, alignment_turns=alignment_turns)

        # Character reactions — LLM-driven wrestlers react to match results
        if llm_policy.allowed("character_agency"):
            try:
                from game_service.character_agent import character_react
                winner = db.query(GameWrestlerDB).filter(
                    GameWrestlerDB.id == result.winner_id
                ).first()
                if winner:
                    event_type = "title_win" if match.is_title_match else "win"
                    reaction = character_react(
                        db, winner.id, event_type,
                        f"Defeated opponent via {result.finish_type}. "
                        f"Match rating: {result.match_rating:.1f} stars.",
                    )
                    if reaction:
                        log_event(
                            "character_reaction", reaction,
                            [winner.id], importance=4,
                        )
            except Exception:
                pass  # Character reactions are optional

        # Process stable effects from match result
        try:
            stable_svc = _get_stable_service()
            losers = [p.wrestler_id for p in db.query(MatchParticipantDB).filter(
                MatchParticipantDB.match_id == match.id,
                MatchParticipantDB.is_winner.is_(False),
            ).all()]
            for loser_id in losers:
                stable_svc.process_match_result_for_stables(
                    db, result.winner_id, loser_id,
                    world.id, show.game_date, commit=False,
                )
        except (ValueError, AttributeError) as e:
            logger.debug("Stable match processing skipped: %s", e)

        # Log post-match angle if one occurred
        if result.post_match_angle:
            angle = result.post_match_angle
            log_event(
                angle["type"],
                angle["description"],
                angle.get("attacker_ids", []) + [angle.get("victim_id") or angle.get("saved_id", "")],
                importance=7,
            )
            show_momentum = min(85, show_momentum + 8)  # Angles are hot

        # Check for storyline triggers from match result
        sl_svc.check_match_storyline_triggers(db, match, show.game_date)
    except Exception as e:
        # Leave the segment genuinely incomplete rather than inventing a
        # plausible-looking rating — a fabricated number here would silently
        # mask a real simulation bug as a mediocre-but-real match, and would
        # corrupt the show's overall_rating average with data that never
        # actually happened.
        logger.error(
            "Match simulation failed for match %s: %s",
            match.id, e, exc_info=True,
        )
        seg.is_completed = False
        seg.rating = None

    if tournament_booking:
        settle_bout(db, show, tournament_booking, match)

    return show_momentum, events, title_change, False


def _simulate_promo_turn(db: Session, seg: ShowSegmentDB, show: ShowDB) -> GameNarrativeLogDB | None:
    if seg.promo_turn_alignment not in ("face", "heel") or not seg.promo_turn_wrestler_id:
        return None
    wrestler = db.query(GameWrestlerDB).filter_by(
        id=seg.promo_turn_wrestler_id, world_id=show.world_id,
    ).first()
    if wrestler is None or _get_show_service().promo_turn_eligibility_error(db, show, wrestler, seg.promo_turn_alignment):
        return None
    return _get_match_aftermath().execute_alignment_turn(db, wrestler, seg.promo_turn_alignment, show.game_date)


def _evaluate_promo_segment(db: Session, seg: ShowSegmentDB, show: ShowDB) -> float:
    """Evaluate a promo segment rating using promo_service when a wrestler is identifiable."""
    from game_service.promo_service import _evaluate_promo_quality

    wrestler_id = None

    # Try to get wrestler from linked promo
    if seg.promo_id:
        promo = db.query(PromoDB).filter(PromoDB.id == seg.promo_id).first()
        if promo:
            # If the promo already has a quality rating, use it
            if promo.quality_rating is not None:
                return round(promo.quality_rating, 1)
            wrestler_id = promo.wrestler_id

    if wrestler_id:
        stats = db.query(WrestlerStatsDB).filter(
            WrestlerStatsDB.wrestler_id == wrestler_id
        ).first()
        # Use a placeholder content string for template promos
        content = seg.description or "Generic promo segment"
        return _evaluate_promo_quality(stats, content, is_player=False)

    # No identifiable wrestler — fall back to random
    return round(random.uniform(2.0, 4.5), 1)


def _calculate_card_psychology_bonus(ratings: list) -> float:
    """Calculate show rating bonus based on card flow."""
    if len(ratings) < 2:
        return 0.0

    bonus = 0.0

    # Good opener bonus
    if ratings[0] > 3.0:
        bonus += 0.2

    # Main event is highest rated
    if ratings[-1] == max(ratings):
        bonus += 0.3

    # Build: ratings generally increase toward main event
    if len(ratings) >= 3:
        mid_avg = sum(ratings[1:-1]) / len(ratings[1:-1])
        if ratings[-1] > mid_avg > ratings[0]:
            bonus += 0.2

    # Monotony penalty: all ratings within 0.5 of each other
    if max(ratings) - min(ratings) < 0.5 and len(ratings) >= 3:
        bonus -= 0.2

    return round(bonus, 1)
