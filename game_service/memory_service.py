"""
Character memory: compact a month or a year of a wrestler's career into a
short summary they can carry into every prompt.

* ``compact_month`` runs on the 1st for the month just ended.
* ``compact_year`` runs on January 1 for the year just ended (after
  December's month, so the year sees every match).
* ``compact_due`` is what the world ticker calls each day; it does nothing
  except on the 1st.

Both read the raw record (completed matches, title reigns, the narrative
log, wrestler history) for the period and write one ``WrestlerMemoryDB`` row
per wrestler who has anything to remember. Running either again for the
same period adds nothing.

Summaries come from templates. When the world's LLM policy allows the
``memory`` feature, wrestlers are summarised in batches by the LLM instead,
fed only the facts for the period being summarised; any reply that cannot
be used keeps the template line.
"""

from __future__ import annotations

import calendar
import logging
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Bundle, Session

from models.game_models import (
    ChampionshipDB,
    ChampionshipHistoryDB,
    GameFederationDB,
    GameNarrativeLogDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    WrestlerHistoryDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB

logger = logging.getLogger(__name__)

NOTABLE_IMPORTANCE = {MEMORY_TIER_MONTH: 7, MEMORY_TIER_YEAR: 8}
MAX_NOTABLE = 3
MAX_OPPONENTS = 3
MAX_SUMMARY_CHARS = 420
LLM_BATCH = 10
DRAW_FINISHES = {"draw", "no_contest", "time_limit_draw", "double_count_out", "double_dq"}
HISTORY_TYPES = {
    "goal_completed", "betrayal_victim", "betrayal_perpetrator", "botch_victim",
    "botch_perpetrator", "went_into_business", "business_victim", "hall_of_fame",
}

SYSTEM_PROMPT = (
    "You keep a professional wrestler's private memory of their career. "
    "For each wrestler you are given the facts of one period. Write what they "
    "remember of it in two sentences at most, in the second person (\"You...\"), "
    "using only the facts given. Never invent a match, a result or a name."
)


# ---------------------------------------------------------------------------
# Periods
# ---------------------------------------------------------------------------

def month_bounds(year: int, month: int) -> Tuple[str, str]:
    last = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last:02d}"


def year_bounds(year: int) -> Tuple[str, str]:
    return f"{year:04d}-01-01", f"{year:04d}-12-31"


def previous_month(game_date: str) -> Tuple[int, int]:
    first = date.fromisoformat(game_date[:8] + "01")
    prev = first - timedelta(days=1)
    return prev.year, prev.month


def period_label(tier: int, period_start: str) -> str:
    year, month = int(period_start[:4]), int(period_start[5:7])
    if tier == MEMORY_TIER_YEAR:
        return str(year)
    return f"{calendar.month_name[month]} {year}"


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------

def _empty_facts() -> Dict[str, Any]:
    return {
        "record": {"wins": 0, "losses": 0, "draws": 0},
        "matches": 0,
        "opponents": {},  # id -> {"name", "matches", "wins", "losses"}
        "titles_won": [],
        "titles_lost": [],
        "title_defenses": 0,
        "best_match": None,
        "notable": [],
        "goals": [],
    }


def gather_facts(db: Session, world_id: str, start: str, end: str, tier: int) -> Dict[str, Dict[str, Any]]:
    """Everything worth remembering in ``[start, end]``, per wrestler id.

    Only wrestlers with at least one fact appear. The result is built in a
    fixed order, so the same record always gives the same facts.
    """
    facts: Dict[str, Dict[str, Any]] = defaultdict(_empty_facts)
    names: Dict[str, str] = {
        w.id: w.name
        for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.world_id == world_id)
    }

    reigns = _world_reigns(db, world_id)
    _gather_matches(db, world_id, start, end, facts, names, reigns)
    _gather_reigns(reigns, start, end, facts)
    _gather_log(db, world_id, start, end, facts, names, NOTABLE_IMPORTANCE[tier])
    _gather_history(db, start, end, facts, names)

    out: Dict[str, Dict[str, Any]] = {}
    for wid in sorted(facts):
        if wid not in names:
            continue
        f = facts[wid]
        opponents = sorted(
            ({"id": oid, **o} for oid, o in f["opponents"].items()),
            key=lambda o: (-o["matches"], -o["wins"], o["name"]),
        )
        f["opponents"] = opponents[:MAX_OPPONENTS]
        f["notable"] = f["notable"][:MAX_NOTABLE]
        f["goals"] = f["goals"][:MAX_NOTABLE]
        f["name"] = names[wid]
        out[wid] = f
    return out


def _world_reigns(db, world_id):
    """Every title reign in the world, oldest first, with the title's name."""
    return (
        db.query(ChampionshipHistoryDB, ChampionshipDB.name)
        .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
        .filter(ChampionshipDB.world_id == world_id)
        .order_by(ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id)
        .all()
    )


def _held_going_in(reigns, championship_id, wrestler_id, day) -> bool:
    """Did this wrestler hold the title before this match day (so a win defends it)?"""
    for reign, _title in reigns:
        if (reign.championship_id == championship_id and reign.wrestler_id == wrestler_id
                and (reign.reign_start or "") < day
                and (reign.reign_end is None or reign.reign_end >= day)):
            return True
    return False


def _gather_matches(db, world_id, start, end, facts, names, reigns) -> None:
    rows = (
        db.query(
            Bundle("match", MatchDB.id, MatchDB.finish_type, MatchDB.is_title_match, MatchDB.championship_id,
                   MatchDB.match_rating),
            Bundle("part", MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner, MatchParticipantDB.team),
            ShowDB.game_date)
        .select_from(MatchDB).join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .filter(
            MatchDB.world_id == world_id,
            MatchDB.is_completed,
            ShowDB.game_date >= start,
            ShowDB.game_date <= end,
            MatchParticipantDB.role == "competitor",
        )
        .order_by(ShowDB.game_date, MatchDB.id, MatchParticipantDB.id)
        .all()
    )
    by_match: Dict[str, Tuple[Any, str, List[Any]]] = {}
    for match, part, day in rows:
        by_match.setdefault(match.id, (match, day, []))[2].append(part)

    for match, day, parts in by_match.values():
        draw = (match.finish_type or "").lower() in DRAW_FINISHES or not any(p.is_winner for p in parts)
        for part in parts:
            f = facts[part.wrestler_id]
            f["matches"] += 1
            won = bool(part.is_winner) and not draw
            if draw:
                f["record"]["draws"] += 1
            elif won:
                f["record"]["wins"] += 1
            else:
                f["record"]["losses"] += 1
            # Only the champion going in defends: not a tag partner, not a new champion.
            if (match.is_title_match and won and match.championship_id
                    and _held_going_in(reigns, match.championship_id, part.wrestler_id, day)):
                f["title_defenses"] += 1
            rivals = [p for p in parts if p.wrestler_id != part.wrestler_id
                      and (part.team is None or p.team != part.team)]
            for rival in rivals:
                o = f["opponents"].setdefault(
                    rival.wrestler_id, {"name": names.get(rival.wrestler_id, "someone"),
                                        "matches": 0, "wins": 0, "losses": 0})
                o["matches"] += 1
                if draw:
                    continue
                if won:
                    o["wins"] += 1
                elif rival.is_winner:
                    # In a multi-way match you lose to the winner, not to the others who lost.
                    o["losses"] += 1
            rating = match.match_rating
            best = f["best_match"]
            if rating is not None and (best is None or rating > best["rating"]):
                f["best_match"] = {
                    "rating": round(float(rating), 1),
                    "date": day,
                    "opponent": names.get(rivals[0].wrestler_id, "someone") if rivals else None,
                    "title_match": bool(match.is_title_match),
                }


def _gather_reigns(reigns, start, end, facts) -> None:
    for reign, title in reigns:
        if start <= (reign.reign_start or "") <= end:
            facts[reign.wrestler_id]["titles_won"].append(
                {"championship_id": reign.championship_id, "name": title, "date": reign.reign_start})
        if reign.reign_end and start <= reign.reign_end <= end:
            facts[reign.wrestler_id]["titles_lost"].append(
                {"championship_id": reign.championship_id, "name": title, "date": reign.reign_end})


def _gather_log(db, world_id, start, end, facts, names, min_importance: int) -> None:
    logs = (
        db.query(GameNarrativeLogDB)
        .filter(
            GameNarrativeLogDB.world_id == world_id,
            GameNarrativeLogDB.game_date >= start,
            GameNarrativeLogDB.game_date <= end,
            GameNarrativeLogDB.importance >= min_importance,
        )
        .order_by(GameNarrativeLogDB.importance.desc(), GameNarrativeLogDB.game_date, GameNarrativeLogDB.id)
        .all()
    )
    for entry in logs:
        involved = entry.involved_entities or []
        if not isinstance(involved, list):
            continue
        text = " ".join((entry.description or "").split())
        if not text:
            continue
        for entity in dict.fromkeys(i for i in involved if isinstance(i, str)):
            if entity in names:
                notable = facts[entity]["notable"]
                if len(notable) < MAX_NOTABLE and text not in notable:
                    notable.append(_clip(text, 160))


def _gather_history(db, start, end, facts, names) -> None:
    if not names:
        return
    rows = (
        db.query(WrestlerHistoryDB)
        .filter(
            WrestlerHistoryDB.wrestler_id.in_(list(names)),
            WrestlerHistoryDB.game_date >= start,
            WrestlerHistoryDB.game_date <= end,
            WrestlerHistoryDB.event_type.in_(sorted(HISTORY_TYPES)),
        )
        .order_by(WrestlerHistoryDB.game_date, WrestlerHistoryDB.id)
        .all()
    )
    for row in rows:
        text = _clip(" ".join((row.description or "").split()), 160)
        if not text:
            continue
        key = "goals" if row.event_type == "goal_completed" else "notable"
        bucket = facts[row.wrestler_id][key]
        if len(bucket) < MAX_NOTABLE and text not in bucket:
            bucket.append(text)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Template summaries
# ---------------------------------------------------------------------------

def _record_text(record: Dict[str, int]) -> str:
    text = f"{record['wins']}-{record['losses']}"
    draws = record.get("draws") or 0
    if draws:
        text += f" with {draws} draw{'s' if draws != 1 else ''}"
    return text


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def template_summary(facts: Dict[str, Any], tier: int, period_start: str) -> str:
    """A short second-person summary built only from ``facts``."""
    label = period_label(tier, period_start)
    sentences: List[str] = []
    if facts["matches"]:
        noun = "match" if facts["matches"] == 1 else "matches"
        sentences.append(f"In {label} you went {_record_text(facts['record'])} in {facts['matches']} {noun}.")
    else:
        sentences.append(f"In {label} you didn't wrestle.")

    for title in facts["titles_won"]:
        sentences.append(f"You won the {title['name']}.")
    for title in facts["titles_lost"]:
        sentences.append(f"You lost the {title['name']}.")
    if facts["title_defenses"]:
        sentences.append(f"You defended your title {_times(facts['title_defenses'])}.")

    if facts["opponents"]:
        top = facts["opponents"][0]
        if top["matches"] >= 2:
            if top["wins"] > top["losses"]:
                sentences.append(f"You got the better of {top['name']}, {top['wins']}-{top['losses']}.")
            elif top["losses"] > top["wins"]:
                sentences.append(f"{top['name']} had your number, {top['losses']}-{top['wins']}.")
            else:
                sentences.append(f"You and {top['name']} kept trading wins.")

    best = facts["best_match"]
    if best and best["rating"] >= 3.5 and best.get("opponent"):
        sentences.append(f"Your best match was {best['rating']:.1f} stars against {best['opponent']}.")

    for goal in facts["goals"][:1]:
        sentences.append(f"You reached a goal: {goal.rstrip('.')}.")
    for note in facts["notable"][:1]:
        sentences.append(f"You remember this: {note.rstrip('.')}.")

    summary = " ".join(sentences)
    return _clip(summary, MAX_SUMMARY_CHARS)


def salient_from(facts: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("record", "matches", "opponents", "titles_won", "titles_lost",
            "title_defenses", "best_match", "notable", "goals")
    return {k: facts[k] for k in keep}


# ---------------------------------------------------------------------------
# LLM summaries
# ---------------------------------------------------------------------------

def _facts_lines(facts: Dict[str, Any]) -> List[str]:
    lines = [f"record {_record_text(facts['record'])} in {facts['matches']} matches"]
    for t in facts["titles_won"]:
        lines.append(f"won the {t['name']} on {t['date']}")
    for t in facts["titles_lost"]:
        lines.append(f"lost the {t['name']} on {t['date']}")
    if facts["title_defenses"]:
        lines.append(f"{facts['title_defenses']} title defenses")
    for o in facts["opponents"]:
        lines.append(f"faced {o['name']} {o['matches']} times ({o['wins']} wins, {o['losses']} losses)")
    best = facts["best_match"]
    if best:
        vs = f" against {best['opponent']}" if best.get("opponent") else ""
        lines.append(f"best match {best['rating']:.1f} stars{vs}")
    lines.extend(f"goal reached: {g}" for g in facts["goals"])
    lines.extend(f"event: {n}" for n in facts["notable"])
    return lines


def _llm_prompt(batch: List[Tuple[str, Dict[str, Any]]], tier: int, period_start: str) -> str:
    label = period_label(tier, period_start)
    out = [f"Period: {label}.", ""]
    for n, (_wid, facts) in enumerate(batch, 1):
        out.append(f"{n}. {facts['name']}")
        out.extend(f"   - {line}" for line in _facts_lines(facts))
    out.append("")
    out.append("Reply with one line per wrestler, exactly: <number> | <memory>. Nothing else.")
    return "\n".join(out)


def parse_llm_summaries(text: str, count: int) -> Dict[int, str]:
    """``{index: summary}`` for every usable ``N | text`` line in a reply."""
    found: Dict[int, str] = {}
    for raw in (text or "").splitlines():
        if "|" not in raw:
            continue
        head, _, body = raw.partition("|")
        head = head.strip().rstrip(".").strip()
        body = " ".join(body.split())
        if not head.isdigit():
            continue
        n = int(head)
        if 1 <= n <= count and n not in found and 20 <= len(body) <= MAX_SUMMARY_CHARS:
            found[n] = body
    return found


def _llm_summaries(entries: List[Tuple[str, Dict[str, Any]]], tier: int, period_start: str) -> Dict[str, str]:
    from game_service import character_agent, llm_policy

    out: Dict[str, str] = {}
    for i in range(0, len(entries), LLM_BATCH):
        if not llm_policy.allowed("memory"):
            break
        batch = entries[i:i + LLM_BATCH]
        reply = character_agent._llm_call(
            SYSTEM_PROMPT, _llm_prompt(batch, tier, period_start), fallback="",
            temperature=0.6, max_tokens=120 * len(batch), feature="memory",
        )
        for n, summary in parse_llm_summaries(reply, len(batch)).items():
            out[batch[n - 1][0]] = summary
    return out


# ---------------------------------------------------------------------------
# Compaction
# ---------------------------------------------------------------------------

def _compact(db: Session, world_id: str, tier: int, start: str, end: str, today: str,
             allow_llm: bool = True) -> List[WrestlerMemoryDB]:
    done = {
        wid for (wid,) in db.query(WrestlerMemoryDB.wrestler_id).filter(
            WrestlerMemoryDB.world_id == world_id,
            WrestlerMemoryDB.tier == tier,
            WrestlerMemoryDB.period_start == start,
            WrestlerMemoryDB.wrestler_id.isnot(None),
        )
    }
    facts = {wid: f for wid, f in gather_facts(db, world_id, start, end, tier).items() if wid not in done}
    if not facts:
        return []

    entries = list(facts.items())
    llm = _llm_summaries(entries, tier, start) if allow_llm else {}
    rows = []
    for wid, f in entries:
        summary = llm.get(wid)
        row = WrestlerMemoryDB(
            world_id=world_id,
            wrestler_id=wid,
            tier=tier,
            period_start=start,
            period_end=end,
            summary=summary or template_summary(f, tier, start),
            salient=salient_from(f),
            source="llm" if summary else "template",
            created_date=today,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def compact_month(db: Session, world_id: str, year: int, month: int, today: str,
                  allow_llm: bool = True) -> List[WrestlerMemoryDB]:
    start, end = month_bounds(year, month)
    return _compact(db, world_id, MEMORY_TIER_MONTH, start, end, today, allow_llm)


def compact_year(db: Session, world_id: str, year: int, today: str,
                 allow_llm: bool = True) -> List[WrestlerMemoryDB]:
    start, end = year_bounds(year)
    return _compact(db, world_id, MEMORY_TIER_YEAR, start, end, today, allow_llm)


# ---------------------------------------------------------------------------
# A federation's year in review
# ---------------------------------------------------------------------------

def federation_year_facts(db: Session, federation: GameFederationDB, start: str, end: str) -> Dict[str, Any]:
    """Shows, ratings, title changes, the biggest winner and best match for one federation's year."""
    shows = (
        db.query(ShowDB)
        .filter(ShowDB.federation_id == federation.id, ShowDB.is_completed,
                ShowDB.is_canceled.is_(False), ShowDB.game_date >= start, ShowDB.game_date <= end)
        .order_by(ShowDB.game_date, ShowDB.id)
        .all()
    )
    rated = [sh for sh in shows if sh.overall_rating is not None]
    best_show = max(rated, key=lambda sh: (sh.overall_rating, sh.game_date, sh.id)) if rated else None

    title_changes = (
        db.query(ChampionshipHistoryDB.id)
        .join(ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id)
        .filter(ChampionshipDB.federation_id == federation.id,
                ChampionshipHistoryDB.reign_start >= start, ChampionshipHistoryDB.reign_start <= end)
        .count()
    )

    rows = (
        db.query(MatchDB.id, MatchDB.match_rating, MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner)
        .join(MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id)
        .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
        .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
        .filter(ShowDB.federation_id == federation.id, MatchDB.is_completed,
                ShowDB.game_date >= start, ShowDB.game_date <= end,
                MatchParticipantDB.role == "competitor")
        .order_by(MatchDB.id, MatchParticipantDB.id)
        .all()
    )
    wins: Dict[str, int] = defaultdict(int)
    best_match: Optional[Tuple[float, str]] = None
    match_people: Dict[str, List[str]] = defaultdict(list)
    for match_id, rating, wid, is_winner in rows:
        match_people[match_id].append(wid)
        if is_winner:
            wins[wid] += 1
        if rating is not None and (best_match is None or (rating, match_id) > best_match):
            best_match = (rating, match_id)

    ids = set(wins) | (set(match_people[best_match[1]]) if best_match else set())
    names = {w.id: w.name for w in db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_(ids))} if ids else {}
    top = sorted(wins.items(), key=lambda kv: (-kv[1], names.get(kv[0], "")))[:1]

    return {
        "federation": federation.short_name or federation.name,
        "shows": len(shows),
        "average_rating": round(sum(sh.overall_rating for sh in rated) / len(rated), 1) if rated else None,
        "best_show": {"name": best_show.name, "rating": round(best_show.overall_rating, 1),
                      "date": best_show.game_date} if best_show else None,
        "title_changes": title_changes,
        "most_wins": {"id": top[0][0], "name": names.get(top[0][0], "someone"), "wins": top[0][1]} if top else None,
        "best_match": {"rating": round(best_match[0], 1),
                       "wrestlers": [names.get(w, "someone") for w in match_people[best_match[1]]]}
        if best_match else None,
    }


def federation_year_summary(facts: Dict[str, Any], year: int) -> str:
    fed = facts["federation"]
    if not facts["shows"]:
        return f"In {year} {fed} didn't run a show."
    noun = "show" if facts["shows"] == 1 else "shows"
    first = f"In {year} {fed} ran {facts['shows']} {noun}"
    if facts["average_rating"] is not None:
        first += f" averaging {facts['average_rating']:.1f} stars"
    if facts["best_show"]:
        first += f"; the best was {facts['best_show']['name']} ({facts['best_show']['rating']:.1f} stars)"
    sentences = [first + "."]
    changes = facts["title_changes"]
    if changes:
        sentences.append(f"Titles changed hands {_times(changes)}.")
    if facts["most_wins"]:
        sentences.append(f"{facts['most_wins']['name']} won the most matches ({facts['most_wins']['wins']}).")
    best = facts["best_match"]
    if best and len(best["wrestlers"]) >= 2:
        sentences.append(f"The best match was {best['rating']:.1f} stars, {' vs '.join(best['wrestlers'][:4])}.")
    return _clip(" ".join(sentences), MAX_SUMMARY_CHARS)


def compact_federation_year(db: Session, world_id: str, year: int, today: str) -> List[WrestlerMemoryDB]:
    """One year-in-review row per active federation, once."""
    start, end = year_bounds(year)
    done = {
        fid for (fid,) in db.query(WrestlerMemoryDB.federation_id).filter(
            WrestlerMemoryDB.world_id == world_id,
            WrestlerMemoryDB.tier == MEMORY_TIER_YEAR,
            WrestlerMemoryDB.period_start == start,
            WrestlerMemoryDB.federation_id.isnot(None),
        )
    }
    feds = (
        db.query(GameFederationDB)
        .filter(GameFederationDB.world_id == world_id, GameFederationDB.is_active)
        .order_by(GameFederationDB.id)
        .all()
    )
    rows = []
    for fed in feds:
        if fed.id in done:
            continue
        facts = federation_year_facts(db, fed, start, end)
        row = WrestlerMemoryDB(
            world_id=world_id, federation_id=fed.id, tier=MEMORY_TIER_YEAR,
            period_start=start, period_end=end,
            summary=federation_year_summary(facts, year), salient=facts,
            source="template", created_date=today,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def federation_history(db: Session, federation_id: str, years: int = 2) -> str:
    """The federation's last few years in review, newest first, for the booker's prompt."""
    rows = (
        db.query(WrestlerMemoryDB)
        .filter(WrestlerMemoryDB.federation_id == federation_id, WrestlerMemoryDB.tier == MEMORY_TIER_YEAR)
        .order_by(WrestlerMemoryDB.period_start.desc())
        .limit(years)
        .all()
    )
    return " ".join(r.summary for r in rows)


def compact_due(db: Session, world_id: str, game_date: str) -> Dict[str, int]:
    """On the 1st, remember last month; on January 1, last year too."""
    counts = {"months": 0, "years": 0, "federations": 0}
    if not game_date.endswith("-01"):
        return counts
    year, month = previous_month(game_date)
    counts["months"] = len(compact_month(db, world_id, year, month, game_date))
    if game_date[5:7] == "01":
        counts["years"] = len(compact_year(db, world_id, year, game_date))
        counts["federations"] = len(compact_federation_year(db, world_id, year, game_date))
    return counts


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def memories_for(db: Session, wrestler_id: str, tier: Optional[int] = None,
                 limit: Optional[int] = None) -> List[WrestlerMemoryDB]:
    """A wrestler's memories, newest period first."""
    q = db.query(WrestlerMemoryDB).filter(WrestlerMemoryDB.wrestler_id == wrestler_id)
    if tier is not None:
        q = q.filter(WrestlerMemoryDB.tier == tier)
    q = q.order_by(WrestlerMemoryDB.period_start.desc(), WrestlerMemoryDB.tier.desc())
    if limit:
        q = q.limit(limit)
    return q.all()


def serialize(memory: WrestlerMemoryDB) -> Dict[str, Any]:
    return {
        "id": memory.id,
        "tier": memory.tier,
        "label": period_label(memory.tier, memory.period_start),
        "period_start": memory.period_start,
        "period_end": memory.period_end,
        "summary": memory.summary,
        "salient": memory.salient or {},
        "source": memory.source,
    }


def update_memory_summary(
    db: Session,
    wrestler_id: str,
    memory_id: str,
    summary: str,
) -> WrestlerMemoryDB:
    """Update a wrestler's memory summary and mark it as player-edited."""
    cleaned = " ".join((summary or "").split())
    if not cleaned:
        raise ValueError("Memory summary cannot be empty")
    if len(cleaned) > MAX_SUMMARY_CHARS:
        raise ValueError(f"Memory summary must be at most {MAX_SUMMARY_CHARS} characters")
    row = (
        db.query(WrestlerMemoryDB)
        .filter(
            WrestlerMemoryDB.id == memory_id,
            WrestlerMemoryDB.wrestler_id == wrestler_id,
        )
        .first()
    )
    if row is None:
        raise LookupError("Memory not found")
    row.summary = cleaned
    row.source = "player"
    db.flush()
    return row


