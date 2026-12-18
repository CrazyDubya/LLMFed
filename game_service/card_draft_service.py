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


from game_service import intent_service, llm_policy
from game_service import show_service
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
    WrestlerIntentDB,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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


async def _require_draftable(db: AsyncSession, show: ShowDB) -> None:
    if show.is_completed or show.is_canceled:
        raise DraftError("This show is over, so there's no card to draft.")
    if (await db.scalar(select(func.count()).select_from(ShowSegmentDB).where(ShowSegmentDB.show_id == show.id)) or 0):
        raise DraftError("Draft my card works on an empty card. Remove what's booked first.")


async def _ppv_for(db: AsyncSession, show: ShowDB) -> Optional[PPVEventDB]:
    if show.show_type != "ppv":
        return None
    return (await db.scalars(select(PPVEventDB).where(PPVEventDB.show_id == show.id))).first()


async def _feuds(db: AsyncSession, federation_id: str) -> List[tuple]:
    """(storyline, set of wrestler ids) for active and climax storylines."""
    rows = list((await db.scalars(select(StorylineDB).where(StorylineDB.federation_id == federation_id, StorylineDB.status.in_(["active", "climax"])))).all())
    out = []
    for sl in rows:
        ids = {p.wrestler_id for p in await db.scalars(select(StorylineParticipantDB).where(StorylineParticipantDB.storyline_id == sl.id))}
        out.append((sl, ids))
    return out


async def _left_out(db: AsyncSession, federation_id: str) -> List[dict]:
    """Signed wrestlers the booker can't use: injured ones."""
    rows = list((await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == federation_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(True)).order_by(GameWrestlerDB.name))).all())
    return [{"id": w.id, "name": w.name, "why": "Injured"} for w in rows]


def _reason(item: dict, names: Dict[str, str], feuds: List[tuple], request: Optional[WrestlerIntentDB],
            next_ppv: Optional[PPVEventDB], championship: Optional[ChampionshipDB],
            is_main_event: bool) -> str:
    if item["kind"] == "promo":
        return f"{names.get(item['wrestler_id'], 'A wrestler')} talks to the crowd between matches."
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


async def _read_segment(db: AsyncSession, seg: ShowSegmentDB) -> Optional[dict]:
    if seg.segment_type == "match" and seg.match_id:
        match = await db.get(MatchDB, seg.match_id)
        if match is None:
            return None
        parts = list((await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match.id).order_by(MatchParticipantDB.id))).all())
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
        promo = await db.get(PromoDB, seg.promo_id)
        if promo is None:
            return None
        return {"kind": "promo", "segment_id": seg.id, "position": seg.position, "wrestler_id": promo.wrestler_id}
    return None


async def draft(db: AsyncSession, show: ShowDB) -> dict:
    """Propose a whole card for ``show`` without booking anything."""
    await _require_draftable(db, show)
    feuds = await _feuds(db, show.federation_id)
    next_ppv = None if show.show_type == "ppv" else await get_next_ppv(db, show.federation_id, show.game_date)
    ppv = await _ppv_for(db, show)
    granted = {i.id for i in await intent_service.granted_match_intents(db, show.federation_id)}

    state = random.getstate()
    savepoint = await db.begin_nested()
    items: List[dict] = []
    fulfilled: Dict[str, str] = {}
    try:
        with llm_policy.offline():
            await show_service.npc_book_card(db, show, ppv_event=ppv)
        await db.flush()
        segments = list((await db.scalars(select(ShowSegmentDB).where(ShowSegmentDB.show_id == show.id).order_by(ShowSegmentDB.position))).all())
        for seg in segments[:MAX_DRAFT_SEGMENTS]:
            item = await _read_segment(db, seg)
            if item is not None:
                items.append(item)
        if granted:
            for intent in list((await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.id.in_(granted)))).all()):
                seg_id = (intent.payload or {}).get("segment_id")
                if intent.status == "fulfilled" and seg_id:
                    fulfilled[seg_id] = intent.id
    finally:
        await savepoint.rollback()
        random.setstate(state)

    ids = {wid for it in items for wid in it.get("participant_ids", [])}
    ids |= {it["wrestler_id"] for it in items if it["kind"] == "promo"}
    wrestlers = {w.id: w for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(ids)))} if ids else {}
    names = {wid: w.name for wid, w in wrestlers.items()}
    champ_ids = {it.get("championship_id") for it in items if it.get("championship_id")}
    champs = {c.id: c for c in await db.scalars(select(ChampionshipDB).where(ChampionshipDB.id.in_(champ_ids)))} if champ_ids else {}
    for c in champs.values():
        if c.current_holder_id and c.current_holder_id not in names:
            holder = await db.get(GameWrestlerDB, c.current_holder_id)
            if holder:
                names[holder.id] = holder.name
    requests = {}
    if fulfilled:
        requests = {i.id: i for i in await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.id.in_(fulfilled.values())))}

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
        else:
            entry.update({"wrestler_id": it["wrestler_id"], "wrestler_name": names.get(it["wrestler_id"], "Unknown")})
        out.append(entry)
    return {
        "show_id": show.id,
        "segments": out,
        "left_out": await _left_out(db, show.federation_id),
        "builds_to": next_ppv.name if next_ppv is not None else None,
    }


async def book(db: AsyncSession, show: ShowDB, segments: List[dict]) -> List[ShowSegmentDB]:
    """Book a confirmed draft in order. Raises DraftError (nothing booked) on any problem."""
    await _require_draftable(db, show)
    if not segments:
        raise DraftError("Keep at least one segment to book.")
    if len(segments) > MAX_DRAFT_SEGMENTS:
        raise DraftError("That card has too many segments.")
    booked = []
    try:
        for item in segments:
            if item["kind"] == "promo":
                seg = await show_service.book_promo_segment(
                    db, show.id,
                    description=f"{await _name(db, item['wrestler_id'])} addresses the crowd",
                    wrestler_id=item["wrestler_id"], world_id=show.world_id, game_date=show.game_date,
                )
            else:
                seg = await show_service.book_match(
                    db, show.id, show.world_id,
                    wrestler_ids=item["participant_ids"],
                    match_type=item.get("match_type") or "singles",
                    stipulation=item.get("stipulation"),
                    is_title_match=bool(item.get("is_title_match")),
                    championship_id=item.get("championship_id"),
                    planned_winner_id=item.get("planned_winner_id"),
                    planned_finish=item.get("planned_finish") or "pinfall",
                )
                await _fulfil_request(db, show, item, seg)
            booked.append(seg)
    except DraftError:
        raise
    except ValueError as exc:
        raise DraftError(str(exc)) from exc
    return booked


async def _name(db: AsyncSession, wrestler_id: str) -> str:
    w = await db.get(GameWrestlerDB, wrestler_id)
    if w is None:
        raise DraftError("A wrestler on this draft is no longer in the world.")
    return w.name


async def _fulfil_request(db: AsyncSession, show: ShowDB, item: dict, seg: ShowSegmentDB) -> None:
    request_id = item.get("request_id")
    if not request_id:
        return
    intent = (await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.id == request_id, WrestlerIntentDB.federation_id == show.federation_id, WrestlerIntentDB.status == "granted"))).first()
    if intent is None or intent.wrestler_id not in item["participant_ids"]:
        return
    intent_service.mark_fulfilled(db, intent, show.game_date, show_id=show.id, segment_id=seg.id)
