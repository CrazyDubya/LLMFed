"""
Kayfabe press: dirt sheet writers as recurring characters.

Four writers cover the whole world. Each has an outlet, a style, a track
record (credibility), sources inside each promotion and a running attitude
toward it. On Sundays they file scoops. Most are about something real (an
unhappy wrestler, a contract running out, money trouble); some are made up,
more often from the writers who care less about being right. Whether a scoop
is true stays hidden until it resolves a month later, and the writer's
credibility moves with it.

After a promoter's pay-per-view the press gets a few questions in. Answers
move morale, popularity, feud heat, momentum and how each writer feels about
the promotion. A promoter who denies a story that turns out true pays for it.
A promoter can also leak a good story to a friendly writer once a week.

AI promotions face the press too. Their promoter answers on the spot, in
character (a shark fires back, an old-school booker credits both workers),
and the answers move their wrestlers and momentum the same way. When the
world allows the ``press`` LLM feature, each writer's questions to a player
promotion are reworded in that writer's own voice; the choices and their
effects stay the same, and the template wording is the fallback.

Everything rolls from the world seed, so replays match.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Callable, Optional


from game_service import rng
from game_service.news_service import OUTLETS
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PressConferenceDB, ReporterDB,
    ScoopDB, ShowDB, ShowSegmentDB, WorldDB, WorldNewsDB, WrestlerRelationshipDB,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

CAST = (
    {"key": "ledger", "name": "Dutch Kowalczyk", "outlet": OUTLETS["dirt_sheet"], "style": "insider",
     "accuracy": 0.85},
    {"key": "wire", "name": "Marla Quince", "outlet": OUTLETS["newswire"], "style": "straight", "accuracy": 0.9},
    {"key": "backstage", "name": "Gail Ostrander", "outlet": OUTLETS["insider"], "style": "mark", "accuracy": 0.7},
    {"key": "cheap_seats", "name": "Benny Ruiz", "outlet": OUTLETS["fan_review"], "style": "hater",
     "accuracy": 0.55},
)
# How likely each kind of writer is to file in a given week.
FILE_RATE = {"insider": 0.8, "straight": 0.5, "mark": 0.5, "hater": 0.7}
SUNDAY = 6
RESOLVE_DAYS = 30
CONFERENCE_WINDOW_DAYS = 2  # a show this recent still gets a press conference
ANSWER_DAYS = 3
LEAK_COOLDOWN_DAYS = 7
LEAK_REFUSED_BELOW = -30  # a writer who feels this badly about you won't run your story
UNHAPPY_MORALE = 40
HAPPY_MORALE = 60
CONTRACT_SOON_DAYS = 60
MONEY_TIGHT = 50000
DEFAULT_SOURCE = 30
NO_COMMENT = {"key": "no_comment", "label": "No comment"}
LLM_FEATURE = "press"
MAX_QUESTION_CHARS = 240
VOICE = {
    "insider": "a dirt-sheet insider who hints at what they know backstage",
    "straight": "a straight news reporter, polite and precise",
    "mark": "an excitable fan-site writer who loves the product",
    "hater": "a snarky critic who expects the worst",
}
# What each kind of AI promoter tends to say, by question. Anything else is
# picked less often, and "No comment" now and then.
AI_LEANS = {
    "shark": {"main": "put_over", "feud": "fire_up", "rumor": "deny", "heckle": "fire_back"},
    "old_school": {"main": "credit_both", "feud": "close_book", "rumor": "no_comment", "heckle": "take_it"},
    "showman": {"main": "put_over", "feud": "fire_up", "rumor": "confirm", "heckle": "fire_back"},
    "upstart": {"main": "put_over", "feud": "fire_up", "rumor": "deny", "heckle": "fire_back"},
}
AI_LEAN_CHANCE = 0.6
AI_NO_COMMENT_CHANCE = 0.1


def _days_after(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def _clamp(v: float, lo: int = 0, hi: int = 100) -> int:
    return int(max(lo, min(hi, round(v))))


def _fed_label(fed: GameFederationDB) -> str:
    return fed.short_name or fed.name


async def _feds(db: AsyncSession, world_id: str) -> list[GameFederationDB]:
    return list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world_id, GameFederationDB.is_active).order_by(GameFederationDB.id))).all())


async def reporters(db: AsyncSession, world_id: str) -> list[ReporterDB]:
    order = {c["key"]: i for i, c in enumerate(CAST)}
    rows = list((await db.scalars(select(ReporterDB).where(ReporterDB.world_id == world_id))).all())
    return sorted(rows, key=lambda r: order.get(r.key, 99))


async def ensure_reporters(db: AsyncSession, world: WorldDB) -> bool:
    """Bring the cast into the world, and give every writer a footing in every promotion. True if anything changed."""
    changed = False
    have = {r.key: r for r in await reporters(db, world.id)}
    feds = await _feds(db, world.id)
    with rng.seeded(rng.world_seed(world), "press:cast", world.id):
        for c in CAST:
            r = have.get(c["key"])
            if r is None:
                r = ReporterDB(world_id=world.id, key=c["key"], name=c["name"], outlet=c["outlet"], style=c["style"],
                               accuracy=c["accuracy"], credibility=50, sources={}, attitude={})
                db.add(r)
                have[c["key"]] = r
                changed = True
            sources, attitude = dict(r.sources or {}), dict(r.attitude or {})
            for fed in feds:
                if fed.id not in sources:
                    sources[fed.id] = random.randint(15, 55)
                    changed = True
                if fed.id not in attitude:
                    attitude[fed.id] = -20 if c["style"] == "hater" else (15 if c["style"] == "mark" else 0)
                    changed = True
            r.sources, r.attitude = sources, attitude
    if changed:
        await db.flush()
    return changed


def _nudge(r: ReporterDB, field: str, fed_id: str, delta: int, lo: int, hi: int) -> None:
    values = dict(getattr(r, field) or {})
    values[fed_id] = _clamp(values.get(fed_id, DEFAULT_SOURCE if field == "sources" else 0) + delta, lo, hi)
    setattr(r, field, values)


def _attitude(r: ReporterDB, fed_id: str, delta: int) -> None:
    _nudge(r, "attitude", fed_id, delta, -100, 100)


def _source(r: ReporterDB, fed_id: str, delta: int) -> None:
    _nudge(r, "sources", fed_id, delta, 0, 100)


# ---------------------------------------------------------------------------
# Scoops
# ---------------------------------------------------------------------------

async def _signed(db: AsyncSession, fed_id: str) -> list[tuple[GameWrestlerDB, ContractDB]]:
    rows = list((await db.execute(select(GameWrestlerDB, ContractDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == fed_id, ContractDB.status == "active").order_by(GameWrestlerDB.id))).all())
    return [(w, c) for w, c in rows]


async def _real_stories(db: AsyncSession, fed: GameFederationDB, game_date: str) -> list[tuple[str, Optional[str], str]]:
    name = _fed_label(fed)
    soon = _days_after(game_date, CONTRACT_SOON_DAYS)
    stories = []
    for w, c in await _signed(db, fed.id):
        if (w.morale if w.morale is not None else 75) < UNHAPPY_MORALE:
            stories.append(("unhappy", w.id, f"{w.name} is unhappy backstage at {name}"))
        if c.end_date and game_date <= c.end_date <= soon:
            stories.append(("contract", w.id, f"{w.name}'s deal with {name} is up soon, and talks have gone quiet"))
    if (fed.budget or 0) < MONEY_TIGHT:
        stories.append(("money", None, f"Money is tight at {name}, and cuts may be coming"))
    return stories


async def _fake_stories(db: AsyncSession, fed: GameFederationDB, style: str) -> list[tuple[str, Optional[str], str]]:
    name = _fed_label(fed)
    if style == "mark":
        return [("hype", None, f"{name} is lining up a big-name signing")]
    stories = [("unhappy", w.id, f"{w.name} is unhappy backstage at {name}") for w, _ in await _signed(db, fed.id)
               if (w.morale if w.morale is not None else 75) >= HAPPY_MORALE]
    if (fed.budget or 0) >= MONEY_TIGHT:
        stories.append(("money", None, f"Money is tight at {name}, and cuts may be coming"))
    return stories or [("hype", None, f"{name} is lining up a big-name signing")]


async def _pending(db: AsyncSession, world_id: str, fed_id: str) -> list[ScoopDB]:
    return list((await db.scalars(select(ScoopDB).where(ScoopDB.world_id == world_id, ScoopDB.federation_id == fed_id, ScoopDB.status == "pending").order_by(ScoopDB.game_date, ScoopDB.id))).all())


async def _post(db: AsyncSession, world_id: str, game_date: str, headline: str, body: str, *, category: str, source: str,
          kayfabe: bool, related: list) -> WorldNewsDB:
    item = WorldNewsDB(world_id=world_id, headline=headline[:200], body=body, category=category, game_date=game_date,
                       is_kayfabe=kayfabe, source=source[:50], related_entities=[x for x in related if x])
    db.add(item)
    await db.flush()
    return item


async def _file(db: AsyncSession, world: WorldDB, r: ReporterDB, fed: GameFederationDB, kind: str, wrestler_id: Optional[str],
          claim: str, is_true: bool, game_date: str, stance: Optional[str] = None) -> ScoopDB:
    scoop = ScoopDB(world_id=world.id, reporter_id=r.id, federation_id=fed.id, kind=kind,
                    subject_wrestler_id=wrestler_id, claim=claim, is_true=is_true, game_date=game_date,
                    resolves_by=_days_after(game_date, RESOLVE_DAYS), status="pending", stance=stance)
    db.add(scoop)
    await db.flush()
    news = await _post(db, world.id, game_date, f"{r.outlet}: {claim}",
                 f"{r.name} of {r.outlet} reports that {claim[0].lower() + claim[1:]}. Nothing has been confirmed.",
                 category="rumors", source=r.outlet, kayfabe=False, related=[fed.id, wrestler_id])
    scoop.news_id = news.id
    return scoop


def _pick_fed(r: ReporterDB, feds: list[GameFederationDB]) -> GameFederationDB:
    weights = []
    for fed in feds:
        w = (r.sources or {}).get(fed.id, DEFAULT_SOURCE) + 5
        if r.style == "hater":
            w += max(0, -(r.attitude or {}).get(fed.id, 0))  # a grudge draws attention
        weights.append(w)
    return random.choices(feds, weights=weights, k=1)[0]


async def file_scoops(db: AsyncSession, world: WorldDB, game_date: str) -> list[str]:
    """Sunday: each writer may file one scoop about one promotion."""
    feds = await _feds(db, world.id)
    if not feds:
        return []
    events = []
    for r in await reporters(db, world.id):
        if random.random() >= FILE_RATE.get(r.style, 0.5):
            continue
        fed = _pick_fed(r, feds)
        taken = {(s.kind, s.subject_wrestler_id) for s in await _pending(db, world.id, fed.id)}
        real = [s for s in await _real_stories(db, fed, game_date) if (s[0], s[1]) not in taken]
        source = (r.sources or {}).get(fed.id, DEFAULT_SOURCE)
        roll = random.random()
        truthful = bool(real) and roll < r.accuracy * (0.6 + source / 250)
        if truthful:
            kind, wrestler_id, claim = random.choice(real)
        elif roll < r.accuracy:
            continue  # an honest writer with nothing solid files nothing
        else:
            fakes = [s for s in await _fake_stories(db, fed, r.style) if (s[0], s[1]) not in taken]
            if not fakes:
                continue
            kind, wrestler_id, claim = random.choice(fakes)
        await _file(db, world, r, fed, kind, wrestler_id, claim, truthful, game_date)
        events.append(f"{r.name} ({r.outlet}): {claim}")
    return events


async def _settle(db: AsyncSession, world: WorldDB, scoop: ScoopDB, game_date: str, log_event: Callable) -> Optional[str]:
    r = await db.get(ReporterDB, scoop.reporter_id)
    fed = await db.get(GameFederationDB, scoop.federation_id)
    if r is None or fed is None:
        scoop.status = "false"
        return None
    scoop.status = "true" if scoop.is_true else "false"
    r.credibility = _clamp((r.credibility or 50) + (5 if scoop.is_true else -5))
    if scoop.is_true:
        _source(r, fed.id, 5)
    line = None
    if scoop.stance == "denied" and scoop.is_true:
        fed.momentum = _clamp((fed.momentum or 50) - 3)
        _attitude(r, fed.id, -10)
        line = f"{_fed_label(fed)} denied it, and {r.name} was right: momentum -3"
    elif scoop.stance == "denied":
        fed.momentum = _clamp((fed.momentum or 50) + 1)
        line = f"{_fed_label(fed)} called {r.name}'s story false, and it was: momentum +1"
    elif scoop.stance == "confirmed" and not scoop.is_true:
        fed.momentum = _clamp((fed.momentum or 50) - 2)
        line = f"{_fed_label(fed)} played along with a story that never happened: momentum -2"
    verdict = "was right" if scoop.is_true else "got it wrong"
    await _post(db, world.id, game_date, f"{r.name} {verdict} about {_fed_label(fed)}",
          f"A month ago {r.outlet} reported that {scoop.claim[0].lower() + scoop.claim[1:]}. "
          + ("It held up." if scoop.is_true else "It never came to pass."),
          category="rumors", source=r.outlet, kayfabe=False, related=[fed.id, scoop.subject_wrestler_id])
    if line and not fed.is_npc:
        log_event("press", line, [fed.id], 4)
    return line


async def _resolve_due(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable) -> list[str]:
    due = list((await db.scalars(select(ScoopDB).where(ScoopDB.world_id == world.id, ScoopDB.status == "pending", ScoopDB.resolves_by <= game_date).order_by(ScoopDB.resolves_by, ScoopDB.id))).all())
    return [line for line in [await _settle(db, world, s, game_date, log_event) for s in due] if line]


# ---------------------------------------------------------------------------
# Press conferences
# ---------------------------------------------------------------------------

async def _by_style(db: AsyncSession, world_id: str, style: str) -> Optional[ReporterDB]:
    return next((r for r in await reporters(db, world_id) if r.style == style), None)


async def _main_event(db: AsyncSession, show: ShowDB) -> tuple[Optional[GameWrestlerDB], Optional[GameWrestlerDB]]:
    seg = (await db.scalars(select(ShowSegmentDB).join(MatchDB, MatchDB.id == ShowSegmentDB.match_id).where(ShowSegmentDB.show_id == show.id, MatchDB.winner_id.isnot(None)).order_by(ShowSegmentDB.position.desc()))).first()
    if seg is None:
        return None, None
    match = await db.get(MatchDB, seg.match_id)
    winner = await db.get(GameWrestlerDB, match.winner_id)
    other = (await db.scalars(select(MatchParticipantDB).where(MatchParticipantDB.match_id == match.id, MatchParticipantDB.wrestler_id != match.winner_id, MatchParticipantDB.role == "competitor").order_by(MatchParticipantDB.id))).first()
    loser = await db.get(GameWrestlerDB, other.wrestler_id) if other else None
    return winner, loser


async def _questions(db: AsyncSession, world: WorldDB, fed: GameFederationDB, show: ShowDB) -> list[dict]:
    qs = []
    wire, ledger, hater = [await _by_style(db, world.id, s) for s in ("straight", "insider", "hater")]
    winner, loser = await _main_event(db, show)
    if winner is not None and wire is not None:
        qs.append({"id": "main", "reporter_id": wire.id,
                   "text": f"{winner.name} won the main event"
                           + (f" over {loser.name}" if loser else "") + ". What's next for them?",
                   "subject": {"winner_id": winner.id, "loser_id": loser.id if loser else None},
                   "choices": [{"key": "put_over", "label": "They're the future of this company"},
                               {"key": "credit_both", "label": "Both of them stole the show"}, NO_COMMENT]})
    if winner is not None and loser is not None and ledger is not None:
        qs.append({"id": "feud", "reporter_id": ledger.id,
                   "text": f"Is it over between {winner.name} and {loser.name}?",
                   "subject": {"winner_id": winner.id, "loser_id": loser.id},
                   "choices": [{"key": "fire_up", "label": "Not even close"},
                               {"key": "close_book", "label": "That chapter is closed"}, NO_COMMENT]})
    rumour = next(iter(sorted(await _pending(db, world.id, fed.id), key=lambda s: (s.game_date, s.id), reverse=True)), None)
    if rumour is not None and rumour.stance is None:
        r = await db.get(ReporterDB, rumour.reporter_id)
        qs.append({"id": "rumor", "reporter_id": r.id,
                   "text": f"{r.outlet} reported that {rumour.claim[0].lower() + rumour.claim[1:]}. Is it true?",
                   "subject": {"scoop_id": rumour.id},
                   "choices": [{"key": "deny", "label": "That's false"},
                               {"key": "confirm", "label": "I won't deny it"}, NO_COMMENT]})
    if hater is not None:
        text = ("That show was a mess. Why should fans keep paying?" if (show.overall_rating or 0) < 3
                else "The crowd looked thin tonight. Is the company in trouble?")
        qs.append({"id": "heckle", "reporter_id": hater.id, "text": text, "subject": {},
                   "choices": [{"key": "fire_back", "label": "Write what you want. The fans know better"},
                               {"key": "take_it", "label": "We hear it, and we'll do better"}, NO_COMMENT]})
    return qs


async def _names_in(q: dict, db: AsyncSession) -> list[str]:
    sub = q.get("subject") or {}
    return [w.name for w in (await _wrestler(db, sub.get("winner_id")), await _wrestler(db, sub.get("loser_id")))
            if w is not None and w.name in q["text"]]


async def _voiced(db: AsyncSession, world: WorldDB, fed: GameFederationDB, show: ShowDB, qs: list[dict]) -> list[dict]:
    """Reword each question in its writer's voice, when the world allows it. Templates are the fallback."""
    from game_service import character_agent, llm_policy

    if not qs or not llm_policy.allowed(LLM_FEATURE):
        return qs
    lines = [f"{_fed_label(fed)} just ran the pay-per-view {show.name}, rated {show.overall_rating or 0:.1f} stars.",
             "Reword each question below as its writer would ask it at the press conference. Keep every fact and "
             "every wrestler's name, keep it one question, under 35 words. Don't name real people, companies or "
             "publications. Answer as 'ID: question', one per line, using the IDs given."]
    for q in qs:
        r = await db.get(ReporterDB, q["reporter_id"])
        voice = VOICE.get(r.style, "a wrestling reporter") if r else "a wrestling reporter"
        lines.append(f"{q['id'].upper()} ({r.name if r else 'a writer'} of {r.outlet if r else 'the press'}, "
                     f"{voice}): {q['text']}")
    reply = character_agent._llm_call(
        "You write questions wrestling reporters ask a promoter at a press conference, in kayfabe.",
        "\n".join(lines), fallback="", temperature=0.9, max_tokens=400, feature=LLM_FEATURE,
    )
    parsed = character_agent._parse_tagged_response(reply, {q["id"]: None for q in qs}, {})
    out = []
    for q in qs:
        text = (parsed.get(q["id"]) or "").strip().strip('"')
        keeps_names = all(name in text for name in await _names_in(q, db))
        if text and len(text) <= MAX_QUESTION_CHARS and keeps_names:
            q = {**q, "text": text, "template": q["text"]}
        out.append(q)
    return out


async def _ai_style(db: AsyncSession, fed: GameFederationDB) -> Optional[str]:
    from game_service import rival_service

    row = await rival_service.promoter(db, fed.id)
    return row.style if row is not None else None


def _ai_pick(style: Optional[str], q: dict) -> str:
    keys = [c["key"] for c in q["choices"] if c["key"] != "no_comment"]
    if random.random() < AI_NO_COMMENT_CHANCE:
        return "no_comment"
    lean = AI_LEANS.get(style or "", {}).get(q["id"])
    if lean is not None and random.random() < AI_LEAN_CHANCE:
        return lean
    return random.choice(keys)


async def _ai_conference(db: AsyncSession, world: WorldDB, fed: GameFederationDB, show: ShowDB, game_date: str) -> Optional[str]:
    """An AI promotion faces the press after its pay-per-view and answers on the spot, in character."""
    qs = await _questions(db, world, fed, show)
    if not qs:
        return None
    style = await _ai_style(db, fed)
    with rng.seeded(rng.world_seed(world), f"press-ai:{show.game_date}:{fed.name}:{show.name}", world.id):
        chosen = {q["id"]: _ai_pick(style, q) for q in qs}
        conf = PressConferenceDB(world_id=world.id, federation_id=fed.id, show_id=show.id, game_date=game_date,
                                 expires_date=game_date, status="answered", questions=qs, answers=chosen,
                                 effects=[])
        db.add(conf)
        conf.effects = [await _apply(db, world, fed, q, chosen[q["id"]]) for q in qs]
    await _write_up(db, world, fed, conf)
    return f"{_fed_label(fed)} faced the press after {show.name}"


async def _open_conferences(db: AsyncSession, world: WorldDB, game_date: str) -> list[str]:
    earliest = _days_after(game_date, -CONFERENCE_WINDOW_DAYS)
    events = []
    for fed in await _feds(db, world.id):
        shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world.id, ShowDB.federation_id == fed.id, ShowDB.show_type == "ppv", ShowDB.is_completed, ~ShowDB.is_canceled, ShowDB.game_date >= earliest, ShowDB.game_date <= game_date).order_by(ShowDB.game_date, ShowDB.id))).all())
        for show in shows:
            if (await db.scalars(select(PressConferenceDB).where(PressConferenceDB.show_id == show.id))).first():
                continue
            if fed.is_npc:
                event = await _ai_conference(db, world, fed, show, game_date)
                if event:
                    events.append(event)
                continue
            qs = await _voiced(db, world, fed, show, await _questions(db, world, fed, show))
            if not qs:
                continue
            db.add(PressConferenceDB(world_id=world.id, federation_id=fed.id, show_id=show.id, game_date=game_date,
                                     expires_date=_days_after(game_date, ANSWER_DAYS), status="open", questions=qs,
                                     answers={}, effects=[]))
            events.append(f"The press wants a word with {_fed_label(fed)} after {show.name}")
    await db.flush()
    return events


async def _wrestler(db: AsyncSession, wid: Optional[str]) -> Optional[GameWrestlerDB]:
    return await db.get(GameWrestlerDB, wid) if wid else None


async def _heat(db: AsyncSession, world_id: str, a: str, b: str, delta: int) -> int:
    w1, w2 = sorted((a, b))
    rel = (await db.scalars(select(WrestlerRelationshipDB).where(WrestlerRelationshipDB.world_id == world_id, WrestlerRelationshipDB.wrestler1_id == w1, WrestlerRelationshipDB.wrestler2_id == w2))).first()
    if rel is None:
        rel = WrestlerRelationshipDB(world_id=world_id, wrestler1_id=w1, wrestler2_id=w2, rivalry_heat=0)
        db.add(rel)
    rel.rivalry_heat = _clamp((rel.rivalry_heat or 0) + delta)
    return rel.rivalry_heat


async def _apply(db: AsyncSession, world: WorldDB, fed: GameFederationDB, q: dict, key: str) -> str:
    r = await db.get(ReporterDB, q["reporter_id"])
    sub = q.get("subject") or {}
    winner, loser = await _wrestler(db, sub.get("winner_id")), await _wrestler(db, sub.get("loser_id"))
    if key == "no_comment":
        if r is not None:
            _attitude(r, fed.id, -3)
        return f"No comment for {r.name if r else 'the press'}"
    if q["id"] == "main" and winner is not None:
        if key == "put_over":
            winner.morale = _clamp((winner.morale if winner.morale is not None else 75) + 5)
            winner.popularity = _clamp((winner.popularity or 0) + 1)
            return f"{winner.name}: morale +5, popularity +1"
        for w in (winner, loser):
            if w is not None:
                w.morale = _clamp((w.morale if w.morale is not None else 75) + 3)
        return "Main event pair: morale +3 each"
    if q["id"] == "feud" and winner is not None and loser is not None:
        if key == "fire_up":
            heat = await _heat(db, world.id, winner.id, loser.id, 10)
            fed.momentum = _clamp((fed.momentum or 50) + 1)
            return f"Feud heat up to {heat}, momentum +1"
        heat = await _heat(db, world.id, winner.id, loser.id, -10)
        return f"Feud heat down to {heat}"
    if q["id"] == "rumor":
        scoop = await db.get(ScoopDB, sub.get("scoop_id"))
        if scoop is None or scoop.status != "pending":
            return "That story has already played out"
        if key == "deny":
            scoop.stance = "denied"
            if r is not None:
                _attitude(r, fed.id, -5)
            return f"Denied {r.name if r else 'the'} story. It settles in a month"
        scoop.stance = "confirmed"
        if r is not None:
            _attitude(r, fed.id, 10)
            _source(r, fed.id, 5)
        return f"{r.name if r else 'The writer'} likes you more for it"
    if q["id"] == "heckle":
        if key == "fire_back":
            fed.momentum = _clamp((fed.momentum or 50) + 2)
            if r is not None:
                _attitude(r, fed.id, -15)
            return f"Momentum +2, and {r.name if r else 'the writer'} won't forget it"
        if r is not None:
            _attitude(r, fed.id, 10)
        return f"{r.name if r else 'The writer'} eases off"
    return "Noted"


async def _boss(db: AsyncSession, fed: GameFederationDB) -> str:
    """How the write-up names the promoter: an AI promotion's promoter by name."""
    if fed.is_npc:
        from game_service import rival_service

        row = await rival_service.promoter(db, fed.id)
        if row is not None:
            return f"{row.name}, the {_fed_label(fed)} boss,"
    return f"the {_fed_label(fed)} boss"


async def _write_up(db: AsyncSession, world: WorldDB, fed: GameFederationDB, conf: PressConferenceDB) -> None:
    show = await db.get(ShowDB, conf.show_id)
    boss = await _boss(db, fed)
    lines = []
    for q in conf.questions or []:
        key = (conf.answers or {}).get(q["id"], "no_comment")
        label = next((c["label"] for c in q["choices"] if c["key"] == key), "No comment")
        lines.append(f"Asked \"{q['text']}\", {boss} said: \"{label}\"")
    await _post(db, world.id, world.current_game_date,
          f"{_fed_label(fed)} boss faces the press after {show.name if show else 'the show'}",
          "\n".join(lines) if conf.status == "answered" else
          f"The {_fed_label(fed)} boss never showed up to face the press.",
          category="press", source=OUTLETS["newswire"], kayfabe=True, related=[fed.id])


async def answer(db: AsyncSession, world: WorldDB, federation_id: str, conference_id: str, answers: dict) -> PressConferenceDB:
    conf = await db.get(PressConferenceDB, conference_id)
    if conf is None or conf.world_id != world.id or conf.federation_id != federation_id:
        raise ValueError("Press conference not found")
    if conf.status != "open":
        raise ValueError("That press conference is over")
    qs = {q["id"]: q for q in conf.questions or []}
    for qid, key in answers.items():
        if qid not in qs:
            raise ValueError(f"Question {qid} not found")
        if key not in {c["key"] for c in qs[qid]["choices"]}:
            raise ValueError(f"That isn't an answer to question {qid}")
    fed = await db.get(GameFederationDB, federation_id)
    chosen = {qid: answers.get(qid, "no_comment") for qid in qs}
    conf.effects = [await _apply(db, world, fed, qs[qid], key) for qid, key in chosen.items()]
    conf.answers, conf.status = chosen, "answered"
    await _write_up(db, world, fed, conf)
    await db.flush()
    return conf


async def _expire(db: AsyncSession, world: WorldDB, game_date: str) -> list[str]:
    events = []
    for conf in list((await db.scalars(select(PressConferenceDB).where(PressConferenceDB.world_id == world.id, PressConferenceDB.status == "open", PressConferenceDB.expires_date < game_date))).all()):
        fed = await db.get(GameFederationDB, conf.federation_id)
        for q in conf.questions or []:
            r = await db.get(ReporterDB, q["reporter_id"])
            if r is not None:
                _attitude(r, fed.id, -3)
        fed.momentum = _clamp((fed.momentum or 50) - 1)
        conf.status, conf.answers = "expired", {}
        conf.effects = ["You skipped the press conference: momentum -1, and the writers noticed"]
        await _write_up(db, world, fed, conf)
        events.append(f"{_fed_label(fed)} skipped the press after a big show")
    await db.flush()
    return events


# ---------------------------------------------------------------------------
# Leaks
# ---------------------------------------------------------------------------

async def _last_leak(db: AsyncSession, world_id: str, fed_id: str) -> Optional[ScoopDB]:
    return (await db.scalars(select(ScoopDB).where(ScoopDB.world_id == world_id, ScoopDB.federation_id == fed_id, ScoopDB.stance == "leaked").order_by(ScoopDB.game_date.desc()))).first()


async def next_leak_date(db: AsyncSession, world: WorldDB, fed_id: str) -> Optional[str]:
    last = await _last_leak(db, world.id, fed_id)
    if last is None:
        return None
    nxt = _days_after(last.game_date, LEAK_COOLDOWN_DAYS)
    return nxt if nxt > world.current_game_date else None


async def leak(db: AsyncSession, world: WorldDB, federation_id: str, reporter_id: str) -> ScoopDB:
    """Hand a friendly writer a good story about your own promotion."""
    r = await db.get(ReporterDB, reporter_id)
    if r is None or r.world_id != world.id:
        raise ValueError("Reporter not found")
    if await next_leak_date(db, world, federation_id):
        raise ValueError("You already leaked a story this week")
    if (r.attitude or {}).get(federation_id, 0) < LEAK_REFUSED_BELOW:
        raise ValueError(f"{r.name} won't take your call")
    fed = await db.get(GameFederationDB, federation_id)
    from game_service.ppv_calendar_service import get_next_ppv
    ppv = await get_next_ppv(db, fed.id, world.current_game_date)
    claim = f"{_fed_label(fed)} has something big planned for {ppv.name if ppv else 'the coming weeks'}"
    scoop = await _file(db, world, r, fed, "hype", None, claim, True, world.current_game_date, stance="leaked")
    fed.momentum = _clamp((fed.momentum or 50) + 1)
    _attitude(r, fed.id, 5)
    _source(r, fed.id, 10)
    await db.flush()
    return scoop


# ---------------------------------------------------------------------------
# Daily tick and the promoter's view
# ---------------------------------------------------------------------------

async def tick(db: AsyncSession, world: WorldDB, game_date: str, log_event: Callable) -> list[str]:
    """Every day: settle due scoops, open and close press conferences. Sundays: file new scoops."""
    await ensure_reporters(db, world)
    with rng.seeded(rng.world_seed(world), f"press:{game_date}", world.id):
        events = await _resolve_due(db, world, game_date, log_event)
        events += await _expire(db, world, game_date)
        events += await _open_conferences(db, world, game_date)
        if date.fromisoformat(game_date).weekday() == SUNDAY:
            events += await file_scoops(db, world, game_date)
    await db.flush()
    return events


def _mood(v: int) -> str:
    if v >= 30:
        return "friendly"
    if v <= LEAK_REFUSED_BELOW:
        return "hostile"
    if v < 0:
        return "cool"
    return "neutral"


async def view(db: AsyncSession, world: WorldDB, federation_id: str) -> dict:
    names = {r.id: r for r in await reporters(db, world.id)}
    convs = list((await db.scalars(select(PressConferenceDB).where(PressConferenceDB.world_id == world.id, PressConferenceDB.federation_id == federation_id).order_by(PressConferenceDB.game_date.desc(), PressConferenceDB.id).limit(6))).all())
    convs.sort(key=lambda c: (c.status != "open", ))
    scoops = list((await db.scalars(select(ScoopDB).where(ScoopDB.world_id == world.id, ScoopDB.federation_id == federation_id).order_by(ScoopDB.game_date.desc(), ScoopDB.id).limit(10))).all())

    def _q(q: dict) -> dict:
        r = names.get(q["reporter_id"])
        return {"id": q["id"], "text": q["text"], "choices": q["choices"],
                "reporter": r.name if r else None, "outlet": r.outlet if r else None}

    async def _show(sid: str) -> Optional[str]:
        s = await db.get(ShowDB, sid)
        return s.name if s else None

    nxt = await next_leak_date(db, world, federation_id)
    return {
        "reporters": [{
            "id": r.id, "name": r.name, "outlet": r.outlet, "style": r.style, "credibility": r.credibility,
            "attitude": (r.attitude or {}).get(federation_id, 0),
            "mood": _mood((r.attitude or {}).get(federation_id, 0)),
            "source": (r.sources or {}).get(federation_id, DEFAULT_SOURCE),
            "takes_leaks": (r.attitude or {}).get(federation_id, 0) >= LEAK_REFUSED_BELOW,
        } for r in names.values()],
        "conferences": [{
            "id": c.id, "show_id": c.show_id, "show_name": await _show(c.show_id), "game_date": c.game_date,
            "expires_date": c.expires_date, "status": c.status, "questions": [_q(q) for q in c.questions or []],
            "answers": c.answers or {}, "effects": c.effects or [],
        } for c in convs],
        "scoops": [{
            "id": s.id, "reporter": names[s.reporter_id].name if s.reporter_id in names else None,
            "outlet": names[s.reporter_id].outlet if s.reporter_id in names else None,
            "claim": s.claim, "game_date": s.game_date, "resolves_by": s.resolves_by, "status": s.status,
            "stance": s.stance,
        } for s in scoops],
        "leak": {"available": nxt is None, "next_date": nxt},
    }
