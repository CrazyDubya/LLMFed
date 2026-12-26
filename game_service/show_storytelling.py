"""Canonical show storytelling serialization with spoiler protection.

All show presentation endpoints (show card, play-by-play, live show runner, and
shareable show pages) read show-level and segment-level storytelling fields from
this module so every view stays in sync and unplayed segments or shows never
leak outcomes, match stories, cage orders, crowd reactions, or post-show reports.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import feud_story
from game_service.fan_service import fan_base_from_json
from models.federation_models import GameFederationDB
from models.show_models import MatchDB, ShowDB, ShowSegmentDB


def house_show_report(show: ShowDB) -> Optional[Dict[str, Any]]:
    """Return the house show verdict report once the show has completed."""
    if not show.is_completed or show.show_type != "house_show":
        return None
    impact = show.audience_impact or {}
    if not impact.get("house_show"):
        return None
    return {
        "region": impact.get("region"),
        "rust_shaken_off": list(impact.get("rust_shaken_off") or []),
        "pairings": list(impact.get("pairings") or []),
    }


def quarter_hours_for(show: ShowDB) -> Optional[List[Dict[str, Any]]]:
    """Return quarter-hour viewer ratings once the show has completed."""
    if not show.is_completed:
        return None
    return show.quarter_hours if show.quarter_hours else None


def hype_packages_for(db: Session, show: ShowDB) -> List[Dict[str, Any]]:
    """Return PPV 'previously on' hype packages (safe for upcoming and completed PPVs)."""
    if show.show_type != "ppv":
        return []
    return feud_story.packages_for(db, show)


def fan_mix_for(db: Session, show: ShowDB) -> Optional[Dict[str, int]]:
    """Return current fan-segment populations for the show's federation, if available."""
    if not show.federation_id:
        return None
    row = db.query(GameFederationDB.fan_base_snapshot).filter(
        GameFederationDB.id == show.federation_id,
    ).one_or_none()
    snapshot = row[0] if row is not None else None
    if not snapshot or not snapshot.get("segments"):
        return None
    current = fan_base_from_json(snapshot).to_dict()
    segments = current.get("segments") or {}
    return {name: seg["population"] for name, seg in segments.items() if "population" in seg}


def show_storytelling(db: Session, show: ShowDB) -> Dict[str, Any]:
    """Serialize show-level storytelling fields with spoiler protection."""
    return {
        "quarter_hours": quarter_hours_for(show),
        "house_report": house_show_report(show),
        "hype": hype_packages_for(db, show),
    }


def chant_metadata(
    match: Optional[MatchDB],
    *,
    completed: bool,
    winner_name: Optional[str] = None,
    fan_mix: Optional[Dict[str, int]] = None,
) -> Optional[Dict[str, Any]]:
    """Return ChantMeter inputs for a completed match, or None if unplayed."""
    if not completed or match is None or not match.is_completed:
        return None
    return {
        "match_id": match.id,
        "crowd_heat": 50 if match.crowd_heat is None else match.crowd_heat,
        "rating": match.match_rating,
        "finish_type": match.finish_type,
        "is_title_match": bool(match.is_title_match),
        "stipulation": match.stipulation,
        "winner_name": winner_name,
        "fan_mix": fan_mix,
    }


def match_storytelling(
    match: Optional[MatchDB],
    *,
    completed: bool,
    winner_name: Optional[str] = None,
    fan_mix: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Serialize match-level storytelling fields (`story`, `order`, `chant`) when completed."""
    if not completed or match is None or not match.is_completed:
        return {}
    notes = match.notes or {}
    return {
        "story": notes.get("story"),
        "order": notes.get("order"),
        "chant": chant_metadata(match, completed=True, winner_name=winner_name, fan_mix=fan_mix),
    }


def segment_storytelling(
    segment: ShowSegmentDB,
    match: Optional[MatchDB] = None,
    *,
    completed: bool,
    winner_name: Optional[str] = None,
    fan_mix: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Serialize segment-level storytelling fields, omitting all spoilers if unplayed."""
    if not completed:
        return {}
    data: Dict[str, Any] = {
        "crowd_reaction": segment.crowd_reaction,
    }
    if match is not None and match.is_completed:
        data.update(match_storytelling(match, completed=True, winner_name=winner_name, fan_mix=fan_mix))
    return data
