"""Draft my card: a promoter's whole card proposed by the NPC booker, booked only on their word.

``draft`` runs the same booker NPC promotions use (``show_service.npc_book_card``)
inside a savepoint that is always rolled back, with LLM calls refused and the
random stream put back afterwards, so a draft writes nothing, costs nothing and
leaves the world's future exactly as it was. Each drafted segment carries a
one-line reason ("why this match").

``book`` books a draft the promoter confirmed (possibly with rows dropped)
through the ordinary booking path, so every check a hand-booked match passes
applies, and marks a granted Locker Room request fulfilled when its match is
booked.
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import angle_service, draft_orders, intent_service, llm_policy
from game_service import show_service, surprise_service
from game_service.ppv_calendar_service import get_next_ppv
from models.game_models import (
    ChampionshipDB,
    ContractDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    PPVEventDB,
    PromoDB,
    ShowDB,
    ShowSegmentDB,
    StorylineDB,
    StorylineParticipantDB,
    WorldDB,
    WrestlerIntentDB,
)

MAX_DRAFT_SEGMENTS = 20

FINISH_LABELS = {
    "pinfall": "pinfall",
    "submission": "submission",
    "count_out": "count-out",
    "disqualification": "disqualification",
    "no_contest": "no contest",
    "i_quit": "I quit",
    "ten_count": "ten count",
}


class DraftError(ValueError):
    """A draft can't be made or booked; the message is for the promoter."""


def _require_draftable(db: Session, show: ShowDB) -> None:
    if show.is_completed or show.is_canceled:
        raise DraftError("This show is over, so there's no card to draft.")
    if db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id).count():
        raise DraftError("Draft my card works on an empty card. Remove what's booked first.")


def _ppv_for(db: Session, show: ShowDB) -> Optional[PPVEventDB]:
    if show.show_type != "ppv":
        return None
    return db.query(PPVEventDB).filter(PPVEventDB.show_id == show.id).first()


def _feuds(db: Session, federation_id: str) -> List[tuple]:
    """(storyline, set of wrestler ids) for active and climax storylines."""
    rows = db.query(StorylineDB).filter(
        StorylineDB.federation_id == federation_id,
        StorylineDB.status.in_(["active", "climax"]),
    ).all()
    out = []
    for sl in rows:
        ids = {p.wrestler_id for p in db.query(StorylineParticipantDB).filter(
            StorylineParticipantDB.storyline_id == sl.id,
        )}
        out.append((sl, ids))
    return out


def _left_out(db: Session, federation_id: str) -> List[dict]:
    """Signed wrestlers the booker can't use: injured ones."""
    rows = db.query(GameWrestlerDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        ContractDB.federation_id == federation_id,
        ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.is_injured.is_(True),
    ).order_by(GameWrestlerDB.name).all()
    return [{"id": w.id, "name": w.name, "why": "Injured"} for w in rows]


def _reason(item: dict, names: Dict[str, str], feuds: List[tuple], request: Optional[WrestlerIntentDB],
            next_ppv: Optional[PPVEventDB], championship: Optional[ChampionshipDB],
            is_main_event: bool) -> str:
    if item["kind"] == "promo":
        return f"{names.get(item['wrestler_id'], 'A wrestler')} talks to the crowd between matches."
    if item["kind"] == "angle":
        lead = names.get(item["wrestler_id"], "A wrestler")
        target = names.get(item["target_wrestler_id"]) if item.get("target_wrestler_id") else None
        if item.get("surprise"):
            surprise_type = item.get("surprise_type")
            if surprise_type == "debut":
                opener = f"Secret debut: {lead} arrives"
            elif surprise_type == "return":
                opener = f"Secret return: {lead} returns"
            elif surprise_type == "legend":
                opener = f"Surprise legend: {lead} appears for one night"
            else:
                opener = f"Surprise appearance by {lead}"
            if target:
                opener += f" and targets {target}"
            return opener + "."
        angle_ids = {wid for wid in (item.get("wrestler_id"), item.get("target_wrestler_id")) if wid}
        feud = next((sl for sl, members in feuds if len(angle_ids & members) >= 2), None)
        if feud is not None:
            text = f"Feud angle: {feud.name}"
            if feud.status == "climax":
                text += ", at its climax"
            if next_ppv is not None:
                text += f". Builds to {next_ppv.name}"
            return text + "."
        kind = item.get("angle_kind") or "interview"
        if kind == "attack" and target:
            return f"{lead} attacks {target} to heat up the show."
        if kind == "backstage" and target:
            return f"{lead} confronts {target} backstage."
        if target:
            return f"{lead} calls out {target} in a backstage interview."
        return f"{lead} speaks in a backstage interview."
    ids = set(item["participant_ids"])
    if request is not None:
        who = names.get(request.wrestler_id, "A wrestler")
        what = "title shot" if request.intent_type == "title_shot" else "match"
        return f"{who} asked for this {what} and you granted it."
    feud = next((sl for sl, members in feuds if len(ids & members) >= 2), None)
    if feud is not None:
        text = f"Feud: {feud.name}"
        if feud.status == "climax":
            text += ", at its climax"
        if next_ppv is not None:
            text += f". Builds to {next_ppv.name}"
        return text + "."
    if championship is not None:
        holder = names.get(championship.current_holder_id) if championship.current_holder_id else None
        if holder:
            return f"{holder} defends the {championship.name}."
        return f"The vacant {championship.name} is on the line."
    if item["match_type"] == "tag_team":
        return "Two of your tag teams meet."
    if any(not item["_is_npc"].get(wid, True) for wid in ids):
        return "Gets your wrestler player on the show."
    if is_main_event:
        return "Your two strongest available wrestlers close the show."
    return "Fills the card by push and popularity."


def _read_segment(db: Session, seg: ShowSegmentDB) -> Optional[dict]:
    if seg.segment_type == "match" and seg.match_id:
        match = db.query(MatchDB).filter(MatchDB.id == seg.match_id).first()
        if match is None:
            return None
        parts = db.query(MatchParticipantDB).filter(
            MatchParticipantDB.match_id == match.id,
        ).order_by(MatchParticipantDB.id).all()
        return {
            "kind": "match",
            "segment_id": seg.id,
            "position": seg.position,
            "participant_ids": [p.wrestler_id for p in parts],
            "match_type": match.match_type or "singles",
            "stipulation": match.stipulation,
            "is_title_match": bool(match.is_title_match),
            "championship_id": match.championship_id,
            "planned_winner_id": match.winner_id,
            "planned_finish": match.finish_type or "pinfall",
        }
    if seg.segment_type == "promo" and seg.promo_id:
        promo = db.query(PromoDB).filter(PromoDB.id == seg.promo_id).first()
        if promo is None:
            return None
        return {"kind": "promo", "segment_id": seg.id, "position": seg.position, "wrestler_id": promo.wrestler_id}
    if seg.segment_type in angle_service.ANGLE_SEGMENT_TYPES and seg.angle:
        angle = seg.angle or {}
        wrestler_id = angle.get("wrestler_id")
        if not wrestler_id:
            return None
        surprise_info = angle.get("surprise")
        return {
            "kind": "angle",
            "segment_id": seg.id,
            "position": seg.position,
            "angle_kind": angle.get("kind") or angle_service.KIND_FOR_SEGMENT.get(seg.segment_type, "interview"),
            "wrestler_id": wrestler_id,
            "target_wrestler_id": angle.get("target_wrestler_id"),
            "surprise": bool(surprise_info),
            "surprise_type": surprise_info.get("type") if isinstance(surprise_info, dict) else None,
        }
    return None


def available(db: Session, show: ShowDB) -> List[GameWrestlerDB]:
    """Everyone the booker could put on this show, biggest name first."""
    from game_service import brand_service
    allowed = brand_service.show_roster_ids(db, show)
    rows = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == show.federation_id, ContractDB.status == "active",
        GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.isnot(True),
    ).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.name, GameWrestlerDB.id).all()
    return [w for w in rows if allowed is None or w.id in allowed]


def _follow_orders(db: Session, show: ShowDB, segments: List[dict], orders: draft_orders.Orders) -> List[str]:
    from game_service import divisions
    mixed = divisions.intergender(db.get(WorldDB, show.world_id))
    holders = {c.id: c.current_holder_id for c in db.query(ChampionshipDB).filter_by(federation_id=show.federation_id)
               if c.current_holder_id}
    return draft_orders.apply(segments, orders, available(db, show),
                              lambda people: divisions.can_share_match(people, mixed), holders)


def draft(db: Session, show: ShowDB, orders: Optional[draft_orders.Orders] = None) -> dict:
    """Propose a whole card for ``show`` without booking anything, following the promoter's ``orders``."""
    _require_draftable(db, show)
    feuds = _feuds(db, show.federation_id)
    next_ppv = None if show.show_type == "ppv" else get_next_ppv(db, show.federation_id, show.game_date)
    ppv = _ppv_for(db, show)
    granted = {i.id for i in intent_service.granted_match_intents(db, show.federation_id)}

    state = random.getstate()
    savepoint = db.begin_nested()
    items: List[dict] = []
    fulfilled: Dict[str, str] = {}
    try:
        with llm_policy.offline():
            show_service.npc_book_card(db, show, ppv_event=ppv)
        db.flush()
        segments = db.query(ShowSegmentDB).filter(
            ShowSegmentDB.show_id == show.id,
        ).order_by(ShowSegmentDB.position).all()
        for seg in segments[:MAX_DRAFT_SEGMENTS]:
            item = _read_segment(db, seg)
            if item is not None:
                items.append(item)
        if granted:
            for intent in db.query(WrestlerIntentDB).filter(WrestlerIntentDB.id.in_(granted)).all():
                seg_id = (intent.payload or {}).get("segment_id")
                if intent.status == "fulfilled" and seg_id:
                    fulfilled[seg_id] = intent.id
    finally:
        savepoint.rollback()
        random.setstate(state)

    ids = {wid for it in items for wid in it.get("participant_ids", [])}
    ids |= {it["wrestler_id"] for it in items if it.get("wrestler_id")}
    ids |= {it["target_wrestler_id"] for it in items if it.get("target_wrestler_id")}
    wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids))} if ids else {}
    names = {wid: w.name for wid, w in wrestlers.items()}
    champ_ids = {it.get("championship_id") for it in items if it.get("championship_id")}
    champs = {c.id: c for c in db.query(ChampionshipDB).filter(ChampionshipDB.id.in_(champ_ids))} if champ_ids else {}
    for c in champs.values():
        if c.current_holder_id and c.current_holder_id not in names:
            holder = db.query(GameWrestlerDB).filter(GameWrestlerDB.id == c.current_holder_id).first()
            if holder:
                names[holder.id] = holder.name
    requests = {}
    if fulfilled:
        requests = {i.id: i for i in db.query(WrestlerIntentDB).filter(WrestlerIntentDB.id.in_(fulfilled.values()))}

    match_items = [it for it in items if it["kind"] == "match"]
    last_match = match_items[-1]["segment_id"] if match_items else None
    out = []
    for it in items:
        it["_is_npc"] = {wid: wrestlers[wid].is_npc for wid in it.get("participant_ids", []) if wid in wrestlers}
        request_id = fulfilled.get(it["segment_id"])
        champ = champs.get(it.get("championship_id"))
        reason = _reason(it, names, feuds, requests.get(request_id), next_ppv, champ,
                         it["segment_id"] == last_match)
        entry = {"kind": it["kind"], "reason": reason}
        if it["kind"] == "match":
            entry.update({
                "participants": [{"id": wid, "name": names.get(wid, "Unknown")} for wid in it["participant_ids"]],
                "match_type": it["match_type"],
                "stipulation": it["stipulation"],
                "is_title_match": it["is_title_match"],
                "championship_id": it["championship_id"],
                "championship_name": champ.name if champ else None,
                "planned_winner_id": it["planned_winner_id"],
                "planned_winner_name": names.get(it["planned_winner_id"]) if it["planned_winner_id"] else None,
                "planned_finish": it["planned_finish"],
                "request_id": request_id,
            })
        elif it["kind"] == "angle":
            entry.update({
                "angle_kind": it["angle_kind"],
                "wrestler_id": it["wrestler_id"],
                "wrestler_name": names.get(it["wrestler_id"], "Unknown"),
                "target_wrestler_id": it["target_wrestler_id"],
                "target_wrestler_name": names.get(it["target_wrestler_id"]) if it["target_wrestler_id"] else None,
                "surprise": it["surprise"],
                "surprise_type": it["surprise_type"],
            })
        else:
            entry.update({"wrestler_id": it["wrestler_id"], "wrestler_name": names.get(it["wrestler_id"], "Unknown")})
        out.append(entry)
    from game_service import commission_service
    notes = commission_service.suit(db, show, out)
    missed = _follow_orders(db, show, out, orders) if orders else []
    return {
        "show_id": show.id,
        "segments": out,
        "missed_orders": missed,
        "notes": notes,
        "left_out": _left_out(db, show.federation_id),
        "builds_to": next_ppv.name if next_ppv is not None else None,
    }


def book(db: Session, show: ShowDB, segments: List[dict]) -> List[ShowSegmentDB]:
    """Book a confirmed draft in order. Raises DraftError (nothing booked) on any problem."""
    _require_draftable(db, show)
    if not segments:
        raise DraftError("Keep at least one segment to book.")
    if len(segments) > MAX_DRAFT_SEGMENTS:
        raise DraftError("That card has too many segments.")
    booked = []
    savepoint = db.begin_nested()
    try:
        for item in segments:
            if item["kind"] == "promo":
                seg = show_service.book_promo_segment(
                    db, show.id,
                    description=f"{_name(db, item['wrestler_id'])} addresses the crowd",
                    wrestler_id=item["wrestler_id"], world_id=show.world_id, game_date=show.game_date,
                )
            elif item["kind"] == "angle":
                angle_kind = item.get("angle_kind") or "interview"
                if item.get("surprise"):
                    seg = surprise_service.book(
                        db, show, angle_kind, item["wrestler_id"], item.get("target_wrestler_id"),
                    )
                else:
                    seg = show_service.book_angle_segment(
                        db, show.id, angle_kind, item["wrestler_id"], item.get("target_wrestler_id"),
                    )
            else:
                seg = show_service.book_match(
                    db, show.id, show.world_id,
                    wrestler_ids=item["participant_ids"],
                    match_type=item.get("match_type") or "singles",
                    stipulation=item.get("stipulation"),
                    is_title_match=bool(item.get("is_title_match")),
                    championship_id=item.get("championship_id"),
                    planned_winner_id=item.get("planned_winner_id"),
                    planned_finish=item.get("planned_finish") or "pinfall",
                )
                _fulfil_request(db, show, item, seg)
            booked.append(seg)
        savepoint.commit()
    except DraftError:
        savepoint.rollback()
        raise
    except ValueError as exc:
        savepoint.rollback()
        raise DraftError(str(exc)) from exc
    from game_service import commission_service
    commission_service.hire_if_asked(db, show)
    return booked


def _name(db: Session, wrestler_id: str) -> str:
    w = db.query(GameWrestlerDB).filter(GameWrestlerDB.id == wrestler_id).first()
    if w is None:
        raise DraftError("A wrestler on this draft is no longer in the world.")
    return w.name


def _fulfil_request(db: Session, show: ShowDB, item: dict, seg: ShowSegmentDB) -> None:
    request_id = item.get("request_id")
    if not request_id:
        return
    intent = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.id == request_id,
        WrestlerIntentDB.federation_id == show.federation_id,
        WrestlerIntentDB.status == "granted",
    ).first()
    if intent is None or intent.wrestler_id not in item["participant_ids"]:
        return
    intent_service.mark_fulfilled(db, intent, show.game_date, show_id=show.id, segment_id=seg.id)
