"""Fan voice: what each kind of fan thought of a show, and fan mail for players.

After a show runs, its ``audience_impact`` records how each fan archetype's
satisfaction and numbers moved. :func:`write_fan_reviews` turns that into one
short reaction per archetype (casual, hardcore, family, smark, lapsed), stored
as a single ``WorldNewsDB`` article with category ``fan_review`` and the show
and federation ids in ``related_entities``. Text comes from templates unless
the world allows the ``fan_review`` LLM feature, in which case one call writes
all five and any archetype the reply misses keeps its template line.

To keep the news feed readable, a world gets at most
:data:`MAX_FAN_REVIEWS_PER_WEEK` reviews of NPC weekly shows per seven game
days; PPVs and shows by player-run federations are always reviewed.

:func:`write_fan_mail` sends a player-controlled wrestler a few lines from fans
of their alignment after a big match (rated 4 stars or more, a title match, or
any PPV match). Stored as ``fan_mail`` articles with the wrestler and match ids.
Templates only.

Outlet names are the fictional ones in :data:`game_service.news_service.OUTLETS`.
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from models.ids import stable_key
from models.game_models import (
    GameFederationDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    WorldNewsDB,
)
from game_service.news_service import OUTLETS

logger = logging.getLogger(__name__)

ARCHETYPES = ("casual", "hardcore", "family", "smark", "lapsed")
ARCHETYPE_LABELS = {
    "casual": "Casual fans",
    "hardcore": "Hardcore fans",
    "family": "Families",
    "smark": "Smart fans",
    "lapsed": "Lapsed fans",
}
MAX_FAN_REVIEWS_PER_WEEK = 6
MAX_REVIEW_LINE_CHARS = 280
BIG_MATCH_RATING = 4.0

# (archetype, mood) -> lines. {show} is the show's name.
REVIEW_LINES: Dict[str, Dict[str, tuple]] = {
    "casual": {
        "loved": ("Big stars, big moments. {show} was a blast.", "Didn't blink once. Already planning the next one."),
        "liked": ("Good night out. A few names I knew, a few I'll remember.",),
        "meh": ("It was fine. Had to look up who half of them were.",),
        "disliked": ("Kind of slow. Where were the stars?",),
        "hated": ("Changed the channel halfway through {show}.", "Not sure I'm coming back for this."),
    },
    "hardcore": {
        "loved": ("Workrate through the roof. {show} is going on the end-of-year list.",),
        "liked": ("Solid in-ring night. A couple of matches were worth the ticket alone.",),
        "meh": ("Middle of the road. Not much to rewatch.",),
        "disliked": ("Too many short matches and not enough wrestling.",),
        "hated": ("Lazy, sloppy, rushed. {show} was a waste of a card.",),
    },
    "family": {
        "loved": ("The kids were screaming the whole time. Best night out in months.",),
        "liked": ("Fun for everyone. The good guys won the ones that mattered.",),
        "meh": ("Kids got a bit restless in the middle.",),
        "disliked": ("Too dark for the little ones in places.",),
        "hated": ("Left early. Not what we brought the family for.",),
    },
    "smark": {
        "loved": ("Booking finally made sense. Every finish meant something at {show}.",),
        "liked": ("Smart card. A couple of payoffs I didn't see coming.",),
        "meh": ("Predictable, but the work was fine.",),
        "disliked": ("Who's writing this? Half the finishes went nowhere.",),
        "hated": ("{show} was a booking disaster from top to bottom.",),
    },
    "lapsed": {
        "loved": ("Tuned in for old times' sake and got hooked again.",),
        "liked": ("Better than I remembered. Might stick around.",),
        "meh": ("Same as it ever was. Not sure it's for me anymore.",),
        "disliked": ("Reminded me why I stopped watching.",),
        "hated": ("That settles it. I'm out.",),
    },
}
CHURN_TAIL = " Some of them won't be back."
GROWTH_TAIL = " They're bringing friends next time."

FAN_MAIL_LINES = {
    "face": (
        "Saw you at {show}. You're the reason I still watch.",
        "My kid has your shirt on right now. Keep fighting the right way.",
        "That match against {opponent} had my whole section on its feet.",
    ),
    "heel": (
        "Everyone booed and that's how I know you're the best in the building.",
        "You cheated against {opponent} and I loved every second of it.",
        "Don't listen to the crowd. They hate you because you're right.",
    ),
    "tweener": (
        "Not sure whose side you're on, and that's why I can't look away.",
        "That match with {opponent} at {show} was something else.",
    ),
}


def _mood(satisfaction_delta: float) -> str:
    if satisfaction_delta >= 4:
        return "loved"
    if satisfaction_delta >= 1:
        return "liked"
    if satisfaction_delta > -1:
        return "meh"
    if satisfaction_delta > -4:
        return "disliked"
    return "hated"


def _segments(show: ShowDB) -> Dict[str, Dict[str, float]]:
    impact = show.audience_impact or {}
    segments = impact.get("segments") if isinstance(impact, dict) else None
    if not isinstance(segments, dict):
        return {}
    return {name: data for name, data in segments.items() if name in ARCHETYPES and isinstance(data, dict)}


def template_reviews(show: ShowDB, segments: Dict[str, Dict[str, float]]) -> Dict[str, str]:
    """One line per archetype from its satisfaction and population change."""
    rng = random.Random(f"fan-review:{stable_key(show.id)}")
    reviews = {}
    for archetype in ARCHETYPES:
        data = segments.get(archetype)
        if data is None:
            continue
        mood = _mood(float(data.get("satisfaction_delta") or 0))
        line = rng.choice(REVIEW_LINES[archetype][mood]).format(show=show.name)
        population_delta = int(data.get("population_delta") or 0)
        if population_delta < 0:
            line += CHURN_TAIL
        elif population_delta > 0 and mood == "loved":
            line += GROWTH_TAIL
        reviews[archetype] = line
    return reviews


def _llm_reviews(show: ShowDB, segments, templates: Dict[str, str]) -> Dict[str, str]:
    from game_service import character_agent, llm_client, llm_policy

    if not llm_policy.allowed("fan_review"):
        return templates
    lines = [
        f"Show: {show.name} ({show.show_type}), rated {show.overall_rating or 0:.1f} stars, "
        f"{show.attendance or 0} in attendance.",
        "How each kind of fan's satisfaction (0-100 scale) and numbers moved:",
    ]
    for archetype in ARCHETYPES:
        data = segments.get(archetype)
        if data is None:
            continue
        lines.append(
            f"{archetype}: satisfaction {float(data.get('satisfaction_delta') or 0):+.1f}, "
            f"fans {int(data.get('population_delta') or 0):+d} ({_mood(float(data.get('satisfaction_delta') or 0))})"
        )
    lines.append(
        "Write one short reaction (under 40 words, first person, as a fan in the crowd) for each kind "
        "of fan listed, as 'CASUAL: text', 'HARDCORE: text', 'FAMILY: text', 'SMARK: text', 'LAPSED: text'. "
        "Match each mood. Don't name real people, companies or publications."
    )
    reply = llm_client.llm_call(
        "You write short, punchy fan reactions to a professional wrestling show.",
        "\n".join(lines), fallback="", temperature=0.9, max_tokens=500, feature="fan_review",
    )
    parsed = character_agent._parse_tagged_response(
        reply, {a: None for a in ARCHETYPES}, {})
    reviews = dict(templates)
    for archetype in templates:
        text = (parsed.get(archetype) or "").strip().strip('"')
        if text and len(text) <= MAX_REVIEW_LINE_CHARS:
            reviews[archetype] = text
    return reviews


def _week_start(game_date: str) -> str:
    return (datetime.strptime(game_date, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")


def _reviews_this_week(db, world_id: str, game_date: str) -> int:
    return db.query(WorldNewsDB).filter(
        WorldNewsDB.world_id == world_id,
        WorldNewsDB.category == "fan_review",
        WorldNewsDB.game_date >= _week_start(game_date),
        WorldNewsDB.game_date <= game_date,
    ).count()


def _always_reviewed(show: ShowDB, fed: Optional[GameFederationDB]) -> bool:
    return show.show_type == "ppv" or bool(fed and not fed.is_npc)


def write_fan_reviews(db, show: ShowDB, fed: Optional[GameFederationDB] = None) -> Optional[WorldNewsDB]:
    """Add the show's fan reviews to the world news. Returns the article, if any."""
    segments = _segments(show)
    if not segments:
        return None
    if not _always_reviewed(show, fed) and \
            _reviews_this_week(db, show.world_id, show.game_date) >= MAX_FAN_REVIEWS_PER_WEEK:
        return None
    reviews = _llm_reviews(show, segments, template_reviews(show, segments))
    article = WorldNewsDB(
        world_id=show.world_id,
        headline=f"What the fans thought of {show.name}",
        body="\n\n".join(f"{ARCHETYPE_LABELS[a]}: {reviews[a]}" for a in ARCHETYPES if a in reviews),
        category="fan_review",
        game_date=show.game_date,
        is_kayfabe=False,
        source=OUTLETS["fan_review"],
        related_entities=[show.id] + ([fed.id] if fed else []),
    )
    db.add(article)
    return article


def _is_big_match(show: ShowDB, match: MatchDB) -> bool:
    return (
        show.show_type == "ppv"
        or bool(match.is_title_match or match.championship_id)
        or (match.match_rating or 0) >= BIG_MATCH_RATING
    )


def write_fan_mail(db, show: ShowDB) -> List[WorldNewsDB]:
    """Fan mail for player wrestlers who worked a big match on this show."""
    rows = db.query(MatchDB, GameWrestlerDB).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id,
    ).join(
        MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id,
    ).join(
        GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id,
    ).filter(
        ShowSegmentDB.show_id == show.id,
        MatchDB.is_completed.is_(True),
        MatchParticipantDB.role == "competitor",
        GameWrestlerDB.is_npc.is_(False),
    ).all()
    letters = []
    for match, wrestler in rows:
        if not _is_big_match(show, match):
            continue
        opponent = db.query(GameWrestlerDB.name).join(
            MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id,
        ).filter(
            MatchParticipantDB.match_id == match.id,
            MatchParticipantDB.role == "competitor",
            GameWrestlerDB.id != wrestler.id,
        ).order_by(MatchParticipantDB.id).first()
        opponent_name = opponent[0] if opponent else "your opponent"
        alignment = wrestler.alignment if wrestler.alignment in FAN_MAIL_LINES else "face"
        rng = random.Random(f"fan-mail:{stable_key(match.id)}:{stable_key(wrestler.id)}")
        pool = FAN_MAIL_LINES[alignment]
        picked = rng.sample(pool, min(2, len(pool)))
        article = WorldNewsDB(
            world_id=show.world_id,
            headline=f"Fan mail for {wrestler.name}",
            body="\n\n".join(line.format(show=show.name, opponent=opponent_name) for line in picked),
            category="fan_mail",
            game_date=show.game_date,
            is_kayfabe=True,
            source=OUTLETS["fan_mail"],
            related_entities=[wrestler.id, match.id],
        )
        db.add(article)
        letters.append(article)
    return letters
