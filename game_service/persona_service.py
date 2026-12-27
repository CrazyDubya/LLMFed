"""
Persona service — manages the duality between the real person and the wrestling character.

Handles: backstory generation, gimmick creation/evolution, life events,
persona collision detection, and migration of existing wrestlers.
"""

import random
import logging
from collections import defaultdict
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, WrestlerBackstoryDB, GimmickHistoryDB,
    LifeEventDB, WrestlerRelationshipDB,
)
from game_service.ticker_query_helpers import get_active_gimmick, get_active_wrestlers

logger = logging.getLogger(__name__)


def _active_world_persona_rows(db: Session, model, world_id: str):
    return db.query(model).join(
        GameWrestlerDB, GameWrestlerDB.id == model.wrestler_id,
    ).filter(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active)


def load_world_backstories(db: Session, world_id: str) -> dict[str, WrestlerBackstoryDB]:
    return {row.wrestler_id: row for row in _active_world_persona_rows(db, WrestlerBackstoryDB, world_id)}


def load_world_active_gimmicks(db: Session, world_id: str) -> dict[str, GimmickHistoryDB]:
    gimmicks = {}
    for row in _active_world_persona_rows(db, GimmickHistoryDB, world_id).filter(GimmickHistoryDB.is_active):
        wrestler_id = row.wrestler_id
        # Legacy data may have multiple active gimmicks; keep the point lookup's choice.
        gimmicks[wrestler_id] = get_active_gimmick(db, wrestler_id) if wrestler_id in gimmicks else row
    return gimmicks


def load_world_active_life_events(
    db: Session, world_id: str, *, min_severity: int | None = None,
) -> dict[str, list[LifeEventDB]]:
    query = _active_world_persona_rows(db, LifeEventDB, world_id).filter(LifeEventDB.is_active)
    if min_severity is not None:
        query = query.filter(LifeEventDB.severity >= min_severity)
    events = defaultdict(list)
    for row in query:
        events[row.wrestler_id].append(row)
    return events


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ARCHETYPES = [
    "monster_heel", "underdog_face", "cocky_technician", "silent_assassin",
    "cult_leader", "comedy_act", "anti_hero", "legacy", "patriot", "daredevil",
]

FAMILY_SITUATIONS = [
    "single", "married", "married_with_kids", "divorced", "divorced_with_kids",
    "long_term_relationship", "estranged_family", "close_family",
]

PRE_WRESTLING_CAREERS = [
    "bouncer", "amateur_wrestler", "football_player", "military",
    "teacher", "construction_worker", "personal_trainer", "martial_artist",
    "actor", "nothing_went_straight_to_wrestling", "college_athlete",
    "firefighter", "security_guard", "stunt_performer",
]

MOTIVATIONS = [
    "passion", "money", "legacy", "escape", "family_tradition",
    "prove_doubters_wrong", "artistic_expression", "fame", "competition",
]

TEMPERAMENTS = ["calm", "volatile", "anxious", "steady", "brooding", "cheerful"]

ORIGIN_TEMPLATES = [
    "Grew up in {hometown}, the {child_pos} of {family_size} siblings. {motivation_story}",
    "A {pre_career} from {hometown} who found wrestling after {turning_point}.",
    "Born into a wrestling family in {hometown}. The business is in their blood.",
    "Came from nothing in {hometown}. Wrestling was the only way out.",
    "{pre_career} turned wrestler. Left everything behind in {hometown} to chase the dream.",
    "Trained in a barn in {hometown}. Nobody gave them a chance. They took it anyway.",
]

TURNING_POINTS = [
    "a chance encounter at a local show",
    "losing everything in their previous career",
    "being told they'd never amount to anything",
    "watching wrestling as a kid and never letting go of the dream",
    "a friend dared them to try out at a local school",
    "recovering from a serious injury and needing a new purpose",
]

MOTIVATION_STORIES = {
    "passion": "Fell in love with wrestling watching late-night TV and never looked back.",
    "money": "Saw the paychecks and knew this was the ticket to a better life.",
    "legacy": "Determined to carry on the family name in the business.",
    "escape": "Wrestling was the way out of a life that was going nowhere.",
    "family_tradition": "Third generation. There was never really another option.",
    "prove_doubters_wrong": "Everyone said they couldn't. That was all the motivation they needed.",
    "artistic_expression": "Saw wrestling as storytelling with the body. An art form.",
    "fame": "Wanted to be known. Wanted the crowd. Wanted the spotlight.",
    "competition": "Needed to compete. Needed to win. Needed to be the best.",
}

ARCHETYPE_DESCRIPTIONS = {
    "monster_heel": "An unstoppable force of destruction who dominates opponents through sheer power and intimidation.",
    "underdog_face": "The scrappy fighter who never gives up, always finding a way back when all seems lost.",
    "cocky_technician": "A supremely skilled wrestler who knows exactly how good they are and makes sure everyone else does too.",
    "silent_assassin": "Says nothing, but their actions in the ring speak volumes. Clinical, efficient, terrifying.",
    "cult_leader": "A charismatic manipulator who draws followers with ideology and fear.",
    "comedy_act": "Entertainment incarnate. They might not win every match, but they always win the crowd.",
    "anti_hero": "Rejects labels. Fights for themselves. The crowd loves them anyway.",
    "legacy": "Carries the weight of a family name and the expectations that come with it.",
    "patriot": "Fights for something bigger than themselves. The people's champion.",
    "daredevil": "No fear, no limits. Will do anything to deliver the most spectacular moments.",
}

ARCHETYPE_VOICE_STYLES = {
    "monster_heel": {
        "vocabulary": "simple", "cadence": "slow_burn", "speech_patterns": [
            "growling", "short_sentences"], "promo_tempo": "menacing"}, "underdog_face": {
                "vocabulary": "simple", "cadence": "emotional", "speech_patterns": [
                    "passionate", "rising_intensity"], "promo_tempo": "building"}, "cocky_technician": {
                        "vocabulary": "elaborate", "cadence": "precise", "speech_patterns": [
                            "condescending", "technical_references"], "promo_tempo": "controlled"}, "silent_assassin": {
                                "vocabulary": "minimal", "cadence": "staccato", "speech_patterns": [
                                    "whisper", "one_liners"], "promo_tempo": "sparse"}, "cult_leader": {
                                        "vocabulary": "academic", "cadence": "hypnotic", "speech_patterns": [
                                            "preaching", "third_person"], "promo_tempo": "methodical"}, "comedy_act": {
                                                "vocabulary": "street", "cadence": "rapid_fire", "speech_patterns": [
                                                    "self_deprecating", "pop_culture"], "promo_tempo": "erratic"}, "anti_hero": {
                                                        "vocabulary": "street", "cadence": "conversational", "speech_patterns": [
                                                            "profane", "honest"], "promo_tempo": "aggressive"}, "legacy": {
                                                                "vocabulary": "elaborate", "cadence": "measured", "speech_patterns": [
                                                                    "respectful", "tradition_invoking"], "promo_tempo": "dignified"}, "patriot": {
                                                                        "vocabulary": "simple", "cadence": "rallying", "speech_patterns": [
                                                                            "inclusive", "motivational"], "promo_tempo": "aggressive"}, "daredevil": {
                                                                                "vocabulary": "street", "cadence": "rapid_fire", "speech_patterns": [
                                                                                    "excited", "cavalier"], "promo_tempo": "erratic"}, }

LIFE_EVENT_POOL = {
    "marriage": {
        "description": "{name} got married in a private ceremony.",
        "severity": 4,
        "morale": 15,
        "performance": 0,
        "public_chance": 0.6,
        "storyline_pot": False},
    "divorce": {
        "description": "{name} is going through a divorce.",
        "severity": 7,
        "morale": -20,
        "performance": -5,
        "public_chance": 0.4,
        "storyline_pot": True},
    "child_born": {
        "description": "{name} welcomed a new baby.",
        "severity": 5,
        "morale": 20,
        "performance": 0,
        "public_chance": 0.7,
        "storyline_pot": False},
    "death_in_family": {
        "description": "{name} lost a close family member.",
        "severity": 9,
        "morale": -25,
        "performance": -10,
        "public_chance": 0.5,
        "storyline_pot": True},
    "legal_trouble": {
        "description": "{name} is dealing with legal issues.",
        "severity": 6,
        "morale": -15,
        "performance": -3,
        "public_chance": 0.7,
        "storyline_pot": True},
    "personal_achievement": {
        "description": "{name} achieved a personal milestone outside of wrestling.",
        "severity": 3,
        "morale": 10,
        "performance": 2,
        "public_chance": 0.8,
        "storyline_pot": False},
    "substance_issue": {
        "description": "{name} has been struggling with substance abuse issues.",
        "severity": 8,
        "morale": -20,
        "performance": -15,
        "public_chance": 0.3,
        "storyline_pot": True},
    "public_controversy": {
        "description": "{name} is at the center of a public controversy.",
        "severity": 6,
        "morale": -10,
        "performance": -2,
        "public_chance": 1.0,
        "storyline_pot": True},
    "charity_work": {
        "description": "{name} made headlines for charitable work in their community.",
        "severity": 2,
        "morale": 10,
        "performance": 0,
        "public_chance": 0.9,
        "storyline_pot": False},
    "outside_media": {
        "description": "{name} appeared on a mainstream media program.",
        "severity": 3,
        "morale": 5,
        "performance": 0,
        "public_chance": 1.0,
        "storyline_pot": False},
    "financial_trouble": {
        "description": "{name} is reportedly dealing with financial difficulties.",
        "severity": 6,
        "morale": -15,
        "performance": -3,
        "public_chance": 0.3,
        "storyline_pot": True},
    "mental_health": {
        "description": "{name} has been open about mental health challenges.",
        "severity": 7,
        "morale": -10,
        "performance": -5,
        "public_chance": 0.4,
        "storyline_pot": True},
    "relationship_start": {
        "description": "{name} has entered a new relationship.",
        "severity": 3,
        "morale": 10,
        "performance": 0,
        "public_chance": 0.5,
        "storyline_pot": False},
    "relationship_end": {
        "description": "{name} recently went through a breakup.",
        "severity": 5,
        "morale": -10,
        "performance": -2,
        "public_chance": 0.3,
        "storyline_pot": False},
    "family_reconciliation": {
        "description": "{name} has reconnected with estranged family members.",
        "severity": 4,
        "morale": 15,
        "performance": 2,
        "public_chance": 0.4,
        "storyline_pot": False},
}

# Single source of truth for event polarity, derived from each event's own
# morale value — other modules (promo_service, news_service) previously
# each hand-maintained their own positive/negative type sets, and they'd
# drifted out of sync with each other and with this pool (e.g. news_service
# reported a wrestler's new relationship or media appearance with a
# "dealing with personal issues" headline).
POSITIVE_LIFE_EVENT_TYPES = frozenset(
    et for et, data in LIFE_EVENT_POOL.items() if data["morale"] >= 0
)
NEGATIVE_LIFE_EVENT_TYPES = frozenset(
    et for et, data in LIFE_EVENT_POOL.items() if data["morale"] < 0
)

LIFE_EVENT_WEEKS = 4       # how long an event weighs on someone
SETTLED_STABILITY = 70     # with nothing going on, a home life drifts back up to this, a point a week

# Ongoing struggles a negative life event weighs the real person down with.
# Tracked on WrestlerBackstoryDB.personal_struggles for as long as the
# originating event stays active.
STRUGGLE_LABELS = {
    "divorce": "divorce",
    "death_in_family": "grief",
    "legal_trouble": "legal_trouble",
    "substance_issue": "substance_abuse",
    "public_controversy": "public_scrutiny",
    "financial_trouble": "financial_pressure",
    "mental_health": "mental_health_struggle",
    "relationship_end": "heartbreak",
}


# ---------------------------------------------------------------------------
# Backstory generation
# ---------------------------------------------------------------------------

def generate_backstory(db: Session, wrestler: GameWrestlerDB) -> WrestlerBackstoryDB:
    """Create a WrestlerBackstoryDB with randomized but coherent origin."""
    hometown = wrestler.hometown or "parts unknown"
    motivation = random.choice(MOTIVATIONS)
    pre_career = random.choice(PRE_WRESTLING_CAREERS)
    family_sit = random.choice(FAMILY_SITUATIONS)
    age = wrestler.age or 25

    # Adjust family situation by age
    if age < 23:
        family_sit = random.choice(["single", "close_family", "estranged_family"])

    template = random.choice(ORIGIN_TEMPLATES)
    origin_story = template.format(
        hometown=hometown,
        child_pos=random.choice(["oldest", "youngest", "middle", "only child"]),
        family_size=random.randint(1, 5),
        motivation_story=MOTIVATION_STORIES.get(motivation, ""),
        pre_career=pre_career.replace("_", " "),
        turning_point=random.choice(TURNING_POINTS),
    )

    # Generate real personality (distinct from character traits)
    real_personality = {
        "temperament": random.choice(TEMPERAMENTS),
        "introversion": random.randint(10, 90),
        "ambition": random.randint(30, 100),
        "ego": random.randint(10, 90),
        "substance_risk": random.randint(0, 50),
        "media_savvy": random.randint(10, 90),
    }

    backstory = WrestlerBackstoryDB(
        wrestler_id=wrestler.id,
        origin_story=origin_story,
        family_situation=family_sit,
        pre_wrestling_career=pre_career,
        wrestling_motivation=motivation,
        real_personality=real_personality,
        personal_struggles=[],
        personal_life_stability=random.randint(50, 85),
    )
    db.add(backstory)
    db.flush()
    return backstory


# ---------------------------------------------------------------------------
# Gimmick generation
# ---------------------------------------------------------------------------

def _pick_archetype(wrestler):
    """Pick an archetype based on existing wrestler attributes."""
    alignment = wrestler.alignment or "face"

    # Weighted selection based on alignment
    if alignment == "heel":
        weights = {
            "monster_heel": 25, "cocky_technician": 25, "silent_assassin": 15,
            "cult_leader": 15, "anti_hero": 10, "comedy_act": 5,
            "legacy": 3, "patriot": 1, "daredevil": 5, "underdog_face": 1,
        }
    elif alignment == "face":
        weights = {
            "underdog_face": 25, "patriot": 15, "legacy": 15,
            "daredevil": 15, "anti_hero": 10, "comedy_act": 10,
            "cocky_technician": 5, "monster_heel": 2, "silent_assassin": 2,
            "cult_leader": 1,
        }
    else:
        weights = {a: 10 for a in ARCHETYPES}
        weights["anti_hero"] = 30

    archetypes = list(weights.keys())
    w = [weights[a] for a in archetypes]
    return random.choices(archetypes, weights=w, k=1)[0]


def generate_initial_gimmick(db: Session, wrestler: GameWrestlerDB,
                             game_date: str) -> GimmickHistoryDB:
    """Create the initial GimmickHistoryDB from existing wrestler data."""
    archetype = _pick_archetype(wrestler)

    description = wrestler.gimmick or ARCHETYPE_DESCRIPTIONS.get(archetype, "")
    voice_style = ARCHETYPE_VOICE_STYLES.get(archetype, {}).copy()

    # Add wrestler's catchphrase to voice style
    if wrestler.catchphrase:
        voice_style["catchphrases"] = [wrestler.catchphrase]

    gimmick = GimmickHistoryDB(
        wrestler_id=wrestler.id,
        gimmick_name=wrestler.name,
        archetype=archetype,
        description=description,
        origin_narrative=f"Debuted as a {archetype.replace('_', ' ')}.",
        alignment=wrestler.alignment or "face",
        voice_style=voice_style,
        visual_identity={},
        start_date=game_date,
        depth_score=random.randint(20, 60),
        effectiveness=random.randint(30, 70),
        staleness=0,
        fan_investment=max(10, wrestler.popularity // 2),
        is_active=True,
    )
    db.add(gimmick)

    # Update wrestler's character depth
    wrestler.character_depth = gimmick.depth_score
    db.flush()
    return gimmick


# ---------------------------------------------------------------------------
# Life events
# ---------------------------------------------------------------------------

def generate_life_event(db: Session, wrestler_id: str, world_id: str,
                        game_date: str) -> LifeEventDB:
    """Randomly generate a life event (~3% chance per call).

    Event probability is weighted by persona traits.
    """
    if random.random() > 0.03:
        return None

    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
    ).first()
    if not wrestler:
        return None

    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler_id,
    ).first()

    # Weight event types by persona
    real_personality = (backstory.real_personality if backstory else {}) or {}
    substance_risk = real_personality.get("substance_risk", 20)
    ambition = real_personality.get("ambition", 50)
    stability = unless_none(backstory.personal_life_stability if backstory else 70, 70)

    weights = {}
    for event_type, data in LIFE_EVENT_POOL.items():
        base_weight = 10
        if event_type == "substance_issue":
            base_weight = substance_risk // 5
        elif event_type == "personal_achievement":
            base_weight = ambition // 10
        elif event_type in ("divorce", "relationship_end"):
            base_weight = max(1, (100 - stability) // 10)
        elif event_type in ("marriage", "child_born", "relationship_start"):
            base_weight = stability // 10
        elif event_type == "financial_trouble":
            base_weight = max(1, (100 - stability) // 8)
        weights[event_type] = max(1, base_weight)

    event_type = random.choices(
        list(weights.keys()), weights=list(weights.values()), k=1
    )[0]
    template = LIFE_EVENT_POOL[event_type]

    is_public = random.random() < template["public_chance"]

    event = LifeEventDB(
        wrestler_id=wrestler_id,
        world_id=world_id,
        game_date=game_date,
        event_type=event_type,
        description=template["description"].format(name=wrestler.name),
        severity=template["severity"],
        is_public=is_public,
        morale_impact=template["morale"],
        performance_impact=template["performance"],
        storyline_potential=template["storyline_pot"],
        was_used_in_storyline=False,
        is_active=True,
    )
    db.add(event)

    label = STRUGGLE_LABELS.get(event_type)
    if label and backstory:
        struggles = list(backstory.personal_struggles or [])
        if label not in struggles:
            struggles.append(label)
            backstory.personal_struggles = struggles

    db.flush()

    logger.info("Life event '%s' for %s (public=%s)", event_type, wrestler.name, is_public)
    return event


def _weeks_between(start: str, today: str) -> int:
    return (date.fromisoformat(today[:10]) - date.fromisoformat(start[:10])).days // 7


def process_life_event_effects(db: Session, event: LifeEventDB, game_date: Optional[str] = None):
    """Apply a week of a life event to the wrestler. It weighs on them for ``LIFE_EVENT_WEEKS``, then it's over."""
    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == event.wrestler_id,
    ).first()
    if not wrestler:
        return

    # Apply morale impact (diminishing over time — event gets less fresh)
    if event.morale_impact:
        # Apply a fraction of the impact each tick (event is already active)
        delta = event.morale_impact // LIFE_EVENT_WEEKS  # Spread over the weeks it lasts
        wrestler.morale = max(0, min(100, wrestler.morale + delta))

    # Update backstory stability
    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler.id,
    ).first()
    if backstory:
        if event.severity >= 7:
            backstory.personal_life_stability = max(
                0, backstory.personal_life_stability - event.severity
            )
        elif event.morale_impact > 0:
            backstory.personal_life_stability = min(
                100, backstory.personal_life_stability + 2
            )

    # A small event is over the week it happens; anything else after LIFE_EVENT_WEEKS.
    today = game_date or event.game_date
    if event.severity <= 3 or _weeks_between(event.game_date, today) >= LIFE_EVENT_WEEKS - 1:
        event.is_active = False
        event.resolved_date = today

    if not event.is_active and backstory:
        label = STRUGGLE_LABELS.get(event.event_type)
        if label and label in (backstory.personal_struggles or []):
            # Only drop the label once no other active event of the same
            # type is still weighing on this wrestler.
            still_active = db.query(LifeEventDB).filter(
                LifeEventDB.wrestler_id == wrestler.id,
                LifeEventDB.event_type == event.event_type,
                LifeEventDB.is_active == True,
                LifeEventDB.id != event.id,
            ).first()
            if not still_active:
                backstory.personal_struggles = [
                    s for s in backstory.personal_struggles if s != label
                ]


# ---------------------------------------------------------------------------
# Gimmick staleness & evolution
# ---------------------------------------------------------------------------

def tick_gimmick_staleness(db: Session, wrestler: GameWrestlerDB, game_date: str,
                           gimmick: GimmickHistoryDB = None):
    """Increase gimmick staleness over time."""
    gimmick = gimmick or get_active_gimmick(db, wrestler.id)
    if not gimmick:
        return

    # Base staleness increase per week
    increment = 1

    # High popularity slows staleness
    if wrestler.popularity > 70:
        increment = max(0, increment - 1)

    # Low effectiveness accelerates it
    if gimmick.effectiveness < 30:
        increment += 1

    # High depth slows staleness (complex characters have more to explore)
    if gimmick.depth_score > 70:
        increment = max(0, increment - 1)

    gimmick.staleness = min(100, (gimmick.staleness or 0) + increment)

    # Staleness erodes effectiveness
    if gimmick.staleness > 60:
        gimmick.effectiveness = max(0, unless_none(gimmick.effectiveness, 50) - 1)


def check_repackaging_pressure(db: Session, wrestler: GameWrestlerDB,
                               gimmick: GimmickHistoryDB = None) -> dict:
    """Check if a wrestler needs a gimmick change. Returns pressure score and reason."""
    gimmick = gimmick or get_active_gimmick(db, wrestler.id)
    if not gimmick:
        return {"pressure": 0, "reason": "no_gimmick"}

    pressure = 0
    reasons = []

    staleness = gimmick.staleness or 0
    effectiveness = unless_none(gimmick.effectiveness, 50)
    fan_investment = unless_none(gimmick.fan_investment, 30)

    if staleness > 70:
        pressure += 30
        reasons.append("stale_gimmick")
    if effectiveness < 25:
        pressure += 30
        reasons.append("ineffective_character")
    if fan_investment < 15:
        pressure += 20
        reasons.append("fans_lost_interest")
    if wrestler.popularity < 20:
        pressure += 20
        reasons.append("low_popularity")
    if wrestler.morale < 25:
        pressure += 10
        reasons.append("low_morale")

    reason = reasons[0] if reasons else "none"
    return {"pressure": min(100, pressure), "reason": reason}


def execute_gimmick_change(db: Session, wrestler: GameWrestlerDB,
                           game_date: str, reason: str = None,
                           current: GimmickHistoryDB = None) -> GimmickHistoryDB:
    """Retire current gimmick and create a new one."""
    # Retire current gimmick
    current = current or get_active_gimmick(db, wrestler.id)

    old_name = None
    old_archetype = None
    if current:
        current.is_active = False
        current.end_date = game_date
        current.reason_for_change = reason or "repackaging"
        old_name = current.gimmick_name
        old_archetype = current.archetype

    # Pick a different archetype
    available = [a for a in ARCHETYPES if a != old_archetype]
    new_archetype = random.choice(available)

    voice_style = ARCHETYPE_VOICE_STYLES.get(new_archetype, {}).copy()

    new_gimmick = GimmickHistoryDB(
        wrestler_id=wrestler.id,
        gimmick_name=wrestler.name,  # Keep same ring name usually
        archetype=new_archetype,
        description=ARCHETYPE_DESCRIPTIONS.get(new_archetype, ""),
        origin_narrative=f"Reinvented as a {new_archetype.replace('_', ' ')} after {reason or 'creative direction'}.",
        alignment=wrestler.alignment,
        voice_style=voice_style,
        visual_identity={},
        start_date=game_date,
        depth_score=random.randint(20, 45),  # New gimmicks start less deep
        effectiveness=random.randint(40, 60),
        staleness=0,
        fan_investment=random.randint(20, 40),
        is_active=True,
    )
    db.add(new_gimmick)

    wrestler.gimmick_changes = (wrestler.gimmick_changes or 0) + 1
    wrestler.character_depth = new_gimmick.depth_score
    wrestler.gimmick = new_gimmick.description

    db.flush()

    # Generate news about the change
    try:
        from game_service.news_service import generate_gimmick_change_news
        generate_gimmick_change_news(
            db, wrestler.world_id, wrestler,
            old_name or "unknown", new_gimmick.gimmick_name, game_date,
        )
    except Exception as e:
        logger.warning("Failed to generate gimmick change news: %s", e)

    logger.info("Gimmick change for %s: %s -> %s (%s)",
                wrestler.name, old_archetype, new_archetype, reason)
    return new_gimmick


def evolve_gimmick(db: Session, wrestler: GameWrestlerDB, game_date: str,
                   gimmick: GimmickHistoryDB = None):
    """Subtle gimmick evolution: adjust depth and fan investment based on activity."""
    gimmick = gimmick or get_active_gimmick(db, wrestler.id)
    if not gimmick:
        return

    # Depth grows slowly with matches and promos
    if wrestler.last_booked_date == game_date:
        gimmick.depth_score = min(100, unless_none(gimmick.depth_score, 40) + 1)

    # Fan investment follows popularity trends
    if wrestler.popularity > 60:
        gimmick.fan_investment = min(100, unless_none(gimmick.fan_investment, 30) + 1)
    elif wrestler.popularity < 30:
        gimmick.fan_investment = max(0, unless_none(gimmick.fan_investment, 30) - 1)

    # Update wrestler's character depth to match
    wrestler.character_depth = gimmick.depth_score


# ---------------------------------------------------------------------------
# Collision detection
# ---------------------------------------------------------------------------

def detect_collision_events(db: Session, wrestler: GameWrestlerDB,
                            game_date: str) -> list:
    """Detect when real life and kayfabe conflict for a wrestler.

    Returns list of collision dicts: {type, description, severity}.
    """
    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler.id,
    ).first()

    active_events = db.query(LifeEventDB).filter(
        LifeEventDB.wrestler_id == wrestler.id,
        LifeEventDB.is_active,
        LifeEventDB.severity >= 7,
    ).all()

    def find_wrestler(wrestler_id):
        return db.query(GameWrestlerDB).filter(GameWrestlerDB.id == wrestler_id).first()

    return _detect_collisions(
        wrestler, backstory, active_events, _wrestler_relationships(db, wrestler.id), find_wrestler,
    )


def _wrestler_relationships(db: Session, wrestler_id: str):
    return db.query(WrestlerRelationshipDB).filter(
        (WrestlerRelationshipDB.wrestler1_id == wrestler_id) |
        (WrestlerRelationshipDB.wrestler2_id == wrestler_id),
    ).all()


def _relationship_collision(relationship: WrestlerRelationshipDB):
    real, kayfabe = relationship.real_relationship, relationship.kayfabe_alignment
    if real == "friends" and kayfabe == "rivals":
        return "friends_as_rivals", "{wrestler} and {other} are real friends booked as enemies", 5
    if real == "enemies" and kayfabe in ("allies", "tag_partners"):
        return "enemies_as_allies", "{wrestler} and {other} actually dislike each other but are booked as allies", 7
    return None


def detect_world_collision_events(db: Session, world_id: str):
    """Yield collision events in wrestler and legacy per-wrestler relationship order."""
    wrestlers = get_active_wrestlers(db, world_id)
    backstories = load_world_backstories(db, world_id)
    events = load_world_active_life_events(db, world_id, min_severity=7)
    rel = WrestlerRelationshipDB
    candidate_relationships = defaultdict(list)
    related_ids = set()
    for wrestler_id, relationship in db.query(GameWrestlerDB.id, rel).join(
        rel, (rel.wrestler1_id == GameWrestlerDB.id) | (rel.wrestler2_id == GameWrestlerDB.id),
    ).filter(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active):
        if _relationship_collision(relationship):
            candidate_relationships[wrestler_id].append(relationship)
            related_ids.update((relationship.wrestler1_id, relationship.wrestler2_id))

    wrestlers_by_id = {w.id: w for w in wrestlers}
    missing_ids = related_ids.difference(wrestlers_by_id)
    if missing_ids:
        # Opponents can be inactive; they still appear in the active wrestler's collision.
        wrestlers_by_id.update(
            (w.id, w) for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(missing_ids))
        )

    for wrestler in wrestlers:
        relationships = candidate_relationships.get(wrestler.id, ())
        if len(relationships) > 1:
            # Collision order determines which event gets each random roll in the ticker.
            relationships = _wrestler_relationships(db, wrestler.id)
        for collision in _detect_collisions(
            wrestler, backstories.get(wrestler.id), events.get(wrestler.id, ()),
            relationships, wrestlers_by_id.get,
        ):
            yield wrestler, collision


def _detect_collisions(wrestler, backstory, active_events, relationships, find_wrestler):
    collisions = []

    # 1. Personal crisis during active push
    if active_events and wrestler.popularity > 60:
        collisions.append({
            "type": "crisis_during_push",
            "description": f"{wrestler.name} is dealing with personal issues while in a top spot",
            "severity": max(e.severity for e in active_events),
        })

    # 2. Real relationships conflicting with kayfabe
    for rel in relationships:
        collision = _relationship_collision(rel)
        if not collision:
            continue
        kind, description, severity = collision
        other_id = rel.wrestler2_id if rel.wrestler1_id == wrestler.id else rel.wrestler1_id
        other = find_wrestler(other_id)
        if other:
            collisions.append({
                "type": kind,
                "description": description.format(wrestler=wrestler.name, other=other.name),
                "severity": severity,
            })

    # 3. Low personal stability + high kayfabe commitment = strain
    if backstory:
        stability = unless_none(backstory.personal_life_stability, 70)
        commitment = unless_none(wrestler.kayfabe_commitment, 50)
        if stability < 30 and commitment > 70:
            collisions.append({
                "type": "facade_cracking",
                "description": f"{wrestler.name}'s real life is falling apart but they're maintaining character",
                "severity": 8,
            })

    return collisions


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

def migrate_existing_wrestlers(db: Session, world_id: str):
    """Populate backstory and gimmick for wrestlers that don't have them."""
    wrestlers = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active,
    ).all()

    count = 0
    for wrestler in wrestlers:
        backstory = db.query(WrestlerBackstoryDB).filter(
            WrestlerBackstoryDB.wrestler_id == wrestler.id,
        ).first()
        if not backstory:
            generate_backstory(db, wrestler)
            count += 1

        gimmick = get_active_gimmick(db, wrestler.id)
        if not gimmick:
            generate_initial_gimmick(db, wrestler, "migration")

    db.flush()
    logger.info("Migrated %d wrestlers with persona data in world %s", count, world_id)
    return count
