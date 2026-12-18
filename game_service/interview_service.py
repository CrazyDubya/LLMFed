"""Post-match interviews and call-outs.

Right after a match the winner or loser cuts a short promo. A promoter writes
one for a wrestler on their own show (or asks the AI for a draft to edit), and
the promo judge scores it; AI promotions cut one after their main events. An
interview can:

* call someone out, which files a challenge in the Locker Room;
* demand a title shot, which files a title-shot request;
* announce a face or heel turn (promoter-written only), which happens at once.

A good interview (quality 3.5 or better) is worth +2 popularity, a bad one
(under 2) costs 1. AI interviews use their own random stream keyed to the show,
so they never shift a seeded world's other rolls, and they only spend AI budget
on pay-per-views; weekly shows use templates.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional


from game_service import divisions, intent_service, promo_judge
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, PostMatchInterviewDB, ShowDB, ShowSegmentDB, WorldDB,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

FEATURE = "post_match"
CALLS = ("none", "call_out", "title_shot", "turn_face", "turn_heel")
MIN_CHARS = 20
MAX_CHARS = 1200
WINDOW_DAYS = 7          # how long after a show its interviews can still be cut
GOOD_QUALITY = 3.5
BAD_QUALITY = 2.0
GOOD_POP = 2
BAD_POP = -1
AI_CHANCE = 0.6          # how often an AI promotion's main event gets an interview
AI_TITLE_SHOT_CHANCE = 0.4
AI_MAX_TOKENS = 160

SYSTEM_PROMPT = (
    "You write short post-match interviews for a pro wrestling simulation. Stay in character, "
    "speak as the wrestler in the first person, two to four sentences, no stage directions, "
    "no hashtags. Mention the result of the match. If a call-out or title demand is given, make it."
)


def _d(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


async def _competitors(db: AsyncSession, match_id: str) -> List[MatchParticipantDB]:
    return list((await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match_id, MatchParticipantDB.role == "competitor").order_by(MatchParticipantDB.id))).all())


async def _on_roster(db: AsyncSession, world_id: str, federation_id: str, wrestler_id: str) -> bool:
    return (await db.execute(select(ContractDB.id).filter_by(world_id=world_id, federation_id=federation_id, wrestler_id=wrestler_id, status="active"))).first() is not None


async def _roster(db: AsyncSession, world_id: str, federation_id: str) -> List[GameWrestlerDB]:
    return list((await db.scalars(select(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.world_id == world_id, ContractDB.federation_id == federation_id, ContractDB.status == "active").order_by(GameWrestlerDB.id))).all())


async def _title_for(db: AsyncSession, world: WorldDB, federation_id: str, wrestler: GameWrestlerDB) -> Optional[ChampionshipDB]:
    """The best singles title the wrestler could challenge for: fits their division, held by someone else."""
    titles = list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.world_id == world.id, ChampionshipDB.federation_id == federation_id, ChampionshipDB.is_active.is_(True), ChampionshipDB.is_tag_team.is_(False)).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.id))).all())
    for title in titles:
        if title.current_holder_id == wrestler.id:
            continue
        if not divisions.fits_title(wrestler, title):
            continue
        if title.weight_class and wrestler.weight_class and title.weight_class != wrestler.weight_class \
                and title.weight_class not in ("open", "any"):
            continue
        return title
    return None


async def _segment_for(db: AsyncSession, show: ShowDB, match_id: str) -> Optional[ShowSegmentDB]:
    return (await db.scalars(select(ShowSegmentDB).filter_by(show_id=show.id, match_id=match_id))).first()


def _result_line(match: MatchDB, wrestler_id: str) -> str:
    if not match.winner_id:
        return "no clear winner"
    return "won" if match.winner_id == wrestler_id else "lost"


# -- What can be interviewed ---------------------------------------------------

async def open_matches(db: AsyncSession, world: WorldDB, show: ShowDB) -> List[Dict[str, Any]]:
    """Completed matches on this show and who could speak after each, with any interview already cut."""
    if show.world_id != world.id:
        return []
    out = []
    segments = list((await db.scalars(select(ShowSegmentDB).where(ShowSegmentDB.show_id == show.id, ShowSegmentDB.segment_type == "match", ShowSegmentDB.match_id.isnot(None)).order_by(ShowSegmentDB.position))).all())
    window_open = _within_window(world, show)
    for seg in segments:
        match = await db.get(MatchDB, seg.match_id)
        if match is None or not match.is_completed:
            continue
        done = (await db.scalars(select(PostMatchInterviewDB).filter_by(match_id=match.id))).first()
        speakers = []
        for p in await _competitors(db, match.id):
            w = await db.get(GameWrestlerDB, p.wrestler_id)
            if w is not None:
                speakers.append({"id": w.id, "name": w.name, "alignment": w.alignment,
                                 "result": _result_line(match, w.id)})
        out.append({
            "match_id": match.id,
            "segment_id": seg.id,
            "label": seg.description or match.match_type,
            "match_type": match.match_type,
            "winner_id": match.winner_id,
            "speakers": speakers,
            "interview": await serialize(db, done) if done else None,
            "can_interview": done is None and window_open and bool(speakers),
        })
    return out


def _within_window(world: WorldDB, show: ShowDB) -> bool:
    try:
        return _d(world.current_game_date) <= _d(show.game_date) + timedelta(days=WINDOW_DAYS)
    except (TypeError, ValueError):
        return True


async def call_targets(db: AsyncSession, world: WorldDB, show: ShowDB, wrestler: GameWrestlerDB) -> List[Dict[str, Any]]:
    """Who the speaker could call out: same roster, allowed to face them."""
    mixed = divisions.intergender(world)
    return [{"id": w.id, "name": w.name} for w in await _roster(db, world.id, show.federation_id)
            if w.id != wrestler.id and divisions.can_face(wrestler, w, mixed)]


# -- Cutting an interview -----------------------------------------------------

async def _check(db: AsyncSession, world: WorldDB, show: ShowDB, match: MatchDB, wrestler: GameWrestlerDB,
           call: str, target: Optional[GameWrestlerDB]) -> None:
    if show.world_id != world.id or match.world_id != world.id:
        raise ValueError("That match isn't in this world")
    if await _segment_for(db, show, match.id) is None:
        raise ValueError("That match isn't on this show")
    if not match.is_completed:
        raise ValueError("The match hasn't happened yet")
    if not _within_window(world, show):
        raise ValueError(f"Interviews close {WINDOW_DAYS} days after the show")
    if (await db.execute(select(PostMatchInterviewDB.id).filter_by(match_id=match.id))).first() is not None:
        raise ValueError("Someone already spoke after this match")
    if wrestler.id not in {p.wrestler_id for p in await _competitors(db, match.id)}:
        raise ValueError("Only someone who was in the match can speak after it")
    if call not in CALLS:
        raise ValueError("Unknown call")
    if call == "call_out":
        if target is None:
            raise ValueError("Pick who to call out")
        if target.id == wrestler.id:
            raise ValueError("A wrestler can't call themselves out")
        if not await _on_roster(db, world.id, show.federation_id, target.id):
            raise ValueError("You can only call out someone on your own roster")
        if not divisions.can_face(wrestler, target, divisions.intergender(world)):
            raise ValueError("Those two can't face each other in this world")
    if call == "title_shot" and await _title_for(db, world, show.federation_id, wrestler) is None:
        raise ValueError("There's no title this wrestler could challenge for")
    if call in ("turn_face", "turn_heel"):
        alignment = "face" if call == "turn_face" else "heel"
        if not wrestler.is_npc:
            raise ValueError("A player's own wrestler turns on their own say")
        if wrestler.alignment == alignment:
            raise ValueError(f"{wrestler.name} is already a {alignment}")
        if not await _on_roster(db, world.id, show.federation_id, wrestler.id):
            raise ValueError("Only your own wrestlers can turn on your show")


async def _quality(db: AsyncSession, wrestler: GameWrestlerDB, content_score: float) -> float:
    from game_service.ticker_query_helpers import get_active_gimmick
    from models.game_models import WrestlerStatsDB
    stats = (await db.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == wrestler.id))).first()
    return promo_judge.combine(content_score, promo_judge.delivery_score(stats, await get_active_gimmick(db, wrestler.id)))


async def _apply_call(db: AsyncSession, world: WorldDB, show: ShowDB, interview: PostMatchInterviewDB,
                wrestler: GameWrestlerDB, target: Optional[GameWrestlerDB], *, source: str,
                log_event: Callable) -> str:
    """Do what the interview asked for, and say what happened in one line."""
    call = interview.call
    quote = interview.content.strip().replace("\n", " ")
    if len(quote) > 160:
        quote = quote[:157].rstrip() + "..."
    reasoning = f"Said after their match at {show.name}: \"{quote}\""
    if call == "call_out" and target is not None:
        intent = await intent_service.create_intent(
            db, world.id, wrestler.id, "challenge", world.current_game_date,
            federation_id=show.federation_id, target_wrestler_id=target.id,
            payload={"reasoning": reasoning, "interview_id": interview.id},
            source=source, enforce_caps=(source == "agent"),
        )
        interview.intent_id = intent.id if intent else None
        log_event("call_out", f"{wrestler.name} called out {target.name} after their match at {show.name}",
                  [wrestler.id, target.id], 6)
        return (f"{wrestler.name}'s challenge to {target.name} is in the Locker Room"
                if intent else f"{wrestler.name} called out {target.name}, but already has too many open requests")
    if call == "title_shot":
        title = await _title_for(db, world, show.federation_id, wrestler)
        if title is None:
            return "No title left to demand a shot at"
        interview.championship_id = title.id
        intent = await intent_service.create_intent(
            db, world.id, wrestler.id, "title_shot", world.current_game_date,
            federation_id=show.federation_id, championship_id=title.id,
            payload={"reasoning": reasoning, "interview_id": interview.id},
            source=source, enforce_caps=(source == "agent"),
        )
        interview.intent_id = intent.id if intent else None
        log_event("title_demand", f"{wrestler.name} demanded a shot at the {title.name} after their match at {show.name}",
                  [wrestler.id], 6)
        return (f"{wrestler.name}'s demand for a {title.name} shot is in the Locker Room"
                if intent else f"{wrestler.name} demanded a {title.name} shot, but already has too many open requests")
    if call in ("turn_face", "turn_heel"):
        from core_engine.match_aftermath import execute_alignment_turn
        alignment = "face" if call == "turn_face" else "heel"
        turn = execute_alignment_turn(db, wrestler, alignment, world.current_game_date)
        return turn.description if turn is not None else f"{wrestler.name} turned {alignment}"
    return ""


def _settle(db: AsyncSession, interview: PostMatchInterviewDB, wrestler: GameWrestlerDB) -> None:
    if interview.quality is None:
        return
    if interview.quality >= GOOD_QUALITY:
        wrestler.popularity = min(100, (wrestler.popularity or 0) + GOOD_POP)
    elif interview.quality < BAD_QUALITY:
        wrestler.popularity = max(0, (wrestler.popularity or 0) + BAD_POP)


async def cut(db: AsyncSession, world: WorldDB, show: ShowDB, *, match_id: str, wrestler_id: str, content: str,
        call: str = "none", target_wrestler_id: Optional[str] = None,
        log_event: Callable) -> PostMatchInterviewDB:
    """A promoter's interview after a match on their own show: judged, then acted on."""
    content = (content or "").strip()
    if len(content) < MIN_CHARS:
        raise ValueError(f"Write at least {MIN_CHARS} characters")
    if len(content) > MAX_CHARS:
        raise ValueError(f"Keep it under {MAX_CHARS} characters")
    match = await db.get(MatchDB, match_id)
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if match is None or wrestler is None or wrestler.world_id != world.id:
        raise ValueError("That match or wrestler isn't in this world")
    target = await db.get(GameWrestlerDB, target_wrestler_id) if target_wrestler_id else None
    if target is not None and target.world_id != world.id:
        target = None
    call = call or "none"
    await _check(db, world, show, match, wrestler, call, target)
    verdict = promo_judge.judge(content, await promo_judge.build_context(db, wrestler, target))
    interview = PostMatchInterviewDB(
        world_id=world.id, federation_id=show.federation_id, show_id=show.id, match_id=match.id,
        wrestler_id=wrestler.id, call=call, target_wrestler_id=target.id if call == "call_out" else None,
        content=content, content_score=verdict.score, quality=await _quality(db, wrestler, verdict.score),
        verdict_reason=verdict.reason, written_by="player", game_date=str(world.current_game_date),
    )
    db.add(interview)
    await db.flush()
    _settle(db, interview, wrestler)
    interview.outcome = await _apply_call(db, world, show, interview, wrestler, target,
                                    source="player", log_event=log_event) or None
    log_event("post_match_interview",
              f"{wrestler.name} spoke after their match at {show.name} ({interview.quality:.1f} of 5)",
              [wrestler.id], 4)
    return interview


# -- AI words -----------------------------------------------------------------

def _template(wrestler: GameWrestlerDB, match: MatchDB, call: str, target: Optional[GameWrestlerDB],
              title: Optional[ChampionshipDB], pick: random.Random) -> str:
    won = match.winner_id == wrestler.id
    opener = pick.choice([
        "Tonight I proved exactly who I am.",
        "You all saw it. Nobody does it like me.",
        "That's how it's done in this ring.",
    ]) if won else pick.choice([
        "Tonight didn't go my way, and I'm not hiding from that.",
        "I came up short, but I'm a long way from finished.",
        "Go ahead and count me out. People always do.",
    ])
    if call == "call_out" and target is not None:
        tail = f" {target.name}, I'm talking to you. Next time, it's you and me."
    elif call == "title_shot" and title is not None:
        tail = f" And the {title.name}? I've earned my shot, and I want it."
    else:
        tail = pick.choice([" Remember my name.", " This is only the start.", " See you next week."])
    line = opener + tail
    if wrestler.catchphrase:
        line += f" {wrestler.catchphrase}"
    return line


def _ai_words(db: AsyncSession, world: WorldDB, show: ShowDB, match: MatchDB, wrestler: GameWrestlerDB,
              call: str, target: Optional[GameWrestlerDB], title: Optional[ChampionshipDB],
              pick: random.Random, *, use_llm: bool) -> tuple[str, bool]:
    """The interview text: the LLM when allowed (and use_llm), the template otherwise. Returns (text, from_llm)."""
    fallback = _template(wrestler, match, call, target, title, pick)
    if not use_llm:
        return fallback, False
    from game_service.character_agent import _llm_call
    parts = [
        f"Wrestler: {wrestler.name} ({wrestler.alignment or 'tweener'}, pronouns {divisions.pronouns(wrestler)})",
        f"Gimmick: {wrestler.gimmick or 'none'}",
        f"Catchphrase: {wrestler.catchphrase or 'none'}",
        f"Show: {show.name}",
        f"Result: they {_result_line(match, wrestler.id)} a {match.match_type} match",
    ]
    if call == "call_out" and target is not None:
        parts.append(f"Call out: {target.name}")
    if call == "title_shot" and title is not None:
        parts.append(f"Demand a shot at: {title.name}")
    if call == "turn_heel":
        parts.append("Announce that they are turning their back on the fans.")
    if call == "turn_face":
        parts.append("Announce that they are done being a villain and stand with the fans.")
    text = _llm_call(SYSTEM_PROMPT, "\n".join(parts), "", temperature=0.9,
                     max_tokens=AI_MAX_TOKENS, feature=FEATURE)
    text = (text or "").strip().strip('"')
    if len(text) < MIN_CHARS:
        return fallback, False
    return text[:MAX_CHARS], True


async def draft(db: AsyncSession, world: WorldDB, show: ShowDB, *, match_id: str, wrestler_id: str,
          call: str = "none", target_wrestler_id: Optional[str] = None) -> Dict[str, Any]:
    """Words a promoter can edit before cutting the interview. Nothing is saved."""
    match = await db.get(MatchDB, match_id)
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if match is None or wrestler is None or wrestler.world_id != world.id:
        raise ValueError("That match or wrestler isn't in this world")
    target = await db.get(GameWrestlerDB, target_wrestler_id) if target_wrestler_id else None
    if target is not None and target.world_id != world.id:
        target = None
    call = call or "none"
    await _check(db, world, show, match, wrestler, call, target)
    title = await _title_for(db, world, show.federation_id, wrestler) if call == "title_shot" else None
    from models import ids
    pick = random.Random(":".join(ids.stable_key(v) for v in (show.id, match.id, wrestler.id)) + f":{call}")
    text, from_llm = _ai_words(db, world, show, match, wrestler, call, target, title, pick, use_llm=True)
    return {"content": text, "written_by": "ai" if from_llm else "template"}


def _ai_rng(world: WorldDB, show: ShowDB) -> random.Random:
    from game_service import rng
    from models import ids
    seed = rng.world_seed(world)
    base = rng.derive(seed, f"interview:{ids.stable_key(show.id)}") if seed is not None else None
    return random.Random(base) if base is not None else random.Random()


async def ai_after_show(db: AsyncSession, world: WorldDB, show: ShowDB, segments: List[ShowSegmentDB],
                  log_event: Callable) -> Optional[PostMatchInterviewDB]:
    """An AI promotion's main-event winner sometimes speaks after the show."""
    fed = await db.get(GameFederationDB, show.federation_id)
    if fed is None or not fed.is_npc:
        return None
    match_segments = [s for s in segments if s.segment_type == "match" and s.match_id and s.is_completed]
    if not match_segments:
        return None
    main = max(match_segments, key=lambda s: s.position)
    match = await db.get(MatchDB, main.match_id)
    if match is None or not match.is_completed or not match.winner_id:
        return None
    if (await db.execute(select(PostMatchInterviewDB.id).filter_by(match_id=match.id))).first() is not None:
        return None
    pick = _ai_rng(world, show)
    if pick.random() >= AI_CHANCE:
        return None
    wrestler = await db.get(GameWrestlerDB, match.winner_id)
    if wrestler is None:
        return None
    call, target, title = "none", None, None
    if pick.random() < AI_TITLE_SHOT_CHANCE:
        title = await _title_for(db, world, show.federation_id, wrestler)
        if title is not None and title.current_holder_id:
            call = "title_shot"
        else:
            title = None
    if call == "none":
        mixed = divisions.intergender(world)
        others = [w for w in await _roster(db, world.id, show.federation_id)
                  if w.id != wrestler.id and divisions.can_face(wrestler, w, mixed)]
        target = intent_service._pick_above(wrestler, others)
        if target is not None:
            call = "call_out"
    text, from_llm = _ai_words(db, world, show, match, wrestler, call, target, title, pick,
                               use_llm=show.show_type == "ppv")
    verdict = promo_judge.rules_verdict(text, await promo_judge.build_context(db, wrestler, target))
    interview = PostMatchInterviewDB(
        world_id=world.id, federation_id=show.federation_id, show_id=show.id, match_id=match.id,
        wrestler_id=wrestler.id, call=call, target_wrestler_id=target.id if target else None,
        content=text, content_score=verdict.score, quality=await _quality(db, wrestler, verdict.score),
        verdict_reason=verdict.reason, written_by="ai" if from_llm else "template",
        game_date=str(show.game_date),
    )
    db.add(interview)
    await db.flush()
    _settle(db, interview, wrestler)
    interview.outcome = await _apply_call(db, world, show, interview, wrestler, target,
                                    source="agent", log_event=log_event) or None
    quote = text if len(text) <= 200 else text[:197].rstrip() + "..."
    log_event("post_match_interview", f"{wrestler.name} after the main event at {show.name}: \"{quote}\"",
              [wrestler.id], 5)
    return interview


# -- Reading -------------------------------------------------------------------

async def serialize(db: AsyncSession, interview: PostMatchInterviewDB) -> Dict[str, Any]:
    wrestler = await db.get(GameWrestlerDB, interview.wrestler_id)
    target = await db.get(GameWrestlerDB, interview.target_wrestler_id) if interview.target_wrestler_id else None
    title = await db.get(ChampionshipDB, interview.championship_id) if interview.championship_id else None
    return {
        "id": interview.id,
        "show_id": interview.show_id,
        "match_id": interview.match_id,
        "wrestler_id": interview.wrestler_id,
        "wrestler_name": wrestler.name if wrestler else None,
        "call": interview.call,
        "target_wrestler_id": interview.target_wrestler_id,
        "target_name": target.name if target else None,
        "championship_name": title.name if title else None,
        "content": interview.content,
        "content_score": interview.content_score,
        "quality": interview.quality,
        "verdict_reason": interview.verdict_reason,
        "written_by": interview.written_by,
        "outcome": interview.outcome,
        "game_date": interview.game_date,
    }


async def for_show(db: AsyncSession, show: ShowDB) -> List[Dict[str, Any]]:
    rows = list((await db.scalars(select(PostMatchInterviewDB).filter_by(show_id=show.id).order_by(PostMatchInterviewDB.created_at))).all())
    return [await serialize(db, r) for r in rows]
