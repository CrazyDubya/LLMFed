"""
Show simulation service — extracted from WorldTicker._simulate_show.

Contains all logic for simulating a single show: match simulation,
promo evaluation, card psychology, viewership, and news generation.
"""

from contextlib import contextmanager
import contextvars
import threading
import logging
import random
from functools import wraps
from typing import Callable, Iterator, List

from sqlalchemy.orm import Session

from game_service import card_spot, house_shows, lookups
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
_release_lock_for_llm_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "llmfed_release_lock_for_llm", default=False,
)


@contextmanager
def release_lock_for_llm_scope(enabled: bool = True) -> Iterator[None]:
    """Enable releasing DB write locks before LLM calls within this execution scope."""
    token = _release_lock_for_llm_var.set(enabled)
    try:
        yield
    finally:
        _release_lock_for_llm_var.reset(token)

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
    *,
    release_lock_for_llm: bool = False,
) -> dict:
    """Simulate a single show, running each match through the match engine.

    A show that was started live (``game_service.live_show_service``) picks up
    where the live night stopped, with any audibles still waiting. In a seeded
    world each segment runs on its own seed, so a live night with no audibles
    plays out exactly as the same show run whole.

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
    release_lock_for_llm = release_lock_for_llm or _release_lock_for_llm_var.get()
    if not _get_show_service().lock_open_show(db, show.id):
        return {"attendance": show.attendance, "overall_rating": show.overall_rating, "events": []}

    segments = card_segments(db, show)
    if not segments:
        return _cancel_show(db, show, log_event, "nothing booked", [])

    state = dict(show.live_state) if show.live_state else fresh_state()
    title_changes: List[GameNarrativeLogDB] = []
    events: List[str] = []
    while True:
        seg = next_segment(segments, state)
        if seg is None:
            break
        seg_events, title_change = run_segment(
            db, show, world, segments, seg, state, log_event,
            release_lock_for_llm=release_lock_for_llm,
        )
        events.extend(seg_events)
        if title_change is not None:
            title_changes.append(title_change)
        if state.pop("refresh_card", False):
            segments = card_segments(db, show)
    return finish_show(
        db, show, world, segments, state, log_event, title_changes, events,
        release_lock_for_llm=release_lock_for_llm,
    )


# ------------------------------------------------------------------
# Steps: one segment at a time, then the show's totals
# ------------------------------------------------------------------

def _angle_types() -> set[str]:
    from game_service.angle_service import ANGLE_SEGMENT_TYPES
    return ANGLE_SEGMENT_TYPES


def fresh_state() -> dict:
    """Where a show stands between segments. Stored on the show while it runs live."""
    return {
        "momentum": 50,  # Neutral start; a hot crowd carries forward
        "ratings": [],
        "done": [],
        "title_change_ids": [],
        "audibles": {},
        "log": [],
        "reactions": {},
        "reacted": {},
    }


def card_segments(db: Session, show: ShowDB) -> List[ShowSegmentDB]:
    """The show's booked segments in running order (open card slots aren't segments yet)."""
    return db.query(ShowSegmentDB).filter(
        ShowSegmentDB.show_id == show.id,
        ShowSegmentDB.slot.is_(None),
    ).order_by(ShowSegmentDB.position).all()


def next_segment(segments: List[ShowSegmentDB], state: dict):
    done = set(state.get("done", []))
    return next((s for s in segments if s.id not in done), None)


def _seeded(world: WorldDB, label: str):
    from game_service import rng
    return rng.seeded(rng.world_seed(world), label, world_id=world.id)


def _key(value: str) -> str:
    """An id without its world namespace, so a replay branch draws the same numbers."""
    from models import ids
    return ids.stable_key(value)


def _on_the_night(run: Callable) -> Callable:
    """Let a big night spend what the AI budget held back for it."""
    @wraps(run)
    def wrapped(db, show, world, *args, **kwargs):
        with llm_policy.show_time(db, world, show):
            return run(db, show, world, *args, **kwargs)
    return wrapped


@_on_the_night
def run_segment(
    db: Session, show: ShowDB, world: WorldDB, segments: List[ShowSegmentDB],
    seg: ShowSegmentDB, state: dict, log_event: Callable,
    *, release_lock_for_llm: bool = False,
):
    """Run one segment and move ``state`` on. Returns the segment's events and any title change."""
    release_lock_for_llm = release_lock_for_llm or _release_lock_for_llm_var.get()
    events: List[str] = []
    title_change = None
    alignment_turns: list[GameNarrativeLogDB] = []
    pending_promos = state.get("pending_promos", {})
    is_live = show.live_state is not None
    match_segments = [s for s in segments if s.segment_type == "match" and s.match_id]
    scratched_match_ids = state.get("scratched_match_ids", [])

    def play_pending_promos() -> None:
        _settle_pending_promos(db, show, segments, state, alignment_turns)

    with _seeded(world, f"show:{_key(show.id)}:seg:{_key(seg.id)}"):
        if seg.segment_type == "match" and seg.match_id:
            tournament_bookings = bookings_for_show(db, show)
            ratings = list(state["ratings"])
            momentum, events, title_change, scratched = _simulate_match_segment(
                db, seg, show, world, match_segments, len(match_segments),
                ratings, state["momentum"], _get_match_engine(), _get_storyline_service(),
                _get_match_aftermath(), log_event, tournament_bookings.get(seg.match_id),
                audible=(state.get("audibles") or {}).get(seg.id),
                alignment_turns=alignment_turns,
                before_match=play_pending_promos if pending_promos else None,
                release_lock_for_llm=release_lock_for_llm,
            )
            if scratched:
                state["scratched_match_ids"] = [*scratched_match_ids, seg.id]
            from game_service import trouble_service
            trouble_service.settle(db, seg, state, ratings, len(ratings) > len(state["ratings"]))
            state["momentum"] = momentum
            state["ratings"] = ratings
            match = db.get(MatchDB, seg.match_id)
            if match is not None and match.is_completed:
                from game_service import briefcase_service
                if briefcase_service.is_cash_in(match):
                    briefcase_service.settle(db, match, show, log_event)
                    state["momentum"] = min(85, state["momentum"] + 6)  # A cash-in blows the roof off
                elif briefcase_service.award(db, match, show, log_event) is None and \
                        briefcase_service.ai_after_match(db, world, show, match, segments, seg, log_event):
                    events.append(f"Briefcase cash-in at {show.name}!")
                    state["refresh_card"] = True
        elif seg.segment_type == "promo" and not seg.is_completed:
            if release_lock_for_llm and (
                llm_policy.allowed("promo") or llm_policy.allowed("promo_judge")
            ):
                db.commit()
            promo_rating = _evaluate_promo_segment(db, seg, show)
            ran = set(state["done"]).difference(scratched_match_ids)
            if (show.show_type == "ppv" and (is_live or match_segments)
                    and not any(match.id in ran for match in match_segments)):
                state["pending_promos"] = {**pending_promos, seg.id: promo_rating}
                if is_live:
                    seg.is_completed = True
                    seg.rating = promo_rating
            else:
                _complete_promo(db, seg, show, promo_rating, alignment_turns)
            # Good promos build show momentum
            if promo_rating >= 3.5:
                state["momentum"] = min(80, state["momentum"] + 4)
            elif promo_rating < 2.0:
                state["momentum"] = max(30, state["momentum"] - 3)
        elif seg.segment_type in _angle_types() and not seg.is_completed:
            from game_service import angle_service, surprise_service
            surprise_service.prepare(db, seg, show)
            angle_rating, angle_events = angle_service.run(db, seg, show, world.current_game_date, log_event)
            events.extend(angle_events)
            angle_rating, pop, pop_lines = surprise_service.reveal(db, seg, show, angle_rating, log_event)
            events.extend(pop_lines)
            if pop:
                state["momentum"] = min(85, state["momentum"] + pop)
            if angle_rating >= 3.5:
                state["momentum"] = min(80, state["momentum"] + 4)
            elif angle_rating < 2.0:
                state["momentum"] = max(30, state["momentum"] - 3)
    if alignment_turns:
        db.flush()
        state["alignment_turn_ids"] = state.get("alignment_turn_ids", []) + [turn.id for turn in alignment_turns]
    state["done"] = list(state["done"]) + [seg.id]
    return events, title_change


@_on_the_night
def finish_show(
    db: Session, show: ShowDB, world: WorldDB, segments: List[ShowSegmentDB], state: dict,
    log_event: Callable, title_changes: List[GameNarrativeLogDB], events: List[str],
    *, release_lock_for_llm: bool = False,
) -> dict:
    """The show's totals once every segment has run: rating, crowd, money, news and fan voice."""
    release_lock_for_llm = release_lock_for_llm or _release_lock_for_llm_var.get()
    from game_service import briefcase_service
    state.pop("refresh_card", None)
    briefcase_service.after_show(db, show)
    match_segments = [s for s in segments if s.segment_type == "match" and s.match_id]
    scratched_match_ids = set(state.get("scratched_match_ids", []))
    canceled = (show.show_type == "ppv" and match_segments
                and all(match.id in scratched_match_ids for match in match_segments))
    if canceled:
        pending_promos = state.pop("pending_promos", {})
        if show.live_state is not None:
            for seg in segments:
                if seg.id in pending_promos:
                    seg.is_completed = False
                    seg.rating = None
            show.live_state = {**state, "finished": True}
        return _cancel_show(db, show, log_event, "all matches scratched", events)

    if state.get("title_change_ids"):
        title_changes = db.query(GameNarrativeLogDB).filter(
            GameNarrativeLogDB.id.in_(state["title_change_ids"])).order_by(GameNarrativeLogDB.id).all() + title_changes
    turn_ids = state.get("alignment_turn_ids", [])
    turns = {turn.id: turn for turn in db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.id.in_(turn_ids),
    ).all()} if turn_ids else {}
    alignment_turns = [turns[turn_id] for turn_id in turn_ids if turn_id in turns]
    with _seeded(world, f"show:{_key(show.id)}:finish"):
        _settle_pending_promos(db, show, segments, state, alignment_turns)
        if show.live_state is not None:
            show.live_state = {**state, "finished": True}
        result = _finish_show(
            db, show, world, segments, list(state["ratings"]), log_event, title_changes, alignment_turns, events,
            release_lock_for_llm=release_lock_for_llm,
        )
    from game_service import interview_service  # its own random stream, after the show's rolls
    if release_lock_for_llm and llm_policy.allowed("post_match"):
        db.commit()
    interview_service.ai_after_show(db, world, show, segments, log_event)
    if release_lock_for_llm and llm_policy.allowed("post_match"):
        db.commit()
    return result


def _finish_show(
    db, show, world, segments, match_ratings, log_event, title_changes, alignment_turns, events,
    *, release_lock_for_llm: bool = False,
) -> dict:
    fed = db.query(GameFederationDB).filter(
        GameFederationDB.id == show.federation_id,
        GameFederationDB.world_id == show.world_id,
    ).first()
    prestige_factor = (fed.prestige if fed else 50) / 100
    match_segments = [s for s in segments if s.segment_type == "match" and s.match_id]

    # Calculate show overall rating
    show.is_completed = True
    card_bonus = _calculate_card_psychology_bonus(match_ratings)

    if match_ratings:
        show.overall_rating = round(
            sum(match_ratings) / len(match_ratings) + card_bonus, 1
        )
    else:
        show.overall_rating = round(2.5 * prestige_factor, 1)
    # Production values from the business office lift or dent every show a little.
    from game_service import business_office
    from game_service import culture_service
    lift = business_office.production_lift(db, show.federation_id) + culture_service.show_lift(db, show.federation_id)
    if lift:
        show.overall_rating = round(min(5.0, max(0.0, show.overall_rating + lift)), 1)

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
            if show.region and not house_shows.is_house(show):
                grow_show_market(fed, show.region, show.overall_rating, attendance / (show.capacity or 5000))

    # A celebrity guest: mainstream pull, their fee, and any trouble on air.
    try:
        from game_service import celebrity_service
        celebrity = celebrity_service.apply_to_show(db, show, fed, ticket_price)
        if celebrity is not None:
            attendance = show.attendance
            events.append(celebrity["line"])
            log_event("celebrity", celebrity["line"], [show.federation_id], 6 if celebrity["botched"] else 4)
    except Exception as e:
        logger.warning("Celebrity guest failed for show %s: %s", show.id, e)

    # Viewers segment by segment, ending on the TV rating.
    try:
        from game_service import quarter_hours
        quarter_hours.apply(db, show, segments, events)
    except Exception as e:
        logger.warning("Quarter-hour chart failed for show %s: %s", show.id, e)

    # A family sponsor walks the moment a hardcore match airs.
    if fed and match_segments:
        from game_service import business_office
        aired = db.query(MatchDB).filter(MatchDB.id.in_([s.match_id for s in match_segments])).all()
        business_office.after_show(db, show, aired)

    # A house show is off TV: it leaves prestige and the TV fans' mood alone.
    if fed and house_shows.is_house(show):
        show.audience_impact = house_shows.wrap_up(db, show, fed, segments, attendance)

    # Dynamic prestige adjustment based on show performance
    if fed and not house_shows.is_house(show):
        vs.update_federation_fanbase(db, fed, show)

    # Granular fan-segment tracking (casual/hardcore/family/smark/lapsed):
    # satisfaction, churn, and merch revenue by demographic.
    if (fed and not house_shows.is_house(show)
            and fed.fan_base_snapshot and fed.fan_base_snapshot.get("segments")):
        try:
            from game_service import fan_service
            fan_base = fan_service.fan_base_from_json(fed.fan_base_snapshot)
            avg_quality = sum(match_ratings) / len(match_ratings) if match_ratings else 2.5
            from game_service import show_reaction_service
            noticed = show_reaction_service.read(
                db, show, segments, title_changes=len(title_changes), turns=len(alignment_turns))
            impact = fan_service.process_show_impact(fan_base, {
                "match_quality": avg_quality,
                "star_power": card_draw,
                **{k: noticed[k] for k in ("storyline_quality", "spectacle", "surprise")},
            })
            fed.fan_base_snapshot = fan_service.fan_base_to_json(fan_base)
            merch = impact["merch_revenue_this_show"]
            # Who sold it: the roster's share follows popularity, alignment and
            # who worked tonight. Their cut comes out of the promotion's take.
            from game_service import merch_service
            worked_ids = {p.wrestler_id for p in db.query(MatchParticipantDB.wrestler_id).filter(
                MatchParticipantDB.match_id.in_([s.match_id for s in match_segments]))} if match_segments else set()
            paid = merch_service.after_show(db, fed, show.game_date, merch, worked_ids)
            fed.weekly_revenue += merch - paid
            show.audience_impact = {
                "merch_revenue": merch,
                "merch_paid_to_talent": paid,
                "noticed": noticed["reasons"],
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

    # Debut vignettes: a debut on this card, or one more vignette for the rest.
    try:
        from game_service import vignette_service
        events.extend(vignette_service.on_show(db, show, fed, segments, log_event))
    except Exception as e:
        logger.warning("Vignettes failed for show %s: %s", show.id, e)

    # Repackaged wrestlers: a fresh-start pop in their first match since.
    try:
        from game_service import repackage_service
        events.extend(repackage_service.on_show(db, show, fed, segments))
    except Exception as e:
        logger.warning("Repackage fresh starts failed for show %s: %s", show.id, e)

    # Record chases: news and an alert when someone on this card closes in on a record.
    try:
        from game_service import record_chase_service
        events.extend(record_chase_service.on_show(db, show, fed, segments))
    except Exception as e:
        logger.warning("Record chases failed for show %s: %s", show.id, e)

    # Milestones: a 100th match, a 50th win, five years with the promotion. Each fires once.
    try:
        from game_service import milestone_service
        events.extend(milestone_service.on_show(db, show, fed, segments))
    except Exception as e:
        logger.warning("Milestones failed for show %s: %s", show.id, e)

    # A referee's bad call is followed up once: a press item and, one-on-one, a rematch feud.
    try:
        from game_service import controversy_service
        events.extend(controversy_service.on_show(db, show, fed, segments))
    except Exception as e:
        logger.warning("Controversy follow-up failed for show %s: %s", show.id, e)

    # A benefit night: the gate goes to somebody who needs it.
    try:
        from game_service import benefit_service
        events.extend(benefit_service.on_show(db, show, fed, log_event))
    except Exception as e:
        logger.warning("Benefit failed for show %s: %s", show.id, e)

    # The athletic commission's inspector writes up a player's show.
    try:
        from game_service import commission_service
        events.extend(commission_service.on_show(db, show, fed, log_event))
    except Exception as e:
        logger.warning("Commission report failed for show %s: %s", show.id, e)

    # Generate news from show results
    try:
        news_svc = _get_news_service()
        news_svc.generate_show_news(
            db, show, match_ratings, fed, title_changes=title_changes, alignment_turns=alignment_turns,
        )
    except Exception as e:
        logger.error("News generation failed for show %s: %s", show.id, e, exc_info=True)

    # Letters for player wrestlers after big matches (deterministic, no LLM)
    try:
        from game_service import fan_voice_service
        fan_voice_service.write_fan_mail(db, show)
    except Exception as e:
        logger.warning("Fan mail failed for show %s: %s", show.id, e)

    log_event(
        "show",
        f"{show.name} drew {attendance} fans, TV: {show.tv_rating} (Rating: {show.overall_rating})",
        [show.federation_id],
        importance=6,
    )
    events.append(f"Show completed: {show.name} ({attendance} attendance, TV: {show.tv_rating})")
    _settle_picks(db, show)

    # Commit deterministic show state before LLM-backed commentary and fan reviews
    # so SQLite write locks are not held across LLM network I/O.
    _commentary_llm = release_lock_for_llm and llm_policy.allowed("commentary")
    _fan_review_llm = release_lock_for_llm and llm_policy.allowed("fan_review")
    if _commentary_llm or _fan_review_llm:
        db.commit()

    # The booth calls PPV and title matches as they happen; the rest are
    # called the first time someone watches them.
    _call_key_matches(db, show, fed, match_segments, world, commit=_commentary_llm)

    # What the fans thought (may invoke LLM)
    try:
        from game_service import fan_voice_service
        fan_voice_service.write_fan_reviews(db, show, fed)
    except Exception as e:
        logger.warning("Fan voice failed for show %s: %s", show.id, e)
    if _commentary_llm or _fan_review_llm:
        db.commit()

    return {
        "attendance": attendance,
        "overall_rating": show.overall_rating,
        "events": events,
    }


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _cancel_show(db: Session, show: ShowDB, log_event: Callable, reason: str, events: list[str]) -> dict:
    show.is_canceled = True
    show.attendance = 0
    show.gate_revenue = 0
    if show.show_type == "ppv":
        show.ppv_buys = 0
    event = f"Show canceled: {show.name} ({reason})"
    log_event("show", event, [show.federation_id])
    _settle_picks(db, show)
    return {"attendance": 0, "overall_rating": None, "events": [*events, event]}


def _settle_picks(db, show) -> None:
    """Score pick'em calls on the show. The leaderboard also settles any show it finds unscored."""
    from game_service import pickem_service

    pickem_service.settle_show(db, show)


def _call_key_matches(db, show, fed, match_segments, world, *, commit: bool = False) -> None:
    """Write commentary for this show's PPV and title matches. Never fails the show."""
    from game_service import commentary_service

    for seg in match_segments:
        match = lookups.by_id(db, MatchDB, seg.match_id)
        if not match or match.world_id != world.id or not match.is_completed or match.commentary:
            continue
        if not commentary_service.wants_eager_commentary(show, match):
            continue
        try:
            commentary_service.ensure_commentary(db, match, show=show, fed=fed, commit=commit)
        except Exception as e:
            logger.warning("Commentary failed for match %s: %s", match.id, e)


GO_LONG_WORTH = 3.0  # stars; stretching anything less makes it worse
GO_LONG_CONDITION = 6


def _simulate_match_segment(
    db, seg, show, world, match_segments, total_segments,
    match_ratings, show_momentum, me, sl_svc, aftermath, log_event, tournament_booking=None,
    *, alignment_turns, before_match=None, audible=None, release_lock_for_llm: bool = False,
) -> tuple[int, list[str], GameNarrativeLogDB | None, bool]:
    """Return updated momentum, events, any title change, and whether the match was scratched.

    ``audible`` is a live call made before the match (``game_service.live_show_service``):
    ``cut_short`` keeps it brief (rating held between 2.0 and 3.5, and a cold match can't
    cool the crowd); ``run_in`` has a wrestler interfere for one side; ``go_long`` stretches
    it, for better or worse; ``send_doctor`` keeps everyone in it from being injured.
    """
    events: List[str] = []
    match = lookups.by_id(db, MatchDB, seg.match_id)
    if match is not None and match.world_id != world.id:
        match = None
    if not match or match.is_completed:
        if match and before_match is not None:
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
    card_spot.place(match, seg)
    match.game_date = show.game_date

    # Pass show momentum to match engine
    match._show_momentum = show_momentum

    from game_service import cinematic_service, road_agent_service
    filmed = cinematic_service.plan(match) is not None  # already shot, so nothing called on the night can change it

    # Manager interference: a manager at ringside may tip the match early —
    # a successful attempt gives their client a momentum boost, a caught
    # attempt is just narrative color.
    ringside_managers = RingsideManagers(db)
    ringside_managers.expect(w.id for w in competitors)
    try:
        interference_boosts = {}
        for wrestler in ([] if filmed else competitors):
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
    kind = None if filmed else (audible or {}).get("kind")
    if kind == "run_in":
        boosts = dict(getattr(match, "_manager_interference", {}) or {})
        boosts[audible["for_wrestler_id"]] = boosts.get(audible["for_wrestler_id"], 0) + 25
        match._manager_interference = boosts

    if kind == "send_doctor":
        match._doctor_saves = []  # the match engine asks the doctor before anyone is hurt

    # A wrestler player who called their own match starts with the momentum their calls earned.
    from game_service import play_match_service
    called = {} if filmed else play_match_service.boosts(db, match)
    if called:
        boosts = dict(getattr(match, "_manager_interference", {}) or {})
        for wid, boost in called.items():
            boosts[wid] = boosts.get(wid, 0) + boost
        match._manager_interference = boosts

    from game_service import celebrity_service
    guest = None if filmed else celebrity_service.guest_for_match(db, show, match)
    match._guest = guest
    from game_service import adopted_town_service, ring_service
    match._adopted_ids = adopted_town_service.ids_at(db, show)
    match._ring = ring_service.ring_of(db, show.world_id, show.federation_id)

    title_change = None
    try:
        result = me.simulate_match_from_db(
            db, match, game_date=show.game_date, ringside_managers=ringside_managers,
        )
        if called:
            result.match_rating, lines = play_match_service.settle(db, match, result.match_rating)
            match.match_rating = result.match_rating
            for line, wid in lines:
                log_event("called_match", line, [wid], importance=4)
                events.append(line)
        if not filmed:
            result.match_rating, laid_out = road_agent_service.lay_out(db, show, match, result.match_rating)
            match.match_rating = result.match_rating
            if laid_out:
                events.append(laid_out)
        if kind == "cut_short" or (match.stipulation or "") == "Briefcase cash-in":
            result.match_rating = round(min(3.5, max(2.0, result.match_rating)), 2)
            result.duration_ticks = max(3, round((result.duration_ticks or 10) * 0.6))
            match.match_rating = result.match_rating
            match.duration_minutes = result.duration_ticks
        if guest is not None:
            result.match_rating, line = celebrity_service.settle_match(db, guest, result.match_rating)
            match.match_rating = result.match_rating
            log_event("celebrity_match", line, [guest["partner_id"]], importance=6)
            events.append(line)
        if kind == "go_long":
            _stretch(match, result, competitors)
        seg.is_completed = True
        seg.rating = result.match_rating
        crowd_read = getattr(result, "crowd_read", None)
        if crowd_read is not None and crowd_read.reaction != "mixed":
            seg.crowd_reaction = crowd_read.reaction
        else:
            seg.crowd_reaction = "pop" if result.crowd_heat > 60 else "mixed"
        if crowd_read is not None:
            for note in crowd_read.notes:
                events.append(note)
        seg.actual_duration_minutes = result.duration_ticks
        # Kickoff matches air free before the paid show and don't count toward its rating.
        if not (match.notes or {}).get("kickoff"):
            match_ratings.append(result.match_rating)

        # Update show momentum from this match's crowd heat
        # Good matches lift the crowd, bad ones cool them
        if result.crowd_heat > 60:
            show_momentum = min(80, show_momentum + 5)
        elif result.crowd_heat < 35 and kind != "cut_short":
            show_momentum = max(30, show_momentum - 5)
        if kind == "go_long":
            show_momentum = min(85, show_momentum + 3) if result.match_rating >= GO_LONG_WORTH else max(30, show_momentum - 3)
        if kind == "run_in":
            show_momentum = min(85, show_momentum + 4)  # A run-in wakes the crowd
            helper = db.get(GameWrestlerDB, audible["wrestler_id"])
            if helper is not None:
                helper.condition = max(0, (100 if helper.condition is None else helper.condition) - 3)
                beneficiary = db.get(GameWrestlerDB, audible["for_wrestler_id"])
                line = f"{helper.name} ran in at {show.name}" + (
                    f" to help {beneficiary.name}" if beneficiary else "")
                match.finish_description = ((match.finish_description or "").rstrip() + f" {line}.").strip()
                log_event("run_in", line, [helper.id, audible["for_wrestler_id"]], importance=5)
                events.append(line)

        # Process post-match consequences
        title_change = aftermath.process_match_aftermath(db, match, show.game_date, alignment_turns=alignment_turns)

        for wid in dict.fromkeys(getattr(match, "_doctor_saves", None) or []):
            hurt = next((w for w in competitors if w.id == wid), None)
            if hurt is not None:
                line = f"The doctor stepped in at {show.name} before {hurt.name} was badly hurt"
                log_event("doctor_stepped_in", line, [hurt.id], importance=4)
                events.append(line)

        # Character reactions — LLM-driven wrestlers react to match results
        if llm_policy.allowed("character_agency"):
            if release_lock_for_llm:
                db.commit()
            try:
                from game_service.character_agent import character_react
                winner = lookups.by_id(db, GameWrestlerDB, result.winner_id)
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
            if losers and not stable_svc.any_in_a_stable(db, [result.winner_id, *losers]):
                db.flush()
                losers = []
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

        # Check for storyline triggers from match result. Feuds don't end off TV.
        if not house_shows.is_house(show):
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


def _stretch(match: MatchDB, result, competitors: List[GameWrestlerDB]) -> None:
    """A match given more time: a good one gets better, a poor one drags, and everyone tires."""
    better = result.match_rating >= GO_LONG_WORTH
    result.match_rating = round(min(5.0, max(0.5, result.match_rating + (0.25 if better else -0.25))), 2)
    result.duration_ticks = round((result.duration_ticks or 10) * 1.4)
    match.match_rating, match.duration_minutes = result.match_rating, result.duration_ticks
    for wrestler in competitors:
        wrestler.condition = max(0, (100 if wrestler.condition is None else wrestler.condition) - GO_LONG_CONDITION)


def _settle_pending_promos(
    db: Session, show: ShowDB, segments: List[ShowSegmentDB], state: dict,
    alignment_turns: list[GameNarrativeLogDB],
) -> None:
    pending_promos = state.pop("pending_promos", {})
    for promo in segments:
        if promo.id in pending_promos:
            _complete_promo(db, promo, show, pending_promos[promo.id], alignment_turns)


def _complete_promo(
    db: Session, seg: ShowSegmentDB, show: ShowDB, rating: float, alignment_turns: list[GameNarrativeLogDB],
) -> None:
    turn = _simulate_promo_turn(db, seg, show)
    if turn is not None:
        alignment_turns.append(turn)
        seg.promo_turn_result = turn.description
    seg.is_completed = True
    seg.rating = rating
    if seg.promo_id:
        from game_service import promo_craft_service
        promo = db.get(PromoDB, seg.promo_id)
        if promo is not None:
            promo_craft_service.after_promo(db, promo.wrestler_id, rating)


def _simulate_promo_turn(db: Session, seg: ShowSegmentDB, show: ShowDB) -> GameNarrativeLogDB | None:
    if seg.promo_turn_alignment not in ("face", "heel") or not seg.promo_turn_wrestler_id:
        return None
    wrestler = db.query(GameWrestlerDB).filter_by(
        id=seg.promo_turn_wrestler_id, world_id=show.world_id,
    ).first()
    if wrestler is None or _get_show_service().promo_turn_eligibility_error(
        db, show, wrestler, seg.promo_turn_alignment, booked_by_federation_id=seg.booked_by_federation_id,
    ):
        return None
    return _get_match_aftermath().execute_alignment_turn(db, wrestler, seg.promo_turn_alignment, show.game_date)


def _evaluate_promo_segment(db: Session, seg: ShowSegmentDB, show: ShowDB) -> float:
    """Evaluate a promo segment rating using promo_service when a wrestler is identifiable."""
    from game_service.promo_service import _evaluate_promo_quality

    wrestler_id = None

    # Try to get wrestler from linked promo
    if seg.promo_id:
        promo = lookups.by_id(db, PromoDB, seg.promo_id)
        if promo:
            # If the promo already has a quality rating, use it
            if promo.quality_rating is not None:
                return round(promo.quality_rating, 1)
            wrestler_id = promo.wrestler_id

    if wrestler_id:
        stats = lookups.one(db, WrestlerStatsDB, wrestler_id=wrestler_id)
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
