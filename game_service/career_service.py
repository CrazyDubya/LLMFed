"""
Wrestler career mode: the moves a wrestler player makes for their own career.

- Pitch a new character to the booker. A promoter run by a player decides; an
  AI booker decides at once by how stale the old act is, how often the wrestler
  has changed, and their morale. A free agent's pitch always goes through.
- Hire an agent for contract talks: more room when they counter, for a cut.
- Work hurt: get back on shows before an injury heals, at the risk of making it
  worse each time they wrestle.
- Side gigs once a week for money and popularity, at a cost to condition.
- Post on social media once a day.
- Announce a farewell tour of a set number of matches, then retire.

Random rolls are seeded from the world seed and stable keys, so a replayed
branch makes the same calls.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Callable, Optional


from game_service import rng
from game_service.persona_service import ARCHETYPE_VOICE_STYLES, ARCHETYPES, get_active_gimmick
from models.game_models import (
    CareerMoveDB, CareerProfileDB, ChampionshipHistoryDB, ContractDB, GameFederationDB,
    GameWrestlerDB, GimmickHistoryDB, MatchDB, MatchParticipantDB, PlayerDB, ShowDB,
    ShowSegmentDB, SocialMediaPostDB, WorldDB, WrestlerBackstoryDB, WrestlerStatsDB,
)
from models.ids import stable_key
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

PITCH_COOLDOWN_DAYS = 30
GIG_COOLDOWN_DAYS = 7
APPROVE_AT = 50
ALIGNMENTS = ("face", "heel", "tweener")

AGENTS = {
    "none": {"title": "No agent", "room": None, "fee": 0.0, "put_off": 0.0,
             "detail": "You negotiate yourself."},
    "steady": {"title": "Steady agent", "room": 1.20, "fee": 0.05, "put_off": 0.0,
               "detail": "Gets you up to 20% over an AI promotion's offer when you counter. Takes 5%."},
    "shark": {"title": "Shark agent", "room": 1.30, "fee": 0.10, "put_off": 0.25,
              "detail": "Gets you up to 30% over, but one counter in four puts the promotion off. Takes 10%."},
}

GIGS = {
    "signing": {"title": "Autograph signing", "money": 1500, "popularity": 1, "condition": -3,
                "min_popularity": 0, "hurt_ok": False,
                "detail": "$1,500 and a little popularity. A long day on your feet."},
    "podcast": {"title": "Podcast guest spot", "money": 800, "popularity": 2, "condition": 0,
                "min_popularity": 0, "hurt_ok": True,
                "detail": "$800 and +2 popularity, but one in five goes off the rails."},
    "seminar": {"title": "Training seminar", "money": 1000, "popularity": 0, "condition": -2,
                "min_popularity": 0, "hurt_ok": False,
                "detail": "$1,000, and teaching sharpens your ring psychology."},
    "cameo": {"title": "Movie cameo", "money": 6000, "popularity": 3, "condition": -8,
              "min_popularity": 60, "hurt_ok": False,
              "detail": "$6,000 and +3 popularity. Needs popularity of 60 or more. Hard on the body."},
}
PODCAST_RISK = 0.20

POST_TONES = {
    "hype": "Hype up your next match",
    "callout": "Call someone out",
    "thanks": "Thank the fans",
}

FAREWELL_MIN, FAREWELL_MAX = 0, 10
HURT_BASE_RISK, HURT_RISK_STEP = 0.25, 0.05
HURT_CONDITION_CAP = 60


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, value))


def _days_after(game_date: str, days: int) -> str:
    return (date.fromisoformat(game_date) + timedelta(days=days)).isoformat()


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def _roll(world: WorldDB, label: str) -> float:
    with rng.seeded(rng.world_seed(world), label, world.id):
        return random.random()


async def wrestler_player(db: AsyncSession, world_id: str, user_id: str) -> Optional[PlayerDB]:
    return (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id, PlayerDB.is_active, PlayerDB.player_type == "wrestler"))).first()


async def controls(db: AsyncSession, world_id: str, user_id: str, wrestler_id: str) -> bool:
    player = await wrestler_player(db, world_id, user_id)
    return player is not None and player.wrestler_id == wrestler_id


async def _wrestler(db: AsyncSession, world: WorldDB, wrestler_id: str) -> GameWrestlerDB:
    w = await db.get(GameWrestlerDB, wrestler_id)
    if w is None or w.world_id != world.id:
        raise ValueError("Wrestler not found")
    return w


def _active(w: GameWrestlerDB) -> None:
    if not w.is_active:
        raise ValueError(f"{w.name} has retired.")


async def profile(db: AsyncSession, world: WorldDB, wrestler_id: str) -> CareerProfileDB:
    p = (await db.scalars(select(CareerProfileDB).where(CareerProfileDB.wrestler_id == wrestler_id))).first()
    if p is None:
        p = CareerProfileDB(world_id=world.id, wrestler_id=wrestler_id, agent="none",
                            side_earnings=0, hurt_matches=0)
        db.add(p)
        await db.flush()
    return p


async def _federation_id(db: AsyncSession, wrestler_id: str) -> Optional[str]:
    c = (await db.scalars(select(ContractDB).where(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active"))).first()
    return c.federation_id if c else None


async def _promoter(db: AsyncSession, world_id: str, federation_id: Optional[str]) -> Optional[PlayerDB]:
    if not federation_id:
        return None
    return (await db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.federation_id == federation_id, PlayerDB.is_active, PlayerDB.player_type == "promoter"))).first()


async def _move(db: AsyncSession, world: WorldDB, w: GameWrestlerDB, kind: str, outcome: str,
          detail: Optional[dict] = None, status: str = "done",
          federation_id: Optional[str] = None) -> CareerMoveDB:
    m = CareerMoveDB(world_id=world.id, wrestler_id=w.id, federation_id=federation_id, kind=kind,
                     status=status, detail=detail or {}, outcome=outcome,
                     move_date=world.current_game_date,
                     decided_date=None if status == "pending" else world.current_game_date)
    db.add(m)
    await db.flush()
    return m


async def _last(db: AsyncSession, wrestler_id: str, *kinds: str) -> Optional[CareerMoveDB]:
    return (await db.scalars(select(CareerMoveDB).where(CareerMoveDB.wrestler_id == wrestler_id, CareerMoveDB.kind.in_(kinds)).order_by(CareerMoveDB.move_date.desc(), CareerMoveDB.created_at.desc()))).first()


# ---------------------------------------------------------------------------
# Character pitch
# ---------------------------------------------------------------------------

async def next_pitch_date(db: AsyncSession, wrestler_id: str) -> Optional[str]:
    last = (await db.scalars(select(CareerMoveDB).where(CareerMoveDB.wrestler_id == wrestler_id, CareerMoveDB.kind == "pitch", CareerMoveDB.status != "pending").order_by(CareerMoveDB.decided_date.desc()))).first()
    if last is None or not last.decided_date:
        return None
    return _days_after(last.decided_date, PITCH_COOLDOWN_DAYS)


async def pending_pitch(db: AsyncSession, wrestler_id: str) -> Optional[CareerMoveDB]:
    return (await db.scalars(select(CareerMoveDB).where(CareerMoveDB.wrestler_id == wrestler_id, CareerMoveDB.kind == "pitch", CareerMoveDB.status == "pending"))).first()


def booker_score(world: WorldDB, w: GameWrestlerDB, current: Optional[GimmickHistoryDB]) -> int:
    """How keen an AI booker is on a pitch, 0 to 100. They approve at 50 or more."""
    staleness = (current.staleness or 0) if current else 50
    noise = int((_roll(world, f"career-pitch:{stable_key(w.id)}:{world.current_game_date}") - 0.5) * 30)
    score = 50 + staleness // 2 - 10 * (w.gimmick_changes or 0) + ((w.morale or 50) - 50) // 2 + noise
    return _clamp(score)


async def _apply_pitch(db: AsyncSession, world: WorldDB, w: GameWrestlerDB, detail: dict) -> None:
    today = world.current_game_date
    current = await get_active_gimmick(db, w.id)
    if current is not None:
        current.is_active = False
        current.end_date = today
        current.reason_for_change = "Pitched a new character"
    db.add(GimmickHistoryDB(
        wrestler_id=w.id, gimmick_name=detail["gimmick_name"], archetype=detail["archetype"],
        description=detail["pitch"], origin_narrative=f"Pitched by {w.name} to the booker.",
        alignment=detail["alignment"], voice_style=dict(ARCHETYPE_VOICE_STYLES.get(detail["archetype"], {})),
        visual_identity={}, start_date=today, depth_score=40, effectiveness=50, staleness=0,
        fan_investment=25, is_active=True,
    ))
    w.gimmick = detail["pitch"]
    w.alignment = detail["alignment"]
    w.alignment_momentum = {"face": 20, "heel": -20}.get(detail["alignment"], 0)
    w.gimmick_changes = (w.gimmick_changes or 0) + 1
    w.popularity = _clamp((w.popularity or 50) - 3)
    w.morale = _clamp((w.morale or 50) + 8)


async def pitch(db: AsyncSession, world: WorldDB, wrestler_id: str, gimmick_name: str, archetype: str,
          alignment: str, pitch_text: str, log_event: Callable) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    name, text = (gimmick_name or "").strip(), (pitch_text or "").strip()
    if not name or not text:
        raise ValueError("Give the character a name and a pitch.")
    if archetype not in ARCHETYPES:
        raise ValueError("Pick one of the listed character types.")
    if alignment not in ALIGNMENTS:
        raise ValueError("Pick face, heel or tweener.")
    if await pending_pitch(db, w.id):
        raise ValueError("Your last pitch is still with the booker.")
    wait = await next_pitch_date(db, w.id)
    if wait and world.current_game_date < wait:
        raise ValueError(f"The booker won't hear another pitch until {wait}.")
    detail = {"gimmick_name": name[:100], "archetype": archetype, "alignment": alignment, "pitch": text[:500]}
    fed_id = await _federation_id(db, w.id)
    if await _promoter(db, world.id, fed_id) is not None:
        return await _move(db, world, w, "pitch", "With the promoter.", detail, "pending", fed_id)
    if fed_id is None:
        await _apply_pitch(db, world, w, detail)
        outcome = f"As a free agent, you're now {name}."
        m = await _move(db, world, w, "pitch", outcome, detail, "approved", None)
    else:
        score = booker_score(world, w, await get_active_gimmick(db, w.id))
        detail["booker_score"] = score
        fed = await db.get(GameFederationDB, fed_id)
        fed_name = fed.name if fed else "the promotion"
        if score >= APPROVE_AT:
            await _apply_pitch(db, world, w, detail)
            m = await _move(db, world, w, "pitch", f"The {fed_name} booker loved it. You debut as {name}.",
                      detail, "approved", fed_id)
        else:
            w.morale = _clamp((w.morale or 50) - 5)
            m = await _move(db, world, w, "pitch", f"The {fed_name} booker passed. Try again in a month.",
                      detail, "turned_down", fed_id)
    if m.status == "approved":
        log_event("character_change", f"{w.name} has a new character: {name}.", [w.id], importance=5)
    return m


async def promoter_pitches(db: AsyncSession, world_id: str, federation_id: str) -> list[dict]:
    rows = list((await db.scalars(select(CareerMoveDB).where(CareerMoveDB.world_id == world_id, CareerMoveDB.federation_id == federation_id, CareerMoveDB.kind == "pitch", CareerMoveDB.status == "pending").order_by(CareerMoveDB.move_date))).all())
    out = []
    for m in rows:
        w = await db.get(GameWrestlerDB, m.wrestler_id)
        out.append({"id": m.id, "wrestler_id": m.wrestler_id, "wrestler_name": w.name if w else "",
                    "move_date": m.move_date, **{k: m.detail.get(k) for k in
                                                 ("gimmick_name", "archetype", "alignment", "pitch")}})
    return out


async def decide_pitch(db: AsyncSession, world: WorldDB, federation_id: str, move_id: str, approve: bool,
                 note: Optional[str], log_event: Callable) -> CareerMoveDB:
    m = await db.get(CareerMoveDB, move_id)
    if m is None or m.world_id != world.id or m.kind != "pitch" or m.federation_id != federation_id:
        raise ValueError("Pitch not found")
    if m.status != "pending":
        raise ValueError("That pitch has already been decided.")
    w = await _wrestler(db, world, m.wrestler_id)
    if await _federation_id(db, w.id) != federation_id:
        m.status, m.decided_date = "turned_down", world.current_game_date
        m.outcome = "They left before you decided."
        return m
    note_text = (note or "").strip()[:300]
    m.decided_date = world.current_game_date
    if approve:
        await _apply_pitch(db, world, w, m.detail)
        m.status = "approved"
        m.outcome = "Approved by the promoter." + (f" {note_text}" if note_text else "")
        log_event("character_change", f"{w.name} has a new character: {m.detail['gimmick_name']}.",
                  [w.id], importance=5)
    else:
        w.morale = _clamp((w.morale or 50) - 5)
        m.status = "turned_down"
        m.outcome = "Turned down by the promoter." + (f" {note_text}" if note_text else "")
    return m


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

async def set_agent(db: AsyncSession, world: WorldDB, wrestler_id: str, style: str) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    if style not in AGENTS:
        raise ValueError("Pick one of the listed agents.")
    p = await profile(db, world, w.id)
    if p.agent == style:
        raise ValueError("That's already your agent.")
    p.agent = style
    p.agent_hired_date = world.current_game_date if style != "none" else None
    outcome = "You let your agent go." if style == "none" else f"You hired a {AGENTS[style]['title'].lower()}."
    return await _move(db, world, w, "agent", outcome, {"agent": style})


async def counter_terms(db: AsyncSession, wrestler_id: str, world: Optional[WorldDB], default_room: float) -> tuple[float, bool, float]:
    """For contract talks: (counter room, whether the promotion is put off, agent fee share)."""
    p = (await db.scalars(select(CareerProfileDB).where(CareerProfileDB.wrestler_id == wrestler_id))).first()
    agent = AGENTS.get(p.agent if p else "none", AGENTS["none"])
    if agent["room"] is None:
        return default_room, False, 0.0
    put_off = False
    if agent["put_off"] and world is not None:
        label = f"career-agent:{stable_key(wrestler_id)}:{world.current_game_date}"
        put_off = _roll(world, label) < agent["put_off"]
    return max(default_room, agent["room"]), put_off, agent["fee"]


def agent_fee_line(fee: float, salary: float) -> str:
    return f" Your agent takes {_money(salary * fee)} a week." if fee else ""


# ---------------------------------------------------------------------------
# Working hurt
# ---------------------------------------------------------------------------

async def work_hurt(db: AsyncSession, world: WorldDB, wrestler_id: str) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    today = world.current_game_date
    if not w.is_injured or not w.injury_return_date or w.injury_return_date <= today:
        raise ValueError("You're not hurt.")
    p = await profile(db, world, w.id)
    p.hurt_until, p.hurt_matches = w.injury_return_date, 0
    w.is_injured = False
    w.condition = min(w.condition or 100, HURT_CONDITION_CAP)
    w.morale = _clamp((w.morale or 50) + 3)
    return await _move(db, world, w, "work_hurt",
                 f"You're cleared to wrestle hurt until {p.hurt_until}. Each match could make it worse.",
                 {"until": p.hurt_until})


async def sit_out(db: AsyncSession, world: WorldDB, wrestler_id: str) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    p = await profile(db, world, w.id)
    if not p.hurt_until or p.hurt_until <= world.current_game_date:
        raise ValueError("You're not working hurt.")
    w.is_injured, w.injury_return_date = True, p.hurt_until
    outcome = f"You're resting until {p.hurt_until}."
    p.hurt_until, p.hurt_matches = None, 0
    return await _move(db, world, w, "sit_out", outcome, {})


async def _matches_on(db: AsyncSession, wrestler_id: str, game_date: str) -> int:
    return (await db.scalar(select(func.count()).select_from(select(MatchParticipantDB).join(MatchDB, MatchDB.id == MatchParticipantDB.match_id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(MatchParticipantDB.wrestler_id == wrestler_id, MatchDB.is_completed, ShowDB.game_date == game_date).subquery())) or 0)


# ---------------------------------------------------------------------------
# Side gigs and posts
# ---------------------------------------------------------------------------

async def next_gig_date(db: AsyncSession, wrestler_id: str) -> Optional[str]:
    last = await _last(db, wrestler_id, "gig")
    return _days_after(last.move_date, GIG_COOLDOWN_DAYS) if last else None


async def side_gig(db: AsyncSession, world: WorldDB, wrestler_id: str, kind: str) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    gig = GIGS.get(kind)
    if gig is None:
        raise ValueError("Pick one of the listed gigs.")
    wait = await next_gig_date(db, w.id)
    if wait and world.current_game_date < wait:
        raise ValueError(f"Your next gig can be on {wait}.")
    if w.is_injured and not gig["hurt_ok"]:
        raise ValueError("You're injured. A podcast is the only gig you can do.")
    if (w.popularity or 0) < gig["min_popularity"]:
        raise ValueError(f"Nobody calls for a {gig['title'].lower()} below popularity {gig['min_popularity']}.")
    p = await profile(db, world, w.id)
    money, pop = gig["money"], gig["popularity"]
    outcome = f"{gig['title']}: {_money(money)}"
    if kind == "podcast" and _roll(world, f"career-gig:{stable_key(w.id)}:{world.current_game_date}") < PODCAST_RISK:
        pop = -2
        w.morale = _clamp((w.morale or 50) - 3)
        outcome += ", but you said too much and the clip is everywhere"
    if kind == "seminar":
        stats = (await db.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == w.id))).first()
        if stats is not None:
            stats.psychology = _clamp((stats.psychology or 50) + 1)
            outcome += ", and +1 psychology"
    w.popularity = _clamp((w.popularity or 50) + pop)
    w.condition = _clamp((w.condition or 100) + gig["condition"])
    backstory = (await db.scalars(select(WrestlerBackstoryDB).where(WrestlerBackstoryDB.wrestler_id == w.id))).first()
    if backstory and (backstory.wrestling_motivation or "") == "money":
        w.morale = _clamp((w.morale or 50) + 2)
    p.side_earnings = (p.side_earnings or 0) + money
    outcome += f". Popularity {pop:+d}."
    return await _move(db, world, w, "gig", outcome, {"gig": kind, "money": money, "popularity": pop})


async def posted_today(db: AsyncSession, world: WorldDB, wrestler_id: str) -> bool:
    return (await db.scalars(select(CareerMoveDB).where(CareerMoveDB.wrestler_id == wrestler_id, CareerMoveDB.kind == "post", CareerMoveDB.move_date == world.current_game_date))).first() is not None


async def post(db: AsyncSession, world: WorldDB, wrestler_id: str, text: str, tone: str,
         target_id: Optional[str]) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    body = (text or "").strip()
    if not body:
        raise ValueError("Write something first.")
    if tone not in POST_TONES:
        raise ValueError("Pick one of the listed tones.")
    if await posted_today(db, world, w.id):
        raise ValueError("You've posted today. Fans see more of you tomorrow.")
    target = None
    if tone == "callout":
        if not target_id:
            raise ValueError("Pick who you're calling out.")
        target = await db.get(GameWrestlerDB, target_id)
        if target is None or target.world_id != world.id or not target.is_active or target.id == w.id:
            raise ValueError("Wrestler not found")
    stats = (await db.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == w.id))).first()
    talk = ((stats.charisma or 50) + (stats.mic_skill or 50)) // 2 if stats else 50
    roll = _roll(world, f"career-post:{stable_key(w.id)}:{world.current_game_date}")
    engagement = _clamp(talk // 2 + (w.popularity or 50) // 3 + int(roll * 25))
    controversy = _clamp(35 + int(roll * 30)) if tone == "callout" else 0
    viral = engagement >= 80
    pop = {"hype": 1, "callout": 2, "thanks": 1}[tone] + (3 if viral else 0)
    if tone == "thanks":
        w.morale = _clamp((w.morale or 50) + 2)
    w.popularity = _clamp((w.popularity or 50) + pop)
    db.add(SocialMediaPostDB(
        wrestler_id=w.id, world_id=world.id, game_date=world.current_game_date, content=body[:280],
        post_type="kayfabe", platform="twitter", engagement_score=engagement, controversy_level=controversy,
        target_wrestler_id=target.id if target else None, is_viral=viral,
        fan_reaction="mixed" if tone == "callout" else "positive", popularity_impact=pop,
    ))
    outcome = f"{'It went viral. ' if viral else ''}Engagement {engagement}. Popularity {pop:+d}."
    if target is not None:
        outcome = f"You called out {target.name}. " + outcome
    return await _move(db, world, w, "post", outcome,
                 {"tone": tone, "text": body[:280], "target_id": target.id if target else None,
                  "engagement": engagement, "viral": viral})


# ---------------------------------------------------------------------------
# Legacy, farewell and retirement
# ---------------------------------------------------------------------------

async def _retire(db: AsyncSession, world: WorldDB, w: GameWrestlerDB, log_event: Callable) -> CareerMoveDB:
    from game_service.wrestler_lifecycle_service import compute_legacy_score, retire_wrestler
    await retire_wrestler(db, w, world.current_game_date)
    w.legacy_score = await compute_legacy_score(db, w.id)
    p = await profile(db, world, w.id)
    p.farewell_shows_left, p.hurt_until = None, None
    log_event("retirement", f"{w.name} retires. Legacy score {w.legacy_score}.", [w.id], importance=8)
    return await _move(db, world, w, "retired", f"You've retired with a legacy score of {w.legacy_score}.",
                 {"legacy_score": w.legacy_score})


async def farewell(db: AsyncSession, world: WorldDB, wrestler_id: str, shows: int, log_event: Callable) -> CareerMoveDB:
    w = await _wrestler(db, world, wrestler_id)
    _active(w)
    if not FAREWELL_MIN <= shows <= FAREWELL_MAX:
        raise ValueError(f"A farewell tour runs 1 to {FAREWELL_MAX} matches, or 0 to retire now.")
    p = await profile(db, world, w.id)
    if p.farewell_shows_left:
        raise ValueError("Your farewell tour is already on.")
    if shows == 0:
        return await _retire(db, world, w, log_event)
    p.farewell_announced_date, p.farewell_shows_left = world.current_game_date, shows
    w.popularity = _clamp((w.popularity or 50) + 3)
    log_event("farewell_tour", f"{w.name} announces a farewell tour: {shows} more matches.", [w.id], importance=7)
    return await _move(db, world, w, "farewell", f"Farewell tour on: {shows} matches left. The fans are coming out for you.",
                 {"shows": shows})


async def legacy(db: AsyncSession, w: GameWrestlerDB) -> dict:
    from game_service.lifecycle_constants import HOF_MIN_LEGACY
    from game_service.wrestler_lifecycle_service import compute_legacy_score
    reigns = (await db.scalar(select(func.count()).select_from(ChampionshipHistoryDB).where(ChampionshipHistoryDB.wrestler_id == w.id)) or 0)
    return {"score": await compute_legacy_score(db, w.id), "title_reigns": reigns,
            "years": w.experience_years or 0, "hall_of_famer": bool(w.is_hall_of_famer),
            "hall_of_fame_bar": HOF_MIN_LEGACY}


# ---------------------------------------------------------------------------
# Daily tick
# ---------------------------------------------------------------------------

async def tick(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable) -> list[str]:
    """After the day's shows: working hurt can go wrong, and farewell matches count down."""
    events = []
    for p in list((await db.scalars(select(CareerProfileDB).where(CareerProfileDB.world_id == world.id, (CareerProfileDB.hurt_until.isnot(None)) | (CareerProfileDB.farewell_shows_left > 0)).order_by(CareerProfileDB.wrestler_id))).all()):
        w = await db.get(GameWrestlerDB, p.wrestler_id)
        if w is None or not w.is_active:
            continue
        matches = await _matches_on(db, w.id, game_date)
        if p.hurt_until:
            if p.hurt_until <= game_date:
                p.hurt_until, p.hurt_matches = None, 0
            elif matches:
                p.hurt_matches = (p.hurt_matches or 0) + matches
                w.popularity = _clamp((w.popularity or 50) + 1)
                risk = HURT_BASE_RISK + HURT_RISK_STEP * (p.hurt_matches - 1)
                if _roll(world, f"career-hurt:{stable_key(w.id)}:{game_date}") < risk:
                    extra = 14 + int(_roll(world, f"career-hurt-weeks:{stable_key(w.id)}:{game_date}") * 29)
                    w.is_injured = True
                    w.injury_return_date = _days_after(p.hurt_until, extra)
                    p.hurt_until, p.hurt_matches = None, 0
                    log_event("injury", f"{w.name} made the injury worse working hurt. Out until "
                              f"{w.injury_return_date}.", [w.id], importance=6)
                    await _move(db, world, w, "aggravated",
                          f"You made it worse. You're out until {w.injury_return_date}.",
                          {"until": w.injury_return_date})
                    events.append(f"{w.name} aggravated an injury")
        if p.farewell_shows_left and matches and w.is_active:
            p.farewell_shows_left = max(0, p.farewell_shows_left - matches)
            w.popularity = _clamp((w.popularity or 50) + 2)
            if p.farewell_shows_left == 0:
                await _retire(db, world, w, log_event)
                events.append(f"{w.name} wrestled their final match")
    return events


# ---------------------------------------------------------------------------
# View
# ---------------------------------------------------------------------------

async def view(db: AsyncSession, world: WorldDB, wrestler_id: str) -> dict:
    w = await _wrestler(db, world, wrestler_id)
    p = (await db.scalars(select(CareerProfileDB).where(CareerProfileDB.wrestler_id == w.id))).first()
    today = world.current_game_date
    current = await get_active_gimmick(db, w.id)
    history = list((await db.scalars(select(GimmickHistoryDB).where(GimmickHistoryDB.wrestler_id == w.id).order_by(GimmickHistoryDB.start_date.desc()).limit(8))).all())
    moves = list((await db.scalars(select(CareerMoveDB).where(CareerMoveDB.wrestler_id == w.id).order_by(CareerMoveDB.move_date.desc(), CareerMoveDB.created_at.desc()).limit(12))).all())
    fed_id = await _federation_id(db, w.id)
    targets = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active, GameWrestlerDB.id != w.id).order_by(GameWrestlerDB.popularity.desc(), GameWrestlerDB.name).limit(40))).all())
    pending = await pending_pitch(db, w.id)
    gig_wait, pitch_wait = await next_gig_date(db, w.id), await next_pitch_date(db, w.id)
    return {
        "wrestler": {"id": w.id, "name": w.name, "alignment": w.alignment, "popularity": w.popularity,
                     "morale": w.morale, "condition": w.condition, "is_active": bool(w.is_active),
                     "is_injured": bool(w.is_injured), "injury_return_date": w.injury_return_date,
                     "gimmick_changes": w.gimmick_changes or 0},
        "today": today,
        "booker": ("player" if await _promoter(db, world.id, fed_id) else "ai") if fed_id else "none",
        "character": {"name": current.gimmick_name, "archetype": current.archetype,
                      "description": current.description, "staleness": current.staleness or 0,
                      "effectiveness": current.effectiveness or 0} if current else None,
        "character_history": [{"name": g.gimmick_name, "archetype": g.archetype, "start_date": g.start_date,
                               "end_date": g.end_date} for g in history],
        "pending_pitch": {"id": pending.id, **pending.detail} if pending else None,
        "can_pitch_from": pitch_wait if pitch_wait and pitch_wait > today else None,
        "agent": p.agent if p else "none",
        "side_earnings": p.side_earnings if p else 0,
        "can_gig_from": gig_wait if gig_wait and gig_wait > today else None,
        "posted_today": await posted_today(db, world, w.id),
        "hurt_until": p.hurt_until if p and p.hurt_until and p.hurt_until > today else None,
        "farewell_shows_left": (p.farewell_shows_left or None) if p else None,
        "legacy": await legacy(db, w),
        "moves": [{"id": m.id, "kind": m.kind, "status": m.status, "outcome": m.outcome,
                   "move_date": m.move_date} for m in moves],
        "options": {
            "archetypes": ARCHETYPES, "alignments": list(ALIGNMENTS),
            "agents": [{"key": k, "title": v["title"], "detail": v["detail"]} for k, v in AGENTS.items()],
            "gigs": [{"key": k, "title": v["title"], "detail": v["detail"]} for k, v in GIGS.items()],
            "tones": [{"key": k, "title": v} for k, v in POST_TONES.items()],
            "callout_targets": [{"id": t.id, "name": t.name} for t in targets],
            "farewell_max": FAREWELL_MAX,
        },
    }
