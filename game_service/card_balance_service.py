"""Card balance checks: plain warnings about how a card is put together.

Four things a booker usually wants to know before a show goes out:

* the promotion has women on the roster but none of them wrestles on this card;
* a pay-per-view has no championship match;
* a wrestler is booked in more than one match;
* three or more gimmick matches share one card;
* a rival promotion runs a PPV the same night (clash_service).

They are warnings only: nothing here blocks a booking.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from sqlalchemy.orm import Session

from game_service.divisions import FEMALE, gender_of
from models.game_models import (
    ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
)

MIN_MATCHES = 2           # Smaller cards are not judged on balance
MIN_WOMEN_SIGNED = 2      # Fewer than two fit women cannot make a match
GIMMICK_LIMIT = 3
GIMMICK_TYPES = frozenset({
    "ladder", "cage", "hell_in_a_cell", "tables", "iron_man", "i_quit", "last_man_standing",
    "war_games", "elimination_chamber", "mixed_tag",
})


def _fit_women(db: Session, federation_id: str, world_id: str) -> int:
    rows = (db.query(GameWrestlerDB)
            .join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
            .filter(ContractDB.federation_id == federation_id, ContractDB.world_id == world_id,
                    ContractDB.status == "active")
            .all())
    return sum(1 for w in {w.id: w for w in rows}.values()
               if gender_of(w) == FEMALE and not w.is_injured)


def check(db: Session, show: ShowDB) -> List[Dict]:
    """Warnings for the show's card, each with a kind and a sentence."""
    from game_service import clash_service
    clash = clash_service.warning(db, show)
    head = [clash] if clash else []
    seg_rows = (db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id,
                                               ShowSegmentDB.segment_type == "match",
                                               ShowSegmentDB.match_id.isnot(None))
                .order_by(ShowSegmentDB.position).all())
    match_ids = [s.match_id for s in seg_rows]
    if len(match_ids) < MIN_MATCHES:
        return head
    matches = db.query(MatchDB).filter(MatchDB.id.in_(match_ids)).all()
    people = (db.query(MatchParticipantDB, GameWrestlerDB)
              .join(GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id)
              .filter(MatchParticipantDB.match_id.in_(match_ids)).all())

    warnings: List[Dict] = list(head)
    booked_in: Dict[str, set] = defaultdict(set)
    names: Dict[str, str] = {}
    women_on_card = False
    for part, wrestler in people:
        booked_in[wrestler.id].add(part.match_id)
        names[wrestler.id] = wrestler.name
        women_on_card = women_on_card or gender_of(wrestler) == FEMALE

    if not women_on_card and _fit_women(db, show.federation_id, show.world_id) >= MIN_WOMEN_SIGNED:
        warnings.append({"kind": "no_womens_match",
                         "message": "No women wrestle on this card, though the roster has women ready to go."})
    if show.show_type == "ppv" and not any(m.is_title_match or m.championship_id for m in matches):
        warnings.append({"kind": "no_title_match",
                         "message": "This pay-per-view has no championship match."})
    twice = sorted(names[w] for w, ms in booked_in.items() if len(ms) > 1)
    if twice:
        warnings.append({"kind": "booked_twice", "wrestlers": twice,
                         "message": f"Booked in more than one match: {', '.join(twice)}."})
    gimmicks = [m for m in matches if (m.match_type or "") in GIMMICK_TYPES]
    if len(gimmicks) >= GIMMICK_LIMIT:
        warnings.append({"kind": "gimmick_heavy", "count": len(gimmicks),
                         "message": f"{len(gimmicks)} gimmick matches on one card can make each feel smaller."})
    return warnings
