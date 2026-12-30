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

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import divisions, lookups, promo_judge, tag_team_service, touring_title_service, weights
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    ShowDB, ShowSegmentDB, TagTeamDB, WorldDB, WrestlerStatsDB,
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
WEIGHT_CLASSES = weights.CLASSES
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


def _name_taken(db: Session, world_id: str, name: str, except_id: Optional[str] = None) -> bool:
    q = db.query(GameWrestlerDB.id).filter(
        GameWrestlerDB.world_id == world_id, func.lower(GameWrestlerDB.name) == name.lower())
    if except_id:
        q = q.filter(GameWrestlerDB.id != except_id)
    return q.first() is not None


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


def _created_this_week(db: Session, world: WorldDB, fed: GameFederationDB) -> int:
    since = (_today(world) - timedelta(days=6)).isoformat()
    rows = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.debut_date >= since,
    ).all()
    return sum(1 for w in rows if (w.personality_traits or {}).get("created_by") == fed.id
               and not (w.personality_traits or {}).get("imported"))


def imports_allowed(world: WorldDB) -> bool:
    if not world.is_multiplayer:
        return True
    return bool((world.world_config or {}).get(SHARED_IMPORTS_KEY, DEFAULT_SHARED_IMPORTS))


def rules(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    titles = db.query(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True).count()
    return {
        "stats": list(STATS),
        "stat_min": STAT_MIN, "stat_max": STAT_MAX, "stat_budget": STAT_BUDGET,
        "creates_per_week": CREATES_PER_WEEK,
        "creates_left": max(0, CREATES_PER_WEEK - _created_this_week(db, world, fed)),
        "genders": list(divisions.GENDERS), "alignments": list(ALIGNMENTS),
        "weight_classes": list(WEIGHT_CLASSES), "finisher_types": list(FINISHER_TYPES),
        "title_divisions": list(divisions.DIVISIONS), "title_weight_classes": list(TITLE_WEIGHT_CLASSES),
        "title_limits": {c: weights.limit_text(c) for c in TITLE_WEIGHT_CLASSES if weights.limit_text(c)},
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


def _new_wrestler(db: Session, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any],
                  stats: Dict[str, int], *, imported: bool) -> GameWrestlerDB:
    name = _clean("name", data.get("name"), required=True)
    if _name_taken(db, world.id, name):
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
        weight_class=weight_class, weight_kg=weights.TYPICAL[weight_class],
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
    db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wrestler.id, **stats, backstage_politics=40, loyalty=60,
                           work_ethic=65, injury_prone=30))
    db.add(ContractDB(world_id=world.id, wrestler_id=wrestler.id, federation_id=fed.id,
                      salary_weekly=STARTER_SALARY, start_date=today.isoformat(),
                      end_date=(today + timedelta(days=STARTER_DAYS)).isoformat(), is_exclusive=True))
    db.flush()
    return wrestler


def create_wrestler(db: Session, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any]) -> GameWrestlerDB:
    if _created_this_week(db, world, fed) >= CREATES_PER_WEEK:
        raise ValueError(f"You can create {CREATES_PER_WEEK} wrestlers a game week; try again next week")
    stats = check_stats(data.get("stats") or {})
    return _new_wrestler(db, world, fed, data, stats, imported=False)


def _on_roster(db: Session, world: WorldDB, fed: GameFederationDB, wrestler_id: str) -> bool:
    return db.query(ContractDB.id).filter_by(world_id=world.id, federation_id=fed.id,
                                             wrestler_id=wrestler_id, status="active").first() is not None


def edit_wrestler(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB,
                  data: Dict[str, Any]) -> GameWrestlerDB:
    if wrestler.world_id != world.id or not _on_roster(db, world, fed, wrestler.id):
        raise ValueError("You can only edit wrestlers on your own roster")
    if not wrestler.is_npc:
        raise ValueError("That wrestler belongs to a player; they edit their own details")
    changes = {k: data[k] for k in EDITABLE if k in data}
    if not changes:
        raise ValueError("Nothing to change")
    if "name" in changes:
        name = _clean("name", changes["name"], required=True)
        if _name_taken(db, world.id, name, except_id=wrestler.id):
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
    db.flush()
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


def _title_name_taken(db: Session, fed: GameFederationDB, name: str, except_id: Optional[str] = None) -> bool:
    q = db.query(ChampionshipDB.id).filter(
        ChampionshipDB.federation_id == fed.id, ChampionshipDB.is_active.is_(True),
        func.lower(ChampionshipDB.name) == name.lower())
    if except_id:
        q = q.filter(ChampionshipDB.id != except_id)
    return q.first() is not None


def create_title(db: Session, world: WorldDB, fed: GameFederationDB, data: Dict[str, Any]) -> ChampionshipDB:
    if db.query(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True).count() >= MAX_TITLES:
        raise ValueError(f"A promotion can have at most {MAX_TITLES} titles")
    fields = _title_fields(data, partial=False)
    if _title_name_taken(db, fed, fields["name"]):
        raise ValueError(f"You already have a title called {fields['name']}")
    title = ChampionshipDB(world_id=world.id, federation_id=fed.id, prestige=TITLE_START_PRESTIGE,
                           is_tag_team=bool(data.get("is_tag_team")), is_active=True, **fields)
    db.add(title)
    db.flush()
    return title


def _own_title(world: WorldDB, fed: GameFederationDB, title: Optional[ChampionshipDB]) -> ChampionshipDB:
    if title is None or title.world_id != world.id or title.federation_id != fed.id or not title.is_active:
        raise ValueError("That title isn't one of yours")
    return title


def edit_title(db: Session, world: WorldDB, fed: GameFederationDB, title: ChampionshipDB,
               data: Dict[str, Any]) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    touring_title_service.check_free(db, title, "change")
    fields = _title_fields(data, partial=True)
    if not fields:
        raise ValueError("Nothing to change")
    if "name" in fields and _title_name_taken(db, fed, fields["name"], except_id=title.id):
        raise ValueError(f"You already have a title called {fields['name']}")
    if {"division", "weight_class"} & set(fields) and title.current_holder_id:
        probe = ChampionshipDB(division=fields.get("division", title.division),
                               weight_class=fields.get("weight_class", title.weight_class))
        for hid in title.holder_ids:
            holder = db.get(GameWrestlerDB, hid)
            if holder is not None and not divisions.fits_title(holder, probe):
                raise ValueError(f"{holder.name} holds it and doesn't fit the title you're making it; vacate it first")
    for k, v in fields.items():
        setattr(title, k, v)
    db.flush()
    return title


def _booked_unrun(db: Session, title: ChampionshipDB) -> bool:
    return db.query(MatchDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id,
    ).filter(MatchDB.championship_id == title.id, MatchDB.is_completed.is_(False),
             ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False)).first() is not None


def _close_open_reigns(db: Session, title: ChampionshipDB, game_date: str, how_lost: str) -> None:
    open_reigns = db.query(ChampionshipHistoryDB).filter(
        ChampionshipHistoryDB.championship_id == title.id,
        ChampionshipHistoryDB.reign_end.is_(None),
    ).all()
    for reign in open_reigns:
        reign.defenses = title.defenses or 0
        reign.reign_end = game_date
        reign.how_lost = how_lost


def _holder_label(db: Session, title: ChampionshipDB) -> tuple[Optional[str], List[str]]:
    ids = list(title.holder_ids)
    names = [w.name for wid in ids if (w := db.get(GameWrestlerDB, wid)) is not None]
    team = db.get(TagTeamDB, title.current_holder_team_id) if title.current_holder_team_id else None
    if not names:
        return None, []
    if team and len(names) == 2:
        return f"{team.name} ({names[0]} & {names[1]})", ids
    return " & ".join(names), ids


def vacate_title(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    title: Optional[ChampionshipDB],
    log_event=None,
    *,
    reason: str = "vacated",
) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    touring_title_service.check_free(db, title, "vacate")
    if _booked_unrun(db, title):
        raise ValueError("That title is on an upcoming card; take the match off first")
    if not title.current_holder_id:
        raise ValueError("That title is already vacant")
    game_date = str(world.current_game_date)[:10]
    label, holder_ids = _holder_label(db, title)
    _close_open_reigns(db, title, game_date, reason)
    title.current_holder_id = None
    title.current_holder2_id = None
    title.current_holder_team_id = None
    title.current_reign_start = None
    title.defenses = 0
    db.flush()
    if log_event is not None:
        desc = f"{fed.name} vacated the {title.name}" + (f" (previously held by {label})" if label else "")
        log_event("title_vacated", desc, [fed.id, title.id] + holder_ids, 6)
    return title


def _require_eligible_holder(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    title: ChampionshipDB,
    wrestler_id: str,
) -> GameWrestlerDB:
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None or wrestler.world_id != world.id or not wrestler.is_active:
        raise ValueError("Wrestler not found or inactive")
    if not _on_roster(db, world, fed, wrestler.id):
        raise ValueError(f"{wrestler.name} is not under active contract with your promotion")
    if not divisions.fits_title(wrestler, title):
        raise ValueError(f"{wrestler.name} does not fit the {title.name}'s division")
    return wrestler


def award_title(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    title: Optional[ChampionshipDB],
    *,
    wrestler_id: Optional[str] = None,
    wrestler2_id: Optional[str] = None,
    tag_team_id: Optional[str] = None,
    log_event=None,
) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    touring_title_service.check_free(db, title, "award")
    if _booked_unrun(db, title):
        raise ValueError("That title is on an upcoming card; take the match off first")

    game_date = str(world.current_game_date)[:10]
    chosen_team: Optional[TagTeamDB] = None
    if title.is_tag_team:
        if tag_team_id:
            team = db.get(TagTeamDB, tag_team_id)
            if team is None or team.world_id != world.id or not team.is_active:
                raise ValueError("Selected tag team is not active")
            w1 = _require_eligible_holder(db, world, fed, title, team.wrestler1_id)
            w2 = _require_eligible_holder(db, world, fed, title, team.wrestler2_id)
            chosen_team = team
        else:
            if not wrestler_id or not wrestler2_id:
                raise ValueError("A tag title requires either an active tag team or two wrestlers")
            if wrestler_id == wrestler2_id:
                raise ValueError("A tag title cannot be awarded to the same wrestler in both slots")
            w1 = _require_eligible_holder(db, world, fed, title, wrestler_id)
            w2 = _require_eligible_holder(db, world, fed, title, wrestler2_id)
            chosen_team = tag_team_service.find_active_team_for_pair(db, world.id, w1.id, w2.id)
        holder1_id, holder2_id = w1.id, w2.id
        team_id = chosen_team.id if chosen_team else None
        winner_label = f"{chosen_team.name} ({w1.name} & {w2.name})" if chosen_team else f"{w1.name} & {w2.name}"
        involved = [fed.id, title.id, w1.id, w2.id]
    else:
        if tag_team_id or wrestler2_id:
            raise ValueError("Singles titles can only be awarded to one wrestler")
        if not wrestler_id:
            raise ValueError("Pick a wrestler to award the title to")
        w1 = _require_eligible_holder(db, world, fed, title, wrestler_id)
        holder1_id, holder2_id, team_id = w1.id, None, None
        winner_label = w1.name
        involved = [fed.id, title.id, w1.id]

    if title.current_holder_id:
        _close_open_reigns(db, title, game_date, "vacated")

    db.add(ChampionshipHistoryDB(
        championship_id=title.id,
        wrestler_id=holder1_id,
        wrestler2_id=holder2_id,
        tag_team_id=team_id,
        reign_start=game_date,
        defenses=0,
        how_won="awarded",
    ))
    title.current_holder_id = holder1_id
    title.current_holder2_id = holder2_id
    title.current_holder_team_id = team_id
    title.current_reign_start = game_date
    title.defenses = 0
    db.flush()
    if log_event is not None:
        log_event("title_awarded", f"{fed.name} awarded the {title.name} to {winner_label}", involved, 7)
    return title


def retire_title(db: Session, world: WorldDB, fed: GameFederationDB, title: ChampionshipDB,
                 log_event) -> ChampionshipDB:
    title = _own_title(world, fed, title)
    touring_title_service.check_free(db, title, "retire")
    if _booked_unrun(db, title):
        raise ValueError("That title is on an upcoming card; take the match off first")
    label, holder_ids = _holder_label(db, title)
    from game_service import title_retirement_service
    title_retirement_service.close_out(db, title, str(world.current_game_date or "")[:10])
    title.is_active = False
    title.current_holder_id = None
    title.current_holder2_id = None
    title.current_holder_team_id = None
    title.current_reign_start = None
    title.defenses = 0
    db.flush()
    log_event("title_retired", f"{fed.name} retired the {title.name}" + (
        f"; {label} was the last champion" if label else ""), [fed.id] + holder_ids, 5)
    return title


# -- Export and import -------------------------------------------------------

def _roster(db: Session, world: WorldDB, fed: GameFederationDB) -> List[GameWrestlerDB]:
    return db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.world_id == world.id, ContractDB.federation_id == fed.id, ContractDB.status == "active",
    ).order_by(GameWrestlerDB.name, GameWrestlerDB.id).all()


def export(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    wrestlers = []
    for w in _roster(db, world, fed):
        stats = lookups.one(db, WrestlerStatsDB, wrestler_id=w.id)
        wrestlers.append({
            "name": w.name, "gender": divisions.gender_of(w), "alignment": w.alignment,
            "weight_class": w.weight_class, "age": w.age, "hometown": w.hometown, "gimmick": w.gimmick,
            "catchphrase": w.catchphrase, "entrance_music": w.entrance_music,
            "finisher_name": w.finisher_name, "finisher_type": w.finisher_type,
            "stats": {k: getattr(stats, k, 50) for k in STATS} if stats else {},
        })
    titles = [{"name": t.name, "division": t.division or divisions.OPEN, "weight_class": t.weight_class,
               "is_tag_team": bool(t.is_tag_team)}
              for t in db.query(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True)
              .order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name)]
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


def import_roster(db: Session, world: WorldDB, fed: GameFederationDB, payload: Dict[str, Any]) -> Dict[str, Any]:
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
            with db.begin_nested():
                w = _new_wrestler(db, world, fed, row, stats, imported=True)
            added.append(w.name)
        except ValueError as e:
            skipped.append({"name": str(row.get("name") or "?")[:60], "reason": str(e)})
    titles_added, titles_skipped = [], []
    for row in titles:
        try:
            with db.begin_nested():
                t = create_title(db, world, fed, row)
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


def serialize_wrestler(db: Session, w: GameWrestlerDB) -> Dict[str, Any]:
    stats = lookups.one(db, WrestlerStatsDB, wrestler_id=w.id)
    return {
        "id": w.id, "name": w.name, "gender": divisions.gender_of(w), "alignment": w.alignment,
        "weight_class": w.weight_class, "age": w.age, "hometown": w.hometown, "gimmick": w.gimmick,
        "catchphrase": w.catchphrase, "entrance_music": w.entrance_music, "finisher_name": w.finisher_name,
        "finisher_type": w.finisher_type, "is_player": not w.is_npc,
        "created_here": (w.personality_traits or {}).get("created_by") is not None,
        "stats": {k: getattr(stats, k, None) for k in STATS} if stats else {},
    }


def serialize_title(db: Session, t: ChampionshipDB) -> Dict[str, Any]:
    holder = db.get(GameWrestlerDB, t.current_holder_id) if t.current_holder_id else None
    holder2 = db.get(GameWrestlerDB, t.current_holder2_id) if t.current_holder2_id else None
    team = db.get(TagTeamDB, t.current_holder_team_id) if t.current_holder_team_id else None
    return {
        "id": t.id, "name": t.name, "division": t.division, "weight_class": t.weight_class,
        "is_tag_team": bool(t.is_tag_team), "prestige": t.prestige,
        "current_holder_id": t.current_holder_id,
        "current_holder2_id": t.current_holder2_id,
        "current_holder_team_id": t.current_holder_team_id,
        "holder_name": holder.name if holder else None,
        "holder2_name": holder2.name if holder2 else None,
        "holder_team_name": team.name if team else None,
    }


def workshop(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    titles = db.query(ChampionshipDB).filter_by(world_id=world.id, federation_id=fed.id, is_active=True) \
        .order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name).all()
    return {"rules": rules(db, world, fed),
            "wrestlers": [serialize_wrestler(db, w) for w in _roster(db, world, fed)],
            "titles": [serialize_title(db, t) for t in titles]}

