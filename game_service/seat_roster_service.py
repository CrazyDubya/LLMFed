"""Starter rosters for a shared world, so five promoters can all run a show in week one.

A new world has 30 to 50 wrestlers and the AI promotions hold four in five of
them. That leaves about eight free agents, which one promoter can live on and
five can't: they spend the first months with two or three wrestlers each and
go broke with nothing to put on.

With ``world_config["starter_rosters"]`` on, every promoter who joins gets
eight newcomers of their own on starter deals, and four more join the free
agents. The eight are drawn on the same popularity ladder for every seat, five
men and three women, so nobody starts ahead; their styles, stats and names are
their own. Someone who joins a running world gets the same start. Each seat is
drawn from the world's seed, so a replay deals the same rosters.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from game_service import divisions, name_pool, rng
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB

CONFIG_KEY = "starter_rosters"
# (gender, popularity) for each of a seat's eight, main eventer first.
LADDER = (
    (divisions.MALE, 52), (divisions.FEMALE, 48), (divisions.MALE, 44), (divisions.FEMALE, 38),
    (divisions.MALE, 35), (divisions.MALE, 30), (divisions.FEMALE, 28), (divisions.MALE, 25),
)
FREE_AGENTS_PER_SEAT = 4
FREE_AGENT_POPULARITY = (20, 45)
MAX_AGE = 33  # nobody hands a new promotion a roster on the edge of retiring
SALARY_PER_POINT = 40.0  # a week, for each point of popularity: about $12,000 for the eight
DEAL_WEEKS = (44, 60)  # spread out, so a roster's deals don't all end together


def enabled(world: WorldDB) -> bool:
    return bool(world is not None and world.is_multiplayer and (world.world_config or {}).get(CONFIG_KEY))


def clean(config: Dict[str, Any], is_multiplayer: bool) -> None:
    """Keep the setting a plain true, and only on a shared world."""
    if config.pop(CONFIG_KEY, None) is True and is_multiplayer:
        config[CONFIG_KEY] = True


def _newcomer(db: Session, world: WorldDB, gender: str, popularity: int, taken: set) -> GameWrestlerDB:
    from game_service.world_service import _generate_npc_wrestler, create_wrestler_goals
    from game_service.wrestler_lifecycle_service import update_career_phase

    today = date.fromisoformat(world.current_game_date)
    wrestler, stats = _generate_npc_wrestler(world.id, today.year, gender=gender, taken=taken)
    if wrestler.age > MAX_AGE:
        wrestler.age = random.randint(21, MAX_AGE)
        wrestler.experience_years = min(wrestler.experience_years or 0, wrestler.age - 18)
        wrestler.birth_date = f"{today.year - wrestler.age}{wrestler.birth_date[4:]}"
        update_career_phase(wrestler)
    wrestler.popularity = popularity
    db.add(wrestler)
    db.flush()
    stats.wrestler_id = wrestler.id
    db.add(stats)
    create_wrestler_goals(db, wrestler, world.current_game_date)
    return wrestler


def stock(db: Session, world: WorldDB, fed: GameFederationDB) -> List[GameWrestlerDB]:
    """Give a promotion that just joined its eight, and the world four more free agents."""
    if not enabled(world):
        return []
    seat = db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.player_type == "promoter").count()
    today = date.fromisoformat(world.current_game_date)
    taken = name_pool.taken_in_world(db, world.id)
    roster = []
    with rng.seeded(rng.world_seed(world), f"starter-roster:{seat}", world_id=world.id):
        for gender, popularity in LADDER:
            wrestler = _newcomer(db, world, gender, popularity, taken)
            db.add(ContractDB(
                world_id=world.id, wrestler_id=wrestler.id, federation_id=fed.id, status="active",
                salary_weekly=popularity * SALARY_PER_POINT, start_date=today.isoformat(),
                end_date=(today + timedelta(weeks=random.randint(*DEAL_WEEKS))).isoformat(), is_exclusive=True,
            ))
            roster.append(wrestler)
        for i in range(FREE_AGENTS_PER_SEAT):
            _newcomer(db, world, divisions.MALE if i % 2 else divisions.FEMALE,
                      random.randint(*FREE_AGENT_POPULARITY), taken)
    db.flush()
    from game_service import creative_plan_service
    creative_plan_service.sync_player_vision(db, fed, world.current_game_date)
    return roster
