"""
World management service - creating worlds, players, and managing game state.
"""

import logging
import random
from typing import Optional
from datetime import datetime, timedelta
from sqlalchemy import update, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import (
    WorldDB, WorldStateDB, PlayerDB,
    GameFederationDB, GameWrestlerDB, WrestlerStatsDB,
    ContractDB, ChampionshipDB,
)
from game_service import divisions, fan_service, name_pool, rng
from game_service.goal_service import create_wrestler_goals

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# NPC wrestler generation data
# ---------------------------------------------------------------------------

GIMMICKS = [
    "A trash-talking powerhouse who backs up every boast",
    "A silent assassin who lets the moves do the talking",
    "A flamboyant showman who lives for the spotlight",
    "A blue-collar brawler fighting for the working class",
    "A cunning tactician who always has a plan",
    "A high-flying daredevil with no fear",
    "A mysterious loner with a dark past",
    "A charismatic leader who inspires loyalty",
    "A ruthless competitor who will do anything to win",
    "A technical wizard who can counter any move",
    "A monster heel who destroys everything in the way",
    "A plucky underdog who never gives up",
    "A conniving villain who hides behind henchmen",
    "A street-smart brawler from the wrong side of the tracks",
    "A comedy character who's actually dangerous when provoked",
    "A supernatural entity that seems to defy human limits",
]

FEDERATION_NAMES = [
    ("Global Wrestling Alliance", "GWA"),
    ("National Wrestling Federation", "NWF"),
    ("Championship Wrestling International", "CWI"),
    ("Extreme Combat Wrestling", "ECW2"),
    ("Pacific Pro Wrestling", "PPW"),
    ("Southern Championship Wrestling", "SCW"),
    ("Midwest Wrestling League", "MWL"),
    ("Empire State Wrestling", "ESW"),
]

REGIONS = ["Northeast", "Southeast", "Midwest", "Southwest", "West Coast", "International"]
STYLES = ["Sports Entertainment", "Strong Style", "Lucha Libre", "Technical", "Hardcore", "Old School"]
WEIGHT_CLASSES = ["lightweight", "cruiserweight", "middleweight", "heavyweight", "super_heavyweight"]

# Named venue pools by region — gives shows real character
VENUES = {
    "Northeast": {
        "club": ["The Hammerstein Ballroom", "The ECW Arena", "The Manhattan Center",
                 "Webster Hall", "The Palladium"],
        "arena": ["Madison Square Garden Theater", "Boardwalk Hall", "The Prudential Center",
                  "Nassau Coliseum", "Barclays Center", "TD Garden"],
        "stadium": ["MetLife Stadium", "Yankee Stadium", "Gillette Stadium"],
    },
    "Southeast": {
        "club": ["Center Stage Theater", "The Impact Zone", "The Sportatorium",
                 "The Cajun Dome Club", "The Warehouse"],
        "arena": ["The Omni", "Greensboro Coliseum", "The Civic Center",
                  "Amway Center", "Bridgestone Arena", "FedExForum"],
        "stadium": ["The Georgia Dome", "Raymond James Stadium", "Bank of America Stadium"],
    },
    "Midwest": {
        "club": ["The Odeum", "Davis Arena", "The Rave",
                 "Harley Race Arena", "The Coliseum Club"],
        "arena": ["Allstate Arena", "Rupp Arena", "The Kiel Center",
                  "Joe Louis Arena", "The Bradley Center", "Bankers Life Fieldhouse"],
        "stadium": ["Soldier Field", "Ford Field", "Lucas Oil Stadium"],
    },
    "Southwest": {
        "club": ["The Bomb Factory", "The Aztec Theater", "The Pavilion",
                 "South Side Ballroom", "The Pit"],
        "arena": ["The Alamodome Theater", "American Airlines Center", "Dickies Arena",
                  "The Toyota Center", "Desert Diamond Arena", "Moody Center"],
        "stadium": ["AT&T Stadium", "NRG Stadium", "The Alamodome"],
    },
    "West Coast": {
        "club": ["The Grand Olympic Auditorium", "The Shrine Expo", "The Cow Palace Club",
                 "The Hollywood Palladium", "The Showbox"],
        "arena": ["The Staples Center", "Oracle Arena", "The Forum",
                  "T-Mobile Arena", "Moda Center", "Climate Pledge Arena"],
        "stadium": ["SoFi Stadium", "Levi's Stadium", "Allegiant Stadium"],
    },
    "International": {
        "club": ["The Budokan Hall", "York Hall", "Korakuen Hall",
                 "Arena Mexico", "Wembley Arena Club"],
        "arena": ["Tokyo Dome City Hall", "Manchester Arena", "The O2 Arena",
                  "Osaka-Jo Hall", "Ryogoku Kokugikan", "Wembley Arena"],
        "stadium": ["Tokyo Dome", "Wembley Stadium", "Melbourne Cricket Ground"],
    },
}


VENUE_TIERS = {
    "club": (1, 1200, 1500.0),
    "arena": (1501, 7500, 10000.0),
    "stadium": (15001, 30000, 40000.0),
}


def venue_tier_for_capacity(capacity: int) -> str:
    return next(tier for tier, (minimum, _, _) in reversed(VENUE_TIERS.items()) if capacity >= minimum or tier == "club")


def calculate_venue_cost(region: str, capacity: int) -> float:
    if region not in REGIONS:
        raise ValueError("Invalid show region")
    return VENUE_TIERS[venue_tier_for_capacity(capacity)][2]


def get_venue_markets(fed: GameFederationDB) -> list[dict]:
    strengths = fed.regional_strength or {}
    return [
        {
            "region": region,
            "regional_strength": strengths.get(region, 50),
            "is_home_region": region == fed.home_region,
            "tiers": [
                {
                    "tier": tier, "min_capacity": minimum, "suggested_capacity": capacity,
                    "venue_cost": cost, "venues": VENUES[region][tier],
                }
                for tier, (minimum, capacity, cost) in VENUE_TIERS.items()
            ],
        }
        for region in REGIONS
    ]


def pick_venue(region: str, capacity: int) -> str:
    """Pick a named venue appropriate for the capacity and region."""
    region_venues = VENUES.get(region, VENUES["Northeast"])
    pool = region_venues.get(venue_tier_for_capacity(capacity), region_venues["arena"])
    return random.choice(pool)


def _random_stat(base: int = 50, variance: int = 25) -> int:
    """Generate a random stat with a normal distribution around base."""
    return max(1, min(100, base + random.randint(-variance, variance)))


def _generate_career_goals(age: int, *, player_controlled: bool = False) -> list:
    """Generate career goals for a wrestler based on age."""
    if player_controlled:
        return ["prove_myself", random.choice(["earn_respect", "headline_biggest_show"])]

    goals = []

    if age < 25:
        goals.append(random.choice([
            "win_first_title", "prove_myself", "make_it_to_main_event",
        ]))
    elif age < 32:
        goals.append(random.choice([
            "become_champion", "main_event_ppv", "build_legacy",
            "become_top_draw", "win_title_at_crown_jewel",
        ]))
    else:
        goals.append(random.choice([
            "one_more_title_run", "mentor_next_generation", "retirement_match",
            "cement_legacy", "prove_doubters_wrong",
        ]))

    # Secondary goal
    goals.append(random.choice([
        "earn_respect", "get_rich", "have_5_star_match",
        "defeat_rival", "headline_biggest_show",
    ]))

    return goals


def _pick_archetype(alignment: str, stats_dict: dict) -> str:
    """Pick a gimmick archetype based on alignment and dominant stats."""
    # Determine dominant style from stats
    style_scores = {
        "power": stats_dict.get("power", 50) + stats_dict.get("toughness", 50),
        "aerial": stats_dict.get("aerial", 50) + stats_dict.get("speed", 50),
        "technical": stats_dict.get("technical", 50) + stats_dict.get("submission", 50),
        "brawling": stats_dict.get("brawling", 50) + stats_dict.get("toughness", 50),
        "charisma": stats_dict.get("charisma", 50) + stats_dict.get("mic_skill", 50),
    }
    dominant = max(style_scores, key=style_scores.get)

    # Map dominant style + alignment to likely archetypes
    archetype_map = {
        ("power", "heel"): ["monster_heel", "cult_leader"],
        ("power", "face"): ["patriot", "legacy"],
        ("power", "tweener"): ["anti_hero", "silent_assassin"],
        ("aerial", "heel"): ["cocky_technician", "daredevil"],
        ("aerial", "face"): ["daredevil", "underdog_face"],
        ("aerial", "tweener"): ["daredevil", "anti_hero"],
        ("technical", "heel"): ["cocky_technician", "silent_assassin"],
        ("technical", "face"): ["legacy", "underdog_face"],
        ("technical", "tweener"): ["anti_hero", "cocky_technician"],
        ("brawling", "heel"): ["monster_heel", "cult_leader"],
        ("brawling", "face"): ["patriot", "underdog_face"],
        ("brawling", "tweener"): ["anti_hero", "silent_assassin"],
        ("charisma", "heel"): ["cult_leader", "cocky_technician"],
        ("charisma", "face"): ["comedy_act", "underdog_face"],
        ("charisma", "tweener"): ["anti_hero", "comedy_act"],
    }
    options = archetype_map.get((dominant, alignment), ["anti_hero"])
    return random.choice(options)


def _generate_npc_wrestler(world_id: str, year: int = 2026, plan=None, *,
                           gender: str | None = None, women_share: float = divisions.DEFAULT_WOMEN_SHARE,
                           taken: set | None = None) -> tuple:
    """Generate a random NPC wrestler with stats (named and shaped by a blueprint plan if given).

    ``gender`` defaults to the plan's, then to a draw where ``women_share`` of
    wrestlers are women; ``taken`` holds the world's names so none repeats.
    """
    if gender is None:
        plan_gender = getattr(plan, "gender", "") if plan is not None else ""
        if plan_gender in divisions.GENDERS:
            gender = plan_gender
        elif plan is not None:
            gender = divisions.MALE
        else:
            gender = divisions.FEMALE if random.random() < women_share else divisions.MALE
    if plan is not None:
        name = plan.name
        if taken is not None:
            taken.add(name)
    else:
        name = name_pool.pick(gender, taken)
    age = random.randint(20, 42)
    exp = max(0, age - 18 - random.randint(0, 5))

    from game_service.wrestler_lifecycle_service import (
        generate_physical_attributes, update_career_phase,
    )
    phys = generate_physical_attributes()
    peak_age = random.randint(26, 32)

    # Generate stats first so we can derive archetype
    exp_bonus = min(exp * 2, 30)
    stats_raw = {
        "power": _random_stat(45 + exp_bonus // 2),
        "speed": _random_stat(55 - age // 4),
        "technical": _random_stat(40 + exp_bonus),
        "aerial": _random_stat(50 - age // 3),
        "brawling": _random_stat(45 + exp_bonus // 2),
        "submission": _random_stat(40 + exp_bonus // 2),
        "stamina": _random_stat(55 - age // 5),
        "toughness": _random_stat(50 + exp_bonus // 3),
        "charisma": _random_stat(50),
        "mic_skill": _random_stat(45),
        "psychology": _random_stat(35 + exp_bonus),
        "selling": _random_stat(40 + exp_bonus // 2),
        "backstage_politics": _random_stat(40),
        "loyalty": _random_stat(50),
        "work_ethic": _random_stat(60),
        "injury_prone": _random_stat(30, 15),
    }

    alignment = random.choice(["face", "heel", "tweener"])
    if plan is not None and plan.alignment:
        alignment = plan.alignment
    charisma_style = random.choice(["cocky", "humble", "intense", "funny", "mysterious"])

    # Pick archetype and generate archetype-specific finisher + signatures
    archetype = _pick_archetype(alignment, stats_raw)

    from core_engine.match_engine import ARCHETYPE_FINISHERS, SIGNATURE_MOVE_POOLS
    finisher_pool = ARCHETYPE_FINISHERS.get(archetype, ARCHETYPE_FINISHERS["anti_hero"])
    finisher_name, finisher_type = random.choice(finisher_pool)

    sig_pool = SIGNATURE_MOVE_POOLS.get(archetype, SIGNATURE_MOVE_POOLS["anti_hero"])
    signature_moves = [list(sig) for sig in random.sample(sig_pool, min(3, len(sig_pool)))]

    wrestler = GameWrestlerDB(
        world_id=world_id,
        name=name,
        gender=gender,
        is_npc=True,
        gimmick=(plan.gimmick if plan is not None and plan.gimmick else random.choice(GIMMICKS)),
        alignment=alignment,
        popularity=random.randint(20, 80),
        condition=random.randint(80, 100),
        morale=random.randint(50, 90),
        age=age,
        experience_years=exp,
        weight_class=random.choice(WEIGHT_CLASSES),
        finisher_name=finisher_name,
        finisher_type=finisher_type,
        signature_moves=signature_moves,
        personality_traits={
            "aggression": random.randint(20, 90),
            "charisma_style": charisma_style,
            "risk_tolerance": random.randint(20, 90),
            "archetype": archetype,
        },
        career_goals=_generate_career_goals(age),
        # Group 1: Aging
        birth_date=f"{year - age}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}",
        peak_age=peak_age,
        # Group 6: Physical Identity
        height_cm=phys["height_cm"],
        weight_kg=phys["weight_kg"],
        body_type=phys["body_type"],
    )
    update_career_phase(wrestler)

    stats = WrestlerStatsDB(**stats_raw)

    return wrestler, stats


# ---------------------------------------------------------------------------
# World creation
# ---------------------------------------------------------------------------

async def create_world(db: AsyncSession, name: str, description: str = None,
                 is_multiplayer: bool = False, max_players: int = 1,
                 world_config: dict = None, host_user_id: str = None,
                 premise: str = None, scenario: str = None, history_years: int = 0) -> WorldDB:
    """Create a new game world with NPC federations and wrestlers.

    ``premise`` builds the world around a description (game_service.world_blueprint);
    ``scenario`` starts one of the hand-made scenarios (game_service.scenario_service).
    """
    world = await _stage_world(db, name, description, is_multiplayer, max_players, world_config, host_user_id,
                         premise=premise, scenario=scenario, history_years=history_years)
    await db.commit()
    await db.refresh(world)
    logger.info("Created world '%s'", name)
    return world


async def _stage_world(db: AsyncSession, name: str, description: str = None,
                 is_multiplayer: bool = False, max_players: int = 1,
                 world_config: dict = None, host_user_id: str = None,
                 premise: str = None, scenario: str = None, history_years: int = 0) -> WorldDB:
    from game_service import history_service, scenario_service

    config = dict(world_config or {})
    config.pop("blueprint", None)
    config.pop(scenario_service.CONFIG_KEY, None)  # set only by the server
    config.pop(history_service.CONFIG_KEY, None)
    if history_years not in history_service.HISTORY_CHOICES:
        raise ValueError("History runs 0, 10, 20 or 30 years.")
    picked = scenario_service.get(scenario) if scenario else None
    if scenario and picked is None:
        raise ValueError(f"Unknown scenario: {scenario}")
    if picked is not None:
        premise = picked.premise
    seed = rng.normalize_seed(config.get(rng.SEED_KEY))
    if seed is None:
        seed = rng.new_seed()
    config[rng.SEED_KEY] = seed
    world = WorldDB(
        name=name,
        description=description,
        is_multiplayer=is_multiplayer,
        max_players=max_players,
        world_config=config,
        host_user_id=host_user_id,
    )
    db.add(world)
    await db.flush()  # Get world.id

    with rng.seeded(seed, "create", world_id=world.id):
        blueprint = await _blueprint_for(db, world, premise)
        await _populate_world(db, world, blueprint)
    if history_years:
        await db.flush()
        with rng.seeded(seed, "history", world_id=world.id):
            await history_service.chronicle(db, world, history_years)
    if picked is not None:
        scenario_service.start(world, picked)
    return world


async def _blueprint_for(db: AsyncSession, world: WorldDB, premise: Optional[str]):
    """The world's plan from its premise, or None for a classic random world."""
    from game_service import llm_policy, world_blueprint

    if not premise or not premise.strip():
        return None
    async with llm_policy.world_scope(db, world):
        blueprint = world_blueprint.build(premise, world.current_game_date or "2026-01-01")
    world.current_game_date = blueprint.start_date
    if not world.description:
        world.description = blueprint.backstory[:1000]
    config = dict(world.world_config or {})
    config["blueprint"] = blueprint.summary()
    world.world_config = config
    return blueprint


async def _populate_world(db: AsyncSession, world: WorldDB, blueprint=None) -> None:

    # Initialize world state
    for key, value in [
        ("economy_health", blueprint.economy_health if blueprint else 75),
        ("industry_popularity", blueprint.industry_popularity if blueprint else 60),
        ("total_fans", 1000000),
        ("tv_market_value", 50000),
    ]:
        db.add(WorldStateDB(world_id=world.id, key=key, value=value))

    # Create NPC federations
    if blueprint is not None:
        fed_plans = [(p.name, p.short_name, p) for p in blueprint.federations]
    else:
        num_feds = random.randint(3, 5)
        fed_plans = [(fed_name, short_name, None) for fed_name, short_name
                     in random.sample(FEDERATION_NAMES, min(num_feds, len(FEDERATION_NAMES)))]
    federations = []
    mixed = divisions.intergender(world)
    share = divisions.women_share(world)
    taken = await name_pool.taken_in_world(db, world.id)

    for fed_name, short_name, plan in fed_plans:
        if plan is None:  # classic world: the same draws, in the same order, as always
            fed_description = f"A {random.choice(STYLES).lower()} promotion based in the {random.choice(REGIONS)}."
            fed_prestige = random.randint(30, 80)
            fed_budget = random.uniform(50000, 500000)
            fed_region, fed_style = random.choice(REGIONS), random.choice(STYLES)
        else:
            fed_description, fed_prestige = plan.description, plan.prestige
            fed_budget = random.uniform(50000, 500000) * (0.4 + plan.prestige / 100)
            fed_region, fed_style = plan.region, plan.style
        fed = GameFederationDB(
            world_id=world.id,
            name=fed_name,
            short_name=short_name,
            description=fed_description,
            is_npc=True,
            prestige=fed_prestige,
            budget=fed_budget,
            home_region=fed_region,
            style=fed_style,
            ai_personality={
                "booking_style": random.choice(["workrate", "entertainment", "hardcore", "storyline"]),
                "risk_tolerance": random.randint(20, 80),
                "talent_priority": random.choice(["homegrown", "free_agents", "mixed"]),
            },
        )
        db.add(fed)
        await db.flush()
        federations.append(fed)

        size_tier = "large" if fed.prestige >= 70 else "medium" if fed.prestige >= 45 else "small"
        fed.fan_base_snapshot = fan_service.fan_base_to_json(
            fan_service.create_initial_fan_base(fed.id, federation_size=size_tier)
        )

        # A world title per federation, and a women's title beside it
        db.add(ChampionshipDB(
            world_id=world.id,
            federation_id=fed.id,
            name=f"{short_name} World Championship",
            prestige=fed.prestige,
            division=divisions.OPEN if mixed else divisions.MEN,
        ))
        db.add(ChampionshipDB(
            world_id=world.id,
            federation_id=fed.id,
            name=f"{short_name} Women's Championship",
            prestige=max(10, fed.prestige - 10),
            division=divisions.WOMEN,
        ))

    # Generate NPC wrestlers and assign to federations
    if blueprint is not None:
        plans = list(blueprint.wrestlers)
        num_wrestlers = max(blueprint.roster_size, len(plans))
        year = int(world.current_game_date[:4])
        # Both sides of a planned rivalry work for the same promotion, so it can be a storyline.
        rival_of = {}
        for r in blueprint.rivalries:
            rival_of.setdefault(r.b, r.a)
    else:
        plans, num_wrestlers, year, rival_of = [], random.randint(30, 50), 2026, {}
    free_agents = []
    fed_by_name = {}
    named = {}
    for i in range(num_wrestlers):
        plan = plans[i] if i < len(plans) else None
        wrestler, stats = _generate_npc_wrestler(world.id, year, plan, women_share=share, taken=taken)
        db.add(wrestler)
        await db.flush()
        stats.wrestler_id = wrestler.id
        db.add(stats)
        if plan is not None:
            named[plan.name] = wrestler

        # 80% chance of being signed to a federation; named wrestlers always are
        partner_fed = fed_by_name.get(rival_of.get(plan.name)) if plan is not None else None
        if federations and (plan is not None or random.random() < 0.8):
            fed = partner_fed or random.choice(federations)
            if plan is not None:
                fed_by_name[plan.name] = fed
            # Contract length: 26-78 weeks (6-18 months)
            contract_weeks = random.randint(26, 78)
            start = datetime.strptime(world.current_game_date, "%Y-%m-%d")
            end_date = (start + timedelta(weeks=contract_weeks)).strftime("%Y-%m-%d")
            db.add(ContractDB(
                world_id=world.id,
                wrestler_id=wrestler.id,
                federation_id=fed.id,
                status="active",
                salary_weekly=random.uniform(500, 10000),
                start_date=world.current_game_date,
                end_date=end_date,
                is_exclusive=random.random() < 0.7,
            ))
        else:
            free_agents.append(wrestler)

    if blueprint is not None:
        await _stage_rivalries(db, world, blueprint, named, fed_by_name)

    # Create structured goal records for each wrestler (Group 2)
    all_wrestlers = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id))).all())
    for w in all_wrestlers:
        await create_wrestler_goals(db, w, world.current_game_date)

    # Generate booking visions and PPV calendars for each federation
    from game_service.booking_vision_service import generate_federation_vision
    from game_service.ppv_calendar_service import generate_ppv_calendar

    await db.flush()  # Ensure all contracts are persisted

    wrestlers_by_id = {w.id: w for w in all_wrestlers}

    for fed in federations:
        # Get the fed's roster
        fed_contracts = list((await db.scalars(select(ContractDB).where(ContractDB.federation_id == fed.id, ContractDB.status == "active"))).all())
        fed_roster = [
            wrestlers_by_id[c.wrestler_id] for c in fed_contracts
            if c.wrestler_id in wrestlers_by_id
        ]

        if fed_roster:
            # Generate booking vision (push tiers, title pipeline, planned feuds)
            await generate_federation_vision(db, fed, fed_roster)
            # Generate PPV calendar for the year
            await generate_ppv_calendar(db, fed, world.current_game_date)


async def _stage_rivalries(db: AsyncSession, world: WorldDB, blueprint, named: dict, fed_by_name: dict) -> None:
    """Planned rivalries become feuds in the promotion both wrestlers work for."""
    from game_service.storyline_service import create_storyline

    for rivalry in blueprint.rivalries:
        a, b = named.get(rivalry.a), named.get(rivalry.b)
        fed = fed_by_name.get(rivalry.a)
        if a is None or b is None or fed is None or fed_by_name.get(rivalry.b) is not fed:
            continue
        description = f"{a.name} and {b.name}: {rivalry.reason}" if rivalry.reason else None
        await create_storyline(db, world.id, fed.id, [a.id, b.id], "feud",
                         description=description, game_date=world.current_game_date)


async def create_new_game(db: AsyncSession, user_id: str, world_options: dict, player_options: dict) -> PlayerDB:
    """Create the world and its first player in one transaction."""
    async def _stage_all() -> PlayerDB:
        world = await _stage_world(db, **world_options, host_user_id=user_id)
        player = await stage_player(db, user_id, world.id, **player_options)
        await db.flush()
        from game_service import scenario_service
        await scenario_service.attach_player(db, world, player)
        return player

    if db.in_transaction():
        async with db.begin_nested():
            player = await _stage_all()
        await db.commit()
    else:
        async with db.begin():
            player = await _stage_all()
    return player


async def join_world(db: AsyncSession, user_id: str, world_id: str, player_type: str,
               invite_code: str = None, **kwargs) -> PlayerDB:
    """Join a world as its host, or with one of the host's invite codes.

    Raises invite_service.InviteError when the invite is missing or can't be
    used, and ValueError for anything else (no world, full, already in it).
    """
    from game_service import invite_service

    world = await db.get(WorldDB, world_id)
    if not world:
        raise ValueError("World not found")
    try:
        await invite_service.check_join(db, world, user_id, invite_code)
        player = await stage_player(db, user_id, world_id, player_type, **kwargs)
        if world.host_user_id == user_id:
            from game_service import scenario_service
            await db.flush()
            await scenario_service.attach_player(db, world, player)
    except Exception:
        await db.rollback()
        raise
    await db.commit()
    await db.refresh(player)
    return player


# ---------------------------------------------------------------------------
# Player management
# ---------------------------------------------------------------------------

async def create_player(db: AsyncSession, user_id: str, world_id: str, player_type: str,
                  **kwargs) -> PlayerDB:
    """Create a player in a world (promoter or wrestler)."""
    player = await stage_player(db, user_id, world_id, player_type, **kwargs)
    await db.commit()
    await db.refresh(player)
    return player


async def stage_player(db: AsyncSession, user_id: str, world_id: str, player_type: str,
                 **kwargs) -> PlayerDB:
    """Add a player and their new character without committing."""
    world = await db.get(WorldDB, world_id)
    if not world:
        raise ValueError("World not found")

    # Check player limit
    existing_count = (await db.scalar(select(func.count()).select_from(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.is_active)) or 0)
    if existing_count >= world.max_players:
        raise ValueError("World is full")

    # Check user doesn't already have a player in this world
    existing = (await db.scalars(select(PlayerDB).where(PlayerDB.user_id == user_id, PlayerDB.world_id == world_id))).first()
    if existing:
        raise ValueError("You already have a character in this world")

    player = PlayerDB(
        user_id=user_id,
        world_id=world_id,
        player_type=player_type,
    )

    if player_type == "promoter":
        fed = await _create_player_federation(db, world_id, kwargs)
        player.federation_id = fed.id
    elif player_type == "wrestler":
        wrestler = await _create_player_wrestler(db, world, kwargs)
        player.wrestler_id = wrestler.id
    else:
        raise ValueError(f"Invalid player type: {player_type}")

    db.add(player)
    return player


async def _create_player_federation(db: AsyncSession, world_id: str, kwargs: dict) -> GameFederationDB:
    """Create a player-owned federation."""
    name = kwargs.get("federation_name", "My Wrestling Federation")
    fed = GameFederationDB(
        world_id=world_id,
        name=name,
        short_name=kwargs.get("federation_short_name", name[:3].upper()),
        description=kwargs.get("federation_description", "A new independent promotion."),
        is_npc=False,
        prestige=20,  # Start small
        budget=50000.0,
        home_region=kwargs.get("home_region", "Northeast"),
        style=kwargs.get("style", "Sports Entertainment"),
    )
    db.add(fed)
    await db.flush()

    fed.fan_base_snapshot = fan_service.fan_base_to_json(
        fan_service.create_initial_fan_base(fed.id, federation_size="small")
    )

    # Starting championships: the top title and a women's title
    world = await db.get(WorldDB, world_id)
    db.add(ChampionshipDB(
        world_id=world_id,
        federation_id=fed.id,
        name=f"{fed.short_name} Championship",
        prestige=20,
        division=divisions.OPEN if divisions.intergender(world) else divisions.MEN,
    ))
    db.add(ChampionshipDB(
        world_id=world_id,
        federation_id=fed.id,
        name=f"{fed.short_name} Women's Championship",
        prestige=15,
        division=divisions.WOMEN,
    ))
    await db.flush()

    # A suggested creative plan; it fills in once the roster is big enough.
    from game_service import creative_plan_service
    await creative_plan_service.sync_player_vision(db, fed, await creative_plan_service.current_date(db, world_id))

    return fed


async def _create_player_wrestler(db: AsyncSession, world: WorldDB, kwargs: dict) -> GameWrestlerDB:
    """Create a player-controlled wrestler."""
    name = kwargs.get("wrestler_name", "The Rookie")
    style = kwargs.get("wrestler_style", "allrounder")
    age = 22

    wrestler = GameWrestlerDB(
        world_id=world.id,
        name=name,
        gender=kwargs.get("wrestler_gender") if kwargs.get("wrestler_gender") in divisions.GENDERS else divisions.MALE,
        is_npc=False,
        gimmick=kwargs.get("wrestler_gimmick", "A hungry newcomer looking to make a name."),
        alignment=kwargs.get("wrestler_alignment", "face"),
        popularity=25,  # Start low
        age=age,
        experience_years=0,
        weight_class=kwargs.get("weight_class", "heavyweight"),
        finisher_name=kwargs.get("finisher_name", "The Debut"),
        finisher_type=kwargs.get("finisher_type", "power"),
        personality_traits={
            "player_controlled": True,
            "style_preference": style,
        },
        career_goals=_generate_career_goals(age, player_controlled=True),
    )
    db.add(wrestler)
    await db.flush()
    await create_wrestler_goals(db, wrestler, world.current_game_date)

    # Stats based on chosen style
    style_bonuses = {
        "technical": {"technical": 20, "submission": 15, "psychology": 10},
        "brawler": {"brawling": 20, "toughness": 15, "power": 10},
        "highflyer": {"aerial": 20, "speed": 15, "selling": 10},
        "powerhouse": {"power": 20, "toughness": 15, "brawling": 10},
        "allrounder": {"psychology": 10, "stamina": 10, "charisma": 10},
        "showman": {"charisma": 20, "mic_skill": 15, "psychology": 10},
    }
    bonuses = style_bonuses.get(style, {})

    stats = WrestlerStatsDB(
        wrestler_id=wrestler.id,
        power=40 + bonuses.get("power", 0),
        speed=45 + bonuses.get("speed", 0),
        technical=35 + bonuses.get("technical", 0),
        aerial=35 + bonuses.get("aerial", 0),
        brawling=35 + bonuses.get("brawling", 0),
        submission=30 + bonuses.get("submission", 0),
        stamina=45 + bonuses.get("stamina", 0),
        toughness=40 + bonuses.get("toughness", 0),
        charisma=40 + bonuses.get("charisma", 0),
        mic_skill=35 + bonuses.get("mic_skill", 0),
        psychology=30 + bonuses.get("psychology", 0),
        selling=35 + bonuses.get("selling", 0),
        backstage_politics=20,
        loyalty=70,
        work_ethic=75,
        injury_prone=25,
    )
    db.add(stats)

    return wrestler


# ---------------------------------------------------------------------------
# World queries
# ---------------------------------------------------------------------------

async def lock_world_for_tick(db: AsyncSession, world_id: str) -> WorldDB | None:
    """Serialize show and calendar writes with the daily tick; hold until commit."""
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores SELECT FOR UPDATE; acquire its write lock without changing the world.
        await db.execute(update(WorldDB).where(WorldDB.id == world_id).values(
            current_tick=WorldDB.current_tick, updated_at=WorldDB.updated_at,
        ).execution_options(synchronize_session=False))
    return (await db.scalars(select(WorldDB).filter_by(id=world_id).execution_options(populate_existing=True).with_for_update())).one_or_none()


async def get_world(db: AsyncSession, world_id: str) -> WorldDB:
    """Get a world by ID."""
    world = await db.get(WorldDB, world_id)
    if not world:
        raise ValueError("World not found")
    return world


async def get_player(db: AsyncSession, player_id: str) -> PlayerDB:
    """Get a player by ID."""
    player = await db.get(PlayerDB, player_id)
    if not player:
        raise ValueError("Player not found")
    return player


async def get_player_for_user(db: AsyncSession, user_id: str, world_id: str) -> PlayerDB:
    """Get a user's player in a specific world."""
    player = (await db.scalars(select(PlayerDB).where(PlayerDB.user_id == user_id, PlayerDB.world_id == world_id))).first()
    if not player:
        raise ValueError("No player found in this world")
    return player


async def require_federation_owner(db: AsyncSession, user_id: str, federation_id: str) -> PlayerDB:
    """Verify the user is the promoter player who controls this federation.

    Raises ValueError (federation doesn't exist — 404) or PermissionError
    (it exists but this user doesn't control it — 403).
    """
    fed = await db.get(GameFederationDB, federation_id)
    if not fed:
        raise ValueError("Federation not found")
    player = (await db.scalars(select(PlayerDB).where(PlayerDB.user_id == user_id, PlayerDB.world_id == fed.world_id))).first()
    if not player or player.federation_id != federation_id:
        raise PermissionError("You do not control this federation")
    return player


async def get_federation(db: AsyncSession, federation_id: str) -> GameFederationDB:
    """Get a federation by ID."""
    fed = await db.get(GameFederationDB, federation_id)
    if not fed:
        raise ValueError("Federation not found")
    return fed


async def get_roster(db: AsyncSession, federation_id: str) -> list:
    """Get all wrestlers contracted to a federation."""
    contracts = list((await db.scalars(select(ContractDB).where(ContractDB.federation_id == federation_id, ContractDB.status == "active"))).all())
    wrestler_ids = [c.wrestler_id for c in contracts]
    if not wrestler_ids:
        return []
    return list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(wrestler_ids)))).all())


async def get_free_agents(db: AsyncSession, world_id: str) -> list:
    """Get wrestlers not under any active contract."""
    contracted_ids = select(ContractDB.wrestler_id).where(ContractDB.status == "active").scalar_subquery()
    return list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active, ~GameWrestlerDB.id.in_(contracted_ids)))).all())


async def get_world_federations(db: AsyncSession, world_id: str) -> list:
    """Get all federations in a world."""
    return list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world_id, GameFederationDB.is_active))).all())


async def get_world_wrestlers(db: AsyncSession, world_id: str, limit: int = 100) -> list:
    """Get wrestlers in a world."""
    return list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active).limit(limit))).all())


async def get_wrestler_with_stats(db: AsyncSession, wrestler_id: str) -> tuple:
    """Get a wrestler with their stats."""
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if not wrestler:
        raise ValueError("Wrestler not found")
    stats = (await db.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == wrestler_id))).first()
    return wrestler, stats
