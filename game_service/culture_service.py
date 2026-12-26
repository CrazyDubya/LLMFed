"""Locker room culture: how a promotion runs its back, and what that costs and buys.

* ``balanced`` (every promotion starts here): nothing changes.
* ``strict``: tight rules. Fewer incidents (x0.6), the roster grumbles a little
  each week (-1 morale, never pushed below 50), and shows are a touch crisper
  (+0.1 stars).
* ``family``: everyone looks out for each other. Fewer incidents (x0.8),
  happier people (+2 morale a week, up to 85), but comfort makes the shows a
  touch flatter (-0.1 stars).
* ``cutthroat``: every spot is fought for. Far more incidents (x1.6), morale
  wears down (-2 a week, never pushed below 35), and the shows are sharper
  (+0.2 stars).

Only a person picks a culture; AI promotions stay balanced. Nothing here is
random: the incident roll keeps its draws and only its odds move.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB

DEFAULT = "balanced"
CULTURES: Dict[str, Dict] = {
    "balanced": {"label": "Balanced", "incidents": 1.0, "morale": 0, "morale_limit": None, "show_lift": 0.0,
                 "blurb": "No house rules beyond the usual."},
    "strict": {"label": "Strict", "incidents": 0.6, "morale": -1, "morale_limit": 50, "show_lift": 0.1,
               "blurb": "Fewer incidents and crisper shows; the roster grumbles a little each week."},
    "family": {"label": "Family", "incidents": 0.8, "morale": 2, "morale_limit": 85, "show_lift": -0.1,
               "blurb": "Happier people and fewer incidents; shows get a touch comfortable."},
    "cutthroat": {"label": "Cutthroat", "incidents": 1.6, "morale": -2, "morale_limit": 35, "show_lift": 0.2,
                  "blurb": "Sharper shows as everyone fights for spots; far more trouble backstage and worn morale."},
}


class CultureError(ValueError):
    pass


def culture_of(fed) -> str:
    value = (getattr(fed, "locker_culture", None) or DEFAULT).lower()
    return value if value in CULTURES else DEFAULT


def effects(fed) -> Dict:
    return CULTURES[culture_of(fed)]


def incident_multiplier(fed) -> float:
    return effects(fed)["incidents"]


def show_lift(db: Session, federation_id) -> float:
    fed = db.get(GameFederationDB, federation_id) if federation_id else None
    return effects(fed)["show_lift"] if fed is not None else 0.0


def set_culture(fed: GameFederationDB, culture: str) -> None:
    culture = (culture or "").lower()
    if culture not in CULTURES:
        raise CultureError(f"Pick one of: {', '.join(CULTURES)}.")
    fed.locker_culture = culture


def weekly(db: Session, fed: GameFederationDB) -> int:
    """The week's morale drift; returns how many wrestlers it moved."""
    eff = effects(fed)
    step, limit = eff["morale"], eff["morale_limit"]
    if not step:
        return 0
    roster = (db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
              .filter(ContractDB.federation_id == fed.id, ContractDB.status == "active",
                      GameWrestlerDB.is_active.is_(True))
              .distinct().order_by(GameWrestlerDB.id).all())
    moved = 0
    for w in roster:
        morale = w.morale if w.morale is not None else 75
        if step > 0 and morale < limit:
            w.morale = min(limit, morale + step)
        elif step < 0 and morale > limit:
            w.morale = max(limit, morale + step)
        else:
            continue
        moved += 1
    return moved


def describe(fed: GameFederationDB) -> Dict:
    return {"federation_id": fed.id, "culture": culture_of(fed),
            "options": [{"key": k, **{f: v[f] for f in ("label", "blurb", "incidents", "morale", "show_lift")}}
                        for k, v in CULTURES.items()]}


def all_keys() -> List[str]:
    return list(CULTURES)
