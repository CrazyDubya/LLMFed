"""While you were away: what changed for one player since they last looked.

In a shared world the host's clock or a ready check moves the day on, so a
guest often comes back to days they didn't watch. The live feed is gone by
then and the narrative log is a long scroll. This builds a short digest from
what the world keeps:

- your results: your promotion's shows, or a wrestler player's matches;
- what you lost: talent who walked or whose deal ran out, and signing offers
  that went nowhere;
- what waits on you: renewal talks, Locker Room requests, promises coming due,
  and offers to a wrestler player;
- what rivals did in public: the biggest narrative lines not about you;
- what autopilot did in your name when the league clock moved the world on.

Only public lines and the player's own records go in, so a rival's plans
(#337) stay with them. A last-seen tick per player marks where "away" starts.
With AI on (key-moments mode or more) one LLM call writes a two-sentence
opener from the digest itself; otherwise a template does.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from game_service import league_clock, llm_policy
from game_service.formatting import format_usd
from models.core_models import PlayerDB, WorldDB
from models.federation_models import ContractRenewalDB, GameFederationDB, TalentOfferDB
from models.wrestler_models import ContractDB, GameWrestlerDB
from models.intent_models import WrestlerIntentDB
from models.show_models import GameNarrativeLogDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from models.talk_models import BackstageTalkDB

FEATURE = "away_digest"
# Lines per section, so the digest stays a summary.
MAX_LINES = 5
# Rival lines must be at least this important (1-10).
RIVAL_IMPORTANCE = 7
# Promises due within this many days count as waiting on you.
PROMISE_SOON_DAYS = 7
# Renewal statuses where the promotion has the next move.
RENEWAL_YOUR_MOVE = ("open", "countered")


def _date_minus(date: str, days: int) -> str:
    return (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")


def _date_plus(date: str, days: int) -> str:
    return (datetime.strptime(date, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


def mark_seen(player: PlayerDB, world: WorldDB) -> None:
    """The player has seen the world as it is now."""
    _mark(player, world.current_tick)


def _mark(player: PlayerDB, tick) -> None:
    player.last_seen_tick = tick or 0
    player.away_digest = None


def mark_seen_for(db: Session, world_id: str, tick: int, user_id: str) -> None:
    """Mark the user's player in this world as caught up to ``tick``, if they have one."""
    player = db.query(PlayerDB).filter(PlayerDB.world_id == world_id, PlayerDB.user_id == user_id).one_or_none()
    if player is not None:
        _mark(player, tick)


def _names(db: Session, ids) -> Dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids)).all())


def _show_lines(db: Session, world_id: str, federation_id: str, since: str, until: str) -> List[str]:
    shows = db.query(ShowDB).filter(
        ShowDB.world_id == world_id, ShowDB.federation_id == federation_id,
        ShowDB.is_completed.is_(True), ShowDB.game_date > since, ShowDB.game_date <= until,
    ).order_by(ShowDB.game_date, ShowDB.id).all()
    lines = []
    for show in shows:
        parts = [f"{show.name} on {show.game_date}"]
        if show.overall_rating is not None:
            parts.append(f"{show.overall_rating:.1f} stars")
        if show.attendance is not None:
            parts.append(f"{show.attendance:,} fans")
        lines.append(", ".join(parts) + ".")
    return lines


def _match_lines(db: Session, world_id: str, wrestler_id: str, since: str, until: str) -> List[str]:
    rows = db.query(MatchDB, ShowDB, MatchParticipantDB).options(selectinload(MatchDB.participants)).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id,
    ).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).join(
        MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id,
    ).filter(
        MatchDB.world_id == world_id, MatchDB.is_completed.is_(True),
        MatchParticipantDB.wrestler_id == wrestler_id, MatchParticipantDB.role == "competitor",
        ShowDB.game_date > since, ShowDB.game_date <= until,
    ).order_by(ShowDB.game_date, MatchDB.id).all()
    opponents: Dict[str, List[str]] = {}
    for match, _show, participant in rows:
        opponents[match.id] = [
            other.wrestler_id for other in match.participants
            if other.role == "competitor" and other.wrestler_id != wrestler_id
            and (participant.team is None or other.team != participant.team)
        ]
    names = _names(db, [w for ws in opponents.values() for w in ws])
    lines = []
    for match, show, participant in rows:
        against = " and ".join(names.get(w, "someone") for w in opponents[match.id]) or "the field"
        if participant.is_winner:
            verdict = "Beat"
        elif match.winner_id is None:
            verdict = "No winner against"
        else:
            verdict = "Lost to"
        title = " for the title" if match.is_title_match else ""
        lines.append(f"{verdict} {against}{title} at {show.name} on {show.game_date}.")
    return lines


def _lost_lines(db: Session, world_id: str, federation_id: str, since: str, until: str) -> List[str]:
    renewals = db.query(ContractRenewalDB).filter(
        ContractRenewalDB.world_id == world_id, ContractRenewalDB.federation_id == federation_id,
        ContractRenewalDB.status.in_(("walked", "lapsed")),
        ContractRenewalDB.closed_date > since, ContractRenewalDB.closed_date <= until,
    ).order_by(ContractRenewalDB.closed_date, ContractRenewalDB.id).all()
    offers = db.query(TalentOfferDB).filter(
        TalentOfferDB.world_id == world_id, TalentOfferDB.federation_id == federation_id,
        TalentOfferDB.status.in_(("rejected", "expired")),
        or_(TalentOfferDB.expires_date.is_(None), TalentOfferDB.expires_date > since),
        TalentOfferDB.offered_date <= until,
        or_(TalentOfferDB.offered_date > since, TalentOfferDB.expires_date <= until),
    ).order_by(TalentOfferDB.offered_date, TalentOfferDB.id).all()
    names = _names(db, [r.wrestler_id for r in renewals] + [o.wrestler_id for o in offers])
    lines = []
    for row in renewals:
        name = names.get(row.wrestler_id, "A wrestler")
        if row.status == "walked":
            lines.append(f"{name} turned down a new deal and will leave when the contract ends on {row.deadline}.")
        else:
            lines.append(f"{name}'s contract ran out on {row.deadline} with no new deal.")
    for offer in offers:
        name = names.get(offer.wrestler_id, "a wrestler")
        how = "turned down" if offer.status == "rejected" else "ran out on"
        lines.append(
            f"Your offer to {name} ({format_usd(offer.salary_offered, none_text='an unknown sum')} a week): "
            f"they {how} it."
        )
    return lines


def _done_lines(db: Session, world: WorldDB, federation_id: str, since_tick: int, until_tick: int) -> List[str]:
    """What was done in the promoter's name: the league clock's basics, and their franchise's own decisions."""
    from game_service.franchise import ledger
    decided = ledger.recent(db, federation_id, limit=60, min_weight=2, since_tick=since_tick, until_tick=until_tick)
    # The biggest first, then in the order they happened.
    decided = sorted((r for r in decided if r.status == "done"), key=lambda r: (-r.weight, r.tick, r.seq))
    return league_clock.log_lines(db, world.id, federation_id, since_tick, until_tick) + [
        f"{r.headline.rstrip('.')} ({r.game_date})." for r in decided]


def _waiting_lines(db: Session, world_id: str, player: PlayerDB, today: str) -> List[str]:
    lines = []
    if player.federation_id:
        fed_id = player.federation_id
        renewals = db.query(ContractRenewalDB).filter(
            ContractRenewalDB.world_id == world_id, ContractRenewalDB.federation_id == fed_id,
            ContractRenewalDB.status.in_(RENEWAL_YOUR_MOVE),
        ).order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all()
        requests = db.query(WrestlerIntentDB).filter(
            WrestlerIntentDB.world_id == world_id, WrestlerIntentDB.federation_id == fed_id,
            WrestlerIntentDB.status == "pending",
        ).count()
        promises = db.query(BackstageTalkDB).filter(
            BackstageTalkDB.world_id == world_id, BackstageTalkDB.federation_id == fed_id,
            BackstageTalkDB.promise_status == "open",
            BackstageTalkDB.promise_deadline <= _date_plus(today, PROMISE_SOON_DAYS),
        ).order_by(BackstageTalkDB.promise_deadline, BackstageTalkDB.id).all()
        names = _names(db, [r.wrestler_id for r in renewals] + [p.wrestler_id for p in promises])
        for row in renewals:
            what = "answered your offer" if row.status == "countered" else "is ready to talk about a new deal"
            lines.append(f"{names.get(row.wrestler_id, 'A wrestler')} {what}. Their contract ends on {row.deadline}.")
        from game_service.franchise import ledger
        for row in ledger.waiting(db, fed_id):
            lines.append(f"Your call: {row.headline}" + (f" It settles itself on {row.answer_by}." if row.answer_by else ""))
        if requests:
            lines.append(f"{requests} Locker Room request{'s' if requests != 1 else ''} waiting for your answer.")
        for talk in promises:
            what = "a title shot" if talk.promise_kind == "title_shot" else "a match"
            lines.append(f"You promised {names.get(talk.wrestler_id, 'a wrestler')} {what} by {talk.promise_deadline}.")
    if player.wrestler_id:
        offers = db.query(TalentOfferDB, GameFederationDB.name).join(
            GameFederationDB, GameFederationDB.id == TalentOfferDB.federation_id,
        ).filter(
            TalentOfferDB.world_id == world_id, TalentOfferDB.wrestler_id == player.wrestler_id,
            TalentOfferDB.status == "pending",
        ).order_by(TalentOfferDB.offered_date, TalentOfferDB.id).all()
        for offer, fed_name in offers:
            until = f", open until {offer.expires_date}" if offer.expires_date else ""
            lines.append(
                f"{fed_name} offered you {format_usd(offer.salary_offered, none_text='an unknown sum')} a week{until}."
            )
    return lines


def _rival_lines(db: Session, world_id: str, mine: set, since_tick: int, until_tick: int) -> List[str]:
    logs = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world_id,
        GameNarrativeLogDB.tick > since_tick, GameNarrativeLogDB.tick <= until_tick,
        GameNarrativeLogDB.importance >= RIVAL_IMPORTANCE,
    ).order_by(GameNarrativeLogDB.importance.desc(), GameNarrativeLogDB.tick.desc(), GameNarrativeLogDB.id).all()
    lines = []
    for log in logs:
        involved = set(log.involved_entities or [])
        if involved & mine:
            continue
        lines.append(log.description)
    return lines


def _mine(db: Session, world_id: str, player: PlayerDB) -> set:
    """The ids a narrative line names when it's about this player."""
    ids = {player.federation_id, player.wrestler_id}
    if player.federation_id:
        ids |= {wid for (wid,) in db.query(ContractDB.wrestler_id).filter(
            ContractDB.federation_id == player.federation_id, ContractDB.status == "active",
        )}
    ids.discard(None)
    return ids


def _capped(lines: List[str]) -> Dict[str, Any]:
    return {"lines": lines[:MAX_LINES], "more": max(0, len(lines) - MAX_LINES)}


def _template_opener(days: int, sections: Dict[str, Dict[str, Any]], promoter: bool) -> str:
    def count(key):
        return len(sections[key]["lines"]) + sections[key]["more"]

    opener = f"{days} day{'s' if days != 1 else ''} went by while you were away."
    results, waiting = count("results"), count("waiting")
    bits = []
    if results:
        noun = "show" if promoter else "match"
        bits.append(f"{results} {noun}{'s' if results != 1 else ''} of yours ran")
    if waiting:
        bits.append(f"{waiting} thing{'s' if waiting != 1 else ''} need{'s' if waiting == 1 else ''} you")
    done = count("done_for_you") if "done_for_you" in sections else 0
    if done:
        bits.append(f"autopilot handled {done} thing{'s' if done != 1 else ''} for you")
    if not bits:
        return opener + " Nothing needs you."
    return opener + " " + " and ".join(bits).capitalize() + "."


def _ai_opener(days: int, sections: Dict[str, Dict[str, Any]], fallback: str) -> tuple[str, bool]:
    from game_service.character_agent import _llm_call

    if not llm_policy.allowed(FEATURE):
        return fallback, False
    facts = "\n".join(
        f"{title}: " + " ".join(sections[key]["lines"])
        for key, title in (("results", "Results"), ("done_for_you", "Done in their name"), ("lost", "Lost"),
                           ("waiting", "Waiting"), ("rivals", "Rivals"))
        if sections[key]["lines"]
    ) or "Nothing happened that involves them."
    text = _llm_call(
        "You are a wrestling promotion's backstage assistant catching your boss up after time away. "
        "Plain, warm, direct. Use only the facts given; never invent names, numbers or events.",
        f"{days} game days passed while your boss was away. Facts:\n{facts}\n\n"
        "Write two sentences: what matters most, then what needs them first. No lists, no quotation marks.",
        fallback, temperature=0.5, max_tokens=120, feature=FEATURE,
    )
    return text, text != fallback


def build(db: Session, world: WorldDB, player: PlayerDB) -> Dict[str, Any]:
    """The digest since the player's last-seen tick. Changes nothing but its own cache."""
    if player.last_seen_tick is None or player.last_seen_tick > (world.current_tick or 0):
        # First look, or the world was rewound past it: they are caught up as of now.
        mark_seen(player, world)
    since_tick = player.last_seen_tick
    until_tick = world.current_tick or 0
    days = max(0, until_tick - since_tick)
    today = world.current_game_date
    since = _date_minus(today, days)
    digest: Dict[str, Any] = {
        "world_id": world.id, "days_away": days, "since_date": since, "until_date": today,
        "since_tick": since_tick, "until_tick": until_tick,
    }
    if days == 0:
        digest.update(opener="You're all caught up.", written_by_ai=False,
                      sections={k: _capped([]) for k in ("results", "lost", "waiting", "rivals", "done_for_you")})
        return digest

    promoter = bool(player.federation_id)
    if promoter:
        results = _show_lines(db, world.id, player.federation_id, since, today)
        lost = _lost_lines(db, world.id, player.federation_id, since, today)
    elif player.wrestler_id:
        results = _match_lines(db, world.id, player.wrestler_id, since, today)
        lost = []
    else:
        results, lost = [], []
    sections = {
        "results": _capped(results),
        "lost": _capped(lost),
        "waiting": _capped(_waiting_lines(db, world.id, player, today)),
        "rivals": _capped(_rival_lines(db, world.id, _mine(db, world.id, player), since_tick, until_tick)),
        "done_for_you": _capped(_done_lines(db, world, player.federation_id, since_tick, until_tick)
                                if promoter else []),
    }
    fallback = _template_opener(days, sections, promoter)
    cached = player.away_digest or {}
    if cached.get("since_tick") == since_tick and cached.get("until_tick") == until_tick and cached.get("opener"):
        opener, by_ai = cached["opener"], bool(cached.get("written_by_ai"))
    else:
        with llm_policy.world_scope(db, world):
            opener, by_ai = _ai_opener(days, sections, fallback)
        player.away_digest = {"since_tick": since_tick, "until_tick": until_tick,
                              "opener": opener, "written_by_ai": by_ai}
    digest.update(opener=opener, written_by_ai=by_ai, sections=sections)
    return digest
