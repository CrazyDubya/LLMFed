"""
Match Simulation Engine

Simulates a wrestling match move-by-move using wrestler stats, chemistry,
and storytelling logic. Produces a narrative log and determines the winner.

The simulation runs in "spots" (key moments), not real-time ticks.
Each spot involves an offensive wrestler performing a move, the defensive
wrestler potentially reversing, and crowd/momentum shifts.
"""

import random
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from core_engine import match_rules, match_story, referees, size

from core_engine.match_constants import (
    # Momentum thresholds
    TAUNT_MOMENTUM_THRESHOLD, SIGNATURE_MOMENTUM_THRESHOLD,
    FINISHER_MOMENTUM_THRESHOLD, FINISH_MOMENTUM_BONUS_THRESHOLD,
    CAGE_ESCAPE_MOMENTUM_THRESHOLD, LADDER_CLIMB_MOMENTUM_THRESHOLD,
    # Probability constants
    TAUNT_CHANCE, COCKY_BACKFIRE_CHANCE, SIGNATURE_CHANCE,
    STIPULATION_SPOT_CHANCE,
    BOTCH_DIFFICULTY_FACTOR, BOTCH_AERIAL_BONUS, BOTCH_MAX_CHANCE,
    BOTCH_MINOR_THRESHOLD, BOTCH_BAD_THRESHOLD,
    REVERSAL_BASE_CHANCE_DIVISOR, REVERSAL_DAMAGE_MULTIPLIER,
    INTERFERENCE_CATCH_CHANCE, INTERFERENCE_DQ_CHANCE, BOOKED_INTERFERENCE_CATCH_CHANCE,
    BOOKED_INTERFERENCE_DAMAGE, BOOKED_INTERFERENCE_MOMENTUM,
    INTERFERENCE_MAX_CHANCE, INTERFERENCE_DAMAGE,
    INTERFERENCE_MOMENTUM_LOSS, INTERFERENCE_MOMENTUM_GAIN,
    NEAR_FALL_CHANCE, NEAR_FALL_HEALTH_THRESHOLD, MULTI_NEAR_FALL_CHANCE,
    UPSET_CHANCE, SHOOT_MAX_CHANCE, SHOOT_EGO_THRESHOLD,
    SHOOT_FRUSTRATION_THRESHOLD, SHOOT_MORALE_THRESHOLD,
    SHOOT_TITLE_MULTIPLIER,
    ELIMINATION_ENDURANCE_THRESHOLD, ELIMINATION_CHANCE,
    # Damage modifiers
    BASE_DAMAGE_MIN, SIGNATURE_DAMAGE_MIN, STAT_BASELINE,
    DEFENSE_DIVISOR, STAMINA_FLOOR, HOMETOWN_DAMAGE_MULTIPLIER,
    DANGEROUS_BOTCH_DAMAGE_MULTIPLIER,
    FINISHER_DAMAGE, SHOOT_FINISHER_DAMAGE,
    # Momentum shift values
    REVERSAL_MOMENTUM_GAIN, REVERSAL_MOMENTUM_LOSS,
    NORMAL_HIT_MOMENTUM_GAIN, NORMAL_HIT_MOMENTUM_LOSS,
    TAUNT_MOMENTUM_DEFAULT, TAUNT_MOMENTUM_INTENSE, TAUNT_MOMENTUM_COCKY,
    # Stamina / endurance drain
    ATTACKER_STAMINA_DRAIN_MIN, ATTACKER_STAMINA_DRAIN_MAX,
    DEFENDER_STAMINA_DRAIN_MIN, DEFENDER_STAMINA_DRAIN_MAX,
    ENDURANCE_DRAIN_FACTOR,
    # Match finish chances
    FINISH_BASE_CHANCE, FINISH_FINISHER_READY_CHANCE,
    FINISH_LOW_HEALTH_BONUS, FINISH_HIGH_MOMENTUM_BONUS,
    DEFENDER_LOW_HEALTH_THRESHOLD,
    # Control switch / comeback
    COMEBACK_LOW_HEALTH_THRESHOLD, COMEBACK_LOW_HEALTH_BONUS,
    # Rating (still needed in _build_result for botch penalty)
    BOTCH_RATING_PENALTY_PER, DANGEROUS_BOTCH_EXTRA_PENALTY, RATING_MIN, RATING_MAX,
    # Highlight tier
    HIGHLIGHT_DAMAGE_THRESHOLD,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Static data — moved to match_data.py for cleanliness, re-exported here
# ---------------------------------------------------------------------------

from core_engine.match_data import (  # noqa: E402,F401
    MOVES, SIGNATURE_MOVE_POOLS, ARCHETYPE_FINISHERS,
    CAGE_SPOTS, LADDER_SPOTS, TABLE_SPOTS, HELL_IN_A_CELL_SPOTS,
    IRON_MAN_FALL_DESCRIPTIONS,
    TAUNT_SPOTS, VENUE_ATMOSPHERE, get_venue_tier,
    CROWD_REACTIONS, REVERSAL_DESCRIPTIONS, NEAR_FALL_DESCRIPTIONS,
    INTERFERENCE_SUCCESS, INTERFERENCE_CAUGHT, INTERFERENCE_FAIL,
    POST_MATCH_ATTACK, POST_MATCH_SAVE,
    TAG_DESCRIPTIONS, DOUBLE_TEAM_MOVES,
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class MatchParticipantState:
    """Runtime state for a wrestler during a match."""
    wrestler_id: str
    name: str
    health: float = 100.0  # 0-100, match ends when pinned at low health
    momentum: float = 50.0  # 0-100, determines who's on offense
    stamina: float = 100.0  # Decreases with each move
    endurance: float = 100.0  # For multi-person elimination tracking
    finisher_available: bool = False
    finisher_used: bool = False
    stats: Dict[str, int] = field(default_factory=dict)
    finisher_name: str = "Finisher"
    alignment: str = "face"
    team: Optional[int] = None
    signature_moves: list = field(default_factory=list)  # [(name, damage, type), ...]
    charisma_style: str = "humble"  # cocky, humble, intense, funny, mysterious
    hometown_bonus: bool = False  # True if wrestling in home region
    pronouns: str = ""  # "she/her" etc., for the LLM narrative; empty when unknown
    weight_kg: int = 100
    height_cm: int = 185
    moves: list = field(default_factory=list)  # their own set: [(what it's called, which move it is, type), ...]


@dataclass
class MatchSpot:
    """A single moment/event in the match."""
    tick: int
    attacker_id: str
    defender_id: str
    move_name: str
    move_type: str  # power, technical, aerial, brawling, submission
    damage: int
    was_reversed: bool = False
    reversal_move: Optional[str] = None
    is_finisher: bool = False
    is_signature: bool = False
    is_near_fall: bool = False
    is_finish: bool = False
    finish_type: Optional[str] = None  # pinfall, submission, count_out, disqualification
    crowd_reaction: str = ""
    heat_change: int = 0
    description: str = ""
    is_botch: bool = False  # Move went wrong
    botch_severity: int = 0  # 0=none, 1=minor (stumble), 2=bad (sloppy), 3=dangerous (injury risk)
    is_shoot: bool = False  # Wrestler went into business for themselves
    phase: str = ""  # shine, control, hope, comeback or finish (singles only; core_engine.match_story)


@dataclass
class ManagerContext:
    """Manager at ringside for a wrestler."""
    manager_id: str
    manager_name: str
    client_wrestler_id: str
    interference_skill: int = 50
    cunning: int = 50
    specialization: str = "all_around"
    booked: bool = False  # a run-in the promoter booked (game_service.interference_service): it always happens


@dataclass
class MatchResult:
    """Final result of a simulated match."""
    winner_id: Optional[str] = None
    finish_type: str = "pinfall"
    finish_description: str = ""
    match_rating: float = 0.0
    crowd_heat: int = 50
    duration_ticks: int = 0
    spots: List[MatchSpot] = field(default_factory=list)
    narrative_summary: str = ""
    interference_occurred: bool = False
    post_match_angle: Optional[Dict[str, Any]] = None
    botch_count: int = 0  # How many botches occurred
    botch_events: List[Dict[str, Any]] = field(default_factory=list)  # [{attacker, victim, severity, move}]
    went_into_business: bool = False  # Someone deviated from the planned finish
    shoot_wrestler_id: Optional[str] = None  # Who went into business
    elimination_order: List[str] = field(default_factory=list)  # wrestler_ids, earliest-eliminated first (multi-person matches only)
    crowd_read: Optional[Any] = None  # core_engine.crowd.CrowdRead, when the match ran on a show
    story: Optional[Dict[str, Any]] = None  # core_engine.match_story read, for singles matches
    order: Optional[Dict[str, Any]] = None  # entries and eliminations (core_engine.big_matches)


# ---------------------------------------------------------------------------
# Match Simulator
# ---------------------------------------------------------------------------

class MatchSimulator:
    """Simulates a wrestling match between participants."""

    # Match length targets based on card position
    MATCH_LENGTH = {
        "opener": (8, 15),
        "midcard": (10, 20),
        "semifinal": (15, 25),
        "main_event": (20, 35),
    }

    def __init__(self, planned_winner_id: str = None, planned_finish: str = None,
                 card_position: str = "midcard", is_title_match: bool = False,
                 stipulation: str = None, managers: List[ManagerContext] = None,
                 rivalry_heat: int = 0, show_momentum: int = 50,
                 venue_capacity: int = None, match_type: str = None,
                 title_prestige: int = None, story_stakes: str = None,
                 referee_trait: str = None, guest: Optional[Dict[str, Any]] = None):
        self.planned_winner_id = planned_winner_id
        self.title_prestige = title_prestige  # the belt's prestige, for title matches
        self.match_type = match_type
        self.planned_finish = match_rules.finish_for(match_type, planned_finish or "pinfall")
        self.card_position = card_position
        self.is_title_match = is_title_match
        self.stipulation = stipulation
        self.managers = managers or []
        self.rivalry_heat = rivalry_heat  # 0-100, from storyline/relationship
        self.show_momentum = show_momentum  # crowd energy from earlier segments
        self.venue_capacity = venue_capacity  # real show capacity, when known
        self.spots: List[MatchSpot] = []
        self.tick = 0
        self._interference_happened = False
        self._dq_triggered = False
        self._shoot_occurred = False
        self._shoot_wrestler_id = None
        self._trust_penalty = 0.0  # Set by caller from relationship trust_level
        self._teams: Dict[str, Any] = {}
        self.story_stakes = story_stakes  # "blowoff", "feud" or None (core_engine.match_story)
        self.referee_trait = referee_trait  # core_engine.referees: strict, lenient, slow_count or None
        self._ref = referees.multipliers(referee_trait)
        self.guest = guest  # a celebrity teaming with whoever stands alone in a handicap match
        self._story_cast = None
        self._story_target = None
        self.size = size.SizeStory()  # who could lift whom (core_engine.size)

    def simulate(self, participants: List[MatchParticipantState]) -> MatchResult:
        """Run the full match simulation."""
        if len(participants) < 2:
            return MatchResult(narrative_summary="Match cancelled - not enough participants")
        self._teams = {p.wrestler_id: p.team for p in participants}

        # Match types with their own rules (see core_engine.match_rules)
        if self.match_type == "handicap" and len(participants) >= 3:
            return self._simulate_handicap(participants)
        if self.match_type in ("six_way", "eight_way") and len(participants) > 2:
            return self._simulate_multi_person(participants, eliminations=False)
        if self.match_type == "war_games" and len(participants) >= 4:
            from core_engine import big_matches
            return big_matches.war_games(self, participants)
        if self.match_type == "elimination_chamber" and len(participants) >= 3:
            from core_engine import big_matches
            return big_matches.elimination_chamber(self, participants)
        if self.match_type == "gauntlet" and len(participants) >= 3:
            from core_engine import big_matches
            return big_matches.gauntlet(self, participants)

        # Detect tag match: 4+ participants with team assignments
        teams = set(p.team for p in participants if p.team is not None)
        if len(teams) >= 2 and len(participants) >= 4:
            return self._simulate_tag_match(participants)

        # Multi-person match (triple threat, fatal four way, battle royal)
        if len(participants) > 2:
            return self._simulate_multi_person(participants)

        return self._simulate_singles(participants)

    def _build_fallback_result(self, participants: List[MatchParticipantState], *, winner_id: Optional[str] = None,
                               finish_type: str = "time_limit_draw",
                               finish_description: str = "The match ends in a time limit draw!",
                               story: Optional[Dict[str, Any]] = None,
                               elimination_order: Optional[List[str]] = None) -> MatchResult:
        """Build a fallback MatchResult using the shared rating and heat path."""
        return MatchResult(
            winner_id=winner_id, finish_type=finish_type, finish_description=finish_description,
            match_rating=self._calculate_rating(participants), crowd_heat=self._calculate_heat(),
            duration_ticks=self.tick, spots=self.spots, story=story,
            elimination_order=elimination_order if elimination_order is not None else [],
        )

    def _run_tick_loop(self, participants: List[MatchParticipantState], *, select_pair, fallback,
                       length_offsets=(0, 0), length_floor: int = 0, extra_brutal: bool = False,
                       tick_margin: int = 10, interference_mode: str = "none",
                       interference_can_finish: bool = True,
                       near_fall_threshold: float = 0.6, near_fall_chance: float = NEAR_FALL_CHANCE,
                       near_fall_before_finish: bool = False, rng=None,
                       on_loop_init=None, can_continue=None, on_tick_start=None, pre_spot=None,
                       post_apply=None, post_spot=None, can_finish=None, on_finish=None,
                       on_tick_end=None) -> MatchResult:
        """Canonical tick loop shared by all six match simulation modes."""
        rng = rng or random
        min_len, max_len = self.MATCH_LENGTH.get(self.card_position, (10, 20))
        target_length = max(rng.randint(min_len + length_offsets[0], max_len + length_offsets[1]), length_floor)
        if extra_brutal and self._brutal():
            target_length += rng.randint(*match_rules.EXTRA_LENGTH)
        if on_loop_init is not None:
            on_loop_init(target_length)

        def _check_near_fall(attacker, defender):
            if (self.tick > target_length * near_fall_threshold
                    and rng.random() < referees.scaled(near_fall_chance, self._ref["near_fall"])):
                near_fall = self._near_fall(attacker, defender)
                if near_fall:
                    self.spots.append(near_fall)

        def _check_finish(attacker, defender):
            if (can_finish is None or can_finish()) and self.tick >= target_length - 3:
                finish_spot = self._attempt_finish(attacker, defender)
                if finish_spot:
                    self.spots.append(finish_spot)
                    result = self._build_result(finish_spot, attacker, defender, participants)
                    if on_finish is not None:
                        on_finish(result, finish_spot, attacker, defender)
                    return result
            return None

        while self.tick < target_length + tick_margin and (can_continue is None or can_continue()):
            self.tick += 1
            if on_tick_start is not None and on_tick_start() is False:
                continue

            attacker, defender = select_pair()
            if pre_spot is not None:
                pre_result = pre_spot(attacker, defender)
                if pre_result is False:
                    continue
                if pre_result is not None:
                    attacker, defender = pre_result

            spot = self._generate_spot(attacker, defender)
            self.spots.append(spot)
            self._apply_spot(spot, attacker, defender)
            if post_apply is not None and post_apply(attacker, defender) is False:
                continue
            if not attacker.finisher_available and attacker.momentum > FINISHER_MOMENTUM_THRESHOLD:
                attacker.finisher_available = True
            if post_spot is not None and post_spot(attacker, defender, target_length) is False:
                continue

            if interference_mode != "none" and self.tick > target_length * 0.5 and not self._interference_happened:
                interference = self._attempt_interference(
                    attacker, defender, booked_only=(interference_mode == "booked"),
                )
                if interference:
                    self.spots.append(interference)
                    if interference_can_finish and interference.is_finish:
                        result = self._build_result(interference, attacker, defender, participants)
                        if on_finish is not None:
                            on_finish(result, interference, attacker, defender)
                        return result

            if near_fall_before_finish:
                _check_near_fall(attacker, defender)
                if (finished := _check_finish(attacker, defender)) is not None:
                    return finished
            else:
                if (finished := _check_finish(attacker, defender)) is not None:
                    return finished
                _check_near_fall(attacker, defender)

            if on_tick_end is not None:
                on_tick_end(attacker, defender)

        return fallback()

    def _simulate_singles(self, participants: List[MatchParticipantState]) -> MatchResult:
        """Run a singles (or non-tag multi-person) match simulation."""
        attacker_idx, defender_idx = 0, 1

        def on_loop_init(target_length):
            if len(participants) == 2:
                self._story_cast = match_story.sides(participants, self.planned_winner_id)
                self._story_target = target_length

        def on_tick_end(attacker, defender):
            nonlocal attacker_idx, defender_idx
            if self._should_switch_control(attacker, defender):
                attacker_idx, defender_idx = defender_idx, attacker_idx

        def fallback():
            if self._brutal():
                winner, loser = sorted(
                    participants[:2], key=lambda p: (p.wrestler_id == self.planned_winner_id, p.health), reverse=True,
                )
                finish_spot = self._rule_finish_spot(winner, loser)
                self.spots.append(finish_spot)
                return self._build_result(finish_spot, winner, loser, participants)
            self._tag_story()
            result = self._build_fallback_result(participants)
            story = self._read_story(None, "time_limit_draw")
            if story is not None:
                result.story = story.as_dict()
                result.match_rating = round(min(RATING_MAX, max(RATING_MIN, result.match_rating + story.rating_change)), 1)
            return result

        return self._run_tick_loop(
            participants, length_offsets=(0, 0), length_floor=0, extra_brutal=True, tick_margin=10,
            interference_mode="all", near_fall_threshold=0.6, near_fall_chance=NEAR_FALL_CHANCE,
            near_fall_before_finish=False, on_loop_init=on_loop_init,
            select_pair=lambda: (participants[attacker_idx], participants[defender_idx]),
            on_tick_end=on_tick_end, fallback=fallback,
        )

    def _simulate_multi_person(self, participants: List[MatchParticipantState],
                               eliminations: bool = True) -> MatchResult:
        """Simulate a multi-person match (triple threat, fatal four way, battle royal)."""
        active, eliminated = list(participants), []

        def select_pair():
            attacker = random.choice(active)
            return attacker, random.choice([p for p in active if p is not attacker])

        def post_spot(attacker, defender, target_length):
            if eliminations and len(active) > 2 and self.tick > target_length * 0.3:
                for p in list(active):
                    if p is attacker:
                        continue
                    if p.endurance < ELIMINATION_ENDURANCE_THRESHOLD and random.random() < ELIMINATION_CHANCE:
                        eliminated.append(p)
                        active.remove(p)
                        self.spots.append(MatchSpot(
                            tick=self.tick, attacker_id=attacker.wrestler_id, defender_id=p.wrestler_id,
                            move_name="Elimination", move_type="power", damage=0,
                            description=f"{p.name} has been eliminated!", crowd_reaction="pop",
                        ))

        def on_finish(result, finish_spot, attacker, defender):
            result.elimination_order = [p.wrestler_id for p in eliminated]

        def fallback():
            elim_ids = [p.wrestler_id for p in eliminated]
            if len(active) >= 2:
                winner = max(active, key=lambda p: p.momentum)
                remaining = [p for p in active if p is not winner]
                loser = remaining[0] if remaining else active[-1]
                return self._build_fallback_result(
                    participants, winner_id=winner.wrestler_id, finish_type="pinfall",
                    finish_description=f"{winner.name} pins {loser.name} after a grueling multi-person match!",
                    elimination_order=elim_ids,
                )
            return self._build_fallback_result(
                participants, winner_id=active[0].wrestler_id if active else None,
                finish_type="last_person_standing",
                finish_description="Last person standing wins!" if active else "No winner — all participants eliminated!",
                elimination_order=elim_ids,
            )

        return self._run_tick_loop(
            participants, length_offsets=(3, 5), length_floor=0, tick_margin=15,
            interference_mode="booked", interference_can_finish=False,
            near_fall_threshold=0.5, near_fall_chance=MULTI_NEAR_FALL_CHANCE, near_fall_before_finish=True,
            can_continue=lambda: len(active) >= 2, select_pair=select_pair, post_spot=post_spot,
            can_finish=lambda: len(active) == 2 or not eliminations, on_finish=on_finish, fallback=fallback,
        )

    def _handicap_sides(self, participants: List[MatchParticipantState]):
        """The wrestler who works alone and the side they face."""
        teams: Dict[Any, List[MatchParticipantState]] = {}
        for p in participants:
            teams.setdefault(p.team, []).append(p)
        alone = next((members[0] for team, members in teams.items() if team is not None and len(members) == 1), None)
        if alone is None:
            alone = participants[0]
        return alone, [p for p in participants if p is not alone]

    def _simulate_handicap(self, participants: List[MatchParticipantState]) -> MatchResult:
        """One wrestler against two or three. The bigger side tags in and out and cheats behind the referee's back."""
        alone, side = self._handicap_sides(participants)
        for p in side:  # everyone on the bigger side counts as one team
            self._teams[p.wrestler_id] = "side"
        self._teams[alone.wrestler_id] = "alone"
        legal, alone_on_offense = 0, False

        def post_apply(attacker, defender):
            nonlocal alone_on_offense
            if self.guest and random.random() < match_rules.GUEST_SPOT_CHANCE:
                self._guest_spot(alone, side[legal])
                alone_on_offense = not self.guest["embarrassed"]
                return False

            if not self.guest and not alone_on_offense and len(side) > 1 \
                    and random.random() < match_rules.HANDICAP_DOUBLE_TEAM_CHANCE:
                helper = side[(legal + 1) % len(side)]
                alone.health -= match_rules.HANDICAP_DOUBLE_TEAM_DAMAGE
                self._update_momentum(alone, -NORMAL_HIT_MOMENTUM_LOSS)
                self.spots.append(MatchSpot(
                    tick=self.tick, attacker_id=helper.wrestler_id, defender_id=alone.wrestler_id,
                    move_name="Double Team", move_type="brawling",
                    damage=match_rules.HANDICAP_DOUBLE_TEAM_DAMAGE,
                    description=f"{helper.name} slips in behind the referee's back and they double-team {alone.name}!",
                    crowd_reaction="The crowd boos the numbers game!", heat_change=3,
                ))

        def on_tick_end(attacker, defender):
            nonlocal legal, alone_on_offense
            partner = side[legal]
            if len(side) > 1 and partner.health < alone.health and random.random() < match_rules.HANDICAP_TAG_CHANCE:
                legal = (legal + 1) % len(side)
                fresh = side[legal]
                self.spots.append(MatchSpot(
                    tick=self.tick, attacker_id=fresh.wrestler_id, defender_id=alone.wrestler_id,
                    move_name="Tag", move_type="tag", damage=0,
                    description=f"{partner.name} tags in a fresh {fresh.name}.",
                    crowd_reaction="Here comes a fresh body.", heat_change=1,
                ))
            if self._should_switch_control(attacker, defender):
                if alone_on_offense or random.random() > match_rules.HANDICAP_HOLD_BONUS:
                    alone_on_offense = not alone_on_offense

        return self._run_tick_loop(
            participants, length_offsets=(0, 0), length_floor=0, tick_margin=10, interference_mode="all",
            near_fall_threshold=0.6, near_fall_chance=NEAR_FALL_CHANCE, near_fall_before_finish=False,
            select_pair=lambda: (alone, side[legal]) if alone_on_offense else (side[legal], alone),
            post_apply=post_apply, on_tick_end=on_tick_end,
            fallback=lambda: self._build_fallback_result(participants),
        )

    def _guest_spot(self, partner: MatchParticipantState, opponent: MatchParticipantState) -> None:
        """The celebrity gets the tag. It counts as their partner's work, since only wrestlers are on the record."""
        name = self.guest["name"]
        if self.guest["embarrassed"]:
            line = random.choice(match_rules.GUEST_BAD).format(g=name, p=partner.name, o=opponent.name)
            spot = MatchSpot(tick=self.tick, attacker_id=opponent.wrestler_id, defender_id=partner.wrestler_id,
                             move_name="Rescue", move_type="brawling", damage=3, description=line,
                             crowd_reaction="The crowd laughs, and not in a good way.", heat_change=-3)
            self._apply_spot(spot, opponent, partner)
        else:
            line = random.choice(match_rules.GUEST_GOOD).format(g=name, p=partner.name, o=opponent.name)
            spot = MatchSpot(tick=self.tick, attacker_id=partner.wrestler_id, defender_id=opponent.wrestler_id,
                             move_name="Celebrity Tag", move_type="brawling", damage=4 + self.guest["skill"] // 20,
                             description=line, crowd_reaction="Every phone in the building is up!", heat_change=4)
            self._apply_spot(spot, partner, opponent)
            partner.stamina = min(100.0, partner.stamina + 4)  # a breather on the apron
        self.spots.append(spot)

    def _simulate_tag_match(self, participants: List[MatchParticipantState]) -> MatchResult:
        """Simulate a tag team match.  Delegates to tag_match_simulator module."""
        from core_engine.tag_match_simulator import simulate_tag_match
        return simulate_tag_match(self, participants)

    def _generate_spot(self, attacker: MatchParticipantState,
                       defender: MatchParticipantState) -> MatchSpot:
        """Generate a single match spot."""
        # --- Charisma style taunt ---
        if attacker.momentum > TAUNT_MOMENTUM_THRESHOLD and random.random() < TAUNT_CHANCE:
            style = attacker.charisma_style or "humble"
            if style in TAUNT_SPOTS:
                taunt = random.choice(TAUNT_SPOTS[style]).format(
                    name=attacker.name, opponent=defender.name)
                momentum_gain = TAUNT_MOMENTUM_DEFAULT
                if style == "intense":
                    momentum_gain = TAUNT_MOMENTUM_INTENSE
                elif style == "cocky":
                    momentum_gain = TAUNT_MOMENTUM_COCKY
                    if random.random() < COCKY_BACKFIRE_CHANCE:
                        # Backfire: opponent fires up
                        return MatchSpot(
                            tick=self.tick,
                            attacker_id=defender.wrestler_id,
                            defender_id=attacker.wrestler_id,
                            move_name="Fired Up",
                            move_type="brawling",
                            damage=3,
                            description=f"{attacker.name} taunts — but {defender.name} fires up! The crowd goes wild!",
                            crowd_reaction="Huge pop from the fired-up underdog!",
                            heat_change=5,
                        )
                return MatchSpot(
                    tick=self.tick,
                    attacker_id=attacker.wrestler_id,
                    defender_id=defender.wrestler_id,
                    move_name="Taunt",
                    move_type="charisma",
                    damage=0,
                    description=taunt,
                    crowd_reaction=random.choice(CROWD_REACTIONS),
                    heat_change=momentum_gain,
                )

        # --- Match-type-specific spots ---
        if self.stipulation and random.random() < STIPULATION_SPOT_CHANCE:
            stip_spot = self._generate_stipulation_spot(attacker, defender)
            if stip_spot:
                return stip_spot

        # --- Signature move ---
        if (attacker.signature_moves and attacker.momentum > SIGNATURE_MOMENTUM_THRESHOLD
                and random.random() < SIGNATURE_CHANCE):
            sig = random.choice(attacker.signature_moves)
            if len(sig) >= 3:
                sig_name, sig_damage, sig_type = sig[0], sig[1], sig[2]
            else:
                logger.warning(f"Malformed signature move for {attacker.name}: {sig}")
                sig_name = sig[0] if sig else "Signature Move"
                sig_damage = sig[1] if len(sig) > 1 else SIGNATURE_DAMAGE_MIN
                sig_type = "power"
            attack_stat = attacker.stats.get(sig_type, STAT_BASELINE)
            damage = int(sig_damage * (attack_stat / STAT_BASELINE) * (attacker.stamina / 100))
            damage = max(SIGNATURE_DAMAGE_MIN, damage)
            return MatchSpot(
                tick=self.tick,
                attacker_id=attacker.wrestler_id,
                defender_id=defender.wrestler_id,
                move_name=sig_name,
                move_type=sig_type,
                damage=damage,
                is_signature=True,
                description=f"{attacker.name} hits the {sig_name}! Signature move!",
                crowd_reaction="The crowd erupts for the signature move!",
                heat_change=random.randint(3, 6),
            )

        # --- Standard move selection ---
        move_name, base_move, base_damage, category = self._pick_move(attacker)
        move_type = category

        # Calculate actual damage based on stats
        attack_stat = attacker.stats.get(category, STAT_BASELINE)
        defense_stat = defender.stats.get("toughness", STAT_BASELINE)
        stamina_factor = attacker.stamina / 100
        damage = int(base_damage * (attack_stat / STAT_BASELINE) *
                     stamina_factor * (1 - defense_stat / DEFENSE_DIVISOR))
        damage = max(BASE_DAMAGE_MIN, damage)

        # Hometown advantage: small damage boost
        if attacker.hometown_bonus:
            damage = int(damage * HOMETOWN_DAMAGE_MULTIPLIER)

        damage = int(damage * size.reach(attacker, defender, base_move))

        # A lift on someone much heavier can fail, and means more when it finally comes off.
        lift = self.size.lift(attacker, defender, base_move)
        if lift == "failed":
            return MatchSpot(
                tick=self.tick, attacker_id=defender.wrestler_id, defender_id=attacker.wrestler_id,
                move_name="Body Press", move_type="power", damage=max(BASE_DAMAGE_MIN, base_damage // 2),
                was_reversed=True, reversal_move="Body Press",
                description=size.failed_line(attacker, defender, move_name),
                crowd_reaction="The crowd gasps at the size difference.", heat_change=1,
            )
        if lift == "big":
            return MatchSpot(
                tick=self.tick, attacker_id=attacker.wrestler_id, defender_id=defender.wrestler_id,
                move_name=move_name, move_type=move_type, damage=int(damage * size.BIG_LIFT_DAMAGE) + 1,
                description=size.lifted_line(attacker, defender, move_name),
                crowd_reaction="The building shakes! They can't believe it!", heat_change=6,
            )

        # --- BOTCH CHECK: moves can go wrong ---
        is_botch, botch_severity, damage = self._check_botch(
            category, base_damage, attack_stat, attacker.stamina, damage)

        # Check for reversal
        was_reversed = False
        reversal_move = None
        reversal_chance = (
            defender.stats.get("technical", STAT_BASELINE)
            + defender.stats.get("psychology", STAT_BASELINE)
            + defender.stats.get("speed", STAT_BASELINE) * 0.5
        ) / REVERSAL_BASE_CHANCE_DIVISOR
        reversal_chance *= (defender.momentum / 100)

        if not is_botch and random.random() < reversal_chance:
            was_reversed = True
            reversal_move, _, rev_dmg, _ = self._pick_move(defender)
            damage = int(rev_dmg * REVERSAL_DAMAGE_MULTIPLIER)

        # Build description
        if is_botch:
            botch_descs = {
                1: [
                    f"{attacker.name} goes for {move_name} but stumbles slightly — lands it awkwardly on {defender.name}.",
                    f"{attacker.name} nearly misses the {move_name} — sloppier than usual.",
                    f"Slight miscommunication — {attacker.name}'s {move_name} doesn't connect cleanly.",
                ],
                2: [
                    f"{attacker.name} BOTCHES the {move_name}! That looked BAD. {defender.name} barely protected themselves.",
                    f"That {move_name} went wrong! {attacker.name} and {defender.name} are both shaken up.",
                    f"Ugly execution on the {move_name} — the crowd groans. {attacker.name} looks frustrated.",
                ],
                3: [
                    f"DANGEROUS BOTCH! {attacker.name}'s {move_name} drops {defender.name} RIGHT on their head!",
                    f"OH NO! {attacker.name}'s {move_name} goes horribly wrong — {defender.name} lands neck-first!",
                    f"SCARY MOMENT! The {move_name} from {attacker.name} was NOT supposed to land like that!",
                ],
            }
            desc = random.choice(botch_descs.get(botch_severity, botch_descs[1]))
        elif was_reversed:
            desc = f"{attacker.name} goes for {move_name}, but {defender.name} {random.choice(REVERSAL_DESCRIPTIONS)} {reversal_move}!"
        else:
            desc = f"{attacker.name} hits {defender.name} with a devastating {move_name}!"

        # Crowd reaction
        heat_change = 0
        crowd = ""
        if is_botch:
            if botch_severity >= 2:
                crowd = "The crowd goes quiet... that didn't look right."
                heat_change = -3  # Botches kill crowd heat
            elif botch_severity == 1:
                crowd = "A slight stumble there..."
                heat_change = -1
        elif damage >= HIGHLIGHT_DAMAGE_THRESHOLD or was_reversed:
            crowd = random.choice(CROWD_REACTIONS)
            heat_change = random.randint(1, 3)
            if attacker.alignment == "face" and not was_reversed:
                heat_change = abs(heat_change)
            elif attacker.alignment == "heel" and not was_reversed:
                heat_change = -abs(heat_change)

        return MatchSpot(
            tick=self.tick,
            attacker_id=attacker.wrestler_id if not was_reversed else defender.wrestler_id,
            defender_id=defender.wrestler_id if not was_reversed else attacker.wrestler_id,
            move_name=move_name if not was_reversed else reversal_move,
            move_type=move_type,
            damage=damage,
            was_reversed=was_reversed,
            reversal_move=reversal_move,
            crowd_reaction=crowd,
            heat_change=heat_change,
            description=desc,
            is_botch=is_botch,
            botch_severity=botch_severity,
        )

    def _generate_stipulation_spot(self, attacker: MatchParticipantState,
                                   defender: MatchParticipantState) -> Optional[MatchSpot]:
        """Generate a match-type-specific special spot."""
        stip = (self.stipulation or "").lower()

        if "cage" in stip or "steel cage" in stip:
            desc, base_dmg, stype = random.choice(CAGE_SPOTS)
            if stype == "escape":
                # Cage escape attempt — only works if momentum > 80
                if attacker.momentum > CAGE_ESCAPE_MOMENTUM_THRESHOLD and attacker.health > 40:
                    return MatchSpot(
                        tick=self.tick, attacker_id=attacker.wrestler_id,
                        defender_id=defender.wrestler_id,
                        move_name="Cage Escape Attempt", move_type="technical",
                        damage=0,
                        description=f"{attacker.name} is climbing the cage! Can they escape?!",
                        crowd_reaction="The crowd is on their feet!",
                        heat_change=5,
                    )
                return None
            return self._build_stipulation_hit(attacker, defender, desc, base_dmg, "brawling",
                                               "Cage Spot", "brawling", 3, CROWD_REACTIONS, (2, 5))

        elif "ladder" in stip:
            desc, base_dmg, stype = random.choice(LADDER_SPOTS)
            if stype == "climb":
                if attacker.momentum > LADDER_CLIMB_MOMENTUM_THRESHOLD:
                    return self._build_special_stip_spot(
                        attacker,
                        defender,
                        "Ladder Climb",
                        "aerial",
                        f"{attacker.name} is climbing the ladder! Fingers inches from the prize!",
                        "This could be it!",
                        6)
                return None
            return self._build_stipulation_hit(attacker, defender, desc, base_dmg, "power",
                                               "Ladder Spot", stype, 5, ["OH MY GOD!"], (3, 7))

        elif "table" in stip:
            desc, base_dmg, stype = random.choice(TABLE_SPOTS)
            if stype == "setup":
                return self._build_special_stip_spot(attacker, defender,
                                                     "Table Setup", "power",
                                                     f"{attacker.name} {desc}!",
                                                     "The crowd knows what's coming!", 3)
            return self._build_stipulation_hit(attacker, defender, desc, base_dmg, "power",
                                               "Table Spot", stype, 8, ["THROUGH THE TABLE!"], (5, 8))

        elif "hell" in stip or "cell" in stip:
            desc, base_dmg, stype = random.choice(HELL_IN_A_CELL_SPOTS)
            if stype == "climb":
                return self._build_special_stip_spot(attacker, defender,
                                                     "Cell Climb", "aerial",
                                                     f"{attacker.name} {desc}! This is getting dangerous!",
                                                     "Don't do it! DON'T DO IT!", 7)
            return self._build_stipulation_hit(attacker, defender, desc, base_dmg, "brawling",
                                               "Cell Spot", stype, 5, ["GOOD GOD ALMIGHTY!"], (4, 8))

        return None

    def _build_special_stip_spot(self, attacker, defender, move_name, move_type,
                                 description, crowd_reaction, heat_change):
        """Build a zero-damage stipulation spot (escapes, climbs, setups)."""
        return MatchSpot(
            tick=self.tick, attacker_id=attacker.wrestler_id,
            defender_id=defender.wrestler_id,
            move_name=move_name, move_type=move_type,
            damage=0, description=description,
            crowd_reaction=crowd_reaction, heat_change=heat_change,
        )

    def _build_stipulation_hit(self, attacker, defender, desc, base_dmg, stat_key,
                               move_name, move_type, min_damage, reactions, heat_range):
        """Build a damage-dealing stipulation spot with stat scaling."""
        damage = int(base_dmg * self._stat_multiplier(attacker, stat_key))
        reaction = random.choice(reactions) if isinstance(reactions, list) else reactions
        return MatchSpot(
            tick=self.tick, attacker_id=attacker.wrestler_id,
            defender_id=defender.wrestler_id,
            move_name=move_name, move_type=move_type,
            damage=max(min_damage, damage),
            description=f"{attacker.name} {desc}!",
            crowd_reaction=reaction,
            heat_change=random.randint(*heat_range),
        )

    def _check_botch(self, category: str, base_damage: int, attack_stat: int,
                     stamina: float, damage: int) -> tuple:
        """Check if a move is botched. Returns (is_botch, severity, modified_damage)."""
        move_difficulty = base_damage / 15.0
        if category == "aerial":
            move_difficulty += BOTCH_AERIAL_BONUS
        fatigue_factor = max(0, (100 - stamina) / 200)
        skill_factor = max(0, (100 - attack_stat) / 300)
        trust_factor = getattr(self, '_trust_penalty', 0.0)

        botch_chance = (move_difficulty * BOTCH_DIFFICULTY_FACTOR) + fatigue_factor + skill_factor + trust_factor
        botch_chance = min(BOTCH_MAX_CHANCE, botch_chance)

        if random.random() >= botch_chance:
            return False, 0, damage

        severity_roll = random.random()
        if severity_roll < BOTCH_MINOR_THRESHOLD:
            return True, 1, max(1, damage // 2)
        elif severity_roll < BOTCH_BAD_THRESHOLD:
            return True, 2, max(1, damage // 3)
        else:
            return True, 3, int(damage * DANGEROUS_BOTCH_DAMAGE_MULTIPLIER)

    def _stat_multiplier(self, wrestler: MatchParticipantState, stat_key: str) -> float:
        """Get damage multiplier from a wrestler's stat vs baseline."""
        return wrestler.stats.get(stat_key, STAT_BASELINE) / STAT_BASELINE

    def _update_momentum(self, wrestler: MatchParticipantState, delta: float):
        """Apply momentum change clamped to 0-100."""
        wrestler.momentum = max(0, min(100, wrestler.momentum + delta))

    def _pick_move_category(self, wrestler: MatchParticipantState) -> str:
        """Pick a move category weighted by wrestler's stats."""
        categories = ["power", "technical", "aerial", "brawling", "submission"]
        weights = [wrestler.stats.get(c, STAT_BASELINE) for c in categories]
        total = sum(weights)
        if total <= 0:
            return random.choice(categories)
        weights = [w / total for w in weights]
        return random.choices(categories, weights=weights, k=1)[0]

    def _pick_move(self, wrestler: MatchParticipantState) -> tuple[str, str, int, str]:
        """(what it's called, which move it is, base damage, kind): from their own set, or the shared list without one.

        Damage is drawn for the kind of move either way, so no set is stronger than another of the same kinds.
        """
        if wrestler.moves:
            name, base, kind = random.choice(wrestler.moves)
            return name, base, random.choice(MOVES[kind])[1], kind
        kind = self._pick_move_category(wrestler)
        name, damage, _ = random.choice(MOVES[kind])
        return name, name, damage, kind

    def _apply_spot(self, spot: MatchSpot, attacker: MatchParticipantState,
                    defender: MatchParticipantState):
        """Apply the effects of a spot to participant states."""
        if spot.was_reversed:
            # Reversal: attacker takes damage, defender gains momentum
            attacker.health -= spot.damage
            self._update_momentum(defender, REVERSAL_MOMENTUM_GAIN)
            self._update_momentum(attacker, -REVERSAL_MOMENTUM_LOSS)
        else:
            # Normal: defender takes damage, attacker gains momentum
            defender.health -= spot.damage
            self._update_momentum(attacker, NORMAL_HIT_MOMENTUM_GAIN)
            self._update_momentum(defender, -NORMAL_HIT_MOMENTUM_LOSS)

        # Stamina drain
        attacker.stamina = max(STAMINA_FLOOR, attacker.stamina - random.uniform(
            ATTACKER_STAMINA_DRAIN_MIN, ATTACKER_STAMINA_DRAIN_MAX))
        defender.stamina = max(STAMINA_FLOOR, defender.stamina - random.uniform(
            DEFENDER_STAMINA_DRAIN_MIN, DEFENDER_STAMINA_DRAIN_MAX))

        # Endurance drain (tracks cumulative damage for multi-person eliminations)
        if not spot.was_reversed:
            defender.endurance = max(0, defender.endurance - spot.damage * ENDURANCE_DRAIN_FACTOR)
        else:
            attacker.endurance = max(0, attacker.endurance - spot.damage * ENDURANCE_DRAIN_FACTOR)

    def _should_switch_control(self, attacker: MatchParticipantState,
                               defender: MatchParticipantState) -> bool:
        """Determine if offensive control should switch."""
        # Psychology stat helps maintain control
        hold_chance = attacker.stats.get("psychology", STAT_BASELINE) / 100
        comeback_chance = defender.stats.get("stamina", STAT_BASELINE) / 200
        comeback_chance += defender.stats.get("speed", STAT_BASELINE) / 400  # Fast wrestlers escape faster

        # Lower health = more likely to mount comeback (fighting spirit)
        if defender.health < COMEBACK_LOW_HEALTH_THRESHOLD:
            comeback_chance += COMEBACK_LOW_HEALTH_BONUS

        switch = random.random() > hold_chance or random.random() < comeback_chance
        if self._story_cast is not None:
            # Lean toward the side the match's story wants on offense right now.
            lead = match_story.leader(match_story.phase_of(self.tick, self._story_target),
                                      self._story_cast, self.planned_winner_id)
            switch = match_story.steer(switch, attacker.wrestler_id, defender.wrestler_id, lead)
        return switch

    def _attempt_finish(self, attacker: MatchParticipantState,
                        defender: MatchParticipantState) -> Optional[MatchSpot]:
        """Attempt to finish the match.

        Includes "going into business" mechanic: a wrestler with high ego,
        high frustration, and low morale may refuse to lose as planned,
        shooting on their opponent to win when they were supposed to lose.
        """
        # Determine if this is the right person to win
        should_win = True
        if self.planned_winner_id and not self._on_planned_side(attacker):
            # Not the planned winner — much less likely to hit finish
            should_win = random.random() < UPSET_CHANCE

            # --- GOING INTO BUSINESS: wrestler refuses to do the job ---
            # Check if this wrestler has the ego/frustration to go into business
            ego = attacker.stats.get("ego", STAT_BASELINE)
            frustration = getattr(attacker, '_frustration', 0)
            morale_mod = getattr(attacker, '_morale', STAT_BASELINE)

            # Conditions: high ego + high frustration + low morale + title match stakes
            shoot_chance = 0.0
            if ego > SHOOT_EGO_THRESHOLD:
                shoot_chance += (ego - SHOOT_EGO_THRESHOLD) / 300  # Up to ~0.10
            if frustration > SHOOT_FRUSTRATION_THRESHOLD:
                shoot_chance += (frustration - SHOOT_FRUSTRATION_THRESHOLD) / 400  # Up to ~0.10
            if morale_mod < SHOOT_MORALE_THRESHOLD:
                shoot_chance += (SHOOT_MORALE_THRESHOLD - morale_mod) / 300  # Up to ~0.10
            if self.is_title_match:
                shoot_chance *= SHOOT_TITLE_MULTIPLIER

            shoot_chance = min(SHOOT_MAX_CHANCE, shoot_chance)

            if shoot_chance > 0 and random.random() < shoot_chance:
                # GOING INTO BUSINESS — wrestler refuses to lose
                self._shoot_occurred = True
                self._shoot_wrestler_id = attacker.wrestler_id
                should_win = True  # They're going to win whether planned or not

                desc = (
                    f"{attacker.name} was supposed to lose — but they're NOT going down! "
                    f"{attacker.name} hits the {attacker.finisher_name} with REAL intent! "
                    f"This was NOT in the script!"
                )
                return MatchSpot(
                    tick=self.tick,
                    attacker_id=attacker.wrestler_id,
                    defender_id=defender.wrestler_id,
                    move_name=attacker.finisher_name,
                    move_type="finisher",
                    damage=SHOOT_FINISHER_DAMAGE,
                    is_finisher=True,
                    is_finish=True,
                    finish_type=match_rules.finish_for(self.match_type, "pinfall"),
                    crowd_reaction="The crowd doesn't know what just happened... something felt WRONG.",
                    heat_change=8,
                    description=desc,
                    is_shoot=True,
                )

        if not should_win:
            return None

        # Check if attacker can hit their finisher
        finish_chance = FINISH_BASE_CHANCE
        if attacker.finisher_available:
            finish_chance = FINISH_FINISHER_READY_CHANCE
        if defender.health < DEFENDER_LOW_HEALTH_THRESHOLD:
            finish_chance += FINISH_LOW_HEALTH_BONUS
        if attacker.momentum > FINISH_MOMENTUM_BONUS_THRESHOLD:
            finish_chance += FINISH_HIGH_MOMENTUM_BONUS

        if random.random() > finish_chance:
            return None

        if self._brutal():
            # Only a beaten wrestler quits or stays down for ten.
            if defender.health > match_rules.BREAKING_POINT:
                return None
            return self._rule_finish_spot(attacker, defender)

        no_dq = (self.stipulation or "").strip().lower().replace(" ", "_") == "no_dq"
        if self.planned_finish == "count_out" or (self.planned_finish == "disqualification" and not no_dq):
            if self.planned_finish == "count_out":
                move_name = "Count Out"
                desc = (
                    f"{defender.name} can't get back in the ring before the referee's ten-count. "
                    f"{attacker.name} wins by count-out!"
                )
            else:
                move_name = "Disqualification"
                desc = f"The referee disqualifies {defender.name}. {attacker.name} wins by disqualification!"
            return MatchSpot(
                tick=self.tick,
                attacker_id=attacker.wrestler_id,
                defender_id=defender.wrestler_id,
                move_name=move_name,
                move_type="ruling",
                damage=0,
                is_finish=True,
                finish_type=self.planned_finish,
                crowd_reaction="The crowd reacts to the referee's decision!",
                heat_change=5,
                description=desc,
            )

        # Finisher hits!
        if self.planned_finish == "submission":
            desc = f"{attacker.name} locks in the {attacker.finisher_name}! {defender.name} struggles... and taps out!"
            finish_type = "submission"
        else:
            desc = f"{attacker.name} hits the {attacker.finisher_name}! Covers {defender.name}... ONE... TWO... THREE! It's over!"
            finish_type = "pinfall"

        return MatchSpot(
            tick=self.tick,
            attacker_id=attacker.wrestler_id,
            defender_id=defender.wrestler_id,
            move_name=attacker.finisher_name,
            move_type="finisher",
            damage=FINISHER_DAMAGE,
            is_finisher=True,
            is_finish=True,
            finish_type=finish_type,
            crowd_reaction="The crowd erupts as the match is over!",
            heat_change=5,
            description=desc,
        )

    def _brutal(self) -> bool:
        return self.match_type in ("i_quit", "last_man_standing")

    def _on_planned_side(self, attacker: MatchParticipantState) -> bool:
        """Whether the attacker is the booked winner, or on the booked winner's side in a handicap or War Games match."""
        if not self.planned_winner_id or attacker.wrestler_id == self.planned_winner_id:
            return True
        if self.match_type not in ("handicap", "war_games"):
            return False
        team = self._teams.get(attacker.wrestler_id)
        return team is not None and team == self._teams.get(self.planned_winner_id)

    def _rule_finish_spot(self, attacker: MatchParticipantState,
                          defender: MatchParticipantState) -> MatchSpot:
        """The finish of an I Quit or Last Man Standing match."""
        if self.match_type == "i_quit":
            finish, move = "i_quit", "I Quit"
            desc = (f"{attacker.name} wrenches on the {attacker.finisher_name} and won't let go. "
                    f"The referee holds the microphone to {defender.name}... \"I QUIT!\" It's over!")
        else:
            finish, move = "ten_count", "Ten Count"
            desc = (f"{attacker.name} drops {defender.name} with the {attacker.finisher_name}! "
                    f"The referee counts... EIGHT... NINE... TEN! {defender.name} can't answer!")
        return MatchSpot(
            tick=self.tick, attacker_id=attacker.wrestler_id, defender_id=defender.wrestler_id,
            move_name=move, move_type="finisher", damage=FINISHER_DAMAGE, is_finisher=True,
            is_finish=True, finish_type=finish, crowd_reaction="The crowd erupts as the match is over!",
            heat_change=6, description=desc,
        )

    def _near_fall(self, attacker: MatchParticipantState,
                   defender: MatchParticipantState) -> Optional[MatchSpot]:
        """Generate a near-fall spot."""
        if defender.health > NEAR_FALL_HEALTH_THRESHOLD:
            return None

        desc = f"{attacker.name} covers! {random.choice(NEAR_FALL_DESCRIPTIONS)}"
        return MatchSpot(
            tick=self.tick,
            attacker_id=attacker.wrestler_id,
            defender_id=defender.wrestler_id,
            move_name="Pin Attempt",
            move_type="pin",
            damage=0,
            is_near_fall=True,
            crowd_reaction="The crowd thought that was it!",
            heat_change=3,
            description=desc,
        )

    def _helps(self, mgr: ManagerContext, attacker: MatchParticipantState) -> bool:
        """A manager works for one client. A booked run-in helps that wrestler's whole side."""
        if mgr.client_wrestler_id == attacker.wrestler_id:
            return True
        side = self._teams.get(attacker.wrestler_id)
        return mgr.booked and side is not None and side == self._teams.get(mgr.client_wrestler_id)

    def _attempt_interference(self, attacker: MatchParticipantState, defender: MatchParticipantState,
                              booked_only: bool = False) -> Optional[MatchSpot]:
        """Check if a manager at ringside interferes, or a booked run-in arrives."""
        if self._interference_happened or not self.managers:
            return None

        for mgr in self.managers:
            # Manager only helps their client (the attacker in this context)
            if not self._helps(mgr, attacker) or (booked_only and not mgr.booked):
                continue

            # Interference chance based on manager's skill
            base_chance = mgr.interference_skill / 100.0
            cunning_bonus = mgr.cunning / 200.0
            chance = base_chance * 0.4 + cunning_bonus * 0.2 + 0.05
            chance = 1.0 if mgr.booked else min(INTERFERENCE_MAX_CHANCE, chance)

            if random.random() > chance:
                continue

            self._interference_happened = True

            # Did they get caught?
            catch = BOOKED_INTERFERENCE_CATCH_CHANCE if mgr.booked else INTERFERENCE_CATCH_CHANCE
            caught = random.random() < referees.scaled(catch, self._ref["catch"])
            if caught:
                # DQ finish — defender wins by disqualification
                if self.match_type not in match_rules.EVERY_MAN_FOR_HIMSELF \
                        and match_rules.allows(self.match_type, "disqualification") and random.random() < referees.scaled(INTERFERENCE_DQ_CHANCE, self._ref["dq"]):
                    self._dq_triggered = True
                    desc = random.choice(INTERFERENCE_CAUGHT).format(
                        mgr=mgr.manager_name, attacker=attacker.name,
                        defender=defender.name
                    )
                    return MatchSpot(
                        tick=self.tick, attacker_id=defender.wrestler_id,
                        defender_id=attacker.wrestler_id,
                        move_name="Disqualification",
                        move_type="interference", damage=0,
                        is_finish=True, finish_type="disqualification",
                        crowd_reaction="The crowd is furious!",
                        heat_change=-5,
                        description=desc,
                    )
                elif mgr.booked:
                    return MatchSpot(
                        tick=self.tick, attacker_id=attacker.wrestler_id,
                        defender_id=defender.wrestler_id,
                        move_name="Ejected",
                        move_type="interference", damage=0,
                        crowd_reaction="The referee throws them out!",
                        heat_change=2,
                        description=(f"{mgr.manager_name} runs in to help {attacker.name}, but the referee sees it "
                                     f"and throws {mgr.manager_name} out of ringside!"),
                    )
                else:
                    # Caught but only warned/ejected
                    desc = random.choice(INTERFERENCE_FAIL).format(
                        mgr=mgr.manager_name, defender=defender.name
                    )
                    return MatchSpot(
                        tick=self.tick, attacker_id=attacker.wrestler_id,
                        defender_id=defender.wrestler_id,
                        move_name="Failed Interference",
                        move_type="interference", damage=0,
                        crowd_reaction="The referee is on to the tricks!",
                        heat_change=2,
                        description=desc,
                    )
            else:
                # Successful interference — bonus damage + momentum
                desc = random.choice(INTERFERENCE_SUCCESS).format(
                    mgr=mgr.manager_name, attacker=attacker.name,
                    defender=defender.name
                )
                damage = BOOKED_INTERFERENCE_DAMAGE if mgr.booked else INTERFERENCE_DAMAGE
                defender.health -= damage
                self._update_momentum(defender, -(BOOKED_INTERFERENCE_MOMENTUM if mgr.booked
                                                  else INTERFERENCE_MOMENTUM_LOSS))
                self._update_momentum(attacker, BOOKED_INTERFERENCE_MOMENTUM if mgr.booked
                                      else INTERFERENCE_MOMENTUM_GAIN)
                if mgr.booked:
                    desc = (f"{mgr.manager_name} runs in behind the referee's back and lays out {defender.name}! "
                            f"{attacker.name} takes over.")
                return MatchSpot(
                    tick=self.tick, attacker_id=attacker.wrestler_id,
                    defender_id=defender.wrestler_id,
                    move_name="Run-in" if mgr.booked else "Manager Interference",
                    move_type="interference", damage=damage,
                    crowd_reaction="The crowd boos the cheating!",
                    heat_change=-3 if attacker.alignment == "heel" else 2,
                    description=desc,
                )

        return None

    def _calculate_rating(self, participants: List[MatchParticipantState]) -> float:
        """Calculate match star rating (0.0 - 5.0).  Delegates to match_rating module."""
        from core_engine.match_rating import calculate_rating
        return calculate_rating(
            self.spots, self.is_title_match, self.rivalry_heat,
            self._interference_happened, self.stipulation,
            self.show_momentum, self.tick, participants,
            venue_capacity=self.venue_capacity,
            title_prestige=getattr(self, "title_prestige", None),
        )

    def _tag_story(self) -> None:
        if self._story_target is None:
            return
        for spot in self.spots:
            if not spot.phase:
                spot.phase = "finish" if spot.is_finish else match_story.phase_of(spot.tick, self._story_target)

    def _read_story(self, winner_id, finish_type):
        if self._story_cast is None:
            return None
        return match_story.read(self.spots, self._story_cast, winner_id=winner_id, finish_type=finish_type,
                                interference=self._interference_happened, stakes=self.story_stakes,
                                big_lift=self.size.big_lifts > 0)

    def _calculate_heat(self) -> int:
        """Calculate final crowd heat level.  Delegates to match_rating module."""
        from core_engine.match_rating import calculate_heat
        return calculate_heat(self.spots, self.show_momentum, self.rivalry_heat)

    def _build_result(self, finish_spot: MatchSpot, attacker: MatchParticipantState,
                      defender: MatchParticipantState,
                      participants: List[MatchParticipantState]) -> MatchResult:
        """Build the final MatchResult."""
        # Computed once and reused everywhere below (for the LLM narrative
        # prompt and as the base for the stored rating) — _calculate_rating
        # adds random noise per call, so calling it twice let the narrative
        # and the persisted match_rating disagree by up to 0.6 stars.
        base_rating = self._calculate_rating(participants)

        # Generate narrative summary
        highlights = [s for s in self.spots if s.damage >=
                      HIGHLIGHT_DAMAGE_THRESHOLD or s.is_near_fall or s.is_finisher or s.is_finish]
        narrative_parts = [s.description for s in highlights[-5:]]  # Last 5 highlights
        narrative = " ".join(narrative_parts)

        # Collect botch events for post-match processing
        botch_events = []
        botch_count = 0
        for s in self.spots:
            if s.is_botch:
                botch_count += 1
                botch_events.append({
                    "attacker_id": s.attacker_id,
                    "victim_id": s.defender_id,
                    "severity": s.botch_severity,
                    "move": s.move_name,
                    "tick": s.tick,
                })

        # Botches hurt match rating
        rating = base_rating
        if botch_count > 0:
            botch_penalty = botch_count * BOTCH_RATING_PENALTY_PER
            for be in botch_events:
                if be["severity"] >= 3:
                    botch_penalty += DANGEROUS_BOTCH_EXTRA_PENALTY
            rating = max(RATING_MIN, rating - botch_penalty)
            rating = round(rating, 1)

        # A match that hits its beats and ends the right way rates higher.
        self._tag_story()
        story = self._read_story(finish_spot.attacker_id, finish_spot.finish_type)
        if story is not None and story.rating_change:
            rating = round(min(RATING_MAX, max(RATING_MIN, rating + story.rating_change)), 1)

        # Keep ALL spots in the result for correct DB persistence.
        # The DB integration layer will persist all events to simulation_log
        # and MatchEventDB. Callers can optionally filter to highlights after.
        result = MatchResult(
            winner_id=finish_spot.attacker_id,
            finish_type=finish_spot.finish_type or "pinfall",
            finish_description=finish_spot.description,
            match_rating=rating,
            crowd_heat=self._calculate_heat(),
            duration_ticks=self.tick,
            spots=self.spots,
            narrative_summary=narrative,
            interference_occurred=self._interference_happened,
            botch_count=botch_count,
            botch_events=botch_events,
            went_into_business=self._shoot_occurred,
            shoot_wrestler_id=self._shoot_wrestler_id,
            story=story.as_dict() if story is not None else None,
        )

        return result


# ---------------------------------------------------------------------------
# DB integration functions — delegated to match_db_integration module.
# Re-exported here for backward compatibility.
# ---------------------------------------------------------------------------

from core_engine.match_db_integration import (  # noqa: E402,F401
    _build_stat_modifiers,
    simulate_match_from_db,
    _generate_post_match_angle,
)
