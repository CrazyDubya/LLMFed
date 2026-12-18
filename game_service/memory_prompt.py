"""
The memory part of a wrestler's character prompt, kept to about 600 tokens.

Sections, in the order the prompt shows them:

1. Defining moments: the three biggest career highlights.
2. People you remember: up to five wrestlers, picked by rivalry heat, trust,
   backstage ties and how often you've faced them, each with your record
   against them.
3. Years gone by: one line per compacted year, newest first.
4. Last month: the newest compacted month.
5. The last four weeks: recent matches and history in full detail.

If the whole thing runs over budget, the oldest years go first, then the
oldest of the last four weeks, then the least important people, and the
month summary is shortened last. Defining moments are always kept.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple


from models.game_models import (
    CareerHighlightDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    WorldDB,
    WrestlerHistoryDB,
    WrestlerRelationshipDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR
from game_service import memory_service
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

TOKEN_BUDGET = 600
RECENT_DAYS = 28
MAX_PEOPLE = 5
MAX_YEARS = 5
MAX_RECENT = 10
DRAW_FINISHES = memory_service.DRAW_FINISHES


def approx_tokens(text: str) -> int:
    """A rough token count: about four characters a token."""
    return math.ceil(len(text) / 4)


# ---------------------------------------------------------------------------
# Match record
# ---------------------------------------------------------------------------

@dataclass
class _Bout:
    match_id: str
    day: str
    won: bool
    draw: bool
    title: bool
    opponents: List[str]
    winners: List[str] = field(default_factory=list)  # the opponents who won, when you lost


@dataclass
class _HeadToHead:
    matches: int = 0
    wins: int = 0
    losses: int = 0
    last: str = ""


@dataclass
class _Record:
    bouts: List[_Bout] = field(default_factory=list)
    h2h: Dict[str, _HeadToHead] = field(default_factory=dict)


async def _record(db: AsyncSession, wrestler_id: str) -> _Record:
    """Every completed, dated match this wrestler competed in, with who they faced."""
    mine = (
        select(MatchParticipantDB.match_id)
        .where(MatchParticipantDB.wrestler_id == wrestler_id, MatchParticipantDB.role == "competitor")
    )
    rows = (
        list((await db.execute(select(MatchDB.id, MatchDB.is_title_match, MatchDB.finish_type, ShowDB.game_date, MatchParticipantDB.wrestler_id, MatchParticipantDB.team, MatchParticipantDB.is_winner).join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).where(MatchDB.id.in_(mine), MatchDB.is_completed, MatchParticipantDB.role == "competitor").order_by(ShowDB.game_date, MatchDB.id, MatchParticipantDB.id))).all())
    )
    grouped: Dict[str, dict] = {}
    for match_id, is_title, finish, day, wid, team, is_winner in rows:
        m = grouped.setdefault(match_id, {"day": day, "title": bool(is_title),
                                          "finish": (finish or "").lower(), "parts": []})
        m["parts"].append((wid, team, bool(is_winner)))

    record = _Record()
    for match_id, m in grouped.items():
        me = next((p for p in m["parts"] if p[0] == wrestler_id), None)
        if me is None:
            continue
        draw = m["finish"] in DRAW_FINISHES or not any(p[2] for p in m["parts"])
        won = me[2] and not draw
        rivals = [p for p in m["parts"] if p[0] != wrestler_id and (me[1] is None or p[1] != me[1])]
        opponents = [p[0] for p in rivals]
        winners = [p[0] for p in rivals if p[2]] if not (won or draw) else []
        record.bouts.append(_Bout(match_id, m["day"], won, draw, m["title"], opponents, winners))
        for opp in opponents:
            h = record.h2h.setdefault(opp, _HeadToHead())
            h.matches += 1
            h.last = m["day"]
            if draw:
                continue
            if won:
                h.wins += 1
            elif opp in winners:
                # In a multi-way match you lose to the winner, not to the others who lost.
                h.losses += 1
    return record


def _h2h_text(h: _HeadToHead) -> str:
    noun = "match" if h.matches == 1 else "matches"
    return f"you're {h.wins}-{h.losses} against them in {h.matches} {noun}"


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

async def _defining_moments(db: AsyncSession, wrestler_id: str) -> List[str]:
    highlights = (
        list((await db.scalars(select(CareerHighlightDB).where(CareerHighlightDB.wrestler_id == wrestler_id, CareerHighlightDB.significance >= 7).order_by(CareerHighlightDB.significance.desc(), CareerHighlightDB.game_date.desc(), CareerHighlightDB.id).limit(3))).all())
    )
    return [
        f"- {h.highlight_type.replace('_', ' ')}: {h.description or 'A moment that defined your career.'}"
        for h in highlights
    ]


def _relationship_words(rel: Optional[WrestlerRelationshipDB]) -> Tuple[List[str], int]:
    """Plain words for a relationship, and how much it matters (higher first)."""
    if rel is None:
        return [], 0
    words: List[str] = []
    heat = rel.rivalry_heat or 0
    trust = rel.trust_level if rel.trust_level is not None else 50
    if heat > 60:
        words.append(f"a bitter rival (heat {heat}/100)")
    elif heat > 30:
        words.append(f"a rival (heat {heat}/100)")
    if rel.kayfabe_alignment == "tag_partners":
        words.append("your tag partner")
    elif rel.kayfabe_alignment == "allies":
        words.append("an ally on screen")
    if trust < 20:
        words.append("you deeply distrust them; something happened between you")
    elif trust < 35:
        words.append("trust between you has been broken")
    elif trust > 80 and rel.real_relationship == "friends":
        words.append("a true friend in this business")
    elif rel.real_relationship == "friends":
        words.append("a real-life friend")
    if rel.real_relationship == "enemies":
        words.append("you can't stand them backstage")
    weight = heat + abs(trust - 50) + (20 if rel.real_relationship in ("friends", "enemies") else 0)
    if rel.kayfabe_alignment in ("tag_partners", "allies"):
        weight += 15
    return words, weight


async def _people(db: AsyncSession, wrestler_id: str, record: _Record) -> List[str]:
    rels = list((await db.scalars(select(WrestlerRelationshipDB).where((WrestlerRelationshipDB.wrestler1_id == wrestler_id)
        | (WrestlerRelationshipDB.wrestler2_id == wrestler_id)))).all())
    by_other: Dict[str, WrestlerRelationshipDB] = {}
    for rel in rels:
        other = rel.wrestler2_id if rel.wrestler1_id == wrestler_id else rel.wrestler1_id
        by_other[other] = rel

    scored = []
    for other in set(by_other) | set(record.h2h):
        words, weight = _relationship_words(by_other.get(other))
        h = record.h2h.get(other)
        weight += min((h.matches if h else 0) * 4, 40)
        if not words and (h is None or h.matches < 2):
            continue
        scored.append((-weight, -(h.matches if h else 0), other, words, h))
    scored.sort(key=lambda s: (s[0], s[1], s[2]))

    names = {
        w.id: w.name for w in await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_([s[2] for s in scored[:MAX_PEOPLE]])))
    }
    lines = []
    for _w, _m, other, words, h in scored[:MAX_PEOPLE]:
        if other not in names:
            continue
        bits = list(words)
        if h:
            bits.append(_h2h_text(h))
        lines.append(f"- {names[other]}: {'; '.join(bits)}.")
    return lines


async def _years(db: AsyncSession, wrestler_id: str) -> List[str]:
    rows = await memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_YEAR, limit=MAX_YEARS)
    return [f"- {memory_service.period_label(r.tier, r.period_start)}: {r.summary}" for r in rows]


async def _last_month(db: AsyncSession, wrestler_id: str) -> Tuple[Optional[str], List[str]]:
    rows = await memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_MONTH, limit=1)
    if not rows:
        return None, []
    row = rows[0]
    return memory_service.period_label(row.tier, row.period_start), [f"- {row.summary}"]


def _history_line(evt: WrestlerHistoryDB) -> Optional[str]:
    details = evt.details or {}
    kind = evt.event_type
    if kind == "betrayal_victim":
        return f"You were BETRAYED: {evt.description}"
    if kind == "betrayal_perpetrator":
        return f"You turned on someone: {evt.description}"
    if kind == "title_win":
        return f"Career high — you won a title: {evt.description}"
    if kind == "title_loss":
        return f"You lost your championship: {evt.description}"
    if kind == "injury":
        return f"You were injured: {evt.description}"
    if kind == "botch_victim":
        return f"You were hurt by a botched move from {details.get('caused_by_name', 'someone')}. You remember this."
    if kind == "botch_perpetrator":
        return f"You botched a move and hurt {details.get('victim_name', 'someone')}. This weighs on you."
    if kind == "went_into_business":
        return f"You went into business for yourself: {evt.description}"
    if kind == "business_victim":
        return (f"{details.get('shooter_name', 'someone')} went into business for themselves against you. "
                "You don't forget.")
    if kind == "goal_completed":
        return f"Achievement unlocked: {evt.description}"
    if kind in ("match_win", "match_loss") and details.get("notable"):
        return evt.description
    return None


def _bout_line(bout: _Bout, names: Dict[str, str]) -> str:
    who = " and ".join(names.get(o, "someone") for o in bout.opponents) or "someone"
    title = " in a title match" if bout.title else ""
    if bout.draw:
        return f"{bout.day}: you fought {who} to a draw{title}."
    if bout.won:
        return f"{bout.day}: you beat {who}{title}."
    beaten_by = [o for o in bout.opponents if o in bout.winners]
    others = [o for o in bout.opponents if o not in bout.winners]
    if beaten_by and others:
        winner = " and ".join(names.get(o, "someone") for o in beaten_by)
        also = " and ".join(names.get(o, "someone") for o in others)
        return f"{bout.day}: you lost to {winner}{title}; {also} also took part."
    return f"{bout.day}: you lost to {who}{title}."


async def _recent(db: AsyncSession, wrestler_id: str, record: _Record, today: Optional[str]) -> List[str]:
    """The last four weeks in full: matches and history, oldest first."""
    since = None
    if today:
        since = (date.fromisoformat(today) - timedelta(days=RECENT_DAYS)).isoformat()

    stmt = select(WrestlerHistoryDB).where(WrestlerHistoryDB.wrestler_id == wrestler_id)
    if since:
        stmt = stmt.where(WrestlerHistoryDB.game_date > since)
    history = list((await db.scalars(stmt.order_by(WrestlerHistoryDB.game_date.desc(), WrestlerHistoryDB.id.desc()).limit(15))).all())

    dated: List[Tuple[str, int, str]] = []
    for evt in history:
        line = _history_line(evt)
        if line:
            dated.append((evt.game_date, 1, line))

    bouts = [b for b in record.bouts if since is None or b.day > since][-MAX_RECENT:]
    ids = {o for b in bouts for o in b.opponents}
    names = {w.id: w.name for w in await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_(ids)))} if ids else {}
    for b in bouts:
        dated.append((b.day, 0, _bout_line(b, names)))

    dated.sort(key=lambda d: (d[0], d[1]))
    return [f"- {line}" for _day, _kind, line in dated[-MAX_RECENT:]]


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

async def _today(db: AsyncSession, wrestler: GameWrestlerDB) -> Optional[str]:
    world = (await db.execute(select(WorldDB.current_game_date).where(WorldDB.id == wrestler.world_id))).first()
    return world[0] if world and world[0] else None


async def memory_parts(db: AsyncSession, wrestler: GameWrestlerDB, budget: int = TOKEN_BUDGET) -> List[str]:
    """The memory section of the character prompt, as prompt parts, within ``budget`` tokens."""
    wrestler_id = wrestler.id
    record = await _record(db, wrestler_id)
    month_label, month = await _last_month(db, wrestler_id)

    sections = {
        "moments": await _defining_moments(db, wrestler_id),
        "people": await _people(db, wrestler_id, record),
        "years": await _years(db, wrestler_id),
        "month": month,
        "recent": await _recent(db, wrestler_id, record, await _today(db, wrestler)),
    }
    headings = {
        "moments": "YOUR DEFINING MOMENTS:",
        "people": "PEOPLE YOU REMEMBER:",
        "years": "YEARS GONE BY:",
        "month": f"LAST MONTH YOU REMEMBER ({month_label}):",
        "recent": "THE LAST FOUR WEEKS (these shape how you think and feel):",
    }
    order = ("moments", "people", "years", "month", "recent")

    def render() -> List[str]:
        out: List[str] = []
        for key in order:
            if sections[key]:
                out.append(headings[key])
                out.extend(sections[key])
        return out

    def size() -> int:
        return approx_tokens(" ".join(render()))

    # Trim until it fits: oldest years, oldest recent lines, least important
    # people, then shorten the month. Defining moments always stay.
    for key, from_front in (("years", False), ("recent", True), ("people", False)):
        while size() > budget and sections[key]:
            sections[key].pop(0 if from_front else -1)
    if size() > budget and sections["month"]:
        over = (size() - budget) * 4 + 1
        text = sections["month"][0]
        keep = max(0, len(text) - over)
        sections["month"] = [text[:keep].rstrip() + "…"] if keep > 40 else []
    return render()


async def career_record(db: AsyncSession, wrestler_id: str) -> Dict[str, int]:
    """All-time wins, losses and draws in completed matches on a show."""
    record = await _record(db, wrestler_id)
    out = {"wins": 0, "losses": 0, "draws": 0, "matches": len(record.bouts)}
    for bout in record.bouts:
        out["draws" if bout.draw else "wins" if bout.won else "losses"] += 1
    return out
