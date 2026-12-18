"""Create and edit wrestlers and titles, and move a roster between worlds as JSON.

* Create a wrestler: the promoter sets the name, look and story, and spends a
  stat budget across twelve ring and character stats. They join the roster on
  a one-year starter deal. A promotion can create a few each game week.
* Edit a wrestler on your roster: name, gimmick, catchphrase, hometown,
  entrance music and finisher. Another player's own wrestler is theirs to edit.
* Create, rename and retire titles, and set a title's division and weight class.
* Export the roster and titles as JSON, and import such a file into another
  world. Imported wrestlers start fresh (popularity, contracts, records) and
  any stats above the budget are scaled down to it, so an import can't bring
  in a stacked roster. Imports are off in shared worlds by default.

Free text here ends up in AI prompts, so lines that talk to the AI are refused
(the same check as the promo judge's).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from game_service import divisions, promo_judge
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, ShowDB,
    ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

FORMAT = "llmfed-roster"
VERSION = 1

STATS = ("power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
         "charisma", "mic_skill", "psychology", "selling")
STAT_MIN = 20
STAT_MAX = 90
STAT_BUDGET = 600            # about what an average generated wrestler has across these twelve
CREATES_PER_WEEK = 3
START_POPULARITY = 35
STARTER_SALARY = 1500.0
STARTER_DAYS = 365
MAX_TITLES = 10
TITLE_START_PRESTIGE = 40
IMPORT_MAX_WRESTLERS = 40
IMPORT_MAX_TITLES = MAX_TITLES
SHARED_IMPORTS_KEY = "allow_roster_imports"
DEFAULT_SHARED_IMPORTS = False

ALIGNMENTS = ("face", "heel", "tweener")
FINISHER_TYPES = ("power", "submission", "aerial")
WEIGHT_CLASSES = ("lightweight", "cruiserweight", "middleweight", "heavyweight", "super_heavyweight")
TITLE_WEIGHT_CLASSES = WEIGHT_CLASSES + ("open",)

TEXT_LIMITS = {
    "name": 60, "hometown": 80, "gimmick": 400, "catchphrase": 160,
    "entrance_music": 120, "finisher_name": 60,
}
EDITABLE = ("name", "gimmick", "catchphrase", "hometown", "entrance_music", "finisher_name", "finisher_type")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# -- Checks ------------------------------------------------------------------

def _clean(field: str, value: Any, *, required: bool = False) -> Optional[str]:
    if value is None:
        if required:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is required")
        return None
    text = _CONTROL.sub("", str(value)).strip()
    text = re.sub(r"\s+", " ", text) if field != "gimmick" else text
    if not text:
        if required:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is required")
        return None
    limit = TEXT_LIMITS.get(field, 200)
    if len(text) > limit:
        raise ValueError(f"{field.replace('_', ' ').capitalize()} can be at most {limit} characters")
    if promo_judge.talks_to_judge(text):
        raise ValueError(f"The {field.replace('_', ' ')} reads like instructions to the AI")
    return text


async def _name_taken(db: AsyncSession, world_id: str, name: str, except_id: Optional[str] = None) -> bool:
    stmt = select(GameWrestlerDB.id).where(
        GameWrestlerDB.world_id == world_id, func.lower(GameWrestlerDB.name) == name.lower())
    if except_id:
        stmt = stmt.where(GameWrestlerDB.id != except_id)
    return (await db.execute(stmt)).first() is not None


def check_stats(stats: Dict[str, Any]) -> Dict[str, int]:
    """Every stat between STAT_MIN and STAT_MAX, and no more than STAT_BUDGET in all."""
    out = {}
    for key in STATS:
        raw = stats.get(key, STAT_MIN) if stats else STAT_MIN
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number")
        if value < STAT_MIN or value > STAT_MAX:
            raise ValueError(f"{key} must be between {STAT_MIN} and {STAT_MAX}")
        out[key] = value
    total = sum(out.values())
    if total > STAT_BUDGET:
        raise ValueError(f"Those stats add up to {total}; the budget is {STAT_BUDGET}")
    return out


def fit_stats(stats: Dict[str, Any]) -> Dict[str, int]:
    """An imported wrestler's stats, clamped and scaled down so they fit the budget."""
    vals = {key: max(STAT_MIN, min(STAT_MAX, _num(stats, key))) for key in STATS}
    total = sum(vals.values())
    if total <= STAT_BUDGET:
        return vals
    floor = STAT_MIN * len(STATS)
    scale = (STAT_BUDGET - floor) / (total - floor)
    vals = {k: STAT_MIN + int((v - STAT_MIN) * scale) for k, v in vals.items()}
    return vals


def _today(world: WorldDB) -> date:
    return date.fromisoformat(str(world.current_game_date)[:10])


async def _created_this_week(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> int:
    since = (_today(world) - timedelta(days=6)).isoformat()
    rows = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id, GameWrestlerDB.debut_date >= since))).all())
    return sum(1 for w in rows if (w.personality_traits or {}).get("created_by") == fed.id
               and not (w.personality_traits or {}).get("imported"))


def imports_allowed(world: WorldDB) -> bool:
    if not world.is_multiplayer:
        return True
    return bool((world.world_config or {}).get(SHARED_IMPORTS_KEY, DEFAULT_SHARED_IMPORTS))


async def rules(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    titles = (await db.scalar(select(func.count()).select_from(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True)) or 0)
    return {
        "stats": list(STATS),
        "stat_min": STAT_MIN, "stat_max": STAT_MAX, "stat_budget": STAT_BUDGET,
        "creates_per_week": CREATES_PER_WEEK,
        "creates_left": max(0, CREATES_PER_WEEK - await _created_this_week(db, world, fed)),
        "genders": list(divisions.GENDERS), "alignments": list(ALIGNMENTS),
        "weight_classes": list(WEIGHT_CLASSES), "finisher_types": list(FINISHER_TYPES),
        "title_divisions": list(divisions.DIVISIONS), "title_weight_classes": list(TITLE_WEIGHT_CLASSES),
        "max_titles": MAX_TITLES, "titles": titles,
        "imports_allowed": imports_allowed(world),
        "text_limits": TEXT_LIMITS,
    }


# -- Wrestlers ---------------------------------------------------------------

def _archetype(alignment: str, stats: Dict[str, int]) -> str:
    """The style the stats lean to, picked without touching the shared random stream."""
    scores = {
        "power": stats["power"] + stats["toughness"],
        "aerial": stats["aerial"] + stats["speed"],
        "technical": stats["technical"] + stats["submission"],
        "brawling": stats["brawling"] + stats["toughness"],
        "charisma": stats["charisma"] + stats["mic_skill"],
    }
    dominant = max(sorted(scores), key=lambda k: scores[k])
    table = {
        "power": {"heel": "monster_heel", "face": "patriot"},
        "aerial": {"heel": "daredevil", "face": "underdog_face"},
        "technical": {"heel": "cocky_technician", "face": "legacy"},
        "brawling": {"heel": "monster_heel", "face": "underdog_face"},
        "charisma": {"heel": "cult_leader", "face": "comedy_act"},
    }
    return table[dominant].get(alignment, "anti_hero")


def _experience(raw: Any, age: int) -> int:
    try:
        years = int(raw or 0)
    except (TypeError, ValueError):
        years = 0
    return max(0, min(age - 18, years))


async def _new_wrestler(db: AsyncSession, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any],
                  stats: Dict[str, int], *, imported: bool) -> GameWrestlerDB:
    name = _clean("name", data.get("name"), required=True)
    if await _name_taken(db, world.id, name):
        raise ValueError(f"There's already a wrestler called {name} in this world")
    gender = data.get("gender") or divisions.MALE
    if gender not in divisions.GENDERS:
        raise ValueError("Unknown gender")
    alignment = data.get("alignment") or "face"
    if alignment not in ALIGNMENTS:
        raise ValueError("Alignment must be face, heel or tweener")
    weight_class = data.get("weight_class") or "heavyweight"
    if weight_class not in WEIGHT_CLASSES:
        raise ValueError("Unknown weight class")
    finisher_type = data.get("finisher_type") or "power"
    if finisher_type not in FINISHER_TYPES:
        raise ValueError("Finisher type must be power, submission or aerial")
    try:
        age = int(data.get("age") or 24)
    except (TypeError, ValueError):
        raise ValueError("Age must be a number")
    if age < 18 or age > 50:
        raise ValueError("Age must be between 18 and 50")
    today = _today(world)
    archetype = _archetype(alignment, stats)
    wrestler = GameWrestlerDB(
        world_id=world.id, name=name, gender=gender, is_npc=True,
        gimmick=_clean("gimmick", data.get("gimmick")) or "A newcomer with something to prove.",
        alignment=alignment, popularity=START_POPULARITY, condition=100, morale=75,
        age=age, experience_years=_experience(data.get("experience_years"), age),
        weight_class=weight_class,
        hometown=_clean("hometown", data.get("hometown")),
        catchphrase=_clean("catchphrase", data.get("catchphrase")),
        entrance_music=_clean("entrance_music", data.get("entrance_music")),
        finisher_name=_clean("finisher_name", data.get("finisher_name")) or "The Statement",
        finisher_type=finisher_type,
        signature_moves=[],
        personality_traits={"archetype": archetype, "created_by": fed.id, **({"imported": True} if imported else {})},
        career_goals=[],
        birth_date=f"{today.year - age}-{today.month:02d}-{min(today.day, 28):02d}",
        peak_age=29, debut_date=today.isoformat(), is_active=True,
    )
    from game_service.wrestler_lifecycle_service import update_career_phase
    update_career_phase(wrestler)
    db.add(wrestler)
    await db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wrestler.id, **stats, backstage_politics=40, loyalty=60,
                           work_ethic=65, injury_prone=30))
    db.add(ContractDB(world_id=world.id, wrestler_id=wrestler.id, federation_id=fed.id,
                      salary_weekly=STARTER_SALARY, start_date=today.isoformat(),
                      end_date=(today + timedelta(days=STARTER_DAYS)).isoformat(), is_exclusive=True))
    await db.flush()
    return wrestler


async def create_wrestler(db: AsyncSession, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any]) -> GameWrestlerDB:
    if await _created_this_week(db, world, fed) >= CREATES_PER_WEEK:
        raise ValueError(f"You can create {CREATES_PER_WEEK} wrestlers a game week; try again next week")
    stats = check_stats(data.get("stats") or {})
    return await _new_wrestler(db, world, fed, data, stats, imported=False)


async def _on_roster(db: AsyncSession, world: WorldDB, fed: GameFederationDB, wrestler_id: str) -> bool:
    return (await db.execute(select(ContractDB.id).filter_by(world_id=world.id, federation_id=fed.id, wrestler_id=wrestler_id, status="active"))).first() is not None


async def edit_wrestler(db: AsyncSession, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB,
                  data: Dict[str, Any]) -> GameWrestlerDB:
    if wrestler.world_id != world.id or not await _on_roster(db, world, fed, wrestler.id):
        raise ValueError("You can only edit wrestlers on your own roster")
    if not wrestler.is_npc:
        raise ValueError("That wrestler belongs to a player; they edit their own details")
    changes = {k: data[k] for k in EDITABLE if k in data}
    if not changes:
        raise ValueError("Nothing to change")
    if "name" in changes:
        name = _clean("name", changes["name"], required=True)
        if await _name_taken(db, world.id, name, except_id=wrestler.id):
            raise ValueError(f"There's already a wrestler called {name} in this world")
        wrestler.name = name
    if "finisher_type" in changes:
        if changes["finisher_type"] not in FINISHER_TYPES:
            raise ValueError("Finisher type must be power, submission or aerial")
        wrestler.finisher_type = changes["finisher_type"]
    for field in ("gimmick", "catchphrase", "hometown", "entrance_music", "finisher_name"):
        if field in changes:
            value = _clean(field, changes[field])
            if field in ("gimmick", "finisher_name") and value is None:
                raise ValueError(f"The {field.replace('_', ' ')} can't be empty")
            setattr(wrestler, field, value)
    await db.flush()
    return wrestler


# -- Titles ------------------------------------------------------------------

def _title_fields(data: Dict[str, Any], *, partial: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if "name" in data or not partial:
        name = _clean("name", data.get("name"), required=True)
        out["name"] = name
    if "division" in data or not partial:
        division = data.get("division") or divisions.OPEN
        if division not in divisions.DIVISIONS:
            raise ValueError("Division must be men, women or open")
        out["division"] = division
    if "weight_class" in data or not partial:
        weight = data.get("weight_class") or None
        if weight is not None and weight not in TITLE_WEIGHT_CLASSES:
            raise ValueError("Unknown weight class")
        out["weight_class"] = weight
    return out


async def _title_name_taken(db: AsyncSession, fed: GameFederationDB, name: str, except_id: Optional[str] = None) -> bool:
    stmt = select(ChampionshipDB.id).where(
        ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
        func.lower(ChampionshipDB.name) == name.lower())
    if except_id:
        stmt = stmt.where(ChampionshipDB.id != except_id)
    return (await db.execute(stmt)).first() is not None


async def create_title(db: AsyncSession, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any]) -> ChampionshipDB:
    if (await db.scalar(select(func.count()).select_from(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True)) or 0) >= MAX_TITLES:
        raise ValueError(f"A promotion can have at most {MAX_TITLES} titles")
    fields = _title_fields(data, partial=False)
    if await _title_name_taken(db, fed, fields["name"]):
        raise ValueError(f"You already have a title called {fields['name']}")
    title = ChampionshipDB(world_id=world.id, federation_id=fed.id, prestige=TITLE_START_PRESTIGE,
                           is_tag_team=bool(data.get("is_tag_team")), is_active=True, **fields)
    db.add(title)
    await db.flush()
    return title


def _own_title(world: WorldDB, fed: GameFederationDB, title: Optional[ChampionshipDB]) -> ChampionshipDB:
    if title is None or title.world_id != world.id or title.federation_id != fed.id or not title.is_active:
        raise ValueError("That title isn't one of yours")
    return title


async def edit_title(db: AsyncSession, world: WorldDB, fed: GameFederationDB, title: ChampionshipDB,
               data: Dict[str, Any]) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    fields = _title_fields(data, partial=True)
    if not fields:
        raise ValueError("Nothing to change")
    if "name" in fields and await _title_name_taken(db, fed, fields["name"], except_id=title.id):
        raise ValueError(f"You already have a title called {fields['name']}")
    if "division" in fields and title.current_holder_id:
        holder = await db.get(GameWrestlerDB, title.current_holder_id)
        probe = ChampionshipDB(division=fields["division"])
        if holder is not None and not title.is_tag_team and not divisions.fits_title(holder, probe):
            raise ValueError(f"{holder.name} holds it and doesn't fit that division; vacate it first")
    for k, v in fields.items():
        setattr(title, k, v)
    await db.flush()
    return title


async def _booked_unrun(db: AsyncSession, title: ChampionshipDB) -> bool:
    return (await db.execute(select(MatchDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(MatchDB.championship_id == title.id, MatchDB.is_completed.is_(False), ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False)))).first() is not None


async def retire_title(db: AsyncSession, world: WorldDB, fed: GameFederationDB, title: ChampionshipDB,
                 log_event) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    if await _booked_unrun(db, title):
        raise ValueError("That title is on an upcoming card; take the match off first")
    holder = await db.get(GameWrestlerDB, title.current_holder_id) if title.current_holder_id else None
    title.is_active = False
    title.current_holder_id = None
    title.current_reign_start = None
    await db.flush()
    log_event("title_retired", f"{fed.name} retired the {title.name}" + (
        f"; {holder.name} was the last champion" if holder else ""), [fed.id] + ([holder.id] if holder else []), 5)
    return title


# -- Export and import -------------------------------------------------------

async def _roster(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> List[GameWrestlerDB]:
    return list((await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.world_id == world.id, ContractDB.federation_id == fed.id, ContractDB.status == "active").order_by(GameWrestlerDB.name, GameWrestlerDB.id))).all())


async def export(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    wrestlers = []
    for w in await _roster(db, world, fed):
        stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=w.id))).first()
        wrestlers.append({
            "name": w.name, "gender": divisions.gender_of(w), "alignment": w.alignment,
            "weight_class": w.weight_class, "age": w.age, "hometown": w.hometown, "gimmick": w.gimmick,
            "catchphrase": w.catchphrase, "entrance_music": w.entrance_music,
            "finisher_name": w.finisher_name, "finisher_type": w.finisher_type,
            "stats": {k: getattr(stats, k, 50) for k in STATS} if stats else {},
        })
    titles = [{"name": t.name, "division": t.division or divisions.OPEN, "weight_class": t.weight_class,
               "is_tag_team": bool(t.is_tag_team)}
              for t in await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name))]
    return {"format": FORMAT, "version": VERSION, "promotion": fed.name, "exported_on": str(world.current_game_date),
            "wrestlers": wrestlers, "titles": titles}


def _as_list(value: Any, what: str, limit: int) -> List[Dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise ValueError(f"{what} must be a list of objects")
    if len(value) > limit:
        raise ValueError(f"An import can hold at most {limit} {what}")
    return value


async def import_roster(db: AsyncSession, world: WorldDB, fed: GameFederationDB, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Add a file's wrestlers and titles to this promotion. Clashing names are skipped, not renamed."""
    if not imports_allowed(world):
        raise ValueError("Roster imports are off in shared worlds")
    if not isinstance(payload, dict) or payload.get("format") != FORMAT:
        raise ValueError("That isn't an LLMFed roster file")
    if payload.get("version") != VERSION:
        raise ValueError(f"This roster file is version {payload.get('version')}; only version {VERSION} can be read")
    wrestlers = _as_list(payload.get("wrestlers"), "wrestlers", IMPORT_MAX_WRESTLERS)
    titles = _as_list(payload.get("titles"), "titles", IMPORT_MAX_TITLES)
    added, skipped, scaled = [], [], 0
    for row in wrestlers:
        stats = fit_stats(row.get("stats") or {})
        if sum(stats.values()) < sum(max(STAT_MIN, min(STAT_MAX, _num(row.get("stats"), k))) for k in STATS):
            scaled += 1
        try:
            async with db.begin_nested():
                w = await _new_wrestler(db, world, fed, row, stats, imported=True)
            added.append(w.name)
        except ValueError as e:
            skipped.append({"name": str(row.get("name") or "?")[:60], "reason": str(e)})
    titles_added, titles_skipped = [], []
    for row in titles:
        try:
            async with db.begin_nested():
                t = await create_title(db, world, fed, row)
            titles_added.append(t.name)
        except ValueError as e:
            titles_skipped.append({"name": str(row.get("name") or "?")[:60], "reason": str(e)})
    return {"added": added, "skipped": skipped, "scaled_down": scaled,
            "titles_added": titles_added, "titles_skipped": titles_skipped}


def _num(stats: Optional[Dict[str, Any]], key: str) -> int:
    try:
        return int(round(float((stats or {}).get(key, 50))))
    except (TypeError, ValueError):
        return 50


async def serialize_wrestler(db: AsyncSession, w: GameWrestlerDB) -> Dict[str, Any]:
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=w.id))).first()
    return {
        "id": w.id, "name": w.name, "gender": divisions.gender_of(w), "alignment": w.alignment,
        "weight_class": w.weight_class, "age": w.age, "hometown": w.hometown, "gimmick": w.gimmick,
        "catchphrase": w.catchphrase, "entrance_music": w.entrance_music, "finisher_name": w.finisher_name,
        "finisher_type": w.finisher_type, "is_player": not w.is_npc,
        "created_here": (w.personality_traits or {}).get("created_by") is not None,
        "stats": {k: getattr(stats, k, None) for k in STATS} if stats else {},
    }


async def serialize_title(db: AsyncSession, t: ChampionshipDB) -> Dict[str, Any]:
    holder = await db.get(GameWrestlerDB, t.current_holder_id) if t.current_holder_id else None
    return {"id": t.id, "name": t.name, "division": t.division, "weight_class": t.weight_class,
            "is_tag_team": bool(t.is_tag_team), "prestige": t.prestige,
            "holder_name": holder.name if holder else None}


async def workshop(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    titles = list((await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name))).all())
    return {"rules": await rules(db, world, fed),
            "wrestlers": [await serialize_wrestler(db, w) for w in await _roster(db, world, fed)],
            "titles": [await serialize_title(db, t) for t in titles]}

