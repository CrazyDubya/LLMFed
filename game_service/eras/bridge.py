"""Between the full game and a long run.

:func:`from_world` reads a world as it stands and makes the start of a run from
it. When that world itself came out of a run, its history carries on: the same
houses, families, laws, records and legends, with everything that was played by
hand folded in. :func:`to_world` goes the other way and builds a full world
from any moment of a run, with the same people in their seats.

Neither changes the world it reads.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import divisions, fan_service, rng
from game_service.eras import engine, laws, legends, lives, season
from game_service.eras.state import Era, House, Owner, Person, State, Title, from_dict, say_year
from game_service.franchise import guidance as guidance_service
from models.core_models import BotSeatDB, PlayerDB, UserDB, WorldDB, WorldStateDB
from models.defaults import unless_none
from models.era_models import EraMomentDB, EraRunDB
from models.franchise_models import FranchiseGuidanceDB
from models.game_models import (
    ChampionshipDB, ContractDB, FederationBusinessDB, GameFederationDB, GameWrestlerDB, HallOfFameDB, SchoolDB, WrestlerStatsDB,
)

CONFIG = "eras"
ORIGIN = "era_origin"  # which wrestler and promotion was who in the run
STYLE_OF = {"Strong Style": "sport", "Technical": "sport", "Sports Entertainment": "spectacle", "Lucha Libre": "spectacle",
            "Old School": "story", "Hardcore": "danger"}
LOOK_OF = {"sport": "Strong Style", "spectacle": "Sports Entertainment", "story": "Old School", "danger": "Hardcore",
           "comedy": "Sports Entertainment"}
MEDICAL = ("none", "basic", "good")
# The host's own settings go along. AI storytelling doesn't: it spends money, so a new world starts with it as any other.
HOUSE_RULES = ("intergender", "women_share", "tick_mode", "league_clock", "feud_of_the_month", "highlight_packages")
RICHEST = 20_000.0
CUSHION = 0.45  # of a season's takings
LEAST = 8  # wrestlers a house comes in with
PAY_SHARE = 0.5  # of what a house takes in, about what wages settle at in a long run
LAST_YEAR = 2999  # the game's calendar stops being a calendar soon after this


def world_year(world: WorldDB) -> int:
    """The year in the world's own history, which can be far past the game's calendar."""
    offset = ((world.world_config or {}).get(CONFIG) or {}).get("year_offset", 0)
    return int((world.current_game_date or "2026-01-01")[:4]) + int(offset)


def calendar_year(year: int) -> int:
    """A year the game's calendar can hold. Far-off years are played on a calendar that starts again every 400."""
    return year if 1900 <= year <= LAST_YEAR else 2000 + year % 400


def next_season(world: WorldDB) -> int:
    """The first season a run would play: this one if it has barely begun."""
    return world_year(world) + (0 if (world.current_game_date or "")[5:7] in ("", "01") else 1)


def _between(value: Any, default: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value if value is not None else default)))


# -- in ----------------------------------------------------------------------

def from_world(db: Session, world: WorldDB) -> State:
    base = _base(db, world)
    dice = random.Random(f"{rng.world_seed(world)}:eras:{world.id}:{world.current_game_date}")
    year = next_season(world)
    state = base or State(dice.randrange(2 ** 48), year, year, Era("The First Age", year, laws.first_rules()))
    known = _origin(db, world) if base else {"houses": {}, "people": {}, "titles": {}}
    if base:
        # Time has passed since the run was left. Everyone is as old as they should be.
        state.year = max(state.year, year)
        state.watch = None
    players = {p.federation_id: p for p in db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.is_active) if p.federation_id}
    feds = db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id, GameFederationDB.is_active).order_by(
        GameFederationDB.id).all()
    old_houses = {h.id: h for h in state.houses}
    houses: Dict[str, House] = {}
    for fed in feds:
        found = old_houses.get(known["houses"].get(fed.id))
        houses[fed.id] = _house(db, state, dice, fed, players.get(fed.id), found)
    state.houses = list(houses.values())
    here = {h.id for h in state.houses}
    for h in state.houses:
        h.relations = {k: v for k, v in h.relations.items() if k in here}
        h.truce = {k: v for k, v in h.truce.items() if k in here}
    people = _people(db, state, dice, world, houses, known)
    _titles(db, state, world, houses, people, known)
    if not state.era.taste:
        state.era.taste = {s: round(dice.gauss(0, 0.06), 3) for s in ("sport", "spectacle", "story", "danger", "comedy")}
    return state


def _base(db: Session, world: WorldDB) -> Optional[State]:
    where = (world.world_config or {}).get(CONFIG) or {}
    moment = db.get(EraMomentDB, where["moment"]) if where.get("moment") else None
    return from_dict(moment.state) if moment is not None else None


def _origin(db: Session, world: WorldDB) -> Dict[str, Dict[str, int]]:
    row = db.query(WorldStateDB).filter(WorldStateDB.world_id == world.id, WorldStateDB.key == ORIGIN).first()
    value = (row.value if row is not None else None) or {}
    return {k: value.get(k) or {} for k in ("houses", "people", "titles")}


def _house(db: Session, state: State, dice: random.Random, fed: GameFederationDB, player: Optional[PlayerDB], h: Optional[House]) -> House:
    business = db.query(FederationBusinessDB).filter(FederationBusinessDB.federation_id == fed.id).first()
    school = db.query(SchoolDB).filter(SchoolDB.federation_id == fed.id).first()
    prestige = _between(fed.prestige, 40)
    cash = max(-5_000.0, min(RICHEST, float(fed.budget or 0) / 1000))
    fans = 15 + prestige * 2.1 * (0.6 + _between(fed.momentum, 50) / 125)
    if cash >= 0:
        # The game counts a week's money, a long run a season's. Every house opens with enough to get through its first.
        cash = max(cash, fans * season.SPEND * CUSHION)
    style = STYLE_OF.get(fed.style, "spectacle")
    if h is None:
        user = db.get(UserDB, player.user_id) if player is not None else None
        if user is not None:
            owner = Owner(state.new_id(), user.display_name or user.username, "non_binary", state.year - 36, state.year, {}, dice.randint(60, 82))
        else:
            owner = engine.new_owner(state, dice)
        h = House(state.new_id(), fed.name, fed.short_name or engine.short_name(fed.name), fed.home_region or "Northeast",
                  _year_of(fed.founded_date, state.year), cash, prestige, fans, style, owner)
        if user is not None:
            _first_heirs(state, dice, h)
    h.name, h.cash, h.prestige, h.fans, h.style, h.look, h.ref = fed.name, cash, prestige, fans, style, fed.style, fed.id
    h.player, h.fallen, h.broke = player is not None, 0, 0
    h.culture = fed.locker_culture or "balanced"
    if business is not None:
        h.tickets, h.production = business.ticket_level or "standard", business.production_level or "standard"
        h.medical = {"elite": 2}.get(business.medical_level, MEDICAL.index(business.medical_level) if business.medical_level in MEDICAL else 0)
    h.school = school.level if school is not None else 0
    row = guidance_service.row(db, fed.id)
    if row is not None and row.guidance or player is not None:
        full = guidance_service.merged(row.guidance if row is not None else None)
        h.guidance = {"priorities": {k: float(v) for k, v in full["priorities"].items()}, "boldness": float(full["boldness"])}
    elif not h.guidance:
        h.guidance = engine.guidance_for(dice, h.owner.life)
        mind = fed.ai_personality or {}
        if isinstance(mind.get("risk_tolerance"), (int, float)):
            h.guidance["boldness"] = _between(mind["risk_tolerance"] / 10, 5, 0.5, 9.5)
    return h


def _first_heirs(state: State, dice: random.Random, h: House) -> None:
    """Three people who could follow, so there's a will to write from the start."""
    from game_service import name_pool
    last = h.owner.name.split()[-1] if " " in h.owner.name else "of " + h.name.split()[0]
    for relation, born in (("child", state.year - dice.randint(4, 12)), ("niece or nephew", state.year - dice.randint(9, 17)),
                           ("protégé", state.year - dice.randint(18, 24))):
        gender = dice.choice(("male", "female"))
        name = name_pool.pick(gender, None, dice)
        h.heirs.append({"name": name if relation == "protégé" else f"{name.split()[0]} {last}", "gender": gender, "born": born,
                        "relation": relation})


def _year_of(day: Optional[str], default: int) -> int:
    try:
        return min(default, int((day or "")[:4]))
    except ValueError:
        return default


def _people(db: Session, state: State, dice: random.Random, world: WorldDB, houses: Dict[str, House], known: Dict[str, Any]) -> Dict[str, Person]:
    old = {p.id: p for p in state.people}
    wrestlers = db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active).order_by(GameWrestlerDB.id).all()
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).join(GameWrestlerDB, GameWrestlerDB.id == WrestlerStatsDB.wrestler_id).filter(
        GameWrestlerDB.world_id == world.id)}
    contracts = {c.wrestler_id: c for c in db.query(ContractDB).filter(ContractDB.world_id == world.id, ContractDB.status == "active")}
    offset, out = world_year(world) - int((world.current_game_date or "2026")[:4]), {}
    for w in wrestlers:
        s, c = stats.get(w.id), contracts.get(w.id)
        p = old.get(known["people"].get(w.id))
        age = int(w.age or 25)
        skill = _between((unless_none(s.technical, 50) + unless_none(s.psychology, 50) + unless_none(s.stamina, 50) + unless_none(s.selling, 50) + max(
            unless_none(s.power, 50), unless_none(s.speed, 50), unless_none(s.brawling, 50), unless_none(s.aerial, 50))) / 5 if s else 50, 50, 5, 99)
        if p is None:
            p = Person(state.new_id(), w.name, w.gender or "male", state.year - age, skill, min(99.0, skill + max(0, 30 - age) * dice.uniform(0.4, 2.2)),
                       50.0, 30.0, debut=state.year - int(w.experience_years or 0))
        p.name, p.skill, p.ceiling = w.name, skill, max(p.ceiling, skill)
        p.mic = _between((unless_none(s.charisma, 50) + unless_none(s.mic_skill, 50)) / 2 if s else 50, 50)
        p.star, p.mood = _between(w.popularity, 40), _between(w.morale, 60)
        p.peak, p.loyalty = max(p.peak, p.star), _between(s.loyalty if s else 50, 50, 5, 95)
        p.ego = _between(s.backstage_politics if s else 50, 50, 5, 95)
        p.turn = w.alignment if w.alignment in ("face", "heel") else "face"
        p.wear = max(p.wear, max(0.0, (age - 24) * 1.6))
        home = houses.get(c.federation_id) if c is not None else None
        p.house = home.id if home is not None else None
        p.pay = float(c.salary_weekly or 0) * 52 / 1000 if home is not None else 0.0
        # The game writes short deals and renews them as they come up. Here they'd all end in one season, so spread them out.
        p.until = max(state.year, _year_of(c.end_date, state.year) + offset) + dice.randint(0, 3) if home is not None else 0
        p.out, p.ref = 0, w.id
        out[w.id] = p
    state.people = sorted(out.values(), key=lambda p: (-p.star, p.id))
    _undercard(state, dice)
    _settle_pay(state)
    paid = sum(p.pay for p in state.people if p.house)
    worth = sum(season.ask(state, p, 0.45) for p in state.people if p.house) or 1.0
    state.wage = max(0.05, min(4.0, state.wage * (paid / worth if paid else 1.0)))
    return out


def _undercard(state: State, dice: random.Random) -> None:
    """A young world only knows its main names, a few to a promotion. Everyone else who was always there turns up now,
    so a house can open its doors in the first season."""
    def someone() -> Person:
        p = season.new_person(state, dice, state.year)
        p.born -= dice.randint(2, 12)
        p.debut, p.skill = p.born + 20, min(p.ceiling, p.skill * dice.uniform(1.0, 1.4))
        p.star = dice.uniform(6, 26)
        p.peak = max(p.peak, p.star)
        state.people.append(p)
        return p

    for h in state.houses:
        for _ in range(LEAST - sum(p.house == h.id for p in state.people)):
            p = someone()
            p.house, p.until = h.id, state.year + dice.randint(0, 3)
            p.pay = season.ask(state, p, 0.45)
    for _ in range(2 * len(state.houses) - sum(p.house is None for p in state.people)):
        someone()


def _settle_pay(state: State) -> None:
    """A week's pay in the game is worth more than a long run's houses could carry for years. Who earns more than whom
    stays as it was; how much comes down to what each house takes in, so nobody goes under just by coming in."""
    for h in state.houses:
        mine = [p for p in state.people if p.house == h.id]
        carries, owed = (h.fans * season.SPEND + h.tv) * PAY_SHARE, sum(p.pay for p in mine)
        if owed > carries:
            for p in mine:
                p.pay *= carries / owed


def _titles(db: Session, state: State, world: WorldDB, houses: Dict[str, House], people: Dict[str, Person], known: Dict[str, Any]) -> None:
    old, rows = {t.id: t for t in state.titles}, []
    for c in db.query(ChampionshipDB).filter(ChampionshipDB.world_id == world.id, ChampionshipDB.is_active).order_by(ChampionshipDB.id):
        if c.is_tag_team or c.federation_id not in houses:
            continue
        t = old.get(known["titles"].get(c.id)) or Title(state.new_id(), c.name, 0, "open", founded=state.year)
        t.name, t.house, t.prestige = c.name, houses[c.federation_id].id, _between(c.prestige, 40)
        t.division = c.division if c.division in ("women", "men") else "open"
        holder = people.get(c.current_holder_id)
        if holder is not None and holder.id != t.holder:
            holder.reigns, t.lineage, t.since = holder.reigns + 1, t.lineage + 1, state.year - 1
        t.holder = holder.id if holder is not None else None
        rows.append(t)
    state.titles = rows


# -- out ---------------------------------------------------------------------

def to_world(db: Session, run: EraRunDB, moment: EraMomentDB, source: WorldDB, host_user_id: str, name: str) -> Dict[str, Any]:
    """Build a full world from this moment and seat everyone who had a franchise. The caller commits.

    Returns ``{"world", "agents": [{"name", "token"}]}``. Agents need a new key for a new world, shown once.
    """
    state = from_dict(moment.state)
    seats = {int(k): v for k, v in (run.seats or {}).items()}
    year = calendar_year(state.year)
    today = f"{year:04d}-01-01"
    config = {k: v for k, v in (source.world_config or {}).items() if k in HOUSE_RULES}
    seed = rng.normalize_seed(random.Random(f"{state.seed}:world:{moment.id}").randrange(2 ** 31))
    config[rng.SEED_KEY] = seed
    config[CONFIG] = {"run": run.id, "from": source.id, "moment": moment.id, "year_offset": state.year - year, "year": state.year, "era": state.era.name,
                      "rules": dict(state.era.rules)}
    config["blueprint"] = {"premise": f"The year {say_year(state.year)}, {state.era.name}", "source": "eras", "backstory": backstory(state),
                           "themes": [], "rivalries": []}
    from game_service import business_cycle_service, league_rules
    config[business_cycle_service.CONFIG_KEY] = True
    rules, stored = state.era.rules, dict((source.world_config or {}).get(league_rules.SETTING) or {})
    # The laws of the age bind the league too, wherever the host hadn't set a number of their own.
    stored.setdefault("salary_cap", round(league_rules.DEFAULTS["salary_cap"] * (0.7 + rules["wages"] * 0.75), -3))
    stored.setdefault("roster_max", int(rules["roster"]) + 3)
    config[league_rules.SETTING] = stored
    world = WorldDB(name=name[:100], description=backstory(state)[:1000], is_multiplayer=source.is_multiplayer, max_players=source.max_players,
                    world_config=config, host_user_id=host_user_id, current_game_date=today)
    db.add(world)
    db.flush()
    with rng.seeded(seed, "create", world_id=world.id):
        made = _build(db, world, state, today, seats)
    db.add(WorldStateDB(world_id=world.id, key=ORIGIN, value=made["origin"]))
    agents = _seat(db, world, source, state, seats, made["feds"], host_user_id)
    db.flush()
    return {"world": world, "agents": agents}


def backstory(state: State) -> str:
    era = state.era
    text = [f"It's the year {say_year(state.year)}, in {era.name}, which began in {say_year(era.began)}."]
    if era.laws:
        text.append(f"The law people argue about is {era.laws[-1]['name']}. {era.laws[-1]['why']}")
    old = sorted(state.legends, key=lambda r: -r["worth"])[:2]
    text += [legends.tell(row, state.year) for row in old]
    feuds = sorted(((h.relations[o], h.name, state.house(o).name) for h in state.houses for o in h.relations if state.house(o) and h.id < o))
    if feuds and feuds[0][0] < -30:
        text.append(f"{feuds[0][1]} and {feuds[0][2]} can't stand each other.")
    return " ".join(text)


def _build(db: Session, world: WorldDB, state: State, today: str, seats: Dict[int, str]) -> Dict[str, Any]:
    from game_service.booking_vision_service import generate_federation_vision
    from game_service.goal_service import create_wrestler_goals
    from game_service.ppv_calendar_service import generate_ppv_calendar
    from game_service.world_service import _generate_npc_wrestler

    good = sum(1 for h in state.houses if h.cash > 0) / max(1, len(state.houses))
    for key, value in (("economy_health", round(45 + good * 40)), ("industry_popularity", round(max(10, min(95, 60 * state.audience)))),
                       ("total_fans", 1_000_000), ("tv_market_value", 50_000)):
        db.add(WorldStateDB(world_id=world.id, key=key, value=value))
    day, mixed = date.fromisoformat(today), divisions.intergender(world)
    origin: Dict[str, Dict[str, int]] = {"houses": {}, "people": {}, "titles": {}}
    feds: Dict[int, GameFederationDB] = {}
    for h in state.houses:
        owned = h.id in seats
        if h.fallen and not owned:
            continue
        look = h.look if STYLE_OF.get(h.look or "") == h.style else LOOK_OF[h.style]
        fed = GameFederationDB(
            world_id=world.id, name=h.name[:100], short_name=h.short[:10], is_npc=True, prestige=round(max(5, h.prestige)),
            # A house that fell opens again with what a newcomer starts with.
            budget=50_000.0 if h.fallen else max(-250_000.0, min(5_000_000.0, h.cash * 1000)),
            description=f"{h.name}, a house of {h.style} since {say_year(h.founded)}. {h.owner.name} runs it, the {_nth(h.generation)} to do so."
            + (f" \"{h.customs[0]}\"" if h.customs else ""),
            home_region=h.region if h.region in REGIONS else "International", style=look, locker_culture=h.culture,
            founded_date=f"{calendar_year(h.founded):04d}-01-01", momentum=50,
            ai_personality={"booking_style": {"sport": "workrate", "danger": "hardcore", "story": "storyline"}.get(h.style, "entertainment"),
                            "risk_tolerance": round(h.guidance["boldness"] * 10),
                            "talent_priority": "homegrown" if h.guidance["priorities"].get("youth", 5) > 6 else "mixed", "owner": h.owner.name})
        db.add(fed)
        db.flush()
        size = "large" if fed.prestige >= 70 else "medium" if fed.prestige >= 45 else "small"
        fed.fan_base_snapshot = fan_service.fan_base_to_json(fan_service.create_initial_fan_base(fed.id, federation_size=size))
        db.add(FederationBusinessDB(world_id=world.id, federation_id=fed.id, ticket_level=h.tickets, production_level=h.production,
                                    medical_level=MEDICAL[h.medical]))
        if h.school:
            db.add(SchoolDB(world_id=world.id, federation_id=fed.id, level=h.school, opened_date=today))
        feds[h.id], origin["houses"][fed.id] = fed, h.id
    taken: set = set()
    people: Dict[int, GameWrestlerDB] = {}
    for p in state.people:
        w, s = _generate_npc_wrestler(world.id, int(today[:4]), gender=p.gender if p.gender in divisions.GENDERS else divisions.MALE)
        _shape(w, s, p, state.year, today, taken)
        db.add(w)
        db.flush()
        s.wrestler_id = w.id
        db.add(s)
        people[p.id], origin["people"][w.id] = w, p.id
        if p.house in feds:
            ends = date(day.year + max(0, p.until - state.year), random.randint(3, 11), random.randint(1, 28))
            db.add(ContractDB(world_id=world.id, wrestler_id=w.id, federation_id=feds[p.house].id, status="active",
                              salary_weekly=round(max(400.0, min(20_000.0, p.pay * 1000 / 52)), 2), start_date=today, end_date=ends.isoformat(),
                              is_exclusive=True))
    covered: Dict[int, set] = {}
    for t in state.titles:
        if t.house not in feds:
            continue
        holder = people.get(t.holder)
        division = t.division
        if division == "open" and not mixed:
            # This world keeps the divisions apart, so an open belt goes to whichever its champion is in.
            division = divisions.WOMEN if holder is not None and holder.gender == divisions.FEMALE else divisions.MEN
        covered.setdefault(t.house, set()).add(division)
        c = ChampionshipDB(world_id=world.id, federation_id=feds[t.house].id, name=t.name[:100], prestige=round(t.prestige), division=division,
                           current_holder_id=holder.id if holder is not None else None,
                           current_reign_start=(day - timedelta(days=60 + 365 * min(5, max(0, state.year - 1 - t.since)))).isoformat() if holder else None)
        db.add(c)
        db.flush()
        origin["titles"][c.id] = t.id
    for fed_id in feds:
        # A belt for the division a house has nobody crowned in yet.
        for division, label in ((divisions.OPEN if mixed else divisions.MEN, "World"), (divisions.WOMEN, "Women's")):
            if division not in covered.get(fed_id, ()):
                db.add(ChampionshipDB(world_id=world.id, federation_id=feds[fed_id].id, name=f"{feds[fed_id].short_name} {label} Championship",
                                      prestige=20, division=division))
    _hall(db, world, state, today, taken)
    db.flush()
    for w in people.values():
        create_wrestler_goals(db, w, today)
    for house_id, fed in feds.items():
        roster = [people[p.id] for p in state.people if p.house == house_id]
        if roster:
            if house_id not in seats:
                generate_federation_vision(db, fed, roster)
            generate_ppv_calendar(db, fed, today)
    return {"origin": origin, "feds": feds}


REGIONS = ("Northeast", "Southeast", "Midwest", "Southwest", "West Coast", "International")


def _nth(n: int) -> str:
    return f"{n:,}" + ("th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def _shape(w: GameWrestlerDB, s: WrestlerStatsDB, p: Person, year: int, today: str, taken: set) -> None:
    """Give a freshly made wrestler this person's name, years, name value and craft."""
    name, n = p.name, 2
    while name in taken:
        name, n = f"{p.name} {'I' * n}", n + 1
    taken.add(name)
    age = max(18, year - p.born)
    w.name, w.age, w.experience_years = name[:100], age, max(0, year - p.debut)
    w.birth_date = f"{int(today[:4]) - age:04d}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
    w.popularity, w.morale, w.alignment = round(_between(p.star, 30, 3, 100)), round(_between(p.mood, 60, 5, 100)), p.turn
    w.is_injured = False
    if p.reigns > 2 or p.parent:
        w.gimmick = f"{'A ' + _nth(p.reigns) + '-time champion' if p.reigns > 2 else 'A newcomer'}{', child of ' + p.parent if p.parent else ''}."
    craft = ("technical", "psychology", "stamina", "selling")
    shift = p.skill - sum(getattr(s, k) for k in craft) / len(craft)
    for k in (*craft, "power", "speed", "brawling", "aerial", "submission", "toughness"):
        setattr(s, k, round(_between(getattr(s, k) + shift * (1.0 if k in craft else 0.6), 50, 5, 99)))
    s.charisma = s.mic_skill = round(_between(p.mic, 50, 5, 99))
    s.loyalty, s.backstage_politics = round(p.loyalty), round(p.ego)


def _hall(db: Session, world: WorldDB, state: State, today: str, taken: set) -> None:
    """The legends people alive could have seen, as retired wrestlers in the Hall of Fame."""
    from game_service.world_service import _generate_npc_wrestler
    for row in sorted(state.legends, key=lambda r: -r["year"])[:12]:
        ago = state.year - row["year"]
        if ago > 70 or row["name"] in taken:
            continue
        w, s = _generate_npc_wrestler(world.id, int(today[:4]))
        taken.add(row["name"])
        retired = f"{int(today[:4]) - ago - 1:04d}-12-01"
        w.name, w.is_active, w.is_hall_of_famer, w.retirement_date = row["name"], False, True, retired
        w.age, w.popularity, w.legacy_score, w.career_phase = min(95, 42 + ago), round(row["true"]["peak"]), round(row["worth"]), "declining"
        w.gimmick = row["tale"]
        db.add(w)
        db.flush()
        s.wrestler_id = w.id
        db.add(s)
        db.add(HallOfFameDB(world_id=world.id, wrestler_id=w.id, inducted_date=retired, legacy_score=round(row["worth"])))


def _seat(db: Session, world: WorldDB, source: WorldDB, state: State, seats: Dict[int, str], feds: Dict[int, GameFederationDB],
          host_user_id: str) -> List[Dict[str, Any]]:
    """Put each player back at the head of their house, as whoever runs it now."""
    from game_service import bot_seat_service, creative_plan_service
    bots = {b.user_id: b for b in db.query(BotSeatDB).filter(BotSeatDB.world_id == source.id, BotSeatDB.revoked_at.is_(None))}
    agents = []
    for house_id, user_id in seats.items():
        h, fed = state.house(house_id), feds.get(house_id)
        if h is None or fed is None:
            continue
        if user_id in bots:
            _bot, token = bot_seat_service.create_seat(db, world, host_user_id, bots[user_id].name, federation=fed)
            agents.append({"name": bots[user_id].name, "federation": fed.name, "token": token})
        else:
            fed.is_npc = False
            db.add(PlayerDB(user_id=user_id, world_id=world.id, player_type="promoter", federation_id=fed.id))
        creative_plan_service.sync_player_vision(db, fed, world.current_game_date)
        db.add(FranchiseGuidanceDB(
            world_id=world.id, federation_id=fed.id, mode="cards",
            guidance={"priorities": {k: round(v) for k, v in h.guidance["priorities"].items()}, "boldness": round(h.guidance["boldness"])},
            memory={"estate": estate(state, h)}))
    db.flush()
    return agents


def estate(state: State, h: House) -> Dict[str, Any]:
    """Who you are now, for your eyes only: the life you grew up in and the note you were left."""
    from game_service import name_pool
    dice = random.Random(f"{state.seed}:met:{h.owner.id}")
    life = {"name": h.owner.name, "gender": h.owner.gender, "born": h.owner.born, **h.owner.life}
    if life.get("events") is not None:
        life = lives.fill_in(life, state.seed, [name_pool.pick(dice.choice(("male", "female")), None, dice) for _ in range(4)])
    return {"generation": h.generation, "since": h.owner.since, "life": life, "note": h.read, "terms": h.bound,
            "regent": {k: h.regent[k] for k in ("name", "until")} if h.regent else None}
