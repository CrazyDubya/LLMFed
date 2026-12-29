"""
Wrestler Lifecycle Service — aging, goals, politics, developmental,
legacy/HoF, physical identity & conditioning.

Goals: goal_service.py | Politics: politics_service.py | Data: lifecycle_constants.py
"""

import logging
import random
import re
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, GameFederationDB, ContractDB,
    ChampionshipDB, ChampionshipHistoryDB, MatchParticipantDB, MatchDB,
    ShowDB, ShowSegmentDB, WrestlerPushDB,
    GameNarrativeLogDB,
    MentorshipDB, CareerHighlightDB, HallOfFameDB,
    LifeEventDB, WorldDB,
)
from models.ids import stable_key
import game_service.lifecycle_constants as LC
from game_service.ticker_query_helpers import get_active_wrestlers

# Re-exports so existing imports from this module keep working
from game_service.goal_service import (          # noqa: F401
    create_wrestler_goals, evaluate_goals, _check_goal_completed,
)
from game_service.politics_service import (      # noqa: F401
    update_locker_room_dynamics, apply_politics_to_booking,
)

logger = logging.getLogger(__name__)


# -- Shared helpers ----------------------------------------------------------

def _get_wrestler_stats(db: Session, wrestler_id: str) -> Optional[WrestlerStatsDB]:
    """Fetch a wrestler's stats row (returns None if missing)."""
    return lookups.one(db, WrestlerStatsDB, wrestler_id=wrestler_id)


# -- Group 1: Aging, Physical Decline & Career Arc --------------------------

def update_career_phase(wrestler: GameWrestlerDB):
    """Derive career phase from age and peak_age."""
    age = wrestler.age or 25
    peak = wrestler.peak_age or 28
    exp = wrestler.experience_years or 0

    if exp < LC.CAREER_PHASE_ROOKIE_MAX_EXP:
        wrestler.career_phase = "rookie"
    elif age < peak + LC.CAREER_PHASE_RISING_OFFSET:
        wrestler.career_phase = "rising"
    elif age < peak + LC.CAREER_PHASE_PRIME_OFFSET:
        wrestler.career_phase = "prime"
    elif age < peak + LC.CAREER_PHASE_VETERAN_OFFSET:
        wrestler.career_phase = "veteran"
    else:
        wrestler.career_phase = "declining"


def age_wrestlers(db: Session, world_id: str, game_date: str):
    """Annual aging — run on Jan 1 each game year. Increments age, applies stat decay."""
    wrestlers = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active,
    ).all()

    for w in wrestlers:
        w.age = (w.age or 25) + 1
        w.experience_years = (w.experience_years or 0) + 1
        update_career_phase(w)

        peak = w.peak_age or 28
        if w.age > peak:
            stats = _get_wrestler_stats(db, w.id)
            if not stats:
                continue

            years_past = w.age - peak
            decline = min(years_past, LC.MAX_DECLINE_PER_YEAR)

            for attr in LC.EARLY_DECLINE_STATS:
                old = getattr(stats, attr, 50)
                setattr(stats, attr, max(LC.MIN_STAT_FLOOR, old - random.randint(1, decline)))

            if years_past > LC.LATE_DECLINE_YEARS_THRESHOLD:
                for attr in LC.LATE_DECLINE_STATS:
                    old = getattr(stats, attr, 50)
                    setattr(stats, attr, max(LC.MIN_STAT_FLOOR, old - random.randint(0, decline - 1)))

            for attr in LC.IMPROVING_STATS:
                old = getattr(stats, attr, 50)
                setattr(stats, attr, min(LC.MAX_STAT_CAP, old + random.randint(0, LC.IMPROVING_STAT_MAX_GAIN)))


def calculate_retirement_pressure(wrestler: GameWrestlerDB) -> int:
    """Calculate how likely a wrestler is to retire (replaces flat 1% random)."""
    rp = LC.RETIREMENT_PRESSURE
    pressure = 0
    phase = wrestler.career_phase or "prime"

    if phase == "declining":
        pressure += rp["declining_phase"]
    elif phase == "veteran":
        pressure += rp["veteran_phase"]

    if unless_none(wrestler.morale, 50) < rp["low_morale_threshold"]:
        pressure += rp["low_morale_bonus"]

    if wrestler.is_injured and (wrestler.age or 25) > rp["injured_age_threshold"]:
        pressure += rp["injured_bonus"]

    if unless_none(wrestler.popularity, 50) < rp["low_pop_threshold"] and (wrestler.age or 25) > rp["low_pop_age_threshold"]:
        pressure += rp["low_pop_bonus"]

    if (wrestler.age or 25) > rp["old_age_threshold"]:
        pressure += rp["old_age_bonus"]

    return pressure


def retire_wrestler(
    db: Session, wrestler: GameWrestlerDB, game_date: str,
) -> Tuple[List[ContractDB], List[ChampionshipDB]]:
    """Retire a wrestler, ending their active contracts and vacating their titles.

    Returns the terminated contracts and the vacated championships.
    """
    wrestler.is_active = False
    wrestler.retirement_date = game_date

    contracts = db.query(ContractDB).filter(
        ContractDB.wrestler_id == wrestler.id,
        ContractDB.status == "active",
    ).all()
    for contract in contracts:
        contract.status = "terminated"
        contract.end_date = game_date

    titles = vacate_wrestler_titles(db, wrestler, game_date, reason="retired")
    db.flush()
    return contracts, titles


def vacate_wrestler_titles(
    db: Session, wrestler: GameWrestlerDB, game_date: str, *, reason: str, federation_id: str | None = None,
) -> list[ChampionshipDB]:
    from sqlalchemy import or_
    titles_query = db.query(ChampionshipDB).filter(
        ChampionshipDB.world_id == wrestler.world_id,
        or_(
            ChampionshipDB.current_holder_id == wrestler.id,
            ChampionshipDB.current_holder2_id == wrestler.id,
        ),
    )
    open_reigns = db.query(ChampionshipHistoryDB).filter(
        or_(
            ChampionshipHistoryDB.wrestler_id == wrestler.id,
            ChampionshipHistoryDB.wrestler2_id == wrestler.id,
        ),
        ChampionshipHistoryDB.reign_end.is_(None),
    )
    if federation_id is not None:
        titles_query = titles_query.filter(ChampionshipDB.federation_id == federation_id)
    titles = titles_query.all()
    if federation_id is not None:
        if not titles:
            return titles
        open_reigns = open_reigns.filter(ChampionshipHistoryDB.championship_id.in_([title.id for title in titles]))
    for reign in open_reigns.all():
        reign.reign_end = game_date
        reign.how_lost = reason

    for title in titles:
        title.current_holder_id = None
        title.current_holder2_id = None
        title.current_holder_team_id = None
        title.current_reign_start = None
        title.defenses = 0

    return titles


def calculate_ring_rust_modifier(wrestler: GameWrestlerDB) -> float:
    """Ring rust modifier for match engine (0.85 - 1.0)."""
    rust = wrestler.ring_rust_days or 0
    if rust <= LC.RING_RUST_NO_PENALTY_DAYS:
        return 1.0
    return max(LC.RING_RUST_MIN_MODIFIER, 1.0 - (rust / LC.RING_RUST_DIVISOR))


def update_public_perception(wrestler: GameWrestlerDB) -> str:
    """Derive how the audience sees this wrestler right now.

    beloved/respected/controversial/forgotten/neutral — a summary label
    consumed by news and character-prompt flavor text.
    """
    pop = wrestler.popularity or 0
    breaks = wrestler.kayfabe_break_count or 0
    legacy = wrestler.legacy_score or 0

    if breaks >= 3 or (pop >= 60 and wrestler.alignment == "heel" and breaks >= 1):
        perception = "controversial"
    elif pop >= 75:
        perception = "beloved" if wrestler.alignment != "heel" else "controversial"
    elif pop < 15:
        perception = "forgotten"
    elif legacy >= 60 or (pop >= 40 and unless_none(wrestler.morale, 50) >= 60):
        perception = "respected"
    else:
        perception = "neutral"

    wrestler.public_perception = perception
    return perception


# -- Group 4: Developmental Pipeline ----------------------------------------

def assign_mentor(db: Session, federation: GameFederationDB,
                  protege: GameWrestlerDB, mentor: GameWrestlerDB,
                  game_date: str) -> Optional[MentorshipDB]:
    """Pair a young wrestler with a veteran who has something to teach them."""
    from game_service import mentorship_service as mentors
    stats = _get_wrestler_stats(db, mentor.id)
    skill = mentors.lesson(stats, _get_wrestler_stats(db, protege.id))
    if stats is None or skill is None:
        return None
    return mentors.make(db, federation, mentor.id, protege.id, game_date, skill, stats)


def auto_assign_mentors(db: Session, federation: GameFederationDB, game_date: str):
    """NPC federation auto-assigns mentors to unmentored rookies, one mentorship to a rookie."""
    contracts = db.query(ContractDB).filter(
        ContractDB.federation_id == federation.id,
        ContractDB.status == "active",
    ).all()
    wrestler_ids = [c.wrestler_id for c in contracts]
    if not wrestler_ids:
        return

    rookies = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(wrestler_ids),
        GameWrestlerDB.is_active,
        GameWrestlerDB.career_phase == "rookie",
    ).all()

    mentored_ids = set(
        m.protege_id for m in db.query(MentorshipDB).filter(
            MentorshipDB.federation_id == federation.id,
        ).all()
    )
    mentoring_ids = set(
        m.mentor_id for m in db.query(MentorshipDB).filter(
            MentorshipDB.federation_id == federation.id,
            MentorshipDB.is_active,
        ).all()
    )

    veterans = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id.in_(wrestler_ids),
        GameWrestlerDB.is_active,
        GameWrestlerDB.career_phase.in_(["veteran", "declining"]),
        GameWrestlerDB.is_injured.is_(False),
    ).all()

    for rookie in rookies:
        if rookie.id in mentored_ids:
            continue
        for vet in veterans:
            if vet.id in mentoring_ids:
                continue
            m = assign_mentor(db, federation, rookie, vet, game_date)
            if m:
                mentoring_ids.add(vet.id)
                mentored_ids.add(rookie.id)
                break


def check_debut_readiness(db: Session, wrestler: GameWrestlerDB) -> bool:
    """Check if a developmental wrestler is ready for a TV tryout."""
    push = db.query(WrestlerPushDB).filter(
        WrestlerPushDB.wrestler_id == wrestler.id,
        WrestlerPushDB.push_tier == "developmental",
    ).first()
    if not push or (push.weeks_at_tier or 0) < LC.DEBUT_MIN_WEEKS:
        return False

    stats = _get_wrestler_stats(db, wrestler.id)
    if not stats:
        return False

    avg_ring = sum(unless_none(getattr(stats, a, 50), 50) for a in LC.DEBUT_RING_STATS) / len(LC.DEBUT_RING_STATS)
    return avg_ring > LC.DEBUT_MIN_AVG_RING and (stats.psychology or 0) > LC.DEBUT_MIN_PSYCHOLOGY


def training_with_mentor(db: Session, wrestler_id: str, stat_name: str) -> int:
    """Enhanced training gain when wrestler has an active mentor.
    Returns bonus gain on top of base training."""
    mentorship = db.query(MentorshipDB).filter(
        MentorshipDB.protege_id == wrestler_id,
        MentorshipDB.is_active,
    ).first()
    if not mentorship:
        return 0

    bonus = 0
    if stat_name == mentorship.skill_focus:
        bonus = max(1, int(mentorship.mentor_bonus * LC.MENTOR_SPECIALTY_MULTIPLIER))
    elif stat_name == "psychology":
        bonus = LC.MENTOR_PSYCHOLOGY_BONUS

    if random.random() < LC.MENTOR_SELF_IMPROVE_CHANCE:
        mentor_stats = _get_wrestler_stats(db, mentorship.mentor_id)
        if mentor_stats and (mentor_stats.psychology or 0) < LC.MAX_STAT_CAP:
            mentor_stats.psychology = min(LC.MAX_STAT_CAP, unless_none(mentor_stats.psychology, 50) + 1)

    return bonus


# -- Group 5: Legacy, Hall of Fame & Nostalgia ------------------------------

def record_career_highlight(db: Session, wrestler_id: str, highlight_type: str,
                            description: str, game_date: str,
                            significance: int = 5, match_id: str = None):
    """Record a notable career moment."""
    db.add(CareerHighlightDB(
        wrestler_id=wrestler_id,
        highlight_type=highlight_type,
        description=description,
        game_date=game_date,
        significance=significance,
        match_id=match_id,
    ))


def check_match_highlights(db: Session, match: MatchDB, wrestler_id: str,
                           game_date: str):
    """Check if a match produced career highlights."""
    rating = match.match_rating or 0

    if rating >= LC.HIGHLIGHT_STAR_THRESHOLD:
        record_career_highlight(
            db, wrestler_id, "5_star_classic",
            f"A {rating}-star classic",
            game_date,
            significance=min(LC.HIGHLIGHT_MAX_SIGNIFICANCE,
                             int(rating * LC.HIGHLIGHT_SIGNIFICANCE_MULTIPLIER)),
            match_id=match.id,
        )

    if match.is_title_match and match.winner_id == wrestler_id:
        prev_reigns = db.query(ChampionshipHistoryDB).filter(
            ChampionshipHistoryDB.wrestler_id == wrestler_id,
        ).count()
        if prev_reigns <= 1:
            record_career_highlight(
                db, wrestler_id, "first_title_win",
                "Won their first championship",
                game_date, significance=8, match_id=match.id,
            )


def compute_legacy_score(db: Session, wrestler_id: str) -> int:
    """Compute a wrestler's legacy score from their career."""
    highlights = db.query(CareerHighlightDB).filter(
        CareerHighlightDB.wrestler_id == wrestler_id,
    ).count()

    reigns = db.query(ChampionshipHistoryDB).filter(
        ChampionshipHistoryDB.wrestler_id == wrestler_id,
    ).count()

    wrestler = lookups.by_id(db, GameWrestlerDB, wrestler_id)
    years = wrestler.experience_years or 0 if wrestler else 0

    participations = db.query(MatchParticipantDB).join(MatchDB).filter(
        MatchParticipantDB.wrestler_id == wrestler_id,
        MatchDB.is_completed,
        MatchDB.match_rating != None,
    ).all()
    avg_rating = (
        sum(unless_none(p.performance_rating, 3.0) for p in participations) / len(participations)
        if participations else 0
    )

    return int(
        (highlights * LC.LEGACY_HIGHLIGHT_WEIGHT)
        + (reigns * LC.LEGACY_REIGN_WEIGHT)
        + (avg_rating * LC.LEGACY_RATING_WEIGHT)
        + (years * LC.LEGACY_YEARS_WEIGHT)
    )


def hall_of_fame_eligible(db: Session, world_id: str) -> List[GameWrestlerDB]:
    """The retired whose careers clear the Hall of Fame's bar and aren't in it yet, biggest legacy first."""
    inducted_ids = set(
        h.wrestler_id for h in db.query(HallOfFameDB).filter(
            HallOfFameDB.world_id == world_id,
        ).all()
    )

    eligible = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active.is_(False),
        GameWrestlerDB.retirement_date != None,
    ).all()

    out = []
    for w in eligible:
        if w.id in inducted_ids:
            continue
        w.legacy_score = compute_legacy_score(db, w.id)
        if w.legacy_score > LC.HOF_MIN_LEGACY:
            out.append(w)
    return sorted(out, key=lambda w: (-w.legacy_score, stable_key(w.id)))


def hall_of_fame_ceremony(db: Session, world_id: str, game_date: str):
    """Annual Hall of Fame induction, by ballot, on April 1 each game year."""
    from game_service import season_service
    world = db.get(WorldDB, world_id)
    winner = season_service.decide_ballot(db, world, game_date) if world is not None else None
    best = db.get(GameWrestlerDB, winner) if winner else None
    if best and not best.is_hall_of_famer:
        best_score = best.legacy_score or 0
        best.is_hall_of_famer = True
        db.add(HallOfFameDB(
            world_id=world_id,
            wrestler_id=best.id,
            inducted_date=game_date,
            legacy_score=best_score,
        ))
        db.add(GameNarrativeLogDB(
            world_id=world_id,
            game_date=game_date,
            tick=0,
            event_type="hall_of_fame",
            description=f"HALL OF FAME: {best.name} inducted! (Legacy score: {best_score})",
            involved_entities=[best.id],
            importance=10,
        ))
        db.flush()
        return best
    return None


def apply_nostalgia_pop(wrestler: GameWrestlerDB, game_date: str,
                        last_appearance: str) -> int:
    """Apply a nostalgia popularity boost for a returning legend. Returns bonus amount."""
    if not last_appearance:
        return 0
    try:
        d1 = datetime.strptime(last_appearance, "%Y-%m-%d")
        d2 = datetime.strptime(game_date, "%Y-%m-%d")
        days_absent = (d2 - d1).days
    except (ValueError, TypeError):
        return 0

    if days_absent < LC.NOSTALGIA_MIN_DAYS_ABSENT or (wrestler.legacy_score or 0) < LC.NOSTALGIA_MIN_LEGACY:
        return 0

    pop_bonus = min(LC.NOSTALGIA_MAX_BONUS, (days_absent // LC.NOSTALGIA_DAYS_PER_UNIT) * LC.NOSTALGIA_PER_UNIT)
    wrestler.popularity = min(LC.MAX_STAT_CAP, unless_none(wrestler.popularity, 50) + pop_bonus)
    return pop_bonus


# -- Group 6: Physical Identity, Specialization & Conditioning --------------

def derive_body_type(height_cm: int, weight_kg: int) -> str:
    """Derive body_type from height and weight."""
    for threshold, btype in LC.BODY_TYPE_THRESHOLDS:
        if weight_kg < threshold:
            return btype
    return LC.BODY_TYPE_DEFAULT


def generate_physical_attributes() -> dict:
    """Generate height_cm, weight_kg, body_type for a wrestler."""
    height = random.randint(*LC.HEIGHT_RANGE)
    base_weight = int(height * LC.HEIGHT_WEIGHT_FACTOR + random.randint(*LC.WEIGHT_OFFSET_RANGE))
    weight = max(LC.WEIGHT_MIN, min(LC.WEIGHT_MAX, base_weight))
    return {
        "height_cm": height,
        "weight_kg": weight,
        "body_type": derive_body_type(height, weight),
    }


def calculate_body_modifier(attacker_weight: int, defender_weight: int) -> dict:
    """Calculate stat modifiers based on weight difference."""
    diff = (attacker_weight or 100) - (defender_weight or 100)
    if diff > LC.BODY_MOD_HEAVY_DIFF:
        return dict(LC.BODY_MOD_HEAVY)
    elif diff < -LC.BODY_MOD_HEAVY_DIFF:
        return dict(LC.BODY_MOD_LIGHT)
    return dict(LC.BODY_MOD_NEUTRAL)


def specialist_skill(*labels: str | None) -> str | None:
    """The specialist stat a match works, from its type or its stipulation text."""
    for label in labels:
        key = re.sub(r"[^a-z0-9]+", "_", (label or "").lower()).strip("_").removesuffix("_match")
        if key in LC.STIPULATION_SPECIALIST_MAP:
            return LC.STIPULATION_SPECIALIST_MAP[key]
    return None


def calculate_stipulation_bonus(stats: WrestlerStatsDB, stipulation: str) -> float:
    """Stipulation specialist bonus multiplier (1.0 - 1.5)."""
    if not stipulation:
        return 1.0
    attr = specialist_skill(stipulation)
    if not attr:
        return 1.0
    spec = getattr(stats, attr, 0) or 0
    return 1.0 + (spec / LC.STIPULATION_BONUS_DIVISOR)


def recover_injury(wrestler: GameWrestlerDB, game_date: str) -> bool:
    """Clear an active wrestler's injury once their return date arrives."""
    if not (wrestler.is_active and wrestler.is_injured and wrestler.injury_return_date
            and wrestler.injury_return_date <= game_date):
        return False
    from game_service import injuries
    plan = (wrestler.injury or {}).get("plan")
    rested = plan == "time_off"
    injuries.on_return(wrestler)
    wrestler.is_injured = False
    wrestler.injury_return_date = None
    if rested:
        # Time off they asked for: back fresh and glad of the break.
        from game_service.career_asks import TIME_OFF_RETURN_MORALE
        wrestler.condition = 100
        wrestler.morale = min(100, (wrestler.morale if wrestler.morale is not None else 75) + TIME_OFF_RETURN_MORALE)
    elif plan in ("suspended", "left_town"):
        # Sat at home or worked elsewhere: rested, not hurt.
        wrestler.condition = 100
    else:
        wrestler.condition = 70
    return True


def load_conditioning_data(db: Session, world_id: str, game_date: str):
    """Load stats and recent workload once for a world's active wrestlers."""
    stats = {
        row.wrestler_id: row for row in db.query(WrestlerStatsDB)
        .join(GameWrestlerDB, GameWrestlerDB.id == WrestlerStatsDB.wrestler_id)
        .filter(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active == True).all()
    }
    try:
        week_ago = (datetime.strptime(game_date, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return stats, {}

    counts = dict(
        db.query(MatchParticipantDB.wrestler_id, func.count())
        .join(GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id)
        .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .filter(
            GameWrestlerDB.world_id == world_id,
            GameWrestlerDB.is_active == True,
            MatchDB.is_completed,
            ShowDB.game_date >= week_ago,
            ShowDB.game_date <= game_date,
        ).group_by(MatchParticipantDB.wrestler_id).all()
    )
    return stats, counts


def update_conditioning(db: Session, wrestler: GameWrestlerDB, game_date: str, conditioning_data=None):
    """Update conditioning based on recent workload."""
    stats = (_get_wrestler_stats(db, wrestler.id) if conditioning_data is None
             else conditioning_data[0].get(wrestler.id))
    if not stats:
        return

    try:
        week_ago = (datetime.strptime(game_date, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return

    matches_this_week = conditioning_data[1].get(wrestler.id, 0) if conditioning_data is not None else (
        db.query(MatchParticipantDB)
        .join(MatchDB)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .filter(
            MatchParticipantDB.wrestler_id == wrestler.id,
            MatchDB.is_completed,
            ShowDB.game_date >= week_ago,
            ShowDB.game_date <= game_date,
        ).count()
    )

    cond = stats.conditioning_level if stats.conditioning_level is not None else LC.CONDITIONING_DEFAULT
    if matches_this_week >= LC.CONDITIONING_OVERWORK_THRESHOLD:
        cond = max(LC.CONDITIONING_MIN, cond - LC.CONDITIONING_OVERWORK_PENALTY)
    elif matches_this_week == 0 and not wrestler.is_injured:
        cond = min(LC.MAX_STAT_CAP, cond + LC.CONDITIONING_REST_GAIN)
    else:
        cond = min(LC.MAX_STAT_CAP, cond + LC.CONDITIONING_WORK_GAIN)
    stats.conditioning_level = cond


def grow_specialization(stats: WrestlerStatsDB, *labels: str | None):
    """Increase specialization from working a gimmick match, given its type and stipulation."""
    attr = specialist_skill(*labels)
    if attr:
        old = getattr(stats, attr, 0) or 0
        setattr(stats, attr, min(LC.MAX_STAT_CAP, old + LC.SPECIALIZATION_GROWTH))


# -- Group 7: Persona — Gimmick Evolution & Life Events --------------------

def tick_persona(db: Session, world_id: str, game_date: str):
    """Weekly persona tick: gimmick staleness, life events, gimmick evolution."""
    from game_service import persona_service

    wrestlers = get_active_wrestlers(db, world_id)
    backstories = persona_service.load_world_backstories(db, world_id)
    gimmicks = persona_service.load_world_active_gimmicks(db, world_id)
    life_events = persona_service.load_world_active_life_events(db, world_id)

    for wrestler in wrestlers:
        if wrestler.id not in backstories:
            persona_service.generate_backstory(db, wrestler)

        gimmick = gimmicks.get(wrestler.id)
        if not gimmick:
            persona_service.generate_initial_gimmick(db, wrestler, game_date)
            continue

        persona_service.tick_gimmick_staleness(db, wrestler, game_date, gimmick)
        persona_service.evolve_gimmick(db, wrestler, game_date, gimmick)

        if wrestler.is_npc:
            pressure = persona_service.check_repackaging_pressure(db, wrestler, gimmick)
            if pressure["pressure"] > 80:
                persona_service.execute_gimmick_change(
                    db, wrestler, game_date, pressure["reason"], gimmick
                )

        new_event = persona_service.generate_life_event(db, wrestler.id, world_id, game_date)

        active_events = life_events.get(wrestler.id, [])
        if new_event is not None:
            active_events.append(new_event)
        if len(active_events) > 1:
            # Morale and stability are clamped after each event; preserve their read order.
            active_events = db.query(LifeEventDB).filter(
                LifeEventDB.wrestler_id == wrestler.id, LifeEventDB.is_active,
            ).all()
        for event in active_events:
            persona_service.process_life_event_effects(db, event, game_date)
        backstory = backstories.get(wrestler.id)
        if not active_events and backstory is not None and \
                (backstory.personal_life_stability or 0) < persona_service.SETTLED_STABILITY:
            backstory.personal_life_stability = (backstory.personal_life_stability or 0) + 1

    db.flush()
