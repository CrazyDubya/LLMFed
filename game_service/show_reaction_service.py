"""What the crowd reacts to besides the wrestling: stories, spectacle and surprise.

Fan moods (game_service.fan_service) weigh five things about a show. Match
quality and star power were always read from the card; these three used to be
the same number for every show. Now they come from what was booked:

- story: matches that belong to a running feud, and how hot it is, plus talking
  and angles. A card of cold matches sits at ``STORY_BASE``.
- spectacle: a PPV, gimmick matches and title matches.
- surprise: title changes, turns, surprise appearances and upsets.

A plain weekly show scores close to what every show used to get, so a normal
card moves nobody and a special one stands out. No random draws here.
"""

from __future__ import annotations

from typing import Dict, Iterable, List

from sqlalchemy.orm import Session

from models.game_models import (
    GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, StorylineDB, StorylineParticipantDB,
)

FEUD_STATUSES = ("brewing", "active", "climax")
PLAIN_TYPES = ("singles", "tag_team", "mixed_tag", "triple_threat", "fatal_four_way")
PLAIN_STIPULATIONS = ("", "title match", "none", "standard")

STORY_BASE = 35
STORY_PER_FEUD = 14         # at full heat; a lukewarm feud adds about half
STORY_PER_TALK = 4          # promos and angles, up to three
SPECTACLE_WEEKLY, SPECTACLE_PPV = 36, 62
SPECTACLE_PER_GIMMICK, SPECTACLE_PER_TITLE = 12, 4
SURPRISE_BASE = 22
SURPRISE_TITLE, SURPRISE_TURN, SURPRISE_ARRIVAL, SURPRISE_UPSET = 16, 14, 22, 8
UPSET_GAP = 20              # the winner was at least this much less popular


def feuds_between(db: Session, world_id: str, wrestler_ids: Iterable[str]) -> Dict[frozenset, StorylineDB]:
    """Running feuds between any two of these wrestlers, hottest first per pair."""
    ids = set(wrestler_ids)
    if len(ids) < 2:
        return {}
    sides: Dict[str, set] = {}
    feuds: Dict[str, StorylineDB] = {}
    for feud, wid in db.query(StorylineDB, StorylineParticipantDB.wrestler_id).join(
        StorylineParticipantDB, StorylineParticipantDB.storyline_id == StorylineDB.id,
    ).filter(
        StorylineDB.world_id == world_id, StorylineDB.status.in_(FEUD_STATUSES),
        StorylineParticipantDB.wrestler_id.in_(ids), StorylineParticipantDB.left_date.is_(None),
    ):
        feuds[feud.id] = feud
        sides.setdefault(feud.id, set()).add(wid)
    found: Dict[frozenset, StorylineDB] = {}
    for sid in sorted(sides, key=lambda s: (-(feuds[s].heat or 0), s)):
        people = sorted(sides[sid])
        for i, a in enumerate(people):
            for b in people[i + 1:]:
                found.setdefault(frozenset((a, b)), feuds[sid])
    return found


def _count(n: int, one: str, many: str) -> str:
    return one if n == 1 else f"{n} {many}"


def read(db: Session, show: ShowDB, segments: List, title_changes: int = 0, turns: int = 0) -> dict:
    """The three scores (0-100) and, in plain words, what drove them."""
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    matches = {m.id: m for m in db.query(MatchDB).filter(MatchDB.id.in_(match_ids))} if match_ids else {}
    cast: Dict[str, List[MatchParticipantDB]] = {}
    if match_ids:
        for p in db.query(MatchParticipantDB).filter(
            MatchParticipantDB.match_id.in_(match_ids), MatchParticipantDB.role == "competitor",
        ):
            cast.setdefault(p.match_id, []).append(p)
    everyone = {p.wrestler_id for ps in cast.values() for p in ps}
    popularity = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.popularity).filter(
        GameWrestlerDB.id.in_(everyone))) if everyone else {}
    feuds = feuds_between(db, show.world_id, everyone)

    story, feud_ids, upsets = float(STORY_BASE), set(), 0
    for ps in cast.values():
        people = {p.wrestler_id for p in ps}
        for pair, feud in feuds.items():
            if pair <= people and feud.id not in feud_ids:
                feud_ids.add(feud.id)
                story += STORY_PER_FEUD * (0.4 + 0.6 * min(100, feud.heat or 0) / 100)
        won = [popularity.get(p.wrestler_id) or 0 for p in ps if p.is_winner]
        lost = [popularity.get(p.wrestler_id) or 0 for p in ps if not p.is_winner]
        if won and lost and max(won) + UPSET_GAP <= max(lost):
            upsets += 1
    talks = sum(s.segment_type != "match" for s in segments)
    story += STORY_PER_TALK * min(3, talks)

    gimmicks = sum(
        m.match_type not in PLAIN_TYPES or (m.stipulation or "").strip().lower() not in PLAIN_STIPULATIONS
        for m in matches.values()
    )
    belts = sum(bool(m.is_title_match) for m in matches.values())
    ppv = show.show_type == "ppv"
    # The third gimmick match in a night adds nothing: it stops being special.
    spectacle = ((SPECTACLE_PPV if ppv else SPECTACLE_WEEKLY) + SPECTACLE_PER_GIMMICK * min(2, gimmicks)
                 + SPECTACLE_PER_TITLE * min(3, belts))

    arrivals = sum(bool((s.angle or {}).get("surprise")) for s in segments)
    surprise = (SURPRISE_BASE + SURPRISE_TITLE * min(2, title_changes) + SURPRISE_TURN * min(2, turns)
                + SURPRISE_ARRIVAL * min(2, arrivals) + SURPRISE_UPSET * min(2, upsets))

    reasons = [text for n, text in (
        (len(feud_ids), _count(len(feud_ids), "a running feud", "running feuds")),
        (title_changes, _count(title_changes, "a title change", "title changes")),
        (turns, _count(turns, "a turn", "turns")),
        (arrivals, _count(arrivals, "a surprise appearance", "surprise appearances")),
        (upsets, _count(upsets, "an upset", "upsets")),
        (gimmicks, _count(gimmicks, "a gimmick match", "gimmick matches")),
    ) if n]
    return {
        "storyline_quality": round(min(100.0, story), 1),
        "spectacle": min(100, spectacle),
        "surprise": min(100, surprise),
        "reasons": reasons,
    }
