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

from sqlalchemy.orm import Session

from game_service import promo_craft_service, promo_delivery, promo_judge
from game_service.promo_service import generate_promo
from game_service.ticker_query_helpers import get_wrestler_federation
from models.game_models import GameWrestlerDB, PlayerDB, PromoBattleDB, PromoDB, WorldDB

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


def _player(db: Session, world_id: str, user_id: str) -> Optional[PlayerDB]:
    return db.query(PlayerDB).filter(
        PlayerDB.world_id == world_id, PlayerDB.user_id == user_id, PlayerDB.is_active,
    ).first()


def _wrestler(db: Session, world_id: str, wrestler_id: str) -> GameWrestlerDB:
    w = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id, GameWrestlerDB.world_id == world_id,
    ).first()
    if not w:
        raise PromoBattleError("Wrestler not found")
    return w


def speakers_for(db: Session, wrestler: GameWrestlerDB) -> List[PlayerDB]:
    """Players who may speak for a wrestler: their own player, or their promoter."""
    players = db.query(PlayerDB).filter(
        PlayerDB.world_id == wrestler.world_id, PlayerDB.is_active,
    ).all()
    fed = get_wrestler_federation(db, wrestler.id)
    out = []
    for p in players:
        if p.player_type == "wrestler" and p.wrestler_id == wrestler.id:
            out.append(p)
        elif p.player_type == "promoter" and fed is not None and p.federation_id == fed.id:
            out.append(p)
    return out


def can_speak_for(db: Session, user_id: str, wrestler: GameWrestlerDB) -> bool:
    return any(p.user_id == user_id for p in speakers_for(db, wrestler))


def _verdict_text(winner: Optional[GameWrestlerDB], a: GameWrestlerDB, b: GameWrestlerDB,
                  a_reason: str, b_reason: str) -> str:
    if winner is None:
        return f"Too close to call. {a.name}: {a_reason} {b.name}: {b_reason}"
    loser = b if winner.id == a.id else a
    win_reason = a_reason if winner.id == a.id else b_reason
    return f"{winner.name} won the exchange with {loser.name}. {win_reason}"


def _shared_story_heat(db: Session, a_id: str, b_id: str) -> List[str]:
    names = []
    for story in promo_judge.contested_storylines(db, a_id, b_id):
        story.heat = min(100, (story.heat or 0) + STORY_HEAT)
        names.append(story.name)
    return names


def _morale(wrestler: GameWrestlerDB) -> int:
    """Morale with 50 standing in only when it is unset; 0 is a real value."""
    return 50 if wrestler.morale is None else wrestler.morale


def _claim(db: Session, battle: PromoBattleDB, status: str) -> bool:
    """Move an open battle to ``status`` in one conditional update.

    Two requests can both read a battle as open; only one of them wins this
    update, so a battle is settled once even when answers arrive together.
    """
    claimed = db.query(PromoBattleDB).filter(
        PromoBattleDB.id == battle.id, PromoBattleDB.status == "open",
    ).update({PromoBattleDB.status: status}, synchronize_session=False)
    db.refresh(battle)
    return claimed == 1


def _apply(db: Session, battle: PromoBattleDB, winner: Optional[GameWrestlerDB],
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
    craft = promo_craft_service.after_battle(
        db, winner.id if winner else None, loser.id if loser else None,
        battle.challenger_wrestler_id, battle.opponent_wrestler_id)
    if craft:
        effects["promo_craft"] = craft
    stories = _shared_story_heat(db, battle.challenger_wrestler_id, battle.opponent_wrestler_id)
    if stories:
        effects["storyline_heat"] = {"amount": STORY_HEAT, "storylines": stories}
    return effects


def _judge_promo(db: Session, promo: PromoDB, speaker: GameWrestlerDB,
                 target: GameWrestlerDB) -> promo_judge.Verdict:
    """The promo's content verdict; a written promo already carries one."""
    if promo.judge_score is not None:
        return promo_judge.Verdict(promo.judge_score, promo.judge_reason or "", promo.judge_source or "rules")
    verdict = promo_judge.judge(promo.content, promo_judge.build_context(db, speaker, target))
    promo.judge_score, promo.judge_reason, promo.judge_source = verdict.score, verdict.reason, verdict.source
    return verdict


def _add_delivery(db: Session, promo: PromoDB, speaker: GameWrestlerDB, target: GameWrestlerDB,
                  spoken: Optional[Dict]) -> None:
    """A promo said into the mic is also judged on its pace and pauses (promo_delivery)."""
    if not spoken:
        return
    words = _judge_promo(db, promo, speaker, target)
    worth, said = promo_delivery.verdict(len(promo.content.split()), spoken["seconds"], spoken["pauses"])
    promo.judge_score = round(max(0.0, min(5.0, words.score + worth)), 2)
    promo.judge_reason = f"{words.reason} {said}".strip()


def _settle(db: Session, battle: PromoBattleDB) -> PromoBattleDB:
    a = _wrestler(db, battle.world_id, battle.challenger_wrestler_id)
    b = _wrestler(db, battle.world_id, battle.opponent_wrestler_id)
    va = _judge_promo(db, battle.challenger_promo, a, b)
    vb = _judge_promo(db, battle.response_promo, b, a)
    battle.challenger_score, battle.opponent_score = va.score, vb.score
    if abs(va.score - vb.score) < DRAW_MARGIN:
        winner, loser = None, None
    elif va.score > vb.score:
        winner, loser = a, b
    else:
        winner, loser = b, a
    battle.winner_wrestler_id = winner.id if winner else None
    battle.verdict = _verdict_text(winner, a, b, va.reason, vb.reason)
    battle.effects = _apply(db, battle, winner, loser)
    battle.status = "judged"
    db.flush()
    return battle


def start_battle(db: Session, world: WorldDB, user_id: str, challenger_id: str,
                 opponent_id: str, content: str, promo_type: str = "in_ring",
                 spoken: Optional[Dict] = None) -> PromoBattleDB:
    """Open a battle with a written promo; an unvoiced rival answers straight away."""
    content = (content or "").strip()
    if not content:
        raise PromoBattleError("Write the promo first")
    if challenger_id == opponent_id:
        raise PromoBattleError("A wrestler can't battle themselves")
    challenger = _wrestler(db, world.id, challenger_id)
    opponent = _wrestler(db, world.id, opponent_id)
    if not can_speak_for(db, user_id, challenger):
        raise PromoBattleError("You don't speak for that wrestler")
    if can_speak_for(db, user_id, opponent):
        raise PromoBattleError("You speak for both wrestlers; pick a rival someone else speaks for")
    if db.query(PromoBattleDB).filter(
            PromoBattleDB.world_id == world.id, PromoBattleDB.status == "open",
            PromoBattleDB.challenger_wrestler_id.in_([challenger_id, opponent_id]),
            PromoBattleDB.opponent_wrestler_id.in_([challenger_id, opponent_id])).first():
        raise PromoBattleError("These two already have a battle waiting for an answer")

    promo = generate_promo(
        db, world.id, challenger_id, target_wrestler_id=opponent_id, promo_type=promo_type,
        game_date=world.current_game_date, is_player_written=True, player_content=content,
    )
    _add_delivery(db, promo, challenger, opponent, spoken)
    tick = world.current_tick or 0
    battle = PromoBattleDB(
        world_id=world.id, challenger_wrestler_id=challenger_id, opponent_wrestler_id=opponent_id,
        challenger_promo_id=promo.id, status="open", started_tick=tick,
        expires_tick=tick + ANSWER_DAYS, game_date=world.current_game_date,
    )
    db.add(battle)
    db.flush()

    if not speakers_for(db, opponent):
        answer = generate_promo(
            db, world.id, opponent_id, target_wrestler_id=challenger_id, promo_type=promo_type,
            game_date=world.current_game_date,
        )
        battle.response_promo_id = answer.id
        db.flush()
        db.refresh(battle)
        _settle(db, battle)
    return battle


def respond(db: Session, world: WorldDB, user_id: str, battle_id: str, content: str,
            spoken: Optional[Dict] = None) -> PromoBattleDB:
    battle = get_battle(db, world.id, battle_id)
    if battle.status != "open":
        raise PromoBattleError("This battle is already settled")
    content = (content or "").strip()
    if not content:
        raise PromoBattleError("Write the answer first")
    opponent = _wrestler(db, world.id, battle.opponent_wrestler_id)
    if not can_speak_for(db, user_id, opponent):
        raise PromoBattleError("You don't speak for that wrestler")
    if not _claim(db, battle, "judged"):
        raise PromoBattleError("This battle is already settled")
    answer = generate_promo(
        db, world.id, opponent.id, target_wrestler_id=battle.challenger_wrestler_id,
        promo_type=battle.challenger_promo.promo_type or "in_ring",
        game_date=world.current_game_date, is_player_written=True, player_content=content,
    )
    battle.response_promo_id = answer.id
    _add_delivery(db, answer, opponent, _wrestler(db, world.id, battle.challenger_wrestler_id), spoken)
    db.flush()
    db.refresh(battle)
    return _settle(db, battle)


def expire_battles(db: Session, world: WorldDB) -> List[PromoBattleDB]:
    """Battles nobody answered in time go to the challenger."""
    tick = world.current_tick or 0
    stale = db.query(PromoBattleDB).filter(
        PromoBattleDB.world_id == world.id, PromoBattleDB.status == "open",
        PromoBattleDB.expires_tick <= tick,
    ).all()
    expired = []
    for battle in stale:
        if not _claim(db, battle, "expired"):
            continue  # answered while we were looking
        a = _wrestler(db, world.id, battle.challenger_wrestler_id)
        b = _wrestler(db, world.id, battle.opponent_wrestler_id)
        battle.winner_wrestler_id = a.id
        battle.verdict = f"{b.name} never answered {a.name}, so {a.name} takes it."
        battle.effects = _apply(db, battle, a, b)
        expired.append(battle)
    db.flush()
    return expired


def get_battle(db: Session, world_id: str, battle_id: str) -> PromoBattleDB:
    battle = db.query(PromoBattleDB).filter(
        PromoBattleDB.id == battle_id, PromoBattleDB.world_id == world_id,
    ).first()
    if not battle:
        raise PromoBattleError("Promo battle not found")
    return battle


def list_battles(db: Session, world_id: str, wrestler_id: Optional[str] = None,
                 limit: int = 30) -> List[PromoBattleDB]:
    q = db.query(PromoBattleDB).filter(PromoBattleDB.world_id == world_id)
    if wrestler_id:
        q = q.filter((PromoBattleDB.challenger_wrestler_id == wrestler_id)
                     | (PromoBattleDB.opponent_wrestler_id == wrestler_id))
    return q.order_by(PromoBattleDB.created_at.desc()).limit(limit).all()


def describe(db: Session, battle: PromoBattleDB, user_id: Optional[str] = None) -> Dict:
    a = db.get(GameWrestlerDB, battle.challenger_wrestler_id)
    b = db.get(GameWrestlerDB, battle.opponent_wrestler_id)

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
        "challenger_promo": promo_out(battle.challenger_promo),
        "response_promo": promo_out(battle.response_promo),
        "challenger_score": battle.challenger_score,
        "opponent_score": battle.opponent_score,
        "winner_wrestler_id": battle.winner_wrestler_id,
        "verdict": battle.verdict,
        "effects": battle.effects,
        "started_tick": battle.started_tick,
        "expires_tick": battle.expires_tick,
        "game_date": battle.game_date,
        "you_can_answer": bool(
            user_id and battle.status == "open" and b is not None and can_speak_for(db, user_id, b)
        ),
    }
