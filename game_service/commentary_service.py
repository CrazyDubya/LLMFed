"""The commentary booth: an announce team that calls a match's big moments.

Each federation gets a two-person booth the first time one of its matches is
called: a play-by-play voice and a color commentator who leans heel or face.
The team is drawn from a generator seeded by the federation's id, so it never
touches the world's own random stream and comes out the same every time.

A match's commentary covers its highlight spots (``highlight_tier`` 2 and up,
at most :data:`MAX_SPOTS`, every finisher and the finish kept) and is stored
on the match once, in this shape::

    {
        "source": "llm" | "template",
        "team": {"pbp": {...}, "color": {...}},
        "intro": [{"speaker": "pbp" | "color", "name": str, "line": str}],
        "lines": [{"spot_index": int, "speaker": "pbp" | "color",
                   "name": str, "line": str}],
        "recap": str,
        "generated_date": "YYYY-MM-DD" | None,
    }

``spot_index`` is the spot's position in ``match.simulation_log``. Lines come
from templates unless the world allows the ``commentary`` LLM feature, in which
case one call writes them and anything the reply gets wrong falls back to the
template line for that spot.
"""

from __future__ import annotations

import logging
import random
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import aliased

from game_service import divisions
from game_service.ticker_query_helpers import get_match_competitor_wrestlers
from models.ids import stable_key
from models.game_models import (
    ChampionshipDB,
    GameFederationDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    StorylineDB,
    StorylineParticipantDB,
)

logger = logging.getLogger(__name__)

MAX_SPOTS = 12
MAX_LINES_PER_SPOT = 2
MAX_LINE_CHARS = 240
MIN_REPORT_CHARS, MAX_REPORT_CHARS = 20, 700
LIVE_STORYLINE_STATUSES = ("brewing", "active", "climax")

# Fictional announcers only: no real broadcaster's name belongs here.
FIRST_NAMES = (
    "Dale", "Marty", "Rhonda", "Gus", "Corinne", "Vic", "Trent", "Lorna",
    "Benny", "Sloane", "Hollis", "Darla", "Rex", "Imogen", "Walt", "Tamsin",
)
LAST_NAMES = (
    "Pruitt", "Okafor", "Vance", "Delacroix", "Haverford", "Brannigan",
    "Quill", "Mendel", "Strand", "Castellano", "Whitlock", "Ashby",
    "Kowalczyk", "Larkspur", "Dunmore", "Reyes",
)
PBP_STYLES = ("measured", "excitable", "old-school")
COLOR_STYLES = ("analytical", "bombastic", "dry")
LEANS = ("heel", "face")
MAX_ANNOUNCER_NAME_CHARS = 60

_in_flight_guard = threading.Lock()
_in_flight: Dict[str, threading.Event] = {}


# ---------------------------------------------------------------------------
# The announce team
# ---------------------------------------------------------------------------

def make_team(seed_key: str) -> Dict[str, Dict[str, str]]:
    """A booth drawn from its own generator, so the world's RNG is untouched."""
    rng = random.Random(f"commentary:{stable_key(seed_key)}")
    first = rng.sample(FIRST_NAMES, 2)
    last = rng.sample(LAST_NAMES, 2)
    return {
        "pbp": {"name": f"{first[0]} {last[0]}", "style": rng.choice(PBP_STYLES)},
        "color": {
            "name": f"{first[1]} {last[1]}",
            "style": rng.choice(COLOR_STYLES),
            "lean": rng.choice(LEANS),
        },
    }


def _valid_team(team: Any) -> bool:
    try:
        return (
            bool(team["pbp"]["name"]) and bool(team["color"]["name"])
            and team["color"].get("lean") in LEANS
        )
    except (KeyError, TypeError):
        return False


def team_for_federation(fed: GameFederationDB) -> Dict[str, Dict[str, str]]:
    """The federation's booth, made and stored the first time it's needed."""
    if not _valid_team(fed.commentary_team):
        fed.commentary_team = make_team(fed.id)
    return fed.commentary_team


def update_team(
    fed: GameFederationDB,
    pbp_name: str,
    pbp_style: str,
    color_name: str,
    color_style: str,
    color_lean: str,
) -> Dict[str, Dict[str, str]]:
    """Validate and save a federation's custom commentary booth."""
    pbp_clean = " ".join((pbp_name or "").split())
    color_clean = " ".join((color_name or "").split())
    if not pbp_clean or len(pbp_clean) > MAX_ANNOUNCER_NAME_CHARS:
        raise ValueError(f"Play-by-play announcer name must be 1-{MAX_ANNOUNCER_NAME_CHARS} characters")
    if not color_clean or len(color_clean) > MAX_ANNOUNCER_NAME_CHARS:
        raise ValueError(f"Color announcer name must be 1-{MAX_ANNOUNCER_NAME_CHARS} characters")
    if pbp_style not in PBP_STYLES:
        raise ValueError(f"Play-by-play style must be one of {', '.join(PBP_STYLES)}")
    if color_style not in COLOR_STYLES:
        raise ValueError(f"Color style must be one of {', '.join(COLOR_STYLES)}")
    if color_lean not in LEANS:
        raise ValueError(f"Color lean must be one of {', '.join(LEANS)}")
    team = {
        "pbp": {"name": pbp_clean, "style": pbp_style},
        "color": {"name": color_clean, "style": color_style, "lean": color_lean},
    }
    fed.commentary_team = team
    return team


def match_show(db, match: MatchDB) -> Tuple[Optional[ShowDB], Optional[GameFederationDB]]:
    """The show a match was on, and its federation, if the match is on a card."""
    show = db.query(ShowDB).join(
        ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id,
    ).filter(ShowSegmentDB.match_id == match.id).first()
    if show is None:
        return None, None
    fed = db.query(GameFederationDB).filter(
        GameFederationDB.id == show.federation_id,
        GameFederationDB.world_id == match.world_id,
    ).first()
    return show, fed


# ---------------------------------------------------------------------------
# What the booth knows going in
# ---------------------------------------------------------------------------

@dataclass
class _Context:
    names: Dict[str, str]
    alignments: Dict[str, str]
    competitors: List[str]
    winner_id: Optional[str]
    finish_type: Optional[str]
    title_name: Optional[str] = None
    title_outcome: Optional[str] = None  # "new" | "retained"
    storyline: Optional[str] = None
    last_met: Optional[str] = None
    show_name: Optional[str] = None
    is_ppv: bool = False
    duration: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    pronouns: Dict[str, str] = field(default_factory=dict)

    def name(self, wrestler_id: Optional[str]) -> str:
        return self.names.get(wrestler_id or "", "the challenger")

    @property
    def loser_id(self) -> Optional[str]:
        others = [c for c in self.competitors if c != self.winner_id]
        return others[0] if self.winner_id and others else None


def _shared_storyline(db, match: MatchDB, a: str, b: str) -> Optional[StorylineDB]:
    involved: Dict[str, set] = {a: set(), b: set()}
    for storyline_id, wrestler_id in db.query(
        StorylineParticipantDB.storyline_id, StorylineParticipantDB.wrestler_id,
    ).filter(StorylineParticipantDB.wrestler_id.in_(involved)):
        involved[wrestler_id].add(storyline_id)
    shared = involved[a] & involved[b]
    if not shared:
        return None
    return db.query(StorylineDB).filter(
        StorylineDB.id.in_(shared),
        StorylineDB.world_id == match.world_id,
        StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
    ).order_by(StorylineDB.heat.desc()).first()


def _last_meeting(db, match: MatchDB, a: str, b: str) -> Optional[MatchDB]:
    one, two = aliased(MatchParticipantDB), aliased(MatchParticipantDB)
    query = db.query(MatchDB).join(one, one.match_id == MatchDB.id).join(two, two.match_id == MatchDB.id).filter(
        one.wrestler_id == a, one.role == "competitor",
        two.wrestler_id == b, two.role == "competitor",
        MatchDB.id != match.id,
        MatchDB.world_id == match.world_id,
        MatchDB.is_completed.is_(True),
    )
    if match.created_at is not None:
        query = query.filter(MatchDB.created_at <= match.created_at)
    return query.order_by(MatchDB.created_at.desc()).first()


def build_context(db, match: MatchDB, show: Optional[ShowDB] = None) -> _Context:
    wrestlers = get_match_competitor_wrestlers(db, match.id)
    ctx = _Context(
        names={w.id: w.name for w in wrestlers},
        alignments={w.id: (w.alignment or "face") for w in wrestlers},
        pronouns={w.id: divisions.pronouns(w) for w in wrestlers},
        competitors=[w.id for w in wrestlers],
        winner_id=match.winner_id,
        finish_type=match.finish_type,
        show_name=show.name if show else None,
        is_ppv=bool(show and show.show_type == "ppv"),
        duration=match.duration_minutes,
    )
    if match.championship_id:
        title = db.query(ChampionshipDB).filter(
            ChampionshipDB.id == match.championship_id,
            ChampionshipDB.world_id == match.world_id,
        ).first()
        if title:
            ctx.title_name = title.name
            if match.winner_id and title.current_holder_id == match.winner_id:
                new_reign = show is not None and title.current_reign_start == show.game_date
                ctx.title_outcome = "new" if new_reign else "retained"
    if len(ctx.competitors) >= 2:
        a, b = ctx.competitors[:2]
        storyline = _shared_storyline(db, match, a, b)
        if storyline:
            ctx.storyline = storyline.name
        previous = _last_meeting(db, match, a, b)
        if previous and previous.winner_id in (a, b):
            loser = b if previous.winner_id == a else a
            ctx.last_met = f"{ctx.name(previous.winner_id)} beat {ctx.name(loser)}"
        elif previous and previous.winner_id is None:
            ctx.last_met = "they fought to a draw"
    return ctx


# ---------------------------------------------------------------------------
# Which spots get called
# ---------------------------------------------------------------------------

def highlight_indices(log: List[Dict[str, Any]], limit: int = MAX_SPOTS) -> List[int]:
    """Positions of the spots the booth calls: every tier 3, then tier 2 spread out."""
    tiers = [(i, int((spot or {}).get("highlight_tier", 1) or 1)) for i, spot in enumerate(log)]
    top = [i for i, tier in tiers if tier >= 3]
    middle = [i for i, tier in tiers if tier == 2]
    if len(top) >= limit:
        return top[-limit:]  # The finish is last; keep it
    room = limit - len(top)
    if len(middle) > room:
        if room == 1:
            middle = [middle[-1]]
        else:
            step = (len(middle) - 1) / (room - 1)
            middle = [middle[round(k * step)] for k in range(room)]
    return sorted(set(top) | set(middle))


def finish_index(log: List[Dict[str, Any]]) -> Optional[int]:
    """The spot the match ended on: the one marked as the finish, else the last.

    Count-outs and disqualifications can end a match without a spot marked
    ``is_finish``; the booth still calls the ending on the final spot.
    """
    for i in range(len(log) - 1, -1, -1):
        if (log[i] or {}).get("is_finish"):
            return i
    return len(log) - 1 if log else None


def called_spots(log: List[Dict[str, Any]], limit: int = MAX_SPOTS) -> List[int]:
    """The highlight spots plus the finish, still at most ``limit``."""
    indices = highlight_indices(log, limit)
    end = finish_index(log)
    if end is not None and end not in indices:
        if len(indices) >= limit:
            indices = indices[1:]
        indices = sorted(indices + [end])
    return indices


# ---------------------------------------------------------------------------
# Template lines
# ---------------------------------------------------------------------------

PBP_BY_TYPE = {
    "power": ("{a} plants {d} with a {move}!", "Raw power from {a}: {move}!"),
    "technical": ("Textbook {move} from {a}.", "{a} picks {d} apart with a {move}."),
    "aerial": ("{a} takes to the air, {move}!", "{a} flies! {move} connects on {d}!"),
    "brawling": ("{a} just unloads on {d}, {move}!", "Fists flying, {a} with a {move}!"),
    "submission": ("{a} locks in the {move}! {d} is in trouble!", "{move}! {d} is reaching for the ropes!"),
    "charisma": ("{a} plays to the crowd, then the {move}!",),
    "interference": ("Wait a minute, somebody's out here! {move}!",),
}
PBP_DEFAULT = ("{a} with the {move} on {d}.", "{move} from {a}!")
PBP_NEAR_FALL = (
    "Cover! One, two, NO! {d} kicks out!",
    "{a} hooks the leg! One, two... {d} gets a shoulder up!",
)
PBP_REVERSAL = ("{a} counters! {move}, and the tide turns!", "What a reversal from {a}!")

FINISH_LINES = {
    "pinfall": "One, two, three! {w} wins!",
    "submission": "{l} taps out! {w} wins it!",
    "count_out": "{l} can't beat the count! {w} takes it by count-out.",
    "disqualification": "The bell's ringing, that's a disqualification! {w} wins, but nobody's happy.",
    "last_person_standing": "{l} can't answer the ten count! {w} is the last one standing!",
    "ten_count": "{l} can't answer the ten count! {w} is the last man standing!",
    "i_quit": "{l} says it! I QUIT! {w} wins!",
}
FINISH_DEFAULT = "It's over! {w} wins!"
# Named moves: the booth calls a signature by name, and a finish by its finisher.
PBP_SIGNATURE = (
    "There it is, the {move}! {a} has put people away with that one before.",
    "{a} goes to the {move}! That's a signature move, and {d} knows it.",
    "The {move}! {a} lands the signature!",
)
FINISHER_CALL = " The {move} gets it done!"
DRAW_LINE = "That's the time limit! Nobody wins this one."

COLOR_FINISH = {
    ("heel", "heel"): "Told you. {w} is the smartest competitor in this business.",
    ("heel", "face"): "Lucky. {w} got lucky and everybody in this building knows it.",
    ("face", "face"): "That's how you do it! {w} did it the right way!",
    ("face", "heel"): "{w} cut every corner tonight, and it worked. I hate it.",
}
COLOR_FINISH_TWEENER = "You never know which {w} is going to show up, but tonight it was the winning one."
COLOR_NEAR_FALL = ("How did {d} kick out of that?", "{d} has more heart than anybody gave credit for.")
COLOR_BOTCH = "Ooh, that didn't land the way {a} wanted."
COLOR_BOTCH_MAJOR = "That looked bad. I hope {d} is all right."
COLOR_SHOOT = "That wasn't in anybody's plan. That looked real."
COLOR_CROWD = ("Listen to this crowd!", "This building is alive tonight!")


def _speaker(team: Dict[str, Dict[str, str]], role: str) -> str:
    return team[role]["name"]


def _line(team, role: str, text: str, spot_index: Optional[int] = None) -> Dict[str, Any]:
    entry = {"speaker": role, "name": _speaker(team, role), "line": text}
    if spot_index is not None:
        entry = {"spot_index": spot_index, **entry}
    return entry


def _pbp_text(spot: Dict[str, Any], ctx: _Context, rng: random.Random) -> str:
    a, d = ctx.name(spot.get("attacker")), ctx.name(spot.get("defender"))
    move = spot.get("move") or "big move"
    if spot.get("is_finish"):
        if not ctx.winner_id:
            return DRAW_LINE
        text = FINISH_LINES.get(ctx.finish_type or "", FINISH_DEFAULT).format(
            w=ctx.name(ctx.winner_id), l=ctx.name(ctx.loser_id))
        if spot.get("is_finisher") and spot.get("move") and spot.get("attacker") == ctx.winner_id:
            text += FINISHER_CALL.format(move=spot["move"])
        if ctx.title_name and ctx.title_outcome == "new":
            text += f" And we have a NEW {ctx.title_name} champion!"
        elif ctx.title_name and ctx.title_outcome == "retained":
            text += f" {ctx.name(ctx.winner_id)} is still the {ctx.title_name} champion!"
        return text
    if spot.get("is_near_fall"):
        return rng.choice(PBP_NEAR_FALL).format(a=a, d=d, move=move)
    if spot.get("reversed"):
        return rng.choice(PBP_REVERSAL).format(a=a, d=d, move=move)
    if spot.get("is_finisher"):
        return f"{a} hits the {move}! This could be it!"
    if spot.get("is_signature"):
        return rng.choice(PBP_SIGNATURE).format(a=a, d=d, move=move)
    templates = PBP_BY_TYPE.get(spot.get("move_type") or "", PBP_DEFAULT)
    return rng.choice(templates).format(a=a, d=d, move=move)


def _color_text(spot: Dict[str, Any], ctx: _Context, team, rng: random.Random) -> Optional[str]:
    a, d = ctx.name(spot.get("attacker")), ctx.name(spot.get("defender"))
    if spot.get("is_shoot"):
        return COLOR_SHOOT
    if spot.get("is_botch"):
        major = (spot.get("botch_severity") or "") in ("major", "severe", "dangerous")
        return (COLOR_BOTCH_MAJOR if major else COLOR_BOTCH).format(a=a, d=d)
    if spot.get("is_finish"):
        if not ctx.winner_id:
            return None
        lean = team["color"]["lean"]
        winner_side = ctx.alignments.get(ctx.winner_id, "face")
        w = ctx.name(ctx.winner_id)
        if winner_side not in LEANS:
            return COLOR_FINISH_TWEENER.format(w=w)
        return COLOR_FINISH[(lean, winner_side)].format(w=w)
    if spot.get("is_near_fall") and rng.random() < 0.5:
        return rng.choice(COLOR_NEAR_FALL).format(a=a, d=d)
    if int(spot.get("highlight_tier", 1) or 1) >= 3 and spot.get("crowd_reaction"):
        return rng.choice(COLOR_CROWD)
    return None


def _template_spot_lines(index: int, spot, ctx: _Context, team, rng) -> List[Dict[str, Any]]:
    lines = [_line(team, "pbp", _pbp_text(spot, ctx, rng), index)]
    color = _color_text(spot, ctx, team, rng)
    if color:
        lines.append(_line(team, "color", color, index))
    return lines


def _intro(ctx: _Context, team) -> List[Dict[str, Any]]:
    names = [ctx.name(c) for c in ctx.competitors]
    if len(names) >= 2:
        matchup = f"{', '.join(names[:-1])} and {names[-1]}"
    else:
        matchup = names[0] if names else "these two"
    if ctx.title_name:
        opener = f"The {ctx.title_name} is on the line as {matchup} go at it!"
    else:
        opener = f"Here we go: {matchup}!"
    intro = [_line(team, "pbp", opener)]
    if ctx.storyline:
        intro.append(_line(team, "color", f"There's real history here. This is all about {ctx.storyline}."))
    if ctx.last_met:
        intro.append(_line(team, "pbp", f"Last time these two met, {ctx.last_met}."))
    return intro


def _recap(ctx: _Context) -> str:
    if not ctx.winner_id:
        return f"{' and '.join(ctx.name(c) for c in ctx.competitors[:2])} fight to a draw."
    how = (ctx.finish_type or "pinfall").replace("_", " ")
    text = f"{ctx.name(ctx.winner_id)} beats {ctx.name(ctx.loser_id)} by {how}"
    if ctx.duration:
        text += f" after {ctx.duration} minutes"
    text += "."
    if ctx.title_name and ctx.title_outcome == "new":
        text += f" A new {ctx.title_name} champion is crowned."
    elif ctx.title_name and ctx.title_outcome == "retained":
        text += f" The {ctx.title_name} stays put."
    return text


# ---------------------------------------------------------------------------
# The LLM path
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You are a two-person professional wrestling announce team calling a match. "
    "PBP is the play-by-play voice; COLOR is the color commentator. "
    "Stay in character, keep every line under 30 words, and never invent results."
)


def _llm_prompt(log, indices: List[int], ctx: _Context, team) -> str:
    pbp, color = team["pbp"], team["color"]
    lines = [
        f"PBP: {pbp['name']} ({pbp['style']}). COLOR: {color['name']} "
        f"({color['style']}, sides with the {color['lean']}s).",
        "Wrestlers: " + ", ".join(
            f"{ctx.name(c)} ({ctx.alignments.get(c, 'face')}"
            + (f", {ctx.pronouns[c]}" if ctx.pronouns.get(c) else "") + ")"
            for c in ctx.competitors),
    ]
    if ctx.title_name:
        outcome = {"new": "the title changes hands", "retained": "the champion retains"}.get(
            ctx.title_outcome or "", "a title match")
        lines.append(f"Title: {ctx.title_name} ({outcome}).")
    if ctx.storyline:
        lines.append(f"Storyline: {ctx.storyline}.")
    if ctx.last_met:
        lines.append(f"Last meeting: {ctx.last_met}.")
    if ctx.winner_id:
        lines.append(f"Result: {_recap(ctx)}")
    else:
        lines.append("Result: a draw.")
    lines.append("Spots (index: what happened):")
    for i in indices:
        spot = log[i]
        flags = [f for f in ("is_finish", "is_finisher", "is_signature", "is_near_fall", "reversed", "is_botch",
                             "is_shoot")
                 if spot.get(f)]
        desc = spot.get("description") or f"{ctx.name(spot.get('attacker'))} {spot.get('move', '')}"
        lines.append(f"{i}: {desc} [{spot.get('move_type', '')}{', ' + ', '.join(flags) if flags else ''}]")
    lines.append(
        "Write one or two lines per spot, each as 'index | PBP | text' or 'index | COLOR | text', "
        "then a line 'RECAP: text' summing up the match in one sentence, and a final line "
        "'REPORT: text' with a wrestling journalist's two or three sentences on the match."
    )
    return "\n".join(lines)


def parse_report(text: str) -> Optional[str]:
    """The match report from the end of the booth's reply, or None."""
    for raw in reversed((text or "").splitlines()):
        head, _, body = raw.strip().partition(":")
        body = body.strip().strip('"')
        if head.upper() == "REPORT" and MIN_REPORT_CHARS <= len(body) <= MAX_REPORT_CHARS:
            return body
    return None


def parse_llm_lines(text: str, indices: List[int], team) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Keep only well-formed lines for spots we asked about; at most two per spot."""
    allowed = set(indices)
    kept: List[Dict[str, Any]] = []
    per_spot: Dict[int, int] = {}
    recap: Optional[str] = None
    for raw in (text or "").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        if raw.upper().startswith("RECAP:"):
            candidate = raw.split(":", 1)[1].strip().strip('"')
            if candidate and len(candidate) <= MAX_LINE_CHARS * 2:
                recap = candidate
            continue
        parts = [p.strip() for p in raw.split("|", 2)]
        if len(parts) != 3:
            continue
        index_text, speaker, line = parts
        try:
            index = int(index_text)
        except ValueError:
            continue
        role = {"PBP": "pbp", "COLOR": "color"}.get(speaker.upper())
        line = line.strip().strip('"')
        if index not in allowed or role is None or not line or len(line) > MAX_LINE_CHARS:
            continue
        if per_spot.get(index, 0) >= MAX_LINES_PER_SPOT:
            continue
        per_spot[index] = per_spot.get(index, 0) + 1
        kept.append(_line(team, role, line, index))
    return kept, recap


# ---------------------------------------------------------------------------
# Putting it together
# ---------------------------------------------------------------------------

def build_commentary(db, match: MatchDB, *, show: Optional[ShowDB] = None,
                     fed: Optional[GameFederationDB] = None, allow_llm: bool = True) -> Dict[str, Any]:
    """Write the booth's lines for a completed match. Stores nothing by itself."""
    from game_service import llm_client, llm_policy

    if show is None and fed is None:
        show, fed = match_show(db, match)
    team = team_for_federation(fed) if fed else make_team(match.world_id or match.id)
    ctx = build_context(db, match, show)
    log = [dict(spot or {}) for spot in (match.simulation_log or [])]
    indices = called_spots(log)
    end = finish_index(log)
    if end is not None:
        log[end]["is_finish"] = True
    rng = random.Random(f"commentary-lines:{stable_key(match.id)}")

    template: Dict[int, List[Dict[str, Any]]] = {
        i: _template_spot_lines(i, log[i], ctx, team, rng) for i in indices
    }
    source = "template"
    recap = _recap(ctx)
    report: Optional[str] = None
    by_spot = template

    if allow_llm and indices and llm_policy.allowed("commentary"):
        reply = llm_client.llm_call(
            SYSTEM_PROMPT, _llm_prompt(log, indices, ctx, team), fallback="",
            temperature=0.9, max_tokens=1000, feature="commentary",
        )
        llm_lines, llm_recap = parse_llm_lines(reply, indices, team)
        if llm_lines:
            source = "llm"
            by_spot = {i: [] for i in indices}
            for entry in llm_lines:
                by_spot[entry["spot_index"]].append(entry)
            for i in indices:  # Any spot the reply missed keeps its template line
                if not by_spot[i]:
                    by_spot[i] = template[i]
            if llm_recap:
                recap = llm_recap
            report = parse_report(reply)

    return {
        "source": source,
        "team": team,
        "intro": _intro(ctx, team),
        "lines": [entry for i in indices for entry in by_spot[i]],
        "recap": recap,
        "report": report,
        "generated_date": show.game_date if show else None,
    }


def ensure_commentary(db, match: MatchDB, *, show: Optional[ShowDB] = None,
                      fed: Optional[GameFederationDB] = None, allow_llm: bool = True,
                      commit: bool = False) -> Optional[Dict[str, Any]]:
    """The match's commentary, written once and stored.

    Safe to call from several requests at once: per-match single-flight
    coordination keeps one process from calling the LLM twice for the same
    match while allowing distinct matches to run concurrently, and the write
    only lands if no other process got there first. Returns ``None`` for a
    match that hasn't been wrestled.
    """
    if match.commentary:
        return match.commentary
    if not match.is_completed:
        return None
    match_id = match.id
    while True:
        with _in_flight_guard:
            inflight = _in_flight.get(match_id)
            if inflight is None:
                event = threading.Event()
                _in_flight[match_id] = event
                owner = True
            else:
                event = inflight
                owner = False

        if not owner:
            event.wait()
            if commit:
                # End any pre-existing read snapshot so SQLite WAL sees the leader's commit.
                db.rollback()
            stored = db.query(MatchDB.commentary).filter(MatchDB.id == match_id).scalar()
            if stored:
                db.expire(match, ["commentary"])
                return match.commentary
            continue

        try:
            stored = db.query(MatchDB.commentary).filter(MatchDB.id == match_id).scalar()
            if stored:
                db.expire(match, ["commentary"])
                return match.commentary
            # Run build_commentary (and llm_client.llm_call) with no lock held.
            data = build_commentary(db, match, show=show, fed=fed, allow_llm=allow_llm)
            if commit:
                # Preserve newly staged records (e.g. llm_tape entries from build_commentary)
                # while closing the read snapshot before acquiring a write transaction in WAL mode.
                pending_new = list(db.new)
                db.rollback()
                if pending_new:
                    db.add_all(pending_new)
            written = db.query(MatchDB).filter(
                MatchDB.id == match_id, MatchDB.commentary.is_(None),
            ).update({MatchDB.commentary: data}, synchronize_session=False)
            if not written:
                logger.debug("Commentary for match %s was written elsewhere first", match_id)
            db.expire(match, ["commentary"])
            if commit:
                db.commit()
            return match.commentary
        finally:
            with _in_flight_guard:
                _in_flight.pop(match_id, None)
            event.set()


def wants_eager_commentary(show: ShowDB, match: MatchDB) -> bool:
    """PPV matches and title matches are called as the show runs."""
    return show.show_type == "ppv" or bool(match.is_title_match or match.championship_id)
