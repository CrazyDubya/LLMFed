"""Federation tag team CRUD and lookup helpers.

Promoters can form, rename/edit, and disband TagTeamDB partnerships for
contracted wrestlers on their roster. Agency and auto-booking services also use
the lookup helpers here to check whether a wrestler has an active tag partner.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, overload

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from game_service import promo_judge
from models.game_models import (
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    TagTeamDB,
    WorldDB,
)

NAME_MAX = 100
FINISHER_MAX = 100
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@overload
def _clean_text(field: str, value: Any, *, required: Literal[True], limit: int = NAME_MAX) -> str: ...


@overload
def _clean_text(field: str, value: Any, *, required: Literal[False] = ..., limit: int = NAME_MAX) -> Optional[str]: ...


def _clean_text(field: str, value: Any, *, required: bool = False, limit: int = NAME_MAX) -> Optional[str]:
    if value is None:
        if required:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is required")
        return None
    text = re.sub(r"\s+", " ", _CONTROL.sub("", str(value))).strip()
    if not text:
        if required:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} is required")
        return None
    if len(text) > limit:
        raise ValueError(f"{field.replace('_', ' ').capitalize()} can be at most {limit} characters")
    if promo_judge.talks_to_judge(text):
        raise ValueError(f"The {field.replace('_', ' ')} reads like instructions to the AI")
    return text


def _roster_ids(db: Session, world_id: str, federation_id: str) -> set[str]:
    rows = db.query(ContractDB.wrestler_id).filter_by(
        world_id=world_id, federation_id=federation_id, status="active",
    ).all()
    return {row[0] for row in rows}


def _name_taken(db: Session, world_id: str, name: str, except_id: Optional[str] = None) -> bool:
    q = db.query(TagTeamDB.id).filter(
        TagTeamDB.world_id == world_id,
        TagTeamDB.is_active.is_(True),
        func.lower(TagTeamDB.name) == name.lower(),
    )
    if except_id:
        q = q.filter(TagTeamDB.id != except_id)
    return q.first() is not None


def find_active_team_for_pair(db: Session, world_id: str, w1_id: str, w2_id: str) -> Optional[TagTeamDB]:
    """Return the active TagTeamDB containing exactly {w1_id, w2_id}, if any."""
    if not w1_id or not w2_id or w1_id == w2_id:
        return None
    return db.query(TagTeamDB).filter(
        TagTeamDB.world_id == world_id,
        TagTeamDB.is_active.is_(True),
        or_(
            (TagTeamDB.wrestler1_id == w1_id) & (TagTeamDB.wrestler2_id == w2_id),
            (TagTeamDB.wrestler1_id == w2_id) & (TagTeamDB.wrestler2_id == w1_id),
        ),
    ).first()


def active_team_for(
    db: Session,
    world_id: str,
    wrestler_id: str,
    federation_id: Optional[str] = None,
) -> Optional[TagTeamDB]:
    """Return an active TagTeamDB that includes ``wrestler_id``.

    When ``federation_id`` is given, requires the partner to also be active and
    under an active contract with that federation.
    """
    teams = db.query(TagTeamDB).filter(
        TagTeamDB.world_id == world_id,
        TagTeamDB.is_active.is_(True),
        or_(TagTeamDB.wrestler1_id == wrestler_id, TagTeamDB.wrestler2_id == wrestler_id),
    ).order_by(TagTeamDB.team_chemistry.desc(), TagTeamDB.id).all()
    if not teams:
        return None
    roster = _roster_ids(db, world_id, federation_id) if federation_id else None
    for team in teams:
        partner_id = team.wrestler2_id if team.wrestler1_id == wrestler_id else team.wrestler1_id
        partner = db.get(GameWrestlerDB, partner_id)
        if partner is None or not partner.is_active:
            continue
        if roster is not None and partner_id not in roster:
            continue
        return team
    return None


def partner_of(team: TagTeamDB, wrestler_id: str) -> Optional[str]:
    if team.wrestler1_id == wrestler_id:
        return team.wrestler2_id
    if team.wrestler2_id == wrestler_id:
        return team.wrestler1_id
    return None


def serialize_tag_team(db: Session, team: TagTeamDB, names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if names is None:
        w1 = db.get(GameWrestlerDB, team.wrestler1_id)
        w2 = db.get(GameWrestlerDB, team.wrestler2_id)
        w1_name = w1.name if w1 else None
        w2_name = w2.name if w2 else None
    else:
        w1_name = names.get(team.wrestler1_id)
        w2_name = names.get(team.wrestler2_id)
    return {
        "id": team.id,
        "world_id": team.world_id,
        "name": team.name,
        "wrestler1_id": team.wrestler1_id,
        "wrestler1_name": w1_name,
        "wrestler2_id": team.wrestler2_id,
        "wrestler2_name": w2_name,
        "team_chemistry": team.team_chemistry or 0,
        "team_finisher_name": team.team_finisher_name,
        "wins": team.wins or 0,
        "losses": team.losses or 0,
        "formed_date": team.formed_date,
        "dissolved_date": team.dissolved_date,
        "is_active": bool(team.is_active),
    }


def list_tag_teams(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    *,
    include_inactive: bool = False,
    include_suggestions: bool = False,
) -> List[Dict[str, Any]]:
    """List tag teams whose members are on this federation's active roster."""
    roster = _roster_ids(db, world.id, fed.id)
    if not roster:
        return []
    q = db.query(TagTeamDB).filter(
        TagTeamDB.world_id == world.id,
        TagTeamDB.wrestler1_id.in_(roster),
        TagTeamDB.wrestler2_id.in_(roster),
    )
    if not include_inactive:
        q = q.filter(TagTeamDB.is_active.is_(True))
    teams = q.order_by(TagTeamDB.wins.desc(), TagTeamDB.team_chemistry.desc(), TagTeamDB.name).all()
    wrestler_ids = {wid for t in teams for wid in (t.wrestler1_id, t.wrestler2_id)}
    people = (
        {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(wrestler_ids)).all()}
        if wrestler_ids else {}
    )
    names = {wid: w.name for wid, w in people.items()}
    if include_suggestions:
        from game_service import team_name_service
    out = []
    for t in teams:
        row = serialize_tag_team(db, t, names)
        if include_suggestions:
            w1, w2 = people.get(t.wrestler1_id), people.get(t.wrestler2_id)
            row["team_id"] = t.id
            row["partners"] = [w1.name if w1 else "", w2.name if w2 else ""]
            row["suggestions"] = (
                team_name_service.suggest(db, world.id, w1, w2, except_team_id=t.id)
                if w1 is not None and w2 is not None else []
            )
        out.append(row)
    return out


def create_tag_team(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    *,
    name: str,
    wrestler1_id: str,
    wrestler2_id: str,
    team_finisher_name: Optional[str] = None,
    log_event=None,
) -> TagTeamDB:
    clean_name = _clean_text("name", name, required=True, limit=NAME_MAX)
    clean_finisher = _clean_text("team_finisher_name", team_finisher_name, required=False, limit=FINISHER_MAX)
    if not wrestler1_id or not wrestler2_id:
        raise ValueError("Pick two wrestlers to form a tag team")
    if wrestler1_id == wrestler2_id:
        raise ValueError("A tag team requires two different wrestlers")
    if _name_taken(db, world.id, clean_name):
        raise ValueError(f"There is already an active tag team called {clean_name}")

    roster = _roster_ids(db, world.id, fed.id)
    if wrestler1_id not in roster or wrestler2_id not in roster:
        raise ValueError("Both wrestlers must be under active contract with your promotion")
    w1 = db.get(GameWrestlerDB, wrestler1_id)
    w2 = db.get(GameWrestlerDB, wrestler2_id)
    if w1 is None or w2 is None or not w1.is_active or not w2.is_active:
        raise ValueError("Both wrestlers must be active")
    if find_active_team_for_pair(db, world.id, wrestler1_id, wrestler2_id) is not None:
        raise ValueError(f"{w1.name} and {w2.name} are already an active tag team")

    team = TagTeamDB(
        world_id=world.id,
        name=clean_name,
        wrestler1_id=wrestler1_id,
        wrestler2_id=wrestler2_id,
        team_chemistry=30,
        team_finisher_name=clean_finisher,
        wins=0,
        losses=0,
        formed_date=str(world.current_game_date)[:10],
        is_active=True,
    )
    db.add(team)
    db.flush()
    if log_event is not None:
        log_event(
            "tag_team_formed",
            f"{fed.name} formed tag team {clean_name} ({w1.name} & {w2.name})",
            [fed.id, w1.id, w2.id],
            4,
        )
    return team


def _own_team(db: Session, world: WorldDB, fed: GameFederationDB, team_id: str) -> TagTeamDB:
    team = db.get(TagTeamDB, team_id)
    if team is None or team.world_id != world.id or not team.is_active:
        raise ValueError("Tag team not found")
    roster = _roster_ids(db, world.id, fed.id)
    if team.wrestler1_id not in roster and team.wrestler2_id not in roster:
        raise ValueError("That tag team does not belong to your promotion")
    return team


def update_tag_team(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    team_id: str,
    data: Dict[str, Any],
) -> TagTeamDB:
    team = _own_team(db, world, fed, team_id)
    changed = False
    if "name" in data:
        clean_name = _clean_text("name", data["name"], required=True, limit=NAME_MAX)
        if _name_taken(db, world.id, clean_name, except_id=team.id):
            raise ValueError(f"There is already an active tag team called {clean_name}")
        team.name = clean_name
        changed = True
    if "team_finisher_name" in data:
        team.team_finisher_name = _clean_text(
            "team_finisher_name", data["team_finisher_name"], required=False, limit=FINISHER_MAX,
        )
        changed = True
    if not changed:
        raise ValueError("Nothing to change")
    db.flush()
    return team


def disband_tag_team(
    db: Session,
    world: WorldDB,
    fed: GameFederationDB,
    team_id: str,
    log_event=None,
) -> TagTeamDB:
    team = _own_team(db, world, fed, team_id)
    team.is_active = False
    team.dissolved_date = str(world.current_game_date)[:10]
    # Keep co-champions on any belt they hold, just clear the formal team link.
    for title in db.query(ChampionshipDB).filter(
        ChampionshipDB.world_id == world.id,
        ChampionshipDB.current_holder_team_id == team.id,
    ).all():
        title.current_holder_team_id = None
    db.flush()
    if log_event is not None:
        log_event(
            "tag_team_dissolved",
            f"{fed.name} disbanded tag team {team.name}",
            [fed.id, team.wrestler1_id, team.wrestler2_id],
            4,
        )
    return team
