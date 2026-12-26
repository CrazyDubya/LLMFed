"""PPV clashes: two promotions running pay-per-views on the same night split the buyers.

When rival promotions in one world both hold a PPV on the same date, fans with
one evening and one wallet pick between them. Each show keeps a share of its
buys that grows with its promotion's prestige against the others that night:

    multiplier = FLOOR + (1 - FLOOR) * own prestige / all clashing prestige

Two equal promotions keep 75% each; an 80-prestige giant against a 20-prestige
upstart keeps 90% and leaves the upstart 60%. Canceled and finished shows of
other dates never count. The card forecast warns the booker about the clash.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, ShowDB

FLOOR = 0.5
DEFAULT_PRESTIGE = 50


def rival_ppvs(db: Session, show: ShowDB) -> List[ShowDB]:
    """Other promotions' PPVs in this world on this show's date."""
    if show.show_type != "ppv" or not show.game_date:
        return []
    return (db.query(ShowDB)
            .filter(ShowDB.world_id == show.world_id, ShowDB.game_date == show.game_date,
                    ShowDB.show_type == "ppv", ShowDB.federation_id != show.federation_id,
                    ShowDB.is_canceled.is_(False), ShowDB.id != show.id)
            .order_by(ShowDB.name, ShowDB.id).all())


def _prestige(db: Session, fed_id: str) -> float:
    fed = db.get(GameFederationDB, fed_id)
    value = getattr(fed, "prestige", None) if fed is not None else None
    return float(value if value is not None else DEFAULT_PRESTIGE)


def buys_multiplier(db: Session, show: ShowDB) -> float:
    """The share of PPV buys this show keeps after rivals on the same night."""
    rivals = rival_ppvs(db, show)
    if not rivals:
        return 1.0
    own = max(1.0, _prestige(db, show.federation_id))
    feds = {r.federation_id for r in rivals}
    total = own + sum(max(1.0, _prestige(db, f)) for f in feds)
    return round(FLOOR + (1.0 - FLOOR) * own / total, 4)


def warning(db: Session, show: ShowDB) -> Dict | None:
    """A card warning naming the rival PPVs that night, or None."""
    rivals = rival_ppvs(db, show)
    if not rivals:
        return None
    names = []
    for r in rivals:
        fed = db.get(GameFederationDB, r.federation_id)
        names.append(f"{fed.name if fed else 'A rival'}'s {r.name}")
    keep = round(buys_multiplier(db, show) * 100)
    return {"kind": "ppv_clash", "rivals": names, "keep_percent": keep,
            "message": f"Same night as {', '.join(names)}: fans split, so expect about {keep}% of the usual PPV buys."}
