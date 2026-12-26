"""
Match DB Integration

Extracted from match_engine.py — functions that bridge between the DB models
and the match simulation engine.  Includes ``simulate_match_from_db`` (the
main entry point used by world_ticker) and ``_generate_post_match_angle``.
"""

from game_service.divisions import PRONOUNS
import random
import logging
from typing import Optional, Dict, Any

from sqlalchemy import insert
from sqlalchemy.orm import Session

from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, MatchDB, MatchParticipantDB,
    MatchEventDB, ChampionshipDB,
)
from core_engine.match_constants import (
    STAMINA_WEAR_FACTOR, HEALTH_WEAR_FACTOR,
    INJURY_HEALTH_THRESHOLD, DEFAULT_INJURY_PRONE, INJURY_PRONE_DIVISOR,
    LOW_TRUST_THRESHOLD, LOW_TRUST_PENALTY_DIVISOR,
    MORALE_MODIFIER_BASE, MORALE_MODIFIER_RANGE,
    CONDITIONING_MODIFIER_BASE, CONDITIONING_MODIFIER_RANGE,
    FACTION_BEATDOWN_CHANCE, FACTION_SAVE_CHANCE,
    HIGHLIGHT_DAMAGE_THRESHOLD,
)
from game_service.manager_service import RingsideManagers
from core_engine import match_rules, move_names

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helper: Stat modifier calculation
# ---------------------------------------------------------------------------

def _build_stat_modifiers(morale: float, wrestler: GameWrestlerDB, conditioning: float) -> float:
    """Compute a combined stat modifier from morale, ring rust, and conditioning.

    Returns a multiplier (roughly 0.6-1.15) applied to all wrestler stats
    before a match simulation.
    """
    from game_service.wrestler_lifecycle_service import calculate_ring_rust_modifier

    # Morale affects performance: range MORALE_MODIFIER_BASE to BASE+RANGE
    stat_modifier = MORALE_MODIFIER_BASE + (morale / 100) * MORALE_MODIFIER_RANGE

    # Ring rust penalty for wrestlers who haven't competed recently
    stat_modifier *= calculate_ring_rust_modifier(wrestler)

    # Conditioning modifier
    cond_modifier = CONDITIONING_MODIFIER_BASE + (conditioning / 100) * CONDITIONING_MODIFIER_RANGE
    stat_modifier *= cond_modifier

    return stat_modifier


# ---------------------------------------------------------------------------
# Run a match from DB models
# ---------------------------------------------------------------------------

def simulate_match_from_db(
    db: Session,
    match: MatchDB,
    game_date: str = None,
    *,
    ringside_managers: Optional[RingsideManagers] = None,
):
    """Load match data from DB, simulate, and persist results.

    Returns a :class:`MatchResult`.
    """
    # Late imports to avoid circular dependency at module load time
    from core_engine.match_engine import (
        MatchSimulator, MatchParticipantState, ManagerContext, MatchResult,
    )

    participants_db = db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id,
        MatchParticipantDB.role == "competitor",
    ).all()

    if len(participants_db) < 2:
        return MatchResult(narrative_summary="Not enough competitors")

    # Older tag bookings stored the input position in the team column.
    if (match.match_type == "tag_team" and not match.is_completed
            and len(participants_db) == 4 and {p.team for p in participants_db} == {0, 1, 2, 3}):
        for participant in participants_db:
            participant.team //= 2

    from game_service.wrestler_lifecycle_service import calculate_stipulation_bonus

    # Fetch each participant's wrestler and stats rows once and reuse them
    # below, rather than re-querying per wrestler during setup or injury checks.
    participant_wrestler_ids = [p.wrestler_id for p in participants_db]
    wrestlers_by_id = {
        w.id: w for w in db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id.in_(participant_wrestler_ids),
        ).all()
    }
    stats_by_id = {
        s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(
            WrestlerStatsDB.wrestler_id.in_(participant_wrestler_ids),
        ).all()
    }

    # Body-weight modifiers are pairwise (attacker vs. defender), so they're
    # only well-defined for a two-person match — precompute both sides here.
    body_mods = {}
    if len(participants_db) == 2:
        from game_service.wrestler_lifecycle_service import calculate_body_modifier
        w_a = wrestlers_by_id.get(participants_db[0].wrestler_id)
        w_b = wrestlers_by_id.get(participants_db[1].wrestler_id)
        if w_a and w_b:
            body_mods[w_a.id] = calculate_body_modifier(w_a.weight_kg, w_b.weight_kg)
            body_mods[w_b.id] = calculate_body_modifier(w_b.weight_kg, w_a.weight_kg)

    interference_map = getattr(match, "_manager_interference", {})

    from game_service import moveset_service, ring_service
    changed_moves = moveset_service.chosen(db, match.world_id)
    ring_mods = ring_service.multipliers(getattr(match, "_ring", None))  # the ring the show put up

    # Build participant states with morale modifier
    participant_states = []
    for p in participants_db:
        wrestler = wrestlers_by_id.get(p.wrestler_id)
        stats = stats_by_id.get(p.wrestler_id)

        if not wrestler or not stats:
            continue

        morale = wrestler.morale if wrestler.morale is not None else 50
        conditioning = stats.conditioning_level if stats.conditioning_level is not None else 70
        stat_modifier = _build_stat_modifiers(morale, wrestler, conditioning)

        # Stipulation specialists get a boost in their match type (cage,
        # ladder, hardcore/tables-style bouts) — check both the match_type
        # (e.g. "cage", "ladder") and the display stipulation (e.g. "No DQ"),
        # since gimmick matches record the specialty in whichever field
        # actually carries it.
        stip_bonus = max(
            calculate_stipulation_bonus(stats, match.match_type),
            calculate_stipulation_bonus(stats, match.stipulation),
        )
        body_mod = body_mods.get(wrestler.id, {})
        interference_boost = interference_map.get(wrestler.id, 0)

        # Load signature moves
        sig_moves = []
        if wrestler.signature_moves:
            for sig in wrestler.signature_moves:
                if isinstance(sig, (list, tuple)) and len(sig) >= 3:
                    sig_moves.append(tuple(sig))

        # Load charisma style
        personality = wrestler.personality_traits or {}
        charisma_style = personality.get("charisma_style", "humble") if isinstance(personality, dict) else "humble"

        state = MatchParticipantState(
            wrestler_id=wrestler.id,
            name=wrestler.name,
            health=wrestler.condition,  # Current condition affects match health
            momentum=min(100.0, 50.0 + interference_boost),
            stats={
                "power": int(stats.power * stat_modifier * stip_bonus * body_mod.get("power", 1.0)),
                "technical": int(stats.technical * stat_modifier),
                "aerial": int(stats.aerial * stat_modifier * body_mod.get("aerial", 1.0)),
                "brawling": int(stats.brawling * stat_modifier * stip_bonus),
                "submission": int(stats.submission * stat_modifier),
                "stamina": int(stats.stamina * stat_modifier),
                "toughness": int(stats.toughness * stat_modifier * stip_bonus),
                "speed": int(stats.speed * stat_modifier * body_mod.get("speed", 1.0)),
                "charisma": int(stats.charisma * stat_modifier),
                "psychology": int(stats.psychology * stat_modifier),
                "selling": int(stats.selling * stat_modifier),
            },
            finisher_name=move_names.finisher_name(wrestler.finisher_name, wrestler.name,
                                                   getattr(wrestler, "finisher_type", None)),
            alignment=wrestler.alignment or "face",
            team=p.team,
            signature_moves=sig_moves,
            charisma_style=charisma_style,
            pronouns=PRONOUNS.get(getattr(wrestler, "gender", None) or "male", "he/him"),
            weight_kg=wrestler.weight_kg or 100,
            height_cm=wrestler.height_cm or 185,
            moves=moveset_service.of(wrestler.id, stats, changed_moves),
        )
        for name, times in ring_mods.items():
            state.stats[name] = int(state.stats[name] * times)
        participant_states.append(state)

    if len(participant_states) < 2:
        return MatchResult(narrative_summary="Not enough competitors with stats")

    if match.is_title_match and match.championship_id:
        holder_id = db.query(ChampionshipDB.current_holder_id).filter(
            ChampionshipDB.id == match.championship_id,
            ChampionshipDB.world_id == match.world_id,
        ).scalar()
        if holder_id is not None and all(p.wrestler_id != holder_id for p in participant_states):
            match.is_title_match = False
            match.championship_id = None

    # Filmed off site: settled on its story, with no ring, crowd or referee (game_service.cinematic_service).
    if (match.notes or {}).get("cinematic"):
        from game_service import cinematic_service
        from models.show_models import ShowDB as _FilmShow, ShowSegmentDB as _FilmSegment
        film_show = db.query(_FilmShow).join(_FilmSegment, _FilmSegment.show_id == _FilmShow.id).filter(
            _FilmSegment.match_id == match.id).first()
        return cinematic_service.film(db, match, participants_db, film_show)

    # Determine card position (may be set by world ticker, fallback to heuristic)
    card_position = getattr(match, "card_position", None) or "midcard"
    if match.is_title_match and card_position == "midcard":
        card_position = "main_event"

    # Load manager context for wrestlers at ringside
    managers = []
    try:
        if ringside_managers is None:
            ringside_managers = RingsideManagers(db)
        for p_state in participant_states:
            bond, mgr = ringside_managers.resolve(p_state.wrestler_id)
            if bond is not None and mgr is not None:
                managers.append(ManagerContext(
                    manager_id=mgr.id,
                    manager_name=mgr.name,
                    client_wrestler_id=p_state.wrestler_id,
                    interference_skill=mgr.interference_skill if mgr.interference_skill is not None else 50,
                    cunning=mgr.cunning if mgr.cunning is not None else 50,
                    specialization=bond.specialization or "all_around",
                ))
    except Exception:
        pass  # Manager integration is optional
    # A run-in the promoter booked goes first (game_service.interference_service).
    try:
        from game_service import interference_service
        booked = interference_service.context(db, match)
        if booked is not None:
            managers.insert(0, booked)
    except Exception as e:
        logger.warning("Booked interference failed for match %s: %s", match.id, e)

    # Calculate rivalry heat and trust between participants
    rivalry_heat = 0
    trust_penalty = 0.0
    first_pair_rel = None
    try:
        from models.game_models import WrestlerRelationshipDB
        if len(participant_states) >= 2 and match.world_id:
            w1, w2 = sorted([
                participant_states[0].wrestler_id,
                participant_states[1].wrestler_id,
            ])
            first_pair_rel = db.query(WrestlerRelationshipDB).filter(
                WrestlerRelationshipDB.world_id == match.world_id,
                WrestlerRelationshipDB.wrestler1_id == w1,
                WrestlerRelationshipDB.wrestler2_id == w2,
            ).first()
            if first_pair_rel:
                rivalry_heat = first_pair_rel.rivalry_heat or 0
                # Low trust = higher botch chance (wrestlers don't protect each other)
                trust = first_pair_rel.trust_level if first_pair_rel.trust_level is not None else 50
                if trust < LOW_TRUST_THRESHOLD:
                    trust_penalty = (LOW_TRUST_THRESHOLD - trust) / LOW_TRUST_PENALTY_DIVISOR
    except Exception:
        pass  # Rivalry heat is optional

    # Load frustration and morale for going-into-business checks
    try:
        from models.game_models import WrestlerGoalDB, WrestlerBackstoryDB
        participant_ids = [p_state.wrestler_id for p_state in participant_states]
        frustration_by_id = {}
        for goal in db.query(WrestlerGoalDB).filter(
            WrestlerGoalDB.wrestler_id.in_(participant_ids),
            WrestlerGoalDB.status == "active",
        ).all():
            wrestler_id = goal.wrestler_id
            if wrestler_id not in frustration_by_id:
                frustration_by_id[wrestler_id] = goal.frustration
            else:
                frustration_by_id[wrestler_id] = max(
                    frustration_by_id[wrestler_id], goal.frustration
                )
        backstories_by_id = {
            backstory.wrestler_id: backstory
            for backstory in db.query(WrestlerBackstoryDB).filter(
                WrestlerBackstoryDB.wrestler_id.in_(participant_ids),
            ).all()
        }
        for p_state in participant_states:
            wrestler = wrestlers_by_id.get(p_state.wrestler_id)
            if wrestler:
                p_state._morale = wrestler.morale if wrestler.morale is not None else 50
                # Get max frustration from active goals
                p_state._frustration = frustration_by_id.get(p_state.wrestler_id, 0)
                # Get ego from backstory
                backstory = backstories_by_id.get(p_state.wrestler_id)
                if backstory and backstory.real_personality:
                    p_state.stats["ego"] = backstory.real_personality.get("ego", 50)
    except Exception:
        pass  # Frustration/ego loading is optional

    # Show momentum passed via match attribute (set by world_ticker)
    show_momentum = getattr(match, "_show_momentum", 50)

    # Real venue capacity, for an accurate venue-atmosphere rating bonus
    # (matches have no direct show_id — reached via the booking segment).
    venue_capacity = None
    try:
        from models.show_models import ShowSegmentDB, ShowDB
        segment = db.query(ShowSegmentDB).filter(ShowSegmentDB.match_id == match.id).first()
        if segment:
            show = db.query(ShowDB).filter(ShowDB.id == segment.show_id).first()
            if show:
                venue_capacity = show.capacity
    except Exception:
        pass  # Venue lookup is optional — falls back to the momentum approximation

    # The referee working the match (game_service.referee_service): their habits change the odds.
    referee_trait = referee_name = None
    try:
        from game_service import referee_service
        from models.show_models import ShowDB as _Show, ShowSegmentDB as _Segment
        segment_for_ref = db.query(_Segment).filter(_Segment.match_id == match.id).first()
        show_for_ref = db.get(_Show, segment_for_ref.show_id) if segment_for_ref else None
        ref = referee_service.for_match(db, match, show_for_ref,
                                        segment_for_ref.position if segment_for_ref else None)
        referee_trait = ref.trait if ref else None
        referee_name = ref.name if ref else None
    except Exception as e:  # a referee is never worth losing the match over
        logger.warning("Referee lookup failed for match %s: %s", match.id, e)

    # Simulate
    simulator = MatchSimulator(
        planned_winner_id=match.winner_id,  # Pre-planned winner from booker
        planned_finish=match.finish_type,
        card_position=card_position,
        is_title_match=match.is_title_match,
        stipulation=match.stipulation,
        managers=managers,
        rivalry_heat=rivalry_heat,
        show_momentum=show_momentum,
        venue_capacity=venue_capacity,
        match_type=match.match_type,
        title_prestige=_title_prestige(db, match),
        story_stakes=_story_stakes(db, match, participant_states),
        referee_trait=referee_trait,
        guest=getattr(match, "_guest", None),
    )
    simulator._trust_penalty = trust_penalty

    # The crowd reads the people in front of it before the bell.
    crowd_read = None
    try:
        crowd_read = _read_crowd(db, match, wrestlers_by_id, participants_db, game_date)
        if crowd_read is not None:
            for p_state in participant_states:
                if p_state.wrestler_id in crowd_read.hometown_ids:
                    p_state.hometown_bonus = True
    except Exception as e:
        logger.debug("Crowd read skipped: %s", e)

    result = simulator.simulate(participant_states)

    if crowd_read is not None:
        from core_engine import crowd as crowd_mod
        result.crowd_heat = max(0, min(100, result.crowd_heat + crowd_read.heat_delta))
        result.match_rating = round(max(0.0, min(5.0, result.match_rating + crowd_read.rating_delta)), 2)
        result.crowd_read = crowd_read
        crowd_mod.apply_rejection(db, crowd_read)

    # Apply chemistry bonus from wrestler relationships (reuse pre-fetched pair)
    try:
        from core_engine.match_aftermath import chemistry_bonus_from_relationship
        if first_pair_rel is not None:
            chem_bonus = chemistry_bonus_from_relationship(first_pair_rel)
            if chem_bonus > 0:
                result.match_rating = round(
                    min(5.0, result.match_rating + chem_bonus), 1
                )
    except Exception:
        pass  # Chemistry bonus is optional enhancement

    # Persist results back to DB
    # Now and then the referee gets a pinfall wrong (game_service.officiating_service).
    if len(participants_db) == 2:
        try:
            from game_service import officiating_service
            officiating_service.apply(
                match, result, {p.wrestler_id: getattr(wrestlers_by_id.get(p.wrestler_id), "name", "")
                                for p in participants_db}, referee_name, referee_trait)
        except Exception as e:
            logger.warning("Officiating check failed for match %s: %s", match.id, e)
    match.winner_id = result.winner_id
    match.finish_type = result.finish_type
    match.finish_description = result.finish_description
    match.match_rating = result.match_rating
    match.crowd_heat = result.crowd_heat
    match.duration_minutes = result.duration_ticks  # 1 tick ≈ 1 minute
    match.is_completed = True
    try:
        from game_service import interference_service
        interference_service.record(match, result.spots)
    except Exception as e:
        logger.warning("Recording booked interference failed for match %s: %s", match.id, e)
    match.simulation_log = [
        {
            "tick": s.tick, "attacker": s.attacker_id, "defender": s.defender_id,
            "move": s.move_name, "move_type": s.move_type, "damage": s.damage,
            "reversed": s.was_reversed, "is_near_fall": s.is_near_fall,
            "is_finisher": s.is_finisher, "is_finish": s.is_finish,
            **({"is_signature": True} if s.is_signature else {}),
            "crowd_reaction": s.crowd_reaction,
            "highlight_tier": (3 if s.is_finisher or s.is_finish else
                               2 if (s.is_near_fall or s.was_reversed or s.is_signature
                                     or s.damage >= HIGHLIGHT_DAMAGE_THRESHOLD) else 1),
            "description": s.description,
            "is_botch": s.is_botch,
            "botch_severity": s.botch_severity,
            "is_shoot": s.is_shoot,
            **({"phase": s.phase} if s.phase else {}),
        }
        for s in result.spots
    ]
    if crowd_read is not None and (crowd_read.notes or crowd_read.reaction != "mixed"):
        notes = dict(match.notes or {})
        notes["crowd"] = {
            "reaction": crowd_read.reaction, "notes": crowd_read.notes,
            "heat_change": crowd_read.heat_delta, "rating_change": crowd_read.rating_delta,
            "repeat_count": crowd_read.repeat_count,
            **({"decider": True} if crowd_read.decider else {}),
        }
        match.notes = notes

    if result.story:
        match.notes = {**(match.notes or {}), "story": result.story}
    if result.order:
        match.notes = {**(match.notes or {}), "order": result.order}

    # Persist individual match events in a single bulk INSERT
    if result.spots:
        event_rows = [
            {
                "match_id": match.id,
                "tick": spot.tick,
                "acting_wrestler_id": spot.attacker_id,
                "target_wrestler_id": spot.defender_id,
                "event_type": spot.move_type,
                "description": spot.description,
                "crowd_reaction": spot.crowd_reaction,
                "heat_change": spot.heat_change,
                "momentum_change": 0,
                "damage": spot.damage,
            }
            for spot in result.spots
        ]
        db.execute(insert(MatchEventDB), event_rows)

    # Credit the winner, and in a tag match the winner's partner too
    winner = next((p for p in participants_db if p.wrestler_id == result.winner_id), None)
    for p in participants_db:
        p.is_winner = winner is not None and (
            p is winner or (match_rules.wins_as_side(match.match_type) and p.team is not None and p.team == winner.team)
        )
        p.performance_rating = result.match_rating

    # Wear on wrestlers' condition
    for p_state in participant_states:
        wrestler = wrestlers_by_id.get(p_state.wrestler_id)
        if wrestler:
            stamina_loss = int((100 - p_state.stamina) * STAMINA_WEAR_FACTOR)
            health_loss = int((100 - p_state.health) * HEALTH_WEAR_FACTOR)
            booked_condition = wrestler.condition
            wrestler.condition = max(0, wrestler.condition - stamina_loss - health_loss)

            # Injury risk check
            if p_state.health < INJURY_HEALTH_THRESHOLD:
                s = stats_by_id.get(wrestler.id)
                injury_prone = s.injury_prone if s else DEFAULT_INJURY_PRONE
                from game_service import injuries
                from models.game_models import WorldDB
                risk = injury_prone / INJURY_PRONE_DIVISOR * injuries.condition_risk(booked_condition) \
                    * injuries.law_risk(db.get(WorldDB, match.world_id) if match.world_id else None)
                if random.random() < risk and not doctor_steps_in(match, wrestler):
                    weeks = injuries.weeks_out()
                    # Use the match's actual game date for return date calculation
                    match_date = game_date or getattr(match, "game_date", None)
                    if not match_date and match.world_id:
                        from models.game_models import WorldDB
                        world = db.query(WorldDB).filter(WorldDB.id == match.world_id).first()
                        if world:
                            match_date = world.current_game_date
                    if not match_date:
                        logger.warning("No game_date available for injury return date; skipping return date")
                    taken = [s.move_type for s in result.spots if s.defender_id == wrestler.id and s.damage]
                    injuries.injure(wrestler, match_date, weeks, cause="match",
                                    part=injuries.body_part(taken))

    # Generate post-match angle (faction run-ins, beatdowns)
    result.post_match_angle = _generate_post_match_angle(
        db, match, result, participant_states
    )

    return result


DOCTOR_CONDITION = 10


def doctor_steps_in(match: MatchDB, wrestler: GameWrestlerDB) -> bool:
    """With the doctor at ringside (a live call), someone about to be injured is only worn down."""
    saves = getattr(match, "_doctor_saves", None)
    if saves is None:
        return False
    saves.append(wrestler.id)
    wrestler.condition = max(0, (wrestler.condition or 0) - DOCTOR_CONDITION)
    return True


def _generate_post_match_angle(
    db: Session, match: MatchDB, result,
    participants,
) -> Optional[Dict[str, Any]]:
    """Check if a post-match angle occurs — faction attacks, saves, etc."""
    from core_engine.match_engine import POST_MATCH_ATTACK, POST_MATCH_SAVE

    if not result.winner_id or not match.world_id:
        return None

    try:
        from models.game_models import StableMemberDB, StableDB, GameWrestlerDB

        loser_id = None
        for p in participants:
            if p.wrestler_id != result.winner_id:
                loser_id = p.wrestler_id
                break
        if not loser_id:
            return None

        # Check if winner is in a heel stable — faction beatdown chance
        winner_member = db.query(StableMemberDB).filter_by(
            wrestler_id=result.winner_id, is_active=True
        ).first()
        if winner_member:
            stable = db.query(StableDB).filter_by(
                id=winner_member.stable_id, is_active=True
            ).first()
            if stable and stable.alignment == "heel" and random.random() < FACTION_BEATDOWN_CHANCE:
                # Faction beatdown on the loser
                stablemates = db.query(StableMemberDB).filter_by(
                    stable_id=stable.id, is_active=True
                ).all()
                attacker_ids = [m.wrestler_id for m in stablemates if m.wrestler_id != result.winner_id]
                if attacker_ids:
                    attackers = db.query(GameWrestlerDB).filter(
                        GameWrestlerDB.id.in_(attacker_ids[:2])
                    ).all()
                    attacker_names = " & ".join(a.name for a in attackers)
                    victim = db.query(GameWrestlerDB).filter_by(id=loser_id).first()
                    desc = random.choice(POST_MATCH_ATTACK).format(
                        attackers=f"{stable.name} ({attacker_names})",
                        victim=victim.name if victim else "the loser"
                    )
                    return {
                        "type": "faction_beatdown",
                        "stable_id": stable.id,
                        "stable_name": stable.name,
                        "victim_id": loser_id,
                        "attacker_ids": attacker_ids[:2],
                        "description": desc,
                    }

        # Check if loser is in a face stable — save chance
        loser_member = db.query(StableMemberDB).filter_by(
            wrestler_id=loser_id, is_active=True
        ).first()
        if loser_member:
            stable = db.query(StableDB).filter_by(
                id=loser_member.stable_id, is_active=True
            ).first()
            if stable and stable.alignment == "face" and random.random() < FACTION_SAVE_CHANCE:
                stablemates = db.query(StableMemberDB).filter_by(
                    stable_id=stable.id, is_active=True
                ).all()
                saver_ids = [m.wrestler_id for m in stablemates if m.wrestler_id != loser_id]
                if saver_ids:
                    savers = db.query(GameWrestlerDB).filter(
                        GameWrestlerDB.id.in_(saver_ids[:2])
                    ).all()
                    saver_names = " & ".join(s.name for s in savers)
                    desc = random.choice(POST_MATCH_SAVE).format(
                        savers=f"{stable.name} ({saver_names})"
                    )
                    return {
                        "type": "faction_save",
                        "stable_id": stable.id,
                        "stable_name": stable.name,
                        "saved_id": loser_id,
                        "saver_ids": saver_ids[:2],
                        "description": desc,
                    }
    except Exception as e:
        logger.warning("Post-match angle generation failed: %s", e)

    return None


def _story_stakes(db, match, participant_states) -> Optional[str]:
    """What the finish of a singles match is for: ending a feud, or keeping one going."""
    if len(participant_states) != 2:
        return None
    try:
        from core_engine import match_story
        from game_service import storyline_service as sl
        feud = sl._find_storyline_between(db, participant_states[0].wrestler_id,
                                          participant_states[1].wrestler_id, match.world_id)
        if feud is None or feud.storyline_type not in sl.BLOWOFF_TYPES:
            return None
        is_ppv, is_main, _ = sl._match_stage(db, match)
        if sl.is_blowoff(feud, is_ppv=is_ppv, is_main_event=is_main, has_stipulation=sl.has_blowoff_stipulation(match)):
            return match_story.BLOWOFF
        return match_story.FEUD
    except Exception as e:
        logger.debug("Story stakes skipped: %s", e)
        return None


def _title_prestige(db, match):
    """The prestige of the belt on the line, if any."""
    if not (match.is_title_match and match.championship_id):
        return None
    from models.game_models import ChampionshipDB
    title = db.get(ChampionshipDB, match.championship_id)
    return title.prestige if title is not None else None


def _read_crowd(db, match, wrestlers_by_id, participants_db, game_date):
    """The crowd's read of a match, from the show it is on. None off a show."""
    from core_engine import crowd as crowd_mod
    from models.show_models import ShowSegmentDB, ShowDB
    seg = db.query(ShowSegmentDB).filter(ShowSegmentDB.match_id == match.id).first()
    if seg is None:
        return None
    show = db.get(ShowDB, seg.show_id)
    last = db.query(ShowSegmentDB.position).filter(
        ShowSegmentDB.show_id == seg.show_id, ShowSegmentDB.segment_type == "match",
    ).order_by(ShowSegmentDB.position.desc()).first()
    people = [wrestlers_by_id[p.wrestler_id] for p in participants_db if p.wrestler_id in wrestlers_by_id]
    return crowd_mod.read(
        db, match, people, show,
        is_main_event=bool(last and last[0] == seg.position),
        game_date=game_date or (show.game_date if show else None),
    )
