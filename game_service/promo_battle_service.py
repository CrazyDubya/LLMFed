"""Promo battles: two wrestlers trade promos and the words decide the winner.

A battle opens when someone who speaks for a wrestler (the wrestler's own
player, or the promoter who holds the wrestler's contract) writes a promo
aimed at a rival. If a person speaks for the rival, they have
``ANSWER_DAYS`` game days to write the answer; otherwise the rival's own voice
answers at once from the promo generator. The promo judge scores both sets of
words on the same scale and the higher score wins.

What a win changes (the player's choice, settled Dec 2026): heat, morale and
popularity only. ``SWAYS_MATCHES`` stays False, so the match engine alone
judges matches; flipping it on is the one-line switch that would also give
the winner an edge in their next match.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional


from game_service import promo_judge
from game_service.promo_service import generate_promo
from game_service.ticker_query_helpers import get_wrestler_federation
from models.game_models import GameWrestlerDB, PlayerDB, PromoBattleDB, PromoDB, WorldDB
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

ANSWER_DAYS = 7
DRAW_MARGIN = 0.2
SWAYS_MATCHES = False

WIN_POPULARITY = 2
WIN_MORALE = 3
LOSS_MORALE = -2
STORY_HEAT = 5


class PromoBattleError(ValueError):
    """A battle request that can't go ahead (bad wrestler, wrong side, wrong state)."""


@dataclass
class Side:
    wrestler: GameWrestlerDB
    human: bool  # a player in this world speaks for this wrestler


async def _player(db: AsyncSession, world_id: str, user_id: str) -> Optional[PlayerDB]:
    return (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id, PlayerDB.is_active))).first()


async def _wrestler(db: AsyncSession, world_id: str, wrestler_id: str) -> GameWrestlerDB:
    w = (await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id == wrestler_id, GameWrestlerDB.world_id == world_id))).first()
    if not w:
        raise PromoBattleError("Wrestler not found")
    return w


async def speakers_for(db: AsyncSession, wrestler: GameWrestlerDB) -> List[PlayerDB]:
    """Players who may speak for a wrestler: their own player, or their promoter."""
    players = list((await db.scalars(select(PlayerDB).where(PlayerDB.world_id == wrestler.world_id, PlayerDB.is_active))).all())
    fed = await get_wrestler_federation(db, wrestler.id)
    out = []
    for p in players:
        if p.player_type == "wrestler" and p.wrestler_id == wrestler.id:
            out.append(p)
        elif p.player_type == "promoter" and fed is not None and p.federation_id == fed.id:
            out.append(p)
    return out


async def can_speak_for(db: AsyncSession, user_id: str, wrestler: GameWrestlerDB) -> bool:
    return any(p.user_id == user_id for p in await speakers_for(db, wrestler))


def _verdict_text(winner: Optional[GameWrestlerDB], a: GameWrestlerDB, b: GameWrestlerDB,
                  a_reason: str, b_reason: str) -> str:
    if winner is None:
        return f"Too close to call. {a.name}: {a_reason} {b.name}: {b_reason}"
    loser = b if winner.id == a.id else a
    win_reason = a_reason if winner.id == a.id else b_reason
    return f"{winner.name} won the exchange with {loser.name}. {win_reason}"


async def _shared_story_heat(db: AsyncSession, a_id: str, b_id: str) -> List[str]:
    names = []
    for story in await promo_judge.contested_storylines(db, a_id, b_id):
        story.heat = min(100, (story.heat or 0) + STORY_HEAT)
        names.append(story.name)
    return names


def _morale(wrestler: GameWrestlerDB) -> int:
    """Morale with 50 standing in only when it is unset; 0 is a real value."""
    return 50 if wrestler.morale is None else wrestler.morale


async def _claim(db: AsyncSession, battle: PromoBattleDB, status: str) -> bool:
    """Move an open battle to ``status`` in one conditional update.

    Two requests can both read a battle as open; only one of them wins this
    update, so a battle is settled once even when answers arrive together.
    """
    claimed = (await db.execute(update(PromoBattleDB).where(PromoBattleDB.id == battle.id, PromoBattleDB.status == "open").values({PromoBattleDB.status: status}).execution_options(synchronize_session=False))).rowcount
    await db.refresh(battle)
    return claimed == 1


async def _apply(db: AsyncSession, battle: PromoBattleDB, winner: Optional[GameWrestlerDB],
           loser: Optional[GameWrestlerDB]) -> Dict:
    effects: Dict = {"sways_matches": SWAYS_MATCHES}
    if winner is not None and loser is not None:
        winner.popularity = max(0, min(100, (winner.popularity or 0) + WIN_POPULARITY))
        winner.morale = max(0, min(100, _morale(winner) + WIN_MORALE))
        loser.morale = max(0, min(100, _morale(loser) + LOSS_MORALE))
        effects.update({
            "winner": {"popularity": WIN_POPULARITY, "morale": WIN_MORALE},
            "loser": {"morale": LOSS_MORALE},
        })
    stories = await _shared_story_heat(db, battle.challenger_wrestler_id, battle.opponent_wrestler_id)
    if stories:
        effects["storyline_heat"] = {"amount": STORY_HEAT, "storylines": stories}
    return effects


async def _judge_promo(db: AsyncSession, promo: PromoDB, speaker: GameWrestlerDB,
                 target: GameWrestlerDB) -> promo_judge.Verdict:
    """The promo's content verdict; a written promo already carries one."""
    if promo.judge_score is not None:
        return promo_judge.Verdict(promo.judge_score, promo.judge_reason or "", promo.judge_source or "rules")
    verdict = promo_judge.judge(promo.content, await promo_judge.build_context(db, speaker, target))
    promo.judge_score, promo.judge_reason, promo.judge_source = verdict.score, verdict.reason, verdict.source
    return verdict


async def _settle(db: AsyncSession, battle: PromoBattleDB) -> PromoBattleDB:
    a = await _wrestler(db, battle.world_id, battle.challenger_wrestler_id)
    b = await _wrestler(db, battle.world_id, battle.opponent_wrestler_id)
    challenger_promo = await db.get(PromoDB, battle.challenger_promo_id)
    response_promo = await db.get(PromoDB, battle.response_promo_id) if battle.response_promo_id else None
    va = await _judge_promo(db, challenger_promo, a, b)
    vb = await _judge_promo(db, response_promo, b, a)
    battle.challenger_score, battle.opponent_score = va.score, vb.score
    if abs(va.score - vb.score) < DRAW_MARGIN:
        winner, loser = None, None
    elif va.score > vb.score:
        winner, loser = a, b
    else:
        winner, loser = b, a
    battle.winner_wrestler_id = winner.id if winner else None
    battle.verdict = _verdict_text(winner, a, b, va.reason, vb.reason)
    battle.effects = await _apply(db, battle, winner, loser)
    battle.status = "judged"
    await db.flush()
    return battle


async def start_battle(db: AsyncSession, world: WorldDB, user_id: str, challenger_id: str,
                 opponent_id: str, content: str, promo_type: str = "in_ring") -> PromoBattleDB:
    """Open a battle with a written promo; an unvoiced rival answers straight away."""
    content = (content or "").strip()
    if not content:
        raise PromoBattleError("Write the promo first")
    if challenger_id == opponent_id:
        raise PromoBattleError("A wrestler can't battle themselves")
    challenger = await _wrestler(db, world.id, challenger_id)
    opponent = await _wrestler(db, world.id, opponent_id)
    if not await can_speak_for(db, user_id, challenger):
        raise PromoBattleError("You don't speak for that wrestler")
    if await can_speak_for(db, user_id, opponent):
        raise PromoBattleError("You speak for both wrestlers; pick a rival someone else speaks for")
    if (await db.scalars(select(PromoBattleDB).where(PromoBattleDB.world_id == world.id, PromoBattleDB.status == "open", PromoBattleDB.challenger_wrestler_id.in_([challenger_id, opponent_id]), PromoBattleDB.opponent_wrestler_id.in_([challenger_id, opponent_id])))).first():
        raise PromoBattleError("These two already have a battle waiting for an answer")

    promo = await generate_promo(
        db, world.id, challenger_id, target_wrestler_id=opponent_id, promo_type=promo_type,
        game_date=world.current_game_date, is_player_written=True, player_content=content,
    )
    tick = world.current_tick or 0
    battle = PromoBattleDB(
        world_id=world.id, challenger_wrestler_id=challenger_id, opponent_wrestler_id=opponent_id,
        challenger_promo_id=promo.id, status="open", started_tick=tick,
        expires_tick=tick + ANSWER_DAYS, game_date=world.current_game_date,
    )
    db.add(battle)
    await db.flush()

    if not await speakers_for(db, opponent):
        answer = await generate_promo(
            db, world.id, opponent_id, target_wrestler_id=challenger_id, promo_type=promo_type,
            game_date=world.current_game_date,
        )
        battle.response_promo_id = answer.id
        await db.flush()
        await db.refresh(battle)
        await _settle(db, battle)
    return battle


async def respond(db: AsyncSession, world: WorldDB, user_id: str, battle_id: str, content: str) -> PromoBattleDB:
    battle = await get_battle(db, world.id, battle_id)
    if battle.status != "open":
        raise PromoBattleError("This battle is already settled")
    content = (content or "").strip()
    if not content:
        raise PromoBattleError("Write the answer first")
    opponent = await _wrestler(db, world.id, battle.opponent_wrestler_id)
    if not await can_speak_for(db, user_id, opponent):
        raise PromoBattleError("You don't speak for that wrestler")
    if not await _claim(db, battle, "judged"):
        raise PromoBattleError("This battle is already settled")
    challenger_promo = await db.get(PromoDB, battle.challenger_promo_id)
    answer = await generate_promo(
        db, world.id, opponent.id, target_wrestler_id=battle.challenger_wrestler_id,
        promo_type=(challenger_promo.promo_type if challenger_promo else None) or "in_ring",
        game_date=world.current_game_date, is_player_written=True, player_content=content,
    )
    battle.response_promo_id = answer.id
    await db.flush()
    await db.refresh(battle)
    return await _settle(db, battle)


async def expire_battles(db: AsyncSession, world: WorldDB) -> List[PromoBattleDB]:
    """Battles nobody answered in time go to the challenger."""
    tick = world.current_tick or 0
    stale = list((await db.scalars(select(PromoBattleDB).where(PromoBattleDB.world_id == world.id, PromoBattleDB.status == "open", PromoBattleDB.expires_tick <= tick))).all())
    expired = []
    for battle in stale:
        if not await _claim(db, battle, "expired"):
            continue  # answered while we were looking
        a = await _wrestler(db, world.id, battle.challenger_wrestler_id)
        b = await _wrestler(db, world.id, battle.opponent_wrestler_id)
        battle.winner_wrestler_id = a.id
        battle.verdict = f"{b.name} never answered {a.name}, so {a.name} takes it."
        battle.effects = await _apply(db, battle, a, b)
        expired.append(battle)
    await db.flush()
    return expired


async def get_battle(db: AsyncSession, world_id: str, battle_id: str) -> PromoBattleDB:
    battle = (await db.scalars(select(PromoBattleDB).where(PromoBattleDB.id == battle_id, PromoBattleDB.world_id == world_id))).first()
    if not battle:
        raise PromoBattleError("Promo battle not found")
    return battle


async def list_battles(db: AsyncSession, world_id: str, wrestler_id: Optional[str] = None,
                 limit: int = 30) -> List[PromoBattleDB]:
    stmt = select(PromoBattleDB).where(PromoBattleDB.world_id == world_id)
    if wrestler_id:
        stmt = stmt.where((PromoBattleDB.challenger_wrestler_id == wrestler_id)
                          | (PromoBattleDB.opponent_wrestler_id == wrestler_id))
    return list((await db.scalars(stmt.order_by(PromoBattleDB.created_at.desc()).limit(limit))).all())


async def describe(db: AsyncSession, battle: PromoBattleDB, user_id: Optional[str] = None) -> Dict:
    a = await db.get(GameWrestlerDB, battle.challenger_wrestler_id)
    b = await db.get(GameWrestlerDB, battle.opponent_wrestler_id)
    challenger_promo = await db.get(PromoDB, battle.challenger_promo_id)
    response_promo = await db.get(PromoDB, battle.response_promo_id) if battle.response_promo_id else None

    def promo_out(p: Optional[PromoDB]) -> Optional[Dict]:
        if p is None:
            return None
        return {"id": p.id, "content": p.content, "quality": p.quality_rating,
                "crowd_reaction": p.crowd_reaction, "judge_score": p.judge_score,
                "judge_reason": p.judge_reason, "judge_source": p.judge_source,
                "written_by_player": bool(p.is_player_written)}

    return {
        "id": battle.id,
        "status": battle.status,
        "challenger": {"id": a.id, "name": a.name} if a else None,
        "opponent": {"id": b.id, "name": b.name} if b else None,
        "challenger_promo": promo_out(challenger_promo),
        "response_promo": promo_out(response_promo),
        "challenger_score": battle.challenger_score,
        "opponent_score": battle.opponent_score,
        "winner_wrestler_id": battle.winner_wrestler_id,
        "verdict": battle.verdict,
        "effects": battle.effects,
        "started_tick": battle.started_tick,
        "expires_tick": battle.expires_tick,
        "game_date": battle.game_date,
        "you_can_answer": bool(
            user_id and battle.status == "open" and b is not None and await can_speak_for(db, user_id, b)
        ),
    }
