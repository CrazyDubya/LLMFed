"""
Career Goals Service — Goal creation, evaluation, and completion checks.

Extracted from wrestler_lifecycle_service.py (Group 2).
"""

import logging
from collections import defaultdict
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, ChampionshipDB, MatchParticipantDB,
    MatchDB, ShowDB, ShowSegmentDB, WrestlerPushDB,
    WrestlerGoalDB, WrestlerHistoryDB,
)
from game_service.lifecycle_constants import (
    GOAL_COMPLETE_MORALE_BONUS, GOAL_COMPLETE_SATISFACTION_BONUS,
    GOAL_FRUSTRATION_PER_WEEK, GOAL_FRUSTRATION_MORALE_THRESHOLD,
    GOAL_FRUSTRATION_MORALE_PENALTY, STANDING_GRIEVANCE_MORALE_FLOOR, GOAL_FRUSTRATION_ALIGNMENT_THRESHOLD,
    GOAL_FRUSTRATION_ALIGNMENT_SHIFT,
    GLASS_CEILING_WEEKS, GLASS_CEILING_FRUSTRATION_BONUS, TITLE_GOAL_TYPES,
    LOW_SATISFACTION_THRESHOLD, LOW_SATISFACTION_MORALE_PENALTY,
    HIGH_SATISFACTION_THRESHOLD, HIGH_SATISFACTION_MORALE_BONUS,
    GOAL_PROVE_MYSELF_POP, GOAL_LEGACY_THRESHOLD, GOAL_TOP_DRAW_RATING,
    GOAL_EARN_RESPECT_POP, GOAL_EARN_RESPECT_MORALE, GOAL_HEADLINE_POP,
)

logger = logging.getLogger(__name__)

_EXISTING_GOAL_STATUSES = ("active", "completed")


def load_career_goals_by_wrestler(db: Session, world_id: str) -> dict[str, list[WrestlerGoalDB]]:
    """Load active and completed goals for the world's active wrestlers in creation order."""
    rows = db.query(WrestlerGoalDB).join(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active,
        WrestlerGoalDB.status.in_(_EXISTING_GOAL_STATUSES),
    ).order_by(WrestlerGoalDB.id).all()
    by_wrestler = defaultdict(list)
    for goal in rows:
        by_wrestler[goal.wrestler_id].append(goal)
    return by_wrestler


def load_pushes_by_wrestler(db: Session, world_id: str) -> dict[str, list[WrestlerPushDB]]:
    """Load push records for the world's active wrestlers, oldest first."""
    rows = db.query(WrestlerPushDB).join(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active,
    ).order_by(WrestlerPushDB.created_at, WrestlerPushDB.id).all()
    by_wrestler = defaultdict(list)
    for push in rows:
        by_wrestler[push.wrestler_id].append(push)
    return by_wrestler


def load_ppv_main_event_wrestlers(db: Session, world_id: str, *,
                                 wrestler_id: str | None = None) -> set[str]:
    """Load competitors in the last completed wrestling bout of each PPV."""
    completed_bouts = db.query(
        ShowSegmentDB.match_id,
        func.row_number().over(
            partition_by=ShowSegmentDB.show_id, order_by=ShowSegmentDB.position.desc(),
        ).label("bout_rank"),
    ).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).join(
        MatchDB, MatchDB.id == ShowSegmentDB.match_id,
    ).filter(
        ShowDB.world_id == world_id,
        ShowDB.show_type == "ppv",
        MatchDB.world_id == world_id,
        MatchDB.is_completed,
        ShowSegmentDB.segment_type == "match",
        ShowSegmentDB.is_completed,
    ).subquery()
    competitors = db.query(MatchParticipantDB.wrestler_id).join(
        completed_bouts, completed_bouts.c.match_id == MatchParticipantDB.match_id,
    ).filter(
        completed_bouts.c.bout_rank == 1,
        MatchParticipantDB.role == "competitor",
    )
    if wrestler_id is not None:
        competitors = competitors.filter(MatchParticipantDB.wrestler_id == wrestler_id)
    return {wid for (wid,) in competitors.distinct()}


def create_wrestler_goals(db: Session, wrestler: GameWrestlerDB, game_date: str, *,
                          existing_goals: list[WrestlerGoalDB] | None = None):
    """Create structured goal records from the wrestler's career_goals JSON."""
    career_goals = cast(list[str] | None, wrestler.career_goals)
    if not career_goals:
        return
    existing_types: set[str]
    if existing_goals is None:
        existing_types = set(db.scalars(select(WrestlerGoalDB.goal_type).where(
            WrestlerGoalDB.wrestler_id == wrestler.id,
            WrestlerGoalDB.status.in_(_EXISTING_GOAL_STATUSES),
        )))
    else:
        existing_types = {cast(str, goal.goal_type) for goal in existing_goals}
    for goal_type in career_goals:
        if goal_type in existing_types:
            continue

        goal = WrestlerGoalDB(wrestler_id=wrestler.id, goal_type=goal_type, status="active", set_date=game_date)
        db.add(goal)
        existing_types.add(goal_type)
        # The old evaluation query saw newly added goals only with autoflush enabled.
        if existing_goals is not None and db.autoflush:
            existing_goals.append(goal)


def worn_down(morale: int | None, amount: int) -> int:
    """Morale after a week of something that just stays wrong. It never takes anyone below the floor."""
    now = unless_none(morale, 50)
    return min(now, max(STANDING_GRIEVANCE_MORALE_FLOOR, now - amount))


def evaluate_goals(db: Session, wrestler: GameWrestlerDB, game_date: str, *,
                   active_goals: list[WrestlerGoalDB] | None = None,
                   pushes: list[WrestlerPushDB] | None = None,
                   ppv_main_event_wrestlers: set[str] | None = None):
    """Check progress on all active goals. Returns list of completed goal types."""
    active = active_goals
    if active is None:
        active = db.query(WrestlerGoalDB).filter(
            WrestlerGoalDB.wrestler_id == wrestler.id,
            WrestlerGoalDB.status == "active",
        ).order_by(WrestlerGoalDB.id).all()

    if pushes is None:
        pushes = db.query(WrestlerPushDB).filter(
            WrestlerPushDB.wrestler_id == wrestler.id,
        ).order_by(WrestlerPushDB.created_at, WrestlerPushDB.id).all()

    push = pushes[0] if pushes else None
    tier_progress = _tier_progress(push)
    has_main_event_push = any(row.push_tier == "main_event" for row in pushes)
    if ppv_main_event_wrestlers is None and any(goal.goal_type == "main_event_ppv" for goal in active):
        ppv_main_event_wrestlers = load_ppv_main_event_wrestlers(db, wrestler.world_id, wrestler_id=wrestler.id)
    has_ppv_main_event = wrestler.id in (ppv_main_event_wrestlers or ())
    completed = []
    for goal in active:
        if _check_goal_completed(
            db, wrestler, goal, has_main_event_push=has_main_event_push,
            has_ppv_main_event=has_ppv_main_event,
        ):
            goal.status = "completed"
            goal.completed_date = game_date
            goal.progress = 100
            completed.append(goal.goal_type)

            wrestler.morale = min(100, unless_none(wrestler.morale, 50) + GOAL_COMPLETE_MORALE_BONUS)
            wrestler.satisfaction = min(100, unless_none(wrestler.satisfaction, 50) + GOAL_COMPLETE_SATISFACTION_BONUS)

            db.add(WrestlerHistoryDB(
                wrestler_id=wrestler.id,
                game_date=game_date,
                event_type="goal_completed",
                description=f"Achieved career goal: {goal.goal_type}",
            ))
        else:
            goal.progress = _estimate_goal_progress(db, wrestler, goal, tier_progress)

            # Frustration grows when stuck
            goal.frustration = min(100, (goal.frustration or 0) + GOAL_FRUSTRATION_PER_WEEK)

            if goal.frustration > GOAL_FRUSTRATION_MORALE_THRESHOLD:
                wrestler.morale = worn_down(wrestler.morale, GOAL_FRUSTRATION_MORALE_PENALTY)
                # Frustrated faces drift heel
                if wrestler.alignment == "face" and goal.frustration > GOAL_FRUSTRATION_ALIGNMENT_THRESHOLD:
                    wrestler.alignment_momentum = (wrestler.alignment_momentum or 0) + GOAL_FRUSTRATION_ALIGNMENT_SHIFT

    # Glass ceiling detection
    if push and (push.weeks_at_tier or 0) > GLASS_CEILING_WEEKS:
        title_goals = [g for g in active if g.goal_type in TITLE_GOAL_TYPES]
        for g in title_goals:
            g.frustration = min(100, (g.frustration or 0) + GLASS_CEILING_FRUSTRATION_BONUS)

    # Satisfaction influences morale
    sat = unless_none(wrestler.satisfaction, 50)
    if sat < LOW_SATISFACTION_THRESHOLD:
        wrestler.morale = worn_down(wrestler.morale, LOW_SATISFACTION_MORALE_PENALTY)
    elif sat > HIGH_SATISFACTION_THRESHOLD:
        wrestler.morale = min(100, unless_none(wrestler.morale, 50) + HIGH_SATISFACTION_MORALE_BONUS)

    return completed


def _check_goal_completed(db: Session, wrestler: GameWrestlerDB, goal: WrestlerGoalDB, *,
                          has_main_event_push: bool | None = None,
                          has_ppv_main_event: bool | None = None) -> bool:
    """Check if a specific goal has been achieved."""
    gt = goal.goal_type

    if gt in ("win_title", "become_champion", "win_first_title", "one_more_title_run"):
        # Check if wrestler currently holds any title
        champ = db.query(ChampionshipDB).filter(
            ChampionshipDB.current_holder_id == wrestler.id,
        ).first()
        return champ is not None

    if gt == "main_event_ppv":
        if has_ppv_main_event is not None:
            return has_ppv_main_event
        return wrestler.id in load_ppv_main_event_wrestlers(db, wrestler.world_id, wrestler_id=wrestler.id)

    if gt in ("have_5_star_match", "5_star_match"):
        best = db.query(MatchParticipantDB).join(MatchDB).filter(
            MatchParticipantDB.wrestler_id == wrestler.id,
            MatchDB.match_rating >= 4.8,
        ).first()
        return best is not None

    if gt == "defeat_rival":
        if goal.target_entity_id:
            # The wrestler must have beaten this specific rival — not just
            # won any match while the rival happened to exist elsewhere.
            rival_in_match = aliased(MatchParticipantDB)
            win = db.query(MatchParticipantDB).join(
                MatchDB, MatchParticipantDB.match_id == MatchDB.id,
            ).join(
                rival_in_match, rival_in_match.match_id == MatchDB.id,
            ).filter(
                MatchParticipantDB.wrestler_id == wrestler.id,
                MatchParticipantDB.is_winner,
                MatchDB.winner_id == wrestler.id,
                rival_in_match.wrestler_id == goal.target_entity_id,
            ).first()
            return win is not None
        return False

    if gt == "prove_myself":
        return (wrestler.popularity or 0) >= GOAL_PROVE_MYSELF_POP

    if gt in ("build_legacy", "cement_legacy"):
        return (wrestler.legacy_score or 0) >= GOAL_LEGACY_THRESHOLD

    if gt == "become_top_draw":
        return (wrestler.draw_rating or 0) >= GOAL_TOP_DRAW_RATING

    if gt in ("earn_respect", "prove_doubters_wrong"):
        return (wrestler.popularity or 0) >= GOAL_EARN_RESPECT_POP and (
            wrestler.morale or 0) >= GOAL_EARN_RESPECT_MORALE

    if gt == "make_it_to_main_event":
        if has_main_event_push is not None:
            return has_main_event_push
        push = db.query(WrestlerPushDB).filter(
            WrestlerPushDB.wrestler_id == wrestler.id,
            WrestlerPushDB.push_tier == "main_event",
        ).first()
        return push is not None

    if gt == "headline_biggest_show":
        return (wrestler.popularity or 0) >= GOAL_HEADLINE_POP

    return False


def _tier_progress(push: WrestlerPushDB | None) -> int:
    """0-100 progress toward main_event based on current push tier."""
    from game_service.booking_vision_service import PUSH_TIERS
    if not push or push.push_tier not in PUSH_TIERS:
        return 0
    rank = PUSH_TIERS.index(push.push_tier)
    return int((len(PUSH_TIERS) - 1 - rank) / (len(PUSH_TIERS) - 1) * 100)


def _estimate_goal_progress(db: Session, wrestler: GameWrestlerDB, goal: WrestlerGoalDB,
                            tier_progress: int) -> int:
    """Estimate 0-100 fractional progress toward a still-active goal."""
    gt = goal.goal_type

    if gt in ("win_title", "become_champion", "win_first_title", "one_more_title_run"):
        return tier_progress

    if gt == "main_event_ppv":
        return tier_progress

    if gt in ("have_5_star_match", "5_star_match"):
        best = db.query(MatchDB).join(MatchParticipantDB).filter(
            MatchParticipantDB.wrestler_id == wrestler.id,
            MatchDB.match_rating != None,  # noqa: E711
        ).order_by(MatchDB.match_rating.desc()).first()
        rating = best.match_rating if best else 0
        return int(max(0, min(100, (rating or 0) / 4.8 * 100)))

    if gt == "prove_myself":
        return int(max(0, min(100, (wrestler.popularity or 0) / GOAL_PROVE_MYSELF_POP * 100)))

    if gt in ("build_legacy", "cement_legacy"):
        return int(max(0, min(100, (wrestler.legacy_score or 0) / GOAL_LEGACY_THRESHOLD * 100)))

    if gt == "become_top_draw":
        return int(max(0, min(100, (wrestler.draw_rating or 0) / GOAL_TOP_DRAW_RATING * 100)))

    if gt in ("earn_respect", "prove_doubters_wrong"):
        pop_pct = max(0, min(100, (wrestler.popularity or 0) / GOAL_EARN_RESPECT_POP * 100))
        morale_pct = max(0, min(100, (wrestler.morale or 0) / GOAL_EARN_RESPECT_MORALE * 100))
        return int((pop_pct + morale_pct) / 2)

    if gt == "make_it_to_main_event":
        return tier_progress

    if gt == "headline_biggest_show":
        return int(max(0, min(100, (wrestler.popularity or 0) / GOAL_HEADLINE_POP * 100)))

    return goal.progress or 0
