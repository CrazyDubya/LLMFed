"""Manager fit: which free manager suits which unmanaged wrestler.

A manager is worth most to a wrestler who can't talk. The score (0-100) adds
three parts:

- gap, up to 50: how far the manager's mic skill is above the wrestler's,
  ``min(gap, 40) * 1.25``. No gap, no points.
- alignment, up to 30: same alignment 30, either side a tweener 15, a face and
  a heel together 0 (the crowd won't buy a heel talking for a face).
- archetype, up to 20: how well the manager's style suits the wrestler's
  gimmick (``AFFINITY``), 8 when the pair has no entry.

Candidates are the promotion's active managers and its signed wrestlers with
no active manager. ``top`` is the best three pairings, no manager or wrestler
used twice, highest score first.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy.orm import Session

from game_service.world_service import get_roster
from models.game_models import ManagerClientDB, ManagerDB
from models.wrestler_models import GimmickHistoryDB, WrestlerStatsDB

TOP = 3
DEFAULT_AFFINITY = 8

# manager archetype -> wrestler archetype -> points (out of 20)
AFFINITY: Dict[str, Dict[str, int]] = {
    "scheming_manager": {"cocky_technician": 20, "monster_heel": 16, "silent_assassin": 16, "cult_leader": 12},
    "corporate_suit": {"legacy": 18, "cocky_technician": 16, "patriot": 12, "monster_heel": 12},
    "flamboyant_mouthpiece": {"monster_heel": 20, "silent_assassin": 20, "comedy_act": 14, "daredevil": 10},
    "enforcer_type": {"underdog_face": 16, "daredevil": 16, "comedy_act": 12, "anti_hero": 14},
    "old_school": {"underdog_face": 20, "legacy": 18, "patriot": 16, "anti_hero": 12},
}


def _alignment_points(manager_alignment: str, wrestler_alignment: str) -> int:
    m, w = (manager_alignment or "heel"), (wrestler_alignment or "face")
    if m == w:
        return 30
    if "tweener" in (m, w):
        return 15
    return 0


def score(manager: ManagerDB, wrestler_mic: int, wrestler_alignment: str, wrestler_archetype: str | None) -> Dict:
    gap = max(0, (manager.mic_skill or 0) - (wrestler_mic or 0))
    gap_points = round(min(gap, 40) * 1.25)
    align = _alignment_points(manager.alignment, wrestler_alignment)
    arch = AFFINITY.get(manager.archetype or "", {}).get(wrestler_archetype or "", DEFAULT_AFFINITY)
    return {"score": gap_points + align + arch, "gap": gap, "gap_points": gap_points,
            "alignment_points": align, "archetype_points": arch}


def fits(db: Session, federation_id: str) -> Dict:
    managers = (db.query(ManagerDB).filter_by(federation_id=federation_id, is_active=True)
                .order_by(ManagerDB.name).all())
    roster = sorted(get_roster(db, federation_id), key=lambda w: w.name)
    ids = [w.id for w in roster]
    managed = {wid for (wid,) in db.query(ManagerClientDB.client_wrestler_id).filter(
        ManagerClientDB.client_wrestler_id.in_(ids), ManagerClientDB.is_active.is_(True))} if ids else set()
    busy_managers = {mid for (mid,) in db.query(ManagerClientDB.manager_id).filter(
        ManagerClientDB.manager_id.in_([m.id for m in managers]), ManagerClientDB.is_active.is_(True))} if managers else set()
    open_wrestlers = [w for w in roster if w.id not in managed]
    mic = {wid: m for wid, m in db.query(WrestlerStatsDB.wrestler_id, WrestlerStatsDB.mic_skill).filter(
        WrestlerStatsDB.wrestler_id.in_([w.id for w in open_wrestlers]))} if open_wrestlers else {}
    arche = {wid: a for wid, a in db.query(GimmickHistoryDB.wrestler_id, GimmickHistoryDB.archetype).filter(
        GimmickHistoryDB.wrestler_id.in_([w.id for w in open_wrestlers]),
        GimmickHistoryDB.is_active.is_(True))} if open_wrestlers else {}

    pairs: List[Dict] = []
    for m in managers:
        for w in open_wrestlers:
            parts = score(m, mic.get(w.id, 50), w.alignment, arche.get(w.id))
            pairs.append({"manager_id": m.id, "manager_name": m.name, "manager_busy": m.id in busy_managers,
                          "wrestler_id": w.id, "wrestler_name": w.name, **parts})
    pairs.sort(key=lambda p: (-p["score"], p["manager_name"], p["wrestler_name"]))

    top: List[Dict] = []
    used_m, used_w = set(), set()
    for p in pairs:
        if p["manager_id"] in used_m or p["wrestler_id"] in used_w:
            continue
        top.append(p)
        used_m.add(p["manager_id"])
        used_w.add(p["wrestler_id"])
        if len(top) == TOP:
            break
    return {"federation_id": federation_id, "top": top, "pairs": pairs}
