"""Copy last week's card: rebook a promotion's last played show onto an upcoming one.

Weekly TV often runs the same shape week to week. This takes the most recent
completed show of the same promotion (and the same brand, for a brand show),
and books its matches and promos again on the target show, after whatever is
already there, in the same order.

A match is skipped, with the reason, when any of its wrestlers is injured,
no longer signed to the promotion, or already on the target card; a title
match drops its title (and is still booked) when the title is gone or the
match no longer fits it, as the normal booking rules decide. A promo is
skipped only for an injured or departed wrestler, or when the same promo is
already on the card, since talking before a match is normal. Angles and other
segments aren't copied, because they were tied to that week's story. Nothing
is copied when there is no earlier played show.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import show_service
from models.game_models import (
    ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PromoDB, ShowDB, ShowSegmentDB,
)


class CopyError(ValueError):
    """Nothing can be copied onto this show."""


def source_show(db: Session, show: ShowDB) -> Optional[ShowDB]:
    q = db.query(ShowDB).filter(ShowDB.federation_id == show.federation_id, ShowDB.is_completed.is_(True),
                                ShowDB.id != show.id, ShowDB.game_date <= show.game_date)
    if show.brand_id:
        q = q.filter(ShowDB.brand_id == show.brand_id)
    return q.order_by(ShowDB.game_date.desc(), ShowDB.created_at.desc()).first()


def _names(db: Session, ids) -> Dict[str, str]:
    ids = list(ids)
    return {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name)
            .filter(GameWrestlerDB.id.in_(ids))} if ids else {}


def copy_last(db: Session, show: ShowDB) -> Dict:
    if show.is_completed or show.is_canceled:
        raise CopyError("This show's card can no longer be edited.")
    source = source_show(db, show)
    if source is None:
        raise CopyError("There is no earlier played show to copy.")
    signed = {c.wrestler_id for c in db.query(ContractDB.wrestler_id).filter(
        ContractDB.federation_id == show.federation_id, ContractDB.status == "active")}
    target_segments = db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id).all()
    on_card = {p.wrestler_id for p in db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id.in_([s.match_id for s in target_segments if s.match_id]))} \
        if target_segments else set()
    promo_pairs = {(p.wrestler_id, p.target_wrestler_id) for p in db.query(PromoDB).filter(
        PromoDB.id.in_([s.promo_id for s in target_segments if s.promo_id]))} if target_segments else set()
    injured = {w.id for w in db.query(GameWrestlerDB.id).filter(GameWrestlerDB.is_injured.is_(True),
                                                                GameWrestlerDB.world_id == show.world_id)}
    segments = (db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == source.id)
                .order_by(ShowSegmentDB.position, ShowSegmentDB.id).all())
    copied: List[Dict] = []
    skipped: List[Dict] = []

    def blocked(ids: List[str], wrestling: bool = True) -> Optional[str]:
        names = _names(db, ids)
        for wid in ids:
            if wid in injured:
                return f"{names.get(wid, 'A wrestler')} is injured"
            if wid not in signed:
                return f"{names.get(wid, 'A wrestler')} is no longer signed here"
            if wrestling and wid in on_card:
                return f"{names.get(wid, 'A wrestler')} is already on this card"
        return None

    for seg in segments:
        if seg.segment_type == "match" and seg.match_id:
            match = db.get(MatchDB, seg.match_id)
            parts = (db.query(MatchParticipantDB).filter(MatchParticipantDB.match_id == match.id,
                                                         MatchParticipantDB.role == "competitor")
                     .order_by(MatchParticipantDB.team, MatchParticipantDB.id).all())
            ids = [p.wrestler_id for p in parts]
            label = " vs. ".join(_names(db, ids).get(i, "?") for i in ids)
            reason = blocked(ids)
            if reason:
                skipped.append({"label": label, "reason": reason})
                continue
            title_id = match.championship_id if match.is_title_match else None
            try:
                with db.begin_nested():
                    show_service.book_match(db, show.id, show.world_id, wrestler_ids=ids,
                                            match_type=match.match_type or "singles",
                                            stipulation=match.stipulation,
                                            is_title_match=bool(title_id), championship_id=title_id)
            except ValueError as e:
                if not title_id:
                    skipped.append({"label": label, "reason": str(e)})
                    continue
                try:
                    with db.begin_nested():
                        show_service.book_match(db, show.id, show.world_id, wrestler_ids=ids,
                                                match_type=match.match_type or "singles",
                                                stipulation=match.stipulation)
                    copied.append({"label": label, "note": f"booked without the title: {e}"})
                    on_card.update(ids)
                except ValueError as e2:
                    skipped.append({"label": label, "reason": str(e2)})
                continue
            copied.append({"label": label, "note": None})
            on_card.update(ids)
        elif seg.segment_type == "promo" and seg.promo_id:
            promo = db.get(PromoDB, seg.promo_id)
            ids = [i for i in (promo.wrestler_id, promo.target_wrestler_id) if i]
            label = "Promo: " + " and ".join(_names(db, ids).get(i, "?") for i in ids)
            reason = blocked(ids, wrestling=False)
            if not reason and (promo.wrestler_id, promo.target_wrestler_id) in promo_pairs:
                reason = "the same promo is already on this card"
            if reason:
                skipped.append({"label": label, "reason": reason})
                continue
            try:
                with db.begin_nested():
                    show_service.book_promo_segment(db, show.id, world_id=show.world_id,
                                                    wrestler_id=promo.wrestler_id,
                                                    target_wrestler_id=promo.target_wrestler_id,
                                                    promo_type=promo.promo_type or "in_ring")
            except ValueError as e:
                skipped.append({"label": label, "reason": str(e)})
                continue
            copied.append({"label": label, "note": None})
            promo_pairs.add((promo.wrestler_id, promo.target_wrestler_id))
        else:
            skipped.append({"label": (seg.description or seg.segment_type or "Segment").strip(),
                            "reason": "angles and other segments aren't copied"})
    db.flush()
    return {"show_id": show.id, "source_show_id": source.id, "source_show": source.name,
            "source_date": source.game_date, "copied": copied, "skipped": skipped}
