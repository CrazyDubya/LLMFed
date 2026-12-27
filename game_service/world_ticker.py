"""
World Ticker - advances the game world by one game day.

Each tick processes player actions, AI decisions, scheduled shows,
storyline progression, economy, and world events.
"""

from models.defaults import unless_none
from models.game_models import (
    WorldDB, PlayerActionDB, GameFederationDB, GameWrestlerDB,
    WrestlerStatsDB, ContractDB, ShowDB, MatchDB,
    MatchParticipantDB, StorylineDB, LIVE_STORYLINE_STATUSES,
    GameNarrativeLogDB, WorldNewsDB, WrestlerRelationshipDB,
    TagTeamDB, PPVEventDB, ShowSegmentDB,
)
from game_service.show_service import lock_show_query
from game_service.show_simulation_service import release_lock_for_llm_scope, simulate_show
from game_service.tag_team_data import generate_tag_team_name
from game_service.ticker_query_helpers import (
    get_active_wrestlers, get_npc_federations, get_active_federations,
)
from game_service import (
    adopted_town_service, ai_deal_service, backstage_talk_service, booker_service, briefcase_service,
    business_cycle_service, business_office, contest_service, contract_renewal_service, couples_service,
    crowdfund_service, culture_service, cup_service, fantasy_service, festival_service, finance_service,
    incident_service, inter_federation_service, life_event_service, llm_policy, llm_tape, lookups,
    manager_career_service, multiplayer_service, name_rights_service, pact_service, promoter_deal_service, rng,
    road_agent_service, rookie_draft_service, sealed_bid_service, second_career_service, show_scout_service,
    tick_feed, touring_title_service, writers_room_service,
)
from models.core_models import PlayerDB
from models import ids
from game_service.lifecycle_constants import (
    PUSH_COLD_ACT_MARGIN,
    PUSH_HOT_ACT_MARGIN,
    PUSH_TIER_POPULARITY_EXPECTATIONS,
)
from game_service.player_action_handler import PlayerActionHandler
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from game_service.wrestler_lifecycle_service import recover_injury, vacate_wrestler_titles
import logging
import random
import zlib
from datetime import datetime, timedelta, timezone
from typing import List
from sqlalchemy.orm import Session

def _llm_generate(prompt: str, fallback: str, system_msg: str = None,
                  feature: str = "character_agency") -> str:
    """Generate text via LLM if the world's LLM policy allows it, else return fallback.

    Never raises — any failure returns the fallback text silently.
    """
    if not llm_policy.allowed(feature):
        return fallback

    def call():
        try:
            from llm_abstraction.provider import get_llm
            llm = get_llm()
            response = llm.generate(prompt, system_message=system_msg, max_tokens=200)
            if response and response.content and response.content.strip():
                return response.content.strip()
        except Exception as e:
            logging.getLogger(__name__).debug("LLM generation failed, using fallback: %s", e)
        return None

    # Inside a seeded game day a replay reads the reply its original got.
    reply = llm_tape.reply(feature, system_msg, prompt, call, llm_policy.within_budget)
    return fallback if reply is None else reply


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Day-of-week constants
# ---------------------------------------------------------------------------
MONDAY = 0
TUESDAY = 1
WEDNESDAY = 2
THURSDAY = 3
FRIDAY = 4
SATURDAY = 5
SUNDAY = 6
ZERO_HEAT_GRACE_DAYS = 7
# Of every ticket dollar, what the crew, the trucks and the building take: the bigger the show, the more of it.
STAGING_SHARE, STAGING_PRESTIGE = 0.3, 0.4
MONEY_LIFTS_UP_TO = 60  # money alone raises prestige to here
PRESTIGE_FADES_FROM = 65  # and above here it has to be earned again and again


# ---------------------------------------------------------------------------
# Lazy service loader — avoids circular imports
# ---------------------------------------------------------------------------
_service_cache = {}


def _get_service(module_name: str):
    """Lazy-load a game_service module by name, caching the result."""
    if module_name not in _service_cache:
        import importlib
        _service_cache[module_name] = importlib.import_module(f"game_service.{module_name}")
    return _service_cache[module_name]


def _get_show_service():
    return _get_service("show_service")


def _get_storyline_service():
    return _get_service("storyline_service")


def _get_news_service():
    return _get_service("news_service")


def _get_stable_service():
    return _get_service("stable_service")


def _get_manager_service():
    return _get_service("manager_service")


def advance_game_date(date_str: str, days: int = 1) -> str:
    """Advance a YYYY-MM-DD date string by N days."""
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    dt += timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def get_day_of_week(date_str: str) -> int:
    """Get day of week (0=Monday, 6=Sunday) from date string."""
    return datetime.strptime(date_str, "%Y-%m-%d").weekday()


# What a week does to morale. It used to happen every day, which sent anyone on
# a losing run from content to nothing in two weeks.
MORALE_LOSING, MORALE_WINNING, MORALE_UNBOOKED, MORALE_UNDERPAID = -5, 3, -3, -2
MORALE_STREAK = 3
MORALE_UNBOOKED_DAYS = 14
MORALE_EVEN = 50        # a quiet week brings an unhappy wrestler back toward here
MORALE_RECOVERY = 2
RELEASE_REQUEST_CHANCE = 0.3


# How big a building an AI promotion books for a weekly show.
CAPACITY_SHOWS = 4          # recent shows it goes by
CAPACITY_FILL = 0.85        # it aims to fill this much of the seats
CAPACITY_RANGE = (500, 18_000)


def weekly_capacity(recent: list, prestige: int | None, wobble: float = 0.0) -> int:
    """Seats for the next weekly show: a little more than it has been drawing.

    ``recent`` is (attendance, capacity) of its last weekly shows. A new
    promotion goes by its prestige. A sold-out run moves up a size at a time,
    and nobody books a building their name can't justify.
    """
    low, high = CAPACITY_RANGE
    ceiling = min(high, 1_500 + (prestige or 0) * 165)
    if recent:
        want = sum(drew for drew, _ in recent) / len(recent) / CAPACITY_FILL
    else:
        want = 1_000 + (prestige or 0) * 60
    return int(round(max(low, min(ceiling, want * (1 + wobble))) / 100.0) * 100)


def weekly_morale_change(morale: int, streak: int, days_unbooked: int, underpaid: bool = False) -> int:
    """How much one week moves morale. A week with nothing to complain about heals a little."""
    change = 0
    if streak <= -MORALE_STREAK:
        change += MORALE_LOSING
    if days_unbooked >= MORALE_UNBOOKED_DAYS:
        change += MORALE_UNBOOKED
    if underpaid:
        change += MORALE_UNDERPAID
    if change == 0 and morale < MORALE_EVEN:
        change = min(MORALE_RECOVERY, MORALE_EVEN - morale)
    if streak >= MORALE_STREAK:
        change += MORALE_WINNING
    return change


class WorldTicker:
    """Advances a game world by one day per tick."""

    def __init__(self, db: Session, world_id: str):
        self.db = db
        self.world = lookups.by_id(db, WorldDB, world_id)
        if not self.world:
            raise ValueError(f"World {world_id} not found")
        self.feed: list = []
        self.events: List[str] = tick_feed.PublicLines(self.feed)

    def tick(self, days: int = 1) -> dict:
        """Advance the world by N game days, committing each day separately."""
        results = []
        with get_world_lock(self.world.id):
            for _ in range(days):
                world = lock_world_for_tick(self.db, self.world.id)
                if world is None:
                    raise ValueError("World not found")
                self.world = world
                # Every step of the day asks for wrestlers and promotions by id.
                # Read the world's once and keep them at hand.
                lookups.hold(
                    self.db,
                    "cast",
                    self.db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == self.world.id),
                )
                lookups.hold(
                    self.db,
                    "feds",
                    self.db.query(GameFederationDB).filter(GameFederationDB.world_id == self.world.id),
                )
                # The world's LLM settings (mode, daily budget) apply to everything
                # the tick runs; its LLM spend is written to the world's ledger
                # before each day's commit.
                with llm_policy.world_scope(self.db, self.world), release_lock_for_llm_scope(True):
                    results.append(self._tick_one_day())
                self.db.commit()
            if results:
                world = lock_world_for_tick(self.db, self.world.id)
                if world is not None:
                    self.world = world
                llm_tape.prune(self.db, self.world)
                # A shared world on the league clock waits a full turn from whenever it last moved.
                from game_service import league_clock
                league_clock.restart(self.world)
                self.db.commit()
            summary = {
                "world_id": self.world.id,
                "new_game_date": self.world.current_game_date,
                "new_tick": self.world.current_tick,
                "days_advanced": days,
                "day_results": results,
            }
        return summary

    def _tick_one_day(self) -> dict:
        """Process one game day, seeded from the world's seed and day number."""
        seed = rng.world_seed(self.world)
        tick = (self.world.current_tick or 0) + 1
        with rng.seeded(seed, f"tick:{tick}", world_id=self.world.id), \
                llm_tape.day(self.db, self.world, seed, tick):
            return self._run_day()

    def _run_day(self) -> dict:
        """Process one game day."""
        self.feed = []  # every line in order, each for everyone or only some users
        self.events = tick_feed.PublicLines(self.feed)  # the public lines
        old_date = self.world.current_game_date
        new_date = advance_game_date(old_date)

        self.world.current_game_date = new_date
        self.world.current_tick += 1
        tick = self.world.current_tick
        llm_policy.new_day(self.db, self.world)

        # 1. Process player actions
        self._process_player_actions(earliest_show_date=old_date)
        # 1a. Franchises that run themselves: planned moves first, then the autopilot's own decisions
        self._safe_tick("Franchise queue", self._franchise_queue_tick)
        self._safe_tick("Franchise autopilot", self._franchise_autopilot_tick)

        if new_date.endswith("-01-01"):
            self._safe_tick("Season rhythm", self._season_rhythm_tick)

        # 1b. Brands: tidy rosters, draft week, the yearly draft
        self._safe_tick("Brands", lambda: self._brand_tick(new_date))

        # 2. NPC AI decisions
        self._npc_decisions()
        self._create_due_promoter_ppvs(new_date)
        self._player_vision_tick(new_date)

        # 2b. Festival week sends the computer-run promotions' shows to one region, before they run.
        self._safe_tick("Festival week", lambda: self.events.extend(festival_service.daily(
            self.db, self.world, new_date, self._log_event, self._private_event)))

        # 2c. The touring champion goes on the next host's card, now that today's cards exist
        self._safe_tick("Touring champion", lambda: self.events.extend(touring_title_service.before_shows(
            self.db, self.world, old_date, new_date, self._log_event, self._private_event)))

        # 3. Simulate shows scheduled for the outgoing or incoming day.
        self._simulate_shows(old_date, new_date)

        # 4. Advance storylines
        self._safe_tick("Storylines", lambda: self._advance_storylines())

        # 4b. Belts that sit undefended or vacant lose a little prestige each week
        if get_day_of_week(new_date) == MONDAY:
            from game_service import title_prestige
            self._safe_tick("Title prestige", lambda: title_prestige.weekly_drift(
                self.db, self.world.id, new_date))

        # 5. Economy tick
        self._safe_tick("Weekly money", lambda: self._economy_tick())

        # 6. Random world events
        self._safe_tick("Random events", lambda: self._world_events(new_date))

        # 7. Contract management. Deals first, so a loaned wrestler is home
        # before their contract is looked at.
        self._safe_tick("Promoter deals", lambda: promoter_deal_service.process_deals(
            self.db, self.world, new_date, self._log_event, self._private_event,
        ))
        self._safe_tick("The Cup", lambda: self.events.extend(cup_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event)))
        self._safe_tick("Fantasy teams", lambda: self.events.extend(fantasy_service.new_year(
            self.db, self.world, new_date, self._log_event)))
        self._safe_tick("Pacts between promotions", lambda: pact_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event))
        self._safe_tick("Managers who are players", lambda: manager_career_service.tick(
            self.db, self.world, new_date, self._private_event))
        self._safe_tick("Scouts at rival shows", lambda: show_scout_service.tick(
            self.db, self.world, new_date, self._private_event))
        self._safe_tick("Adopted home towns", lambda: self.events.extend(adopted_town_service.weekly(
            self.db, self.world, new_date, self._log_event)))
        self._safe_tick("AI deals", lambda: ai_deal_service.tick(self.db, self.world, new_date))
        # Then renewal talks, so a deal signed today
        # extends the contract before expiry looks at it.
        self._safe_tick("Contract renewals", lambda: contract_renewal_service.process_renewals(
            self.db, self.world, new_date, self._log_event, self._private_event,
        ))
        self._safe_tick("Contracts", lambda: self._check_contracts(new_date))
        self._safe_tick("Name rights", lambda: self.events.extend(name_rights_service.daily(
            self.db, self.world, new_date, self._log_event, self._private_event)))
        # 7b. Promises made in backstage talks: kept, broken, or void
        self._safe_tick("Backstage promises", lambda: backstage_talk_service.check_promises(
            self.db, self.world.id, new_date, self._private_event,
        ))
        # 7c. Trouble in the locker room at promotions a person runs
        self._safe_tick("Backstage incidents", lambda: incident_service.tick(
            self.db, self.world, new_date, self._private_event,
        ))

        # 8. Wrestler condition recovery
        self._safe_tick("Recovery", lambda: self._recover_conditions())

        # 8b. Popularity settles toward recent form once a week
        if get_day_of_week(new_date) == MONDAY:
            self._safe_tick("Road agents", lambda: road_agent_service.pay(self.db, self.world))
            self._safe_tick("On-screen couples", lambda: self.events.extend(couples_service.weekly(
                self.db, self.world, new_date, self._log_event, self._private_event)))
            self._safe_tick("Writers' room", lambda: writers_room_service.weekly(self.db, self.world, new_date, self._private_event))
            self._safe_tick("Second careers", lambda: self.events.extend(second_career_service.tick(
                self.db, self.world, new_date, self._log_event, self._private_event)))
            from game_service import popularity_service
            self._safe_tick("Popularity", lambda: popularity_service.weekly_settle(self.db, self.world, new_date))
            from game_service import motion_service
            self._safe_tick("Year in motion", lambda: motion_service.write_down(self.db, self.world, new_date))

        # 9. Morale processing
        self._safe_tick("Morale", lambda: self._process_morale(new_date))

        # 10. Tag team management (Tuesdays)
        self._safe_tick("Tag teams", lambda: self._manage_tag_teams(new_date))

        # 11. Inter-federation dynamics
        self._safe_tick("Talent market", lambda: self._inter_federation_dynamics(new_date))
        self._safe_tick("Crowdfunded cards", lambda: crowdfund_service.daily(
            self.db, self.world, new_date, self._log_event, self._private_event))
        self._safe_tick("Contests", lambda: self.events.extend(contest_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event)))
        self._safe_tick("Rookie draft", lambda: self.events.extend(rookie_draft_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event)))
        self._safe_tick("Sealed bids", lambda: self.events.extend(sealed_bid_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event)))

        # 12. Weekly news generation (Sundays)
        self._generate_weekly_news(new_date)
        # 12b. The press: scoops settle, press conferences open and close, Sunday scoops.
        # Commit deterministic day state before LLM-backed press/hype phases when LLM is active.
        self._safe_tick(
            "Press", lambda: self._press_tick(new_date), nested=not llm_policy.allowed("press"),
        )
        self._safe_tick("Surprises", lambda: self._surprise_tick(new_date))
        self._safe_tick(
            "Hype packages",
            lambda: self._hype_tick(new_date),
            nested=not llm_policy.allowed("hype_package"),
        )
        self._safe_tick("Owner targets", lambda: self._owner_target_tick(new_date))
        self._safe_tick("Bookers for hire", lambda: self.events.extend(booker_service.tick(
            self.db, self.world, new_date, self._log_event, self._private_event)))
        # 12c. Rival promoters: invasions resolve after their show, grudges cool, sore rivals strike
        self._safe_tick("Rival promoters", lambda: self._rival_tick(new_date))

        # 13. Wrestler lifecycle (Groups 1-6)
        self._safe_tick("Wrestler careers", lambda: self._wrestler_lifecycle(new_date))

        # 13b. Character memory: last month on the 1st, last year on Jan 1
        self._safe_tick(
            "Character memory",
            lambda: self._compact_memories(new_date),
            nested=not llm_policy.allowed("memory"),
        )

        # 14. Persona & social media (Group 7)
        self._persona_tick(new_date)
        self._safe_tick("Life events", lambda: life_event_service.tick(
            self.db, self.world, new_date, self._private_event,
        ))

        # 15. Stable/faction internal dynamics (Wednesdays + Saturdays)
        self._stable_dynamics_tick(new_date)

        # 16. Manager effectiveness tracking (Thursdays)
        self._manager_tick(new_date)

        # 17. Character agency — LLM-driven wrestler decisions
        self._character_agency_tick(new_date)

        # 17b. Scenario goal: won, lost, or still going
        self._safe_tick("Scenario", lambda: self._scenario_tick(new_date))

        # 17c. Followers hear what changed for wrestlers they follow
        # Sunday's highlight package goes out before follow alerts are read (game_service.highlight_service).
        self._safe_tick("Highlight package", lambda: self._highlight_tick(new_date))
        self._safe_tick("Follow alerts", lambda: self._follow_tick(new_date))

        # 17d. Old match detail and social posts go, so long-running worlds stay light
        if get_day_of_week(new_date) == MONDAY:
            from game_service import archive_service
            self._safe_tick("Tidying old records", lambda: archive_service.weekly(self.db, self.world, new_date))

        # 18. Reset daily LLM budget window and log spend
        self._reset_llm_budget()

        return {
            "game_date": new_date,
            "tick": tick,
            "events": list(self.events),
            "feed": self.feed,
        }

    def _franchise_queue_tick(self) -> None:
        from game_service.franchise import orders
        orders.run_day(self.db, self.world, self._log_event)

    def _franchise_autopilot_tick(self) -> None:
        from game_service.franchise import autopilot
        autopilot.run_day(
            self.db, self.world, self._log_event, plan_ppvs=self._npc_vision_check,
            tell=lambda fed_id, line: self._private_event(line, federation_ids=[fed_id]))

    def _season_rhythm_tick(self) -> None:
        from game_service.franchise import skips
        skips.rhythm_day(self.db, self.world)

    def _highlight_tick(self, new_date: str) -> None:
        from game_service import highlight_service
        if highlight_service.tick(self.db, self.world, new_date):
            self.events.append("This week's highlight package is out.")

    def _follow_tick(self, new_date: str) -> None:
        from game_service import follow_service, subject_follow_service
        follow_service.tick(self.db, self.world, new_date)
        subject_follow_service.tick(self.db, self.world, new_date)

    def _scenario_tick(self, new_date: str) -> None:
        from game_service import scenario_service

        line = scenario_service.check(self.db, self.world, new_date)
        if line:
            self.events.append(line)

    # ------------------------------------------------------------------
    # Phase 1: Process player action queue
    # ------------------------------------------------------------------

    def _process_player_actions(self, *, earliest_show_date: str | None = None):
        """Process pending player actions."""
        handler = PlayerActionHandler(self.db, self.world, self._log_event, earliest_show_date=earliest_show_date)

        pending = self.db.query(PlayerActionDB).filter(
            PlayerActionDB.world_id == self.world.id,
            PlayerActionDB.status == "pending",
        ).all()

        signed_today = {}  # wrestler id -> player who signed them this tick
        for action in multiplayer_service.order_actions(self.db, self.world.id, pending):
            target = multiplayer_service.signing_target(action)
            try:
                action.status = "processing"
                result = handler.execute(action)
                action.status = "completed"
                action.result = result
                action.processed_at = datetime.now(timezone.utc)
                self._private_event(f"Processed action: {action.action_type}", player_ids=[action.player_id])
                if target:
                    signed_today[target] = action.player_id
            except Exception as e:
                action.status = "failed"
                # Losing to a rival's signing says so without revealing their offer.
                outbid = target in signed_today and signed_today[target] != action.player_id
                error = multiplayer_service.OUTBID if outbid else str(e)
                action.result = {"error": error}
                action.processed_at = datetime.now(timezone.utc)
                logger.warning(f"Player action {action.id} failed: {e}")

    # ------------------------------------------------------------------
    # Phase 2: NPC AI decisions
    # ------------------------------------------------------------------

    def _npc_decisions(self):
        """AI-controlled federations and wrestlers make decisions.

        Uses the booking vision system to:
        - Book PPV shows when the calendar says so
        - Book weekly TV that builds toward the next PPV
        - Plan PPV cards when entering the build window
        - Adapt vision when circumstances change (hot/cold acts)
        """
        day_of_week = get_day_of_week(self.world.current_game_date)
        game_date = self.world.current_game_date

        npc_feds = get_npc_federations(self.db, self.world.id)
        if not npc_feds:
            return

        todays_ppvs = self.db.query(PPVEventDB).filter(
            PPVEventDB.world_id == self.world.id,
            PPVEventDB.federation_id.in_([fed.id for fed in npc_feds]),
            PPVEventDB.scheduled_date == game_date,
            PPVEventDB.is_completed.is_(False),
            PPVEventDB.show_id.is_(None),
        ).order_by(PPVEventDB.created_at, PPVEventDB.id).all()
        ppv_by_fed = {}
        for ppv in todays_ppvs:
            ppv_by_fed.setdefault(ppv.federation_id, ppv)

        for fed in npc_feds:
            # Check if today is a PPV day
            ppv = ppv_by_fed.get(fed.id)
            if ppv:
                self._npc_book_ppv_show(fed, ppv)
            else:
                # Regular weekly show on the fed's designated day. Uses a
                # stable hash (not the builtin hash(), which is randomized
                # per-process for strings) and the immutable id rather than
                # the name, so a fed's show day survives a restart. A seeded
                # world's ids drop their world namespace here, so same-seed
                # worlds share show days.
                from game_service import brand_service
                if brand_service.brands(self.db, fed.id):
                    # A split promotion airs each brand's show on that brand's day.
                    for brand in brand_service.brand_for_today(self.db, fed.id, game_date):
                        self._npc_book_weekly_show(fed, brand)
                else:
                    show_day = zlib.crc32(ids.stable_key(fed.id).encode()) % 7
                    if day_of_week == show_day:
                        self._npc_book_weekly_show(fed)

            # Weekly vision check: plan upcoming PPV cards, adapt to hot/cold acts
            if day_of_week == MONDAY:  # Planning day
                self._npc_vision_check(fed, game_date)

    def _create_due_promoter_ppvs(self, game_date: str):
        events = self.db.query(PPVEventDB, GameFederationDB).join(
            GameFederationDB, GameFederationDB.id == PPVEventDB.federation_id,
        ).filter(
            PPVEventDB.world_id == self.world.id,
            GameFederationDB.world_id == self.world.id,
            GameFederationDB.is_active,
            GameFederationDB.is_npc.is_(False),
            PPVEventDB.scheduled_date == game_date,
            PPVEventDB.is_completed.is_(False),
        ).order_by(PPVEventDB.created_at, PPVEventDB.id).all()
        for ppv, fed in events:
            if ppv.show_id is None:
                _get_show_service().create_ppv_show(self.db, fed, ppv)
            ppv.is_completed = True

    def _npc_book_ppv_show(self, fed: GameFederationDB, ppv: PPVEventDB):
        """Book and create a PPV show from the PPV calendar."""
        show_svc = _get_show_service()
        show = show_svc.create_ppv_show(self.db, fed, ppv)

        # Book the card using planned matches from PPV + vision
        segments = show_svc.npc_book_card(self.db, show, ppv_event=ppv)
        ppv.is_completed = True
        self.db.add(ppv)

        if segments:
            self.events.append(
                f"PPV: {ppv.name} ({len(segments)} matches, capacity {ppv.capacity})"
            )

    def _rival_tick(self, game_date: str):
        from game_service import rival_service
        self.events.extend(rival_service.tick(self.db, self.world, game_date, self._private_event))

    def _press_tick(self, game_date: str):
        from game_service import press_service
        self.events.extend(press_service.tick(self.db, self.world, game_date, self._log_event))

    def _surprise_tick(self, game_date: str):
        from game_service import surprise_service
        self.events.extend(surprise_service.tick(self.db, self.world, game_date, self._log_event))

    def _hype_tick(self, game_date: str):
        from game_service import feud_story
        self.events.extend(
            feud_story.tick(
                self.db, self.world, game_date, commit=llm_policy.allowed("hype_package"),
            )
        )

    def _owner_target_tick(self, game_date: str):
        from game_service import owner_target_service
        owner_target_service.tick(self.db, self.world, game_date, self._log_event)

    def _brand_tick(self, game_date: str):
        from game_service import brand_service
        self.events.extend(brand_service.tick(self.db, self.world, game_date, self._log_event))

    def _npc_book_weekly_show(self, fed: GameFederationDB, brand=None):
        """NPC federation auto-books a weekly show, building toward next PPV."""
        if pact_service.is_dark(self.db, fed.id, self.world.current_game_date):
            self.events.append(f"{fed.short_name or fed.name} is off the air this week: they lost a bet.")
            return
        show_svc = _get_show_service()

        # Check if we're in a PPV build window
        from game_service.ppv_calendar_service import get_next_ppv, is_build_window, is_go_home_week
        next_ppv = get_next_ppv(self.db, fed.id, self.world.current_game_date)

        show_name = f"{fed.short_name or fed.name} Weekly"
        if next_ppv and is_go_home_week(self.world.current_game_date, next_ppv.scheduled_date):
            if getattr(next_ppv, 'is_crown_jewel', False):
                show_name = f"{fed.short_name or fed.name} {next_ppv.name} Go-Home Special"
            else:
                show_name = f"{fed.short_name or fed.name} Go-Home Show"
        elif next_ppv and is_build_window(self.world.current_game_date, next_ppv.scheduled_date):
            if getattr(next_ppv, 'is_crown_jewel', False):
                show_name = f"Road to {next_ppv.name}"
            else:
                show_name = f"{fed.short_name or fed.name} Weekly (Building to {next_ppv.name})"

        if brand is not None:
            show_name = brand.show_name if show_name == f"{fed.short_name or fed.name} Weekly" \
                else f"{brand.show_name}: {show_name.removeprefix(f'{fed.short_name or fed.name} ')}"
            show_name = show_name[:100]
        from game_service.world_service import pick_venue
        weekly_cap = weekly_capacity(
            self.db.query(ShowDB.attendance, ShowDB.capacity).filter(
                ShowDB.federation_id == fed.id, ShowDB.show_type == "weekly", ShowDB.is_completed.is_(True),
                ShowDB.attendance.isnot(None), ShowDB.brand_id == (brand.id if brand is not None else None),
            ).order_by(ShowDB.game_date.desc(), ShowDB.id).limit(CAPACITY_SHOWS).all(),
            fed.prestige, random.uniform(-0.1, 0.1),
        )
        weekly_venue = pick_venue(fed.home_region or "Northeast", weekly_cap, self.world)
        show = show_svc.create_show(
            self.db, self.world.id, fed.id,
            name=show_name,
            show_type="weekly",
            venue=weekly_venue,
            capacity=weekly_cap,
            game_date=self.world.current_game_date,
            brand_id=brand.id if brand is not None else None,
        )
        segments = show_svc.npc_book_card(self.db, show, next_ppv=next_ppv)
        if segments:
            self.events.append(
                f"{fed.short_name or fed.name} airs weekly show ({len(segments)} matches)"
            )

    def _player_vision_tick(self, game_date: str):
        """Keep player federations' creative plans in step with their rosters."""
        def _tick():
            from game_service import creative_plan_service
            for fed in self.db.query(GameFederationDB).filter(
                GameFederationDB.world_id == self.world.id,
                GameFederationDB.is_npc.is_(False),
                GameFederationDB.is_active.is_(True),
            ).all():
                for line in creative_plan_service.sync_player_vision(self.db, fed, game_date):
                    self._private_event(f"[CREATIVE] {fed.short_name}: {line}", federation_ids=[fed.id])
        self._safe_tick("Player creative plan sync", _tick)

    def _npc_vision_check(self, fed: GameFederationDB, game_date: str):
        """Weekly strategic check — plan PPV cards and adapt to hot/cold acts."""
        from models.game_models import BookingVisionDB
        from game_service.ppv_calendar_service import (
            get_next_ppv, is_build_window, is_go_home_week,
            plan_ppv_card_from_vision, ink_ppv_match,
        )
        from game_service.booking_vision_service import (
            adapt_vision_for_hot_act, adapt_vision_for_cold_act,
        )

        vision = lookups.one(self.db, BookingVisionDB, federation_id=fed.id)
        if not vision:
            return

        # Plan upcoming PPV card if entering build window
        next_ppv = get_next_ppv(self.db, fed.id, game_date)
        if next_ppv and is_build_window(game_date, next_ppv.scheduled_date):
            # Only plan once (check if matches already penciled)
            if not next_ppv.planned_main_event and not next_ppv.planned_matches:
                plan_ppv_card_from_vision(self.db, next_ppv, vision)
                self.events.append(f"{fed.short_name}: PPV card planned for {next_ppv.name}")

        # Go-home week: convert the penciled card to ink — publicly
        # announced and no longer subject to hot/cold-act reshuffling.
        if next_ppv and is_go_home_week(game_date, next_ppv.scheduled_date):
            card_matches = list(next_ppv.planned_matches or [])
            if next_ppv.planned_main_event:
                card_matches.append(next_ppv.planned_main_event)
            for match in card_matches:
                if match.get("status") == "penciled":
                    ink_ppv_match(next_ppv, match.get("wrestler_ids", []))

        # Check for hot/cold acts — wrestlers whose popularity diverges from push tier
        from models.game_models import WrestlerPushDB
        pushes = self.db.query(WrestlerPushDB).filter(
            WrestlerPushDB.federation_id == fed.id,
        ).all()

        wrestlers_by_id = {
            w.id: w for w in self.db.query(GameWrestlerDB).filter(
                GameWrestlerDB.id.in_([push.wrestler_id for push in pushes]),
            ).all()
        }

        for push in pushes:
            push.weeks_at_tier = (push.weeks_at_tier or 0) + 1
            wrestler = wrestlers_by_id.get(push.wrestler_id)
            if not wrestler:
                continue

            # Hot act: popularity way above their tier
            expected = PUSH_TIER_POPULARITY_EXPECTATIONS.get(push.push_tier, 40)

            if wrestler.popularity > expected + PUSH_HOT_ACT_MARGIN and push.direction != "rising":
                adapt_vision_for_hot_act(self.db, vision, wrestler.id, game_date)
            elif (wrestler.popularity < expected - PUSH_COLD_ACT_MARGIN
                  and push.push_tier in ("main_event", "upper_midcard")):
                adapt_vision_for_cold_act(self.db, vision, wrestler.id, game_date)

    # ------------------------------------------------------------------
    # Phase 3: Simulate shows
    # ------------------------------------------------------------------

    def _simulate_shows(self, old_date: str, new_date: str):
        """Simulate pending shows on either date of this tick."""
        pending = self.db.query(ShowDB).filter(
            ShowDB.world_id == self.world.id,
            ShowDB.game_date.in_((old_date, new_date)),
            ShowDB.is_completed.is_(False),
            ShowDB.is_canceled.is_(False),
        )
        shows = lock_show_query(pending).order_by(ShowDB.game_date, ShowDB.id).all()

        for show in shows:
            result = simulate_show(self.db, show, self.world, self._log_event)
            self.events.extend(result.get("events", []))

    # ------------------------------------------------------------------
    # Phase 4: Storyline advancement
    # ------------------------------------------------------------------

    def _advance_storylines(self):
        """Progress active storylines and periodically generate new ones."""
        sl_svc = _get_storyline_service()
        game_date = self.world.current_game_date
        expired_cold_arcs = False

        active = self.db.query(StorylineDB).filter(
            StorylineDB.world_id == self.world.id,
            StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
        ).all()

        for storyline in active:
            # Storylines heat decays daily — unserviced storylines fade faster
            decay_chance = 0.3  # 30% chance per day (was 10%)
            decay_amount = 1
            if storyline.status == "climax":
                decay_chance = 0.5  # Climax storylines need constant fuel
                decay_amount = 2
            if random.random() < decay_chance:
                storyline.heat = max(0, storyline.heat - decay_amount)

            # Storylines can naturally escalate
            if storyline.status == "brewing" and storyline.heat > 60:
                storyline.status = "active"
            elif storyline.status == "active" and storyline.heat > 85:
                storyline.status = "climax"

            # Long-running climax storylines auto-resolve
            if storyline.status == "climax" and storyline.heat < 30:
                sl_svc.resolve_storyline(self.db, storyline, "Fizzled out", game_date=game_date)
            elif storyline.status in ("brewing", "active") and storyline.heat == 0:
                if storyline.zero_heat_since is None:
                    storyline.zero_heat_since = game_date
                elif game_date >= advance_game_date(storyline.zero_heat_since, ZERO_HEAT_GRACE_DAYS):
                    sl_svc.resolve_storyline(self.db, storyline, "Fizzled out after a week at zero heat", game_date=game_date)
                    storyline.end_date = game_date
                    expired_cold_arcs = True

        if expired_cold_arcs:
            self.db.flush()

        # Weekly storyline generation (on Wednesdays)
        if get_day_of_week(game_date) == WEDNESDAY:
            new_sls = sl_svc.auto_generate_storylines(self.db, self.world.id, game_date)
            for sl in new_sls:
                self.events.append(f"New storyline: {sl.name}")

    # ------------------------------------------------------------------
    # Phase 5: Economy
    # ------------------------------------------------------------------

    def _economy_tick(self):
        """Weekly financial processing (on Sundays)."""
        if get_day_of_week(self.world.current_game_date) != SUNDAY:
            return

        feds = get_active_federations(self.db, self.world.id)
        briefcase_service.weekly(
            self.db, self.world, notify=lambda line, fids: self._private_event(line, federation_ids=fids))

        for fed in feds:
            # Calculate weekly expenses (salaries)
            contracts = self.db.query(ContractDB).filter(
                ContractDB.federation_id == fed.id,
                ContractDB.status == "active",
            ).all()
            total_salary = sum(c.salary_weekly for c in contracts)

            # Add TV deal income; networks pay more in a boom and less in a slump.
            # Running the office, and the crew, trucks and building behind every ticket sold.
            staging = STAGING_SHARE + STAGING_PRESTIGE * ((fed.prestige or 0) / 100) ** 2
            operations = random.uniform(5000, 20000) + staging * finance_service.week_gates(
                self.db, fed.id, self.world.current_game_date)
            tv_money = (fed.tv_deal_value or 0.0) * business_cycle_service.multiplier(
                self.world, self.world.current_game_date)
            income = tv_money + fed.weekly_revenue
            expenses = total_salary + operations
            # The business office: sponsors, production, the TV contract's clause, last week's sheet.
            office = business_office.settle_week(
                self.db, self.world, fed, salaries=total_salary, operations=operations,
                shows_net=fed.weekly_revenue or 0.0,
                notify=lambda line, fid=fed.id: self._private_event(line, federation_ids=[fid]),
            )
            income += office["income"]
            expenses += office["expense"]

            fed.budget += income - expenses
            fed.weekly_expenses = round(expenses, 2)
            culture_service.weekly(self.db, fed)
            # Write the week down for the promotion's financial statements (game_service.finance_service).
            try:
                week = finance_service.record_week(
                    self.db, fed, self.world.current_game_date, tv=tv_money,
                    shows_net=fed.weekly_revenue or 0.0, sponsors=office["income"], salaries=total_salary,
                    operations=operations, production=office["expense"] - office.get("medical", 0.0),
                    medical=office.get("medical", 0.0))
                week.budget_after = round(fed.budget, 2)
            except Exception as e:
                logger.warning("Finance week failed for federation %s: %s", fed.id, e)
            fed.weekly_revenue = 0  # Reset for next week

            # Prestige adjusts slowly based on finances and show quality
            if fed.budget < 0:
                fed.prestige = max(0, fed.prestige - 1)
            else:
                # Money buys a small name, not a great one, and a great one fades unless the shows keep it up.
                luck = random.random()
                if fed.budget > 200000 and fed.prestige < MONEY_LIFTS_UP_TO and luck < 0.5:
                    fed.prestige += 1
                elif fed.prestige > PRESTIGE_FADES_FROM and luck < (fed.prestige - PRESTIGE_FADES_FROM) / 40:
                    fed.prestige -= 1

    # ------------------------------------------------------------------
    # Phase 6: World events
    # ------------------------------------------------------------------

    def _world_events(self, game_date: str):
        """Random events: injuries, retirements, etc."""
        # Small chance of random events per day
        if random.random() < 0.05:  # 5% per day
            self._random_injury(game_date)

        if random.random() < 0.01:  # 1% per day
            self._random_retirement(game_date)

    def _random_injury(self, game_date: str):
        """Random wrestler injury."""
        wrestlers = [
            w for w in get_active_wrestlers(self.db, self.world.id)
            if not w.is_injured
        ]

        if not wrestlers:
            return

        # Weight by injury_prone stat
        victim = random.choice(wrestlers)
        stats = lookups.one(self.db, WrestlerStatsDB, wrestler_id=victim.id)

        injury_chance = (stats.injury_prone if stats else 30) / 100
        if random.random() > injury_chance:
            return

        weeks_out = random.randint(2, 26)
        from game_service import injuries
        injuries.injure(victim, game_date, weeks_out, cause="training")
        victim.condition = max(0, victim.condition - random.randint(20, 50))

        self._log_event(
            "injury",
            f"{victim.name} suffers injury, out {weeks_out} weeks",
            [victim.id],
            importance=7,
        )
        self.events.append(f"INJURY: {victim.name} (out {weeks_out} weeks)")
        _get_news_service().generate_injury_news(
            self.db, self.world.id, victim, weeks_out, game_date,
        )

        def _tick_vision_injury():
            from models.game_models import BookingVisionDB
            from game_service.booking_vision_service import adapt_vision_for_injury
            contract = self.db.query(ContractDB).filter(
                ContractDB.wrestler_id == victim.id,
                ContractDB.status == "active",
            ).first()
            if not contract:
                return
            vision = lookups.one(self.db, BookingVisionDB, federation_id=contract.federation_id)
            if vision:
                adapt_vision_for_injury(self.db, vision, victim.id, weeks_out, game_date)

        self._safe_tick("Vision adaptation for injury", _tick_vision_injury)

    def _random_retirement(self, game_date: str):
        """Pressure-based retirement (replaces flat random)."""
        from game_service.audit_service import record_change
        from game_service.wrestler_lifecycle_service import (
            calculate_retirement_pressure, retire_wrestler,
        )

        wrestlers = self.db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == self.world.id,
            GameWrestlerDB.is_active,
            GameWrestlerDB.age >= 34,
        ).all()

        for w in wrestlers:
            pressure = calculate_retirement_pressure(w)
            if pressure > 0 and random.random() < pressure / 1000:
                contracts, titles = retire_wrestler(self.db, w, game_date)
                self._log_event(
                    "retirement",
                    f"{w.name} announces retirement after {w.experience_years} years",
                    [w.id],
                    importance=8,
                )
                self.events.append(f"RETIREMENT: {w.name}")
                record_change(
                    self.db, entity_type="wrestler", entity_id=w.id,
                    field_name="is_active", old_value=True, new_value=False,
                    action="retire", actor_type="system", world_id=self.world.id,
                    reason=f"retirement_pressure={pressure}",
                )

                for contract in contracts:
                    record_change(
                        self.db, entity_type="contract", entity_id=contract.id,
                        field_name="status", old_value="active", new_value="terminated",
                        action="terminate", actor_type="system", world_id=self.world.id,
                        reason="wrestler_retired",
                    )
                    self._adapt_vision_for_departure(w.id, contract.federation_id, game_date)

                for title in titles:
                    self._log_event(
                        "title_vacated",
                        f"The {title.name} is vacated after {w.name}'s retirement",
                        [w.id, title.id],
                        importance=7,
                    )
                    self.events.append(f"TITLE VACATED: {title.name}")

                break  # One retirement per day max

    # ------------------------------------------------------------------
    # Phase 7: Contract management
    # ------------------------------------------------------------------

    def _check_contracts(self, game_date: str):
        """Expire due contracts and handle departures from a federation."""
        from game_service.audit_service import record_change

        expiring = self.db.query(ContractDB).filter(
            ContractDB.world_id == self.world.id,
            ContractDB.status == "active",
            ContractDB.loan_deal_id.is_(None),  # loans end in promoter_deal_service
            ContractDB.end_date != None,
            ContractDB.end_date <= game_date,
        ).all()
        if not expiring:
            return

        for contract in expiring:
            contract.status = "expired"
        self.db.flush()

        active_pairs = set(self.db.query(ContractDB.wrestler_id, ContractDB.federation_id).filter(
            ContractDB.world_id == self.world.id,
            ContractDB.status == "active",
            ContractDB.wrestler_id.in_({contract.wrestler_id for contract in expiring}),
        ).all())
        signed_wrestlers = {wrestler_id for wrestler_id, _ in active_pairs}
        departures = {}

        for contract in expiring:
            wrestler, fed = contract.wrestler, contract.federation
            if not wrestler:
                continue

            fed_name = (fed.short_name or fed.name) if fed else "Unknown"
            description = f"{wrestler.name}'s contract with {fed_name} has expired"
            event = f"Contract expired: {wrestler.name}'s deal with {fed_name}"
            if wrestler.id not in signed_wrestlers:
                description += " — now a free agent!"
                event = f"Contract expired: {wrestler.name} is now a free agent"
            self._log_event("contract_expired", description, [wrestler.id, contract.federation_id], importance=6)
            self.events.append(event)
            record_change(
                self.db, entity_type="contract", entity_id=contract.id,
                field_name="status", old_value="active", new_value="expired",
                action="expire", actor_type="system", world_id=self.world.id,
                reason="end_date_reached",
            )

            pair = (wrestler.id, contract.federation_id)
            if pair not in active_pairs and (pair not in departures or contract.end_date > departures[pair].end_date):
                departures[pair] = contract

        for contract in departures.values():
            wrestler, fed = contract.wrestler, contract.federation
            fed_name = fed.name if fed else "Unknown"
            self._adapt_vision_for_departure(wrestler.id, contract.federation_id, contract.end_date)
            titles = vacate_wrestler_titles(
                self.db, wrestler, contract.end_date, reason="vacated", federation_id=contract.federation_id,
            )
            if titles:
                self._downgrade_pending_title_defenses(wrestler.id, contract.federation_id, [t.id for t in titles])
            for title in titles:
                self._log_event(
                    "title_vacated", f"The {title.name} is vacated after {wrestler.name} leaves {fed_name}",
                    [wrestler.id, title.id], importance=7,
                )
                self.events.append(f"TITLE VACATED: {title.name}")

        # Same-day transfer settlement must see the vacancies even with autoflush disabled.
        self.db.flush()

    def _downgrade_pending_title_defenses(self, wrestler_id: str, federation_id: str, title_ids: list[str]):
        defenses = self.db.query(MatchDB).join(MatchDB.segment).join(ShowSegmentDB.show).filter(
            MatchDB.world_id == self.world.id,
            MatchDB.championship_id.in_(title_ids),
            MatchDB.is_title_match.is_(True),
            MatchDB.is_completed.is_(False),
            ShowSegmentDB.is_completed.is_(False),
            ShowDB.world_id == self.world.id,
            ShowDB.federation_id == federation_id,
            ShowDB.is_completed.is_(False),
            ShowDB.is_canceled.is_(False),
            MatchDB.participants.any(
                (MatchParticipantDB.wrestler_id == wrestler_id) & (MatchParticipantDB.role == "competitor"),
            ),
        ).all()
        for match in defenses:
            match.is_title_match = False
            match.championship_id = None

    def _adapt_vision_for_departure(self, wrestler_id: str, federation_id: str, game_date: str):
        """Drop a departing wrestler from the federation's booking vision."""
        def _tick_vision_departure():
            from models.game_models import BookingVisionDB
            from game_service.booking_vision_service import adapt_vision_for_departure
            vision = lookups.one(self.db, BookingVisionDB, federation_id=federation_id)
            if vision:
                adapt_vision_for_departure(self.db, vision, wrestler_id, game_date)

        self._safe_tick("Vision adaptation for departure", _tick_vision_departure)

    # ------------------------------------------------------------------
    # Phase 8: Recovery
    # ------------------------------------------------------------------

    def _recover_conditions(self):
        """Wrestlers recover condition daily."""
        wrestlers = get_active_wrestlers(self.db, self.world.id)

        for w in wrestlers:
            if recover_injury(w, self.world.current_game_date):
                self.events.append(f"{w.name} returns from injury")
            elif not w.is_injured:
                # Natural condition recovery
                w.condition = min(100, w.condition + random.randint(1, 3))

    # ------------------------------------------------------------------
    # Phase 9: Morale processing
    # ------------------------------------------------------------------

    def _process_morale(self, game_date: str):
        """Weekly (Mondays): morale moves with streaks, booking and pay."""
        from game_service import career_asks

        if get_day_of_week(game_date) != MONDAY:
            return
        wrestlers = [
            w for w in get_active_wrestlers(self.db, self.world.id)
            if not w.is_injured
        ]

        contracts_by_wrestler = {
            c.wrestler_id: c for c in self.db.query(ContractDB).filter(
                ContractDB.wrestler_id.in_([w.id for w in wrestlers]),
                ContractDB.status == "active",
            ).all()
        }

        for w in wrestlers:
            contract = contracts_by_wrestler.get(w.id)
            unbooked = 0
            if contract and w.last_booked_date:
                unbooked = self._days_between(w.last_booked_date, game_date)
            change = weekly_morale_change(
                w.morale, (w.win_streak or 0) if contract else 0, unbooked,  # a free agent's last run is over
                underpaid=bool(contract and w.popularity > 60 and contract.salary_weekly < 1500),
            )
            if change:
                w.morale = max(0, min(100, w.morale + change))

            # Rock bottom: they ask the booker for their release, in the Locker Room.
            if contract and w.morale < 20 and w.is_npc and random.random() < RELEASE_REQUEST_CHANCE:
                ask = career_asks.ask_for_release(self.db, self.world, w, contract, game_date)
                if ask is not None:
                    self._log_event(
                        "release_request",
                        f"{w.name} has requested their release",
                        [w.id, ask.federation_id], importance=7,
                    )
                    self.events.append(f"{w.name} requests release!")

    def _days_between(self, date1: str, date2: str) -> int:
        """Calculate days between two YYYY-MM-DD strings."""
        try:
            d1 = datetime.strptime(date1, "%Y-%m-%d")
            d2 = datetime.strptime(date2, "%Y-%m-%d")
            return abs((d2 - d1).days)
        except (ValueError, TypeError):
            return 0

    def _is_long_term_injured(self, wrestler, game_date: str, weeks_threshold: int = 8) -> bool:
        """Check if a wrestler is injured for more than threshold weeks."""
        if not wrestler.is_injured or not wrestler.injury_return_date:
            return False
        return self._days_between(game_date, wrestler.injury_return_date) / 7 > weeks_threshold

    def _get_fed_roster_ids(self, fed: GameFederationDB) -> list:
        """Get all active wrestler IDs in a federation."""
        contracts = self.db.query(ContractDB).filter(
            ContractDB.federation_id == fed.id,
            ContractDB.status == "active",
        ).all()
        return [c.wrestler_id for c in contracts]

    # ------------------------------------------------------------------
    # Phase 10: Tag team management
    # ------------------------------------------------------------------

    def _manage_tag_teams(self, game_date: str):
        """Form tag teams per NPC federation and check dissolution world-wide (Tuesdays)."""
        if get_day_of_week(game_date) != TUESDAY:
            return

        npc_feds = get_npc_federations(self.db, self.world.id)

        for fed in npc_feds:
            self._npc_form_tag_teams(fed, game_date)
        if npc_feds:
            self._check_tag_team_dissolution(game_date)

    def _npc_form_tag_teams(self, fed: GameFederationDB, game_date: str):
        """Form tag teams from wrestlers with high chemistry."""
        wrestler_ids = self._get_fed_roster_ids(fed)

        if len(wrestler_ids) < 4:  # Need at least 4 for tag teams to make sense
            return

        # Check existing teams
        existing_teams = self.db.query(TagTeamDB).filter(
            TagTeamDB.world_id == self.world.id,
            TagTeamDB.is_active,
        ).all()
        teamed_ids = set()
        for t in existing_teams:
            teamed_ids.add(t.wrestler1_id)
            teamed_ids.add(t.wrestler2_id)

        # Look for high-chemistry pairs not already teamed
        relationships = self.db.query(
            WrestlerRelationshipDB.wrestler1_id, WrestlerRelationshipDB.wrestler2_id,
        ).filter(
            WrestlerRelationshipDB.world_id == self.world.id,
            WrestlerRelationshipDB.matches_together >= 3,
            WrestlerRelationshipDB.chemistry_score >= 3.5,
        ).order_by(WrestlerRelationshipDB.chemistry_score.desc()).all()

        from game_service import stakes_service
        apart = stakes_service.split_until(self.db, self.world.id, game_date)
        for rel in relationships:
            if rel.wrestler1_id in teamed_ids or rel.wrestler2_id in teamed_ids:
                continue
            if "|".join(sorted((rel.wrestler1_id, rel.wrestler2_id))) in apart:
                continue
            if rel.wrestler1_id not in wrestler_ids or rel.wrestler2_id not in wrestler_ids:
                continue

            # Check compatible alignment
            w1 = lookups.by_id(self.db, GameWrestlerDB, rel.wrestler1_id)
            w2 = lookups.by_id(self.db, GameWrestlerDB, rel.wrestler2_id)
            if not w1 or not w2 or w1.is_injured or w2.is_injured:
                continue
            if w1.alignment != w2.alignment and "tweener" not in (w1.alignment, w2.alignment):
                continue

            team_name, finisher_name = generate_tag_team_name(
                self.db, self.world.id, w1, w2,
            )
            self.db.add(TagTeamDB(
                world_id=self.world.id,
                name=team_name,
                team_finisher_name=finisher_name,
                wrestler1_id=rel.wrestler1_id,
                wrestler2_id=rel.wrestler2_id,
                formed_date=game_date,
            ))
            teamed_ids.add(rel.wrestler1_id)
            teamed_ids.add(rel.wrestler2_id)
            self._log_event(
                "tag_team_formed",
                f"{team_name} have formed a tag team!",
                [rel.wrestler1_id, rel.wrestler2_id], importance=6,
            )
            self.events.append(f"New tag team: {team_name}")
            break  # One new team per week per fed max

    def _check_tag_team_dissolution(self, game_date: str):
        """Dissolve tag teams where members have diverged."""
        teams = self.db.query(TagTeamDB).filter(
            TagTeamDB.world_id == self.world.id,
            TagTeamDB.is_active,
        ).all()

        for team in teams:
            w1 = lookups.by_id(self.db, GameWrestlerDB, team.wrestler1_id)
            w2 = lookups.by_id(self.db, GameWrestlerDB, team.wrestler2_id)
            if not w1 or not w2:
                continue

            dissolve = False
            # Different alignments (after a turn)
            if w1.alignment != w2.alignment and "tweener" not in (w1.alignment, w2.alignment):
                dissolve = True
            # One member injured for 8+ weeks
            if self._is_long_term_injured(w1, game_date) or self._is_long_term_injured(w2, game_date):
                dissolve = True

            if dissolve:
                team.is_active = False
                team.dissolved_date = game_date
                self._log_event(
                    "tag_team_dissolved",
                    f"{team.name} have disbanded!",
                    [team.wrestler1_id, team.wrestler2_id], importance=6,
                )
                self.events.append(f"Tag team split: {team.name}")

    # ------------------------------------------------------------------
    # Phase 11: Inter-federation dynamics
    # ------------------------------------------------------------------

    def _inter_federation_dynamics(self, game_date: str):
        """Market share, talent poaching, federation momentum."""
        # Daily: update federation momentum
        inter_federation_service.update_federation_momentum(
            self.db, self.world, self.events, self._log_event, game_date,
        )
        inter_federation_service.process_promoter_offers(
            self.db, self.world, self.events, self._log_event, game_date,
            self._adapt_vision_for_departure,
        )

        # Weekly (Sundays): market share redistribution and talent offers
        if get_day_of_week(game_date) == SUNDAY:
            inter_federation_service.redistribute_market_share(
                self.db, self.world, self.events, self._log_event,
            )
            inter_federation_service.process_talent_offers(
                self.db, self.world, self.events, self._log_event, game_date,
                self._adapt_vision_for_departure,
            )
            inter_federation_service.generate_talent_offers(
                self.db, self.world, self.events, self._log_event, game_date,
            )
            inter_federation_service.adjust_tv_deals(
                self.db, self.world, self.events, self._log_event,
            )

    # ------------------------------------------------------------------
    # Phase 12: Weekly news
    # ------------------------------------------------------------------

    def _generate_weekly_news(self, game_date: str):
        """Generate weekly dirt sheet news on Sundays."""
        if get_day_of_week(game_date) != SUNDAY:
            return
        self._safe_tick("Weekly news", lambda: _get_news_service().generate_weekly_dirt_sheet(
            self.db, self.world.id, game_date))

    # ------------------------------------------------------------------
    # Phase 13: Wrestler lifecycle (Groups 1-6)
    # ------------------------------------------------------------------

    def _wrestler_lifecycle(self, game_date: str):
        """Dispatch lifecycle processing by cadence: annual → seasonal → weekly → daily."""
        self._lifecycle_annual(game_date)
        self._lifecycle_seasonal(game_date)
        self._lifecycle_weekly(game_date)
        self._lifecycle_daily_ring_rust(game_date)

    def _lifecycle_annual(self, game_date: str):
        """Jan 1: Age wrestlers and roll PPV calendars. Mar 1 and Apr 1: the Hall of Fame ballot and induction."""
        from game_service.wrestler_lifecycle_service import (
            age_wrestlers, hall_of_fame_ceremony,
        )

        if game_date.endswith("-01-01"):
            age_wrestlers(self.db, self.world.id, game_date)
            self.events.append("Annual aging applied to all wrestlers")
            from game_service.ppv_calendar_service import rollover_ppv_calendar
            for fed in get_active_federations(self.db, self.world.id):
                new_ppvs = rollover_ppv_calendar(self.db, fed, game_date)
                if new_ppvs:
                    self.events.append(
                        f"{fed.short_name or fed.name}: {len(new_ppvs)} PPVs scheduled for new year"
                    )

        if game_date.endswith("-03-01"):
            from game_service import season_service
            ballot = season_service.name_ballot(self.db, self.world, game_date)
            if ballot is not None:
                names = [n["label"] for n in ballot.nominees]
                self._log_event("hall_of_fame_ballot",
                                f"On the Hall of Fame ballot: {', '.join(names)}. Voting is open until Apr 1.",
                                [n["id"] for n in ballot.nominees], importance=6)

        if game_date.endswith("-04-01"):
            inductee = hall_of_fame_ceremony(self.db, self.world.id, game_date)
            if inductee:
                self.events.append(f"HALL OF FAME: {inductee.name} inducted!")

    def _lifecycle_seasonal(self, game_date: str):
        """Quarterly events: New Year (Jan 7), KOTR (Jun 1), Summer (Jul-Aug), Year-End (Dec 31)."""
        if game_date.endswith("-01-07"):
            self._seasonal_new_year_resolution(game_date)
        if game_date.endswith("-06-01"):
            self._seasonal_king_of_the_ring(game_date)

        month = game_date[5:7]
        if month in ("07", "08") and get_day_of_week(game_date) == MONDAY:
            for fed in get_active_federations(self.db, self.world.id):
                fed.momentum = min(100, unless_none(fed.momentum, 50) + 2)

        if game_date.endswith("-12-01"):
            from game_service import season_service
            if season_service.nominate(self.db, self.world, game_date):
                self._log_event("award_nominees",
                                f"The {game_date[:4]} award nominees are in. Voting is open until Dec 31.",
                                [], importance=7)
                self.events.append(f"Award nominees named for {game_date[:4]}")

        from game_service import season_service as _season
        for ch in _season.check_challenges(self.db, self.world, game_date, self._log_event):
            self.events.append(f"TROPHY: challenge met ({_season.CHALLENGES[ch.key]['title']})")

        from game_service import career_service
        self.events.extend(career_service.tick(self.db, self.world, game_date, self._log_event))

        from game_service import injuries
        self.events.extend(injuries.tick(self.db, self.world, game_date, self._log_event))

        from game_service import merch_service
        self.events.extend(merch_service.monthly(self.db, self.world, game_date, self._log_event))

        # Named before the month's summary goes out, so the summary can mention it.
        from game_service import feud_of_month_service

        def _tick_feud():
            feud = feud_of_month_service.tick(self.db, self.world, game_date)
            if feud is not None:
                self.events.append(f"Feud of the month: {feud['name']}.")

        self._safe_tick("Feud of the month", _tick_feud)

        from game_service import monthly_summary_service

        def _tick_summary():
            if monthly_summary_service.tick(self.db, self.world, game_date) is not None:
                self.events.append("The month in wrestling is out.")

        self._safe_tick("Monthly summary", _tick_summary)

        from game_service import magazine_service

        def _tick_magazine():
            issue = magazine_service.tick(self.db, self.world, game_date)
            if issue is not None:
                self.events.append(f"{issue['title']}, issue {issue['number']}, is out. On the cover: {issue['cover']['headline']}.")

        self._safe_tick("Magazine", _tick_magazine)

        if game_date.endswith("-12-31"):
            self._generate_year_end_summary(game_date)
            from game_service import league_season_service

            def _tick_season():
                crowned = league_season_service.tick(self.db, self.world, game_date, self._log_event)
                if crowned:
                    self.events.append(f"LEAGUE CHAMPION: {crowned['name']}")

            self._safe_tick("League season", _tick_season)

    def _lifecycle_weekly(self, game_date: str):
        """Thursdays: goals, locker room dynamics, mentors, conditioning."""
        if get_day_of_week(game_date) != THURSDAY:
            return

        from game_service.goal_service import (
            create_wrestler_goals, evaluate_goals, load_career_goals_by_wrestler,
            load_ppv_main_event_wrestlers, load_pushes_by_wrestler,
        )
        from game_service.wrestler_lifecycle_service import (
            update_locker_room_dynamics, auto_assign_mentors,
            update_conditioning, update_public_perception, load_conditioning_data,
        )

        wrestlers = get_active_wrestlers(self.db, self.world.id)
        goals_by_wrestler = load_career_goals_by_wrestler(self.db, self.world.id)
        pushes_by_wrestler = load_pushes_by_wrestler(self.db, self.world.id)
        ppv_main_event_wrestlers = None
        for w in wrestlers:
            goals = goals_by_wrestler[w.id]
            create_wrestler_goals(self.db, w, game_date, existing_goals=goals)
            completed_types = {
                goal.goal_type for goal in goals if goal.status == "completed" and goal.target_entity_id is None
            }
            active_goals = []
            for goal in goals:
                if goal.status != "active":
                    continue
                if goal.target_entity_id is None and goal.goal_type in completed_types:
                    goal.status = "abandoned"
                else:
                    active_goals.append(goal)
            if ppv_main_event_wrestlers is None and any(goal.goal_type == "main_event_ppv" for goal in active_goals):
                self.db.flush()
                ppv_main_event_wrestlers = load_ppv_main_event_wrestlers(self.db, self.world.id)
            completed = evaluate_goals(
                self.db, w, game_date, active_goals=active_goals, pushes=pushes_by_wrestler[w.id],
                ppv_main_event_wrestlers=ppv_main_event_wrestlers,
            )
            for g in completed:
                self.events.append(f"{w.name} achieved: {g}")
            update_public_perception(w)

        feds = get_active_federations(self.db, self.world.id)
        for fed in feds:
            update_locker_room_dynamics(self.db, fed, game_date)
            if fed.is_npc:
                auto_assign_mentors(self.db, fed, game_date)
            from game_service import mentorship_service
            mentorship_service.weekly(
                self.db, fed, game_date,
                notify=lambda line, fid=fed.id: self._private_event(line, federation_ids=[fid]))

        from game_service import clause_service
        clause_service.weekly(self.db, self.world.id, game_date,
                              notify=lambda line, fid: self._private_event(line, federation_ids=[fid]))

        conditioning_data = load_conditioning_data(self.db, self.world.id, game_date)
        for w in wrestlers:
            update_conditioning(self.db, w, game_date, conditioning_data=conditioning_data)

        from game_service import ai_roster_service, school_service
        ai_roster_service.weekly(self.db, self.world, game_date, self._log_event)
        self.events.extend(school_service.tick(self.db, self.world, game_date, self._log_event))

    def _lifecycle_daily_ring_rust(self, game_date: str):
        """Daily ring rust tracking — days since last booked."""
        for w in get_active_wrestlers(self.db, self.world.id):
            if w.last_booked_date:
                try:
                    w.ring_rust_days = self._days_between(w.last_booked_date, game_date)
                except (ValueError, TypeError):
                    pass

    def _compact_memories(self, game_date: str):
        """Fold last month (and, on Jan 1, last year) into each wrestler's memory."""
        from game_service import memory_service

        counts = memory_service.compact_due(self.db, self.world.id, game_date)
        if counts["months"]:
            self.events.append(f"Character memory: {counts['months']} wrestlers remembered last month")
        if counts["years"]:
            self.events.append(f"Character memory: {counts['years']} wrestlers remembered last year")
        if counts.get("federations"):
            self.events.append(f"Character memory: {counts['federations']} federations wrote their year in review")

    # ------------------------------------------------------------------
    # Phase 14: Persona & Social Media (Group 7)
    # ------------------------------------------------------------------

    def _safe_tick(self, label: str, fn, *, nested: bool = True):
        """Run a step of the day. If it fails, undo it, tell the players, and carry on."""
        from game_service import day_health

        shown, told = len(self.events), len(self.feed)
        try:
            if nested:
                with self.db.begin_nested():
                    fn()
            else:
                # Commit prior deterministic work so LLM-backed steps can run without
                # holding a SQLite write lock and can commit short transactions safely.
                self.db.commit()
                fn()
        except Exception as e:
            logger.error("%s failed: %s", label, e, exc_info=True)
            if not nested:
                self.db.rollback()
            del self.events[shown:]
            del self.feed[told:]
            self.events.append(day_health.line(label))
            day_health.record(self.db, self.world.id, label, e, self.world.current_game_date)

    def _persona_tick(self, game_date: str):
        """Persona duality processing: gimmick evolution, life events, social media."""
        # Weekly persona tick on Fridays
        if get_day_of_week(game_date) == FRIDAY:
            def _tick_persona():
                from game_service.wrestler_lifecycle_service import tick_persona
                tick_persona(self.db, self.world.id, game_date)
                self.events.append("Persona lifecycle tick processed")

            def _tick_kayfabe():
                from game_service.storyline_service import (
                    check_life_event_storylines,
                    check_relationship_collision_storylines,
                )
                for sl in check_life_event_storylines(self.db, self.world.id, game_date):
                    self.events.append(f"Worked-shoot storyline '{sl.name}' created!")
                for sl in check_relationship_collision_storylines(self.db, self.world.id, game_date):
                    self.events.append(f"Collision storyline '{sl.name}' created!")

            def _tick_persona_collisions():
                # Surface where a wrestler's real life and kayfabe are
                # colliding — a crisis during a push, or a facade cracking
                # under low personal stability with a strict kayfabe
                # commitment. The relationship-based collisions here overlap
                # with _tick_kayfabe's storyline triggers, so this is
                # throttled to avoid repeating the same note every week.
                from game_service.persona_service import detect_world_collision_events
                for wrestler, collision in detect_world_collision_events(self.db, self.world.id):
                    if random.random() > 0.15:
                        continue
                    self.db.add(GameNarrativeLogDB(
                        world_id=self.world.id,
                        game_date=game_date,
                        tick=0,
                        event_type="persona_collision",
                        description=collision["description"],
                        involved_entities=[wrestler.id],
                        importance=min(10, collision["severity"]),
                    ))
                    self.events.append(collision["description"])

            self._safe_tick("Persona tick", _tick_persona)
            self._safe_tick("Kayfabe collision check", _tick_kayfabe)
            self._safe_tick("Persona collision detection", _tick_persona_collisions)

        # Daily social media tick
        def _tick_social():
            from game_service import social_media_service
            social_media_service.tick_social_media(self.db, self.world.id, game_date)

        self._safe_tick("Social media tick", _tick_social)

    def _stable_dynamics_tick(self, game_date: str):
        """Process internal faction politics for all active stables.

        Runs on Wednesdays and Saturdays — two chances per week for
        loyalty drift, influence jockeying, and auto-generated drama.
        """
        day_of_week = get_day_of_week(game_date)
        if day_of_week not in (WEDNESDAY, SATURDAY):
            return

        def _tick_stables():
            stable_svc = _get_stable_service()
            from models.game_models import StableDB
            stables = self.db.query(StableDB).filter_by(
                world_id=self.world.id, is_active=True
            ).all()
            for stable in stables:
                stable_svc.tick_stable_dynamics(self.db, stable, game_date, commit=False)
            if stables:
                self.events.append(f"Faction dynamics processed for {len(stables)} stable(s)")

        self._safe_tick("Faction dynamics", _tick_stables)

    def _manager_tick(self, game_date: str):
        """Track manager effectiveness and bond evolution.

        Runs on Thursdays — manager bonds slowly grow in effectiveness
        as the pairing builds chemistry.
        """
        if get_day_of_week(game_date) != THURSDAY:
            return

        def _tick_managers():
            from models.game_models import ManagerClientDB
            bonds = self.db.query(ManagerClientDB).filter_by(
                world_id=self.world.id, is_active=True
            ).all()
            for bond in bonds:
                # Effectiveness slowly grows over time (chemistry building)
                if bond.effectiveness < 90:
                    bond.effectiveness = min(100, bond.effectiveness + 1)
                # Recalculate bonuses as effectiveness grows
                if bond.effectiveness > 70:
                    bond.charisma_bonus = min(20, bond.charisma_bonus + 1)
                    bond.heat_bonus = min(20, bond.heat_bonus + 1)
            if bonds:
                self.events.append(f"Manager bonds updated for {len(bonds)} pairing(s)")

        self._safe_tick("Managers", _tick_managers)

    # ------------------------------------------------------------------
    # Phase 17: Character agency — LLM-driven wrestler decisions
    # ------------------------------------------------------------------

    def _character_agency_tick(self, game_date: str):
        """LLM-driven characters make autonomous decisions.

        This is the core of 'LLMFed' — wrestlers are LLM-driven agents that
        call out rivals, propose alliances, demand title shots, react to events,
        and generate in-character content. When the LLM is off for this world,
        template-based fallbacks drive the same mechanical effects.
        """
        def _tick_requests():
            from game_service import career_asks, intent_service
            for ask in career_asks.tick(self.db, self.world, game_date):
                self._private_event(
                    f"[LOCKER ROOM] {intent_service.describe_new(self.db, ask)}",
                    federation_ids=[ask.federation_id], wrestler_ids=[ask.wrestler_id],
                )
            answered = intent_service.expire_intents(self.db, self.world.id, game_date)
            answered += intent_service.resolve_npc_intents(self.db, self.world.id, game_date)
            for intent in answered:
                self._private_event(
                    intent_service.describe(self.db, intent),
                    federation_ids=[intent.federation_id], wrestler_ids=[intent.wrestler_id],
                )

        def _tick_promo_battles():
            from game_service import promo_battle_service
            for battle in promo_battle_service.expire_battles(self.db, self.world):
                self.events.append(f"[PROMO] {battle.verdict}")

        def _tick_agency():
            from game_service.character_agent import tick_character_agency
            agent_events = tick_character_agency(
                self.db,
                self.world.id,
                game_date,
                commit_each=llm_policy.allowed("character_agency"),
            )
            for evt in agent_events:
                self.events.append(f"[CHARACTER] {evt}")

        self._safe_tick("Locker Room requests", _tick_requests)
        self._safe_tick("Promo battles", _tick_promo_battles)
        self._safe_tick(
            "Wrestlers' own moves",
            _tick_agency,
            nested=not llm_policy.allowed("character_agency"),
        )

    # ------------------------------------------------------------------
    # LLM budget management
    # ------------------------------------------------------------------

    def _reset_llm_budget(self):
        """Reset the daily LLM token budget window.

        Logs the spend for the previous window so operators can track
        cost-per-game-day. The lifetime counters survive the reset.
        """
        if not llm_policy.env_enabled():
            return
        try:
            from llm_abstraction.provider import get_llm
            llm = get_llm()
            snapshot = llm.budget.reset()
            if snapshot.get("request_count", 0) > 0:
                logger.info(
                    "LLM daily budget reset — window spend: $%.4f (%d requests, %d tokens)",
                    snapshot.get("total_cost_usd", 0),
                    snapshot.get("request_count", 0),
                    snapshot.get("total_tokens", 0),
                )
        except Exception as e:
            logger.debug("LLM budget reset skipped: %s", e)

    # ------------------------------------------------------------------
    # Seasonal events
    # ------------------------------------------------------------------

    def _seasonal_new_year_resolution(self, game_date: str):
        """Q1 event: Wrestlers with unmet goals get a fresh-start morale boost."""
        wrestlers = get_active_wrestlers(self.db, self.world.id)

        boosted = 0
        for w in wrestlers:
            if unless_none(w.morale, 50) < 60:
                w.morale = min(100, unless_none(w.morale, 50) + 5)
                boosted += 1

        if boosted:
            self._log_event(
                "seasonal_event",
                f"New Year's Resolution: {boosted} wrestlers start the year with renewed motivation!",
                importance=5,
            )
            self.events.append(f"New Year's Resolution: {boosted} wrestlers got a morale boost")

    def _seasonal_king_of_the_ring(self, game_date: str):
        """June 1: AI promotions seed King and Queen of the Ring, fought out on their own shows."""
        from game_service import crown_service
        self.events.extend(crown_service.open_season(self.db, self.world, self._log_event))
        for player in self.db.query(PlayerDB).filter_by(world_id=self.world.id, player_type="promoter", is_active=True):
            if player.federation_id:
                self._private_event(
                    "[SEASON] It's King and Queen of the Ring season. Start your own brackets on the "
                    "Tournaments page any time before August.", federation_ids=[player.federation_id])

    # ------------------------------------------------------------------
    # Year-end summary
    # ------------------------------------------------------------------

    def _generate_year_end_summary(self, game_date: str):
        """Generate year-end awards and summary news. Fires on Dec 31."""
        year = game_date[:4]

        # Find all completed shows this year
        year_start = f"{year}-01-01"
        shows = self.db.query(ShowDB).filter(
            ShowDB.world_id == self.world.id,
            ShowDB.is_completed,
            ShowDB.game_date >= year_start,
            ShowDB.game_date <= game_date,
        ).all()

        # Best show of the year
        rated = [s for s in shows if s.overall_rating is not None]
        best_show = max(rated, key=lambda s: (s.overall_rating, s.id)) if rated else None

        # Most popular wrestler (current popularity)
        wrestlers = self.db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == self.world.id,
            GameWrestlerDB.is_active,
        ).order_by(GameWrestlerDB.popularity.desc()).all()
        wrestler_of_year = wrestlers[0] if wrestlers else None

        # Best match of the year
        # Matches carry no date of their own; a match's date is its show's.
        best_match = self.db.query(MatchDB).join(
            ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id,
        ).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
            MatchDB.world_id == self.world.id,
            MatchDB.is_completed,
            MatchDB.match_rating != None,
            ShowDB.game_date >= year_start,
            ShowDB.game_date <= game_date,
        ).order_by(MatchDB.match_rating.desc(), MatchDB.id).first()

        # Most dominant (highest win count)
        from sqlalchemy import func
        win_counts = (
            self.db.query(
                MatchParticipantDB.wrestler_id,
                func.count(MatchParticipantDB.id).label("wins"),
            )
            .join(MatchDB)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(
                MatchDB.world_id == self.world.id,
                MatchParticipantDB.is_winner,
                MatchDB.is_completed,
                ShowDB.game_date >= year_start,
                ShowDB.game_date <= game_date,
            )
            .group_by(MatchParticipantDB.wrestler_id)
            .order_by(func.count(MatchParticipantDB.id).desc(), MatchParticipantDB.wrestler_id)
            .first()
        )

        most_wins_wrestler = None
        most_wins_count = 0
        if win_counts:
            most_wins_wrestler = lookups.by_id(self.db, GameWrestlerDB, win_counts[0])
            most_wins_count = win_counts[1]

        # Federation of the year (highest momentum)
        feds = self.db.query(GameFederationDB).filter(
            GameFederationDB.world_id == self.world.id,
            GameFederationDB.is_active,
        ).order_by(GameFederationDB.momentum.desc()).all()
        fed_of_year = feds[0] if feds else None

        # Build summary. The voted awards come first; a category nobody could be
        # nominated for falls back to the year's numbers.
        from game_service import season_service
        voted = season_service.announce(self.db, self.world, game_date)
        voted_categories = {a.category for a in voted}
        awards = season_service.award_lines(voted)
        if voted_categories & {"wrestler", "wrestler_men", "wrestler_women"}:
            wrestler_of_year = None
        if "show" in voted_categories:
            best_show = None
        if "match" in voted_categories:
            best_match = None
        if "promotion" in voted_categories:
            fed_of_year = None
        if wrestler_of_year:
            awards.append(f"Wrestler of the Year: {wrestler_of_year.name} (Popularity: {wrestler_of_year.popularity})")
        if best_show:
            fed = lookups.by_id(self.db, GameFederationDB, best_show.federation_id)
            fed_name = (fed.short_name or fed.name) if fed else "Unknown"
            awards.append(f"Show of the Year: {best_show.name} by {fed_name} ({best_show.overall_rating:.1f} stars)")
        if best_match and best_match.match_rating:
            awards.append(f"Match of the Year: {best_match.match_rating:.1f}-star classic")
        if most_wins_wrestler:
            awards.append(f"Most Dominant: {most_wins_wrestler.name} ({most_wins_count} wins)")
        if fed_of_year:
            awards.append(
                f"Federation of the Year: {fed_of_year.short_name or fed_of_year.name} (Momentum: {fed_of_year.momentum})")

        summary = f"YEAR IN REVIEW {year}\n" + "\n".join(f"  - {a}" for a in awards)

        self._log_event(
            "year_end_awards",
            summary,
            [],
            importance=10,
        )

        # Generate news article
        self.db.add(WorldNewsDB(
            world_id=self.world.id,
            headline=f"YEAR IN REVIEW: The {year} Wrestling Awards!",
            body="\n\n".join(awards),
            category="year_end",
            game_date=game_date,
            is_kayfabe=False,
            source=_get_news_service().OUTLETS["year_end"],
        ))

        self.events.append(f"Year-end awards generated for {year}")
        for award in awards:
            self.events.append(f"AWARD: {award}")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _private_event(self, text: str, *, player_ids=(), federation_ids=(), wrestler_ids=()):
        """A feed line about players' own plans: only they (and admins) see it.

        A line that touches no player (an NPC booker answering an NPC wrestler)
        stays public, as before.
        """
        filters = []
        if player_ids:
            filters.append(PlayerDB.id.in_([p for p in player_ids if p]))
        if federation_ids:
            filters.append(PlayerDB.federation_id.in_([f for f in federation_ids if f]))
        if wrestler_ids:
            filters.append(PlayerDB.wrestler_id.in_([w for w in wrestler_ids if w]))
        users = set()
        if filters:
            from sqlalchemy import or_
            users = {user_id for (user_id,) in self.db.query(PlayerDB.user_id).filter(
                PlayerDB.world_id == self.world.id, PlayerDB.is_active.is_(True), or_(*filters),
            )}
        if users:
            self.feed.append(tick_feed.entry(text, users))
        else:
            self.events.append(text)

    def _log_event(self, event_type: str, description: str,
                   involved: list = None, importance: int = 5):
        """Log a narrative event."""
        self.db.add(GameNarrativeLogDB(
            world_id=self.world.id,
            game_date=self.world.current_game_date,
            tick=self.world.current_tick,
            event_type=event_type,
            description=description,
            involved_entities=involved or [],
            importance=importance,
        ))
