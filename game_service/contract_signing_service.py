"""Contract signings: two wrestlers sign for a match at the next pay-per-view.

Booked as an angle (kind ``signing``) with a second wrestler. When it runs it
books the two in a singles match on the promotion's next pay-per-view after
this show, and it ends one of two ways the booker chose:

* ``clean``: both sign, the feud heats a little;
* ``brawl``: the table goes over, the feud heats more, the segment rates a
  little higher, and both come out of it a little banged up.

If the match can't be booked when the angle runs (the card is full or
finished, someone is hurt, the division rules forbid it) the signing still
airs and says why the match isn't set yet.
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from models.game_models import GameWrestlerDB, MatchDB, ShowDB, ShowSegmentDB


def next_ppv(db: Session, show: ShowDB) -> Optional[ShowDB]:
    """The promotion's first pay-per-view after this show that hasn't run."""
    return (db.query(ShowDB)
            .filter(ShowDB.federation_id == show.federation_id, ShowDB.show_type == "ppv",
                    ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
                    ShowDB.game_date > (show.game_date or ""), ShowDB.id != show.id)
            .order_by(ShowDB.game_date, ShowDB.name).first())


def sign(db: Session, seg: ShowSegmentDB, show: ShowDB, a: GameWrestlerDB, b: GameWrestlerDB,
         *, brawl: bool) -> List[str]:
    """Book the match the two just signed for. Returns lines for the show's events."""
    from game_service import show_service
    lines = [f"The table went over and {a.name} and {b.name} brawled." if brawl
             else f"{a.name} and {b.name} both signed."]
    ppv = next_ppv(db, show)
    if ppv is None:
        lines.append("There's no pay-per-view on the calendar yet, so the match waits.")
        seg.angle = {**(seg.angle or {}), "booked": None, "not_booked": "no pay-per-view"}
        return lines
    try:
        with db.begin_nested():
            match_seg = show_service.book_match(db, ppv.id, ppv.world_id, wrestler_ids=[a.id, b.id],
                                                match_type="singles", title_federation_id=show.federation_id)
    except ValueError as e:
        lines.append(f"The match at {ppv.name} isn't set yet: {e}")
        seg.angle = {**(seg.angle or {}), "booked": None, "not_booked": str(e)}
        return lines
    match = db.get(MatchDB, match_seg.match_id)
    if match is not None:
        match.notes = {**(match.notes or {}), "signed_at": {"show": show.name, "date": show.game_date,
                                                            "ended": "brawl" if brawl else "clean"}}
    seg.angle = {**(seg.angle or {}), "booked": {"show_id": ppv.id, "match_id": match_seg.match_id}}
    lines.append(f"{a.name} vs {b.name} is signed for {ppv.name}.")
    return lines
