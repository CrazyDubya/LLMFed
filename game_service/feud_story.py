"""Feud story pages and "previously on" hype packages.

A feud's page tells it in order: how it started, every match between the two
sides, every promo one cut on the other, every attack or confrontation, and how
it ended. Nothing new is stored for this; the beats are read back from the
matches, promos and the narrative log.

Before a pay-per-view, each feud with both sides booked against each other on
the card gets a short "previously on" package: a template built from the beats,
reworded by the AI when the world's AI is on and the day's budget allows. The
package is kept in the storyline's ``ai_notes["packages"]`` under the show's id,
so it's written once and costs nothing to read. A world can switch packages
off with ``world_config["hype_packages"] = False``.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from models.game_models import (
    GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PromoDB, ShowDB,
    ShowSegmentDB, StorylineDB, WorldDB,
)

LLM_FEATURE = "hype_package"
SETTING = "hype_packages"
LEAD_DAYS = 3  # packages are written this many days before the PPV, or on the day
MAX_BEATS = 60
MAX_PACKAGE_WORDS = 120
LOG_KINDS = ("storyline", "storyline_blowoff", "storyline_resolved", "angle_attack", "angle_backstage", "angle_interview")
FEUD_STATUSES = ("brewing", "active", "climax")


def enabled(world: Optional[WorldDB]) -> bool:
    return bool(((world.world_config or {}) if world else {}).get(SETTING, True))


def sides(db: Session, storyline: StorylineDB) -> List[GameWrestlerDB]:
    """The feud's two leads, protagonist first where roles say so."""
    parts = sorted(storyline.participants, key=lambda p: (p.role != "protagonist", p.id or 0))
    people = [db.get(GameWrestlerDB, p.wrestler_id) for p in parts[:2]]
    return [w for w in people if w is not None]


def _shared_matches(db: Session, a: str, b: str, since: Optional[str]) -> List[Tuple[MatchDB, Optional[ShowDB]]]:
    """Completed matches with both wrestlers in them, with their show, oldest first."""
    a_matches = db.query(MatchParticipantDB.match_id).filter(MatchParticipantDB.wrestler_id == a)
    both = {mid for (mid,) in db.query(MatchParticipantDB.match_id).filter(
        MatchParticipantDB.wrestler_id == b, MatchParticipantDB.match_id.in_(a_matches))}
    if not both:
        return []
    rows = db.query(MatchDB, ShowDB).outerjoin(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).outerjoin(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id,
    ).filter(MatchDB.id.in_(both), MatchDB.is_completed.is_(True)).all()
    out = [(m, s) for m, s in rows if not since or not s or s.game_date >= since]
    return sorted(out, key=lambda pair: ((pair[1].game_date if pair[1] else ""), pair[0].id))


def beats(db: Session, storyline: StorylineDB) -> List[dict]:
    """The feud, in order. Each beat: date, kind, text, and where it applies rating, match_id, show_id."""
    people = sides(db, storyline)
    names = {w.id: w.name for w in people}
    out: List[dict] = []
    if storyline.start_date:
        text = storyline.description or (f"{' and '.join(names.values())} start a feud." if names else "It begins.")
        out.append({"date": storyline.start_date, "kind": "start", "text": text})

    if len(people) == 2:
        a, b = people
        for match, show in _shared_matches(db, a.id, b.id, storyline.start_date):
            winner = names.get(match.winner_id) or (db.get(GameWrestlerDB, match.winner_id).name
                                                    if match.winner_id else None)
            where = f" at {show.name}" if show else ""
            kind = f"{match.stipulation} match" if match.stipulation else "Match"
            text = (f"{kind}{where}: {winner} won" if winner else f"{kind}{where}: no winner")
            if match.championship_id:
                text += ", title on the line"
            out.append({"date": show.game_date if show else (storyline.start_date or ""), "kind": "match",
                        "text": text + ".", "rating": match.match_rating, "match_id": match.id,
                        "show_id": show.id if show else None, "winner_id": match.winner_id})
        promos = db.query(PromoDB).filter(
            PromoDB.world_id == storyline.world_id,
            ((PromoDB.wrestler_id == a.id) & (PromoDB.target_wrestler_id == b.id))
            | ((PromoDB.wrestler_id == b.id) & (PromoDB.target_wrestler_id == a.id)),
        ).all()
        for promo in promos:
            if storyline.start_date and (promo.game_date or "") < storyline.start_date:
                continue
            speaker, target = names[promo.wrestler_id], names[promo.target_wrestler_id]
            out.append({"date": promo.game_date or "", "kind": "promo",
                        "text": f"{speaker} cut a promo on {target}.", "rating": promo.quality_rating})

    logs = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == storyline.world_id,
        GameNarrativeLogDB.event_type.in_(LOG_KINDS),
        GameNarrativeLogDB.game_date >= (storyline.start_date or ""),
    ).order_by(GameNarrativeLogDB.game_date, GameNarrativeLogDB.id).limit(2000).all()
    for row in logs:
        if storyline.id not in (row.involved_entities or []):
            continue
        kind = {"storyline_blowoff": "end", "storyline_resolved": "end", "storyline": "turn"}.get(
            row.event_type, "angle"
        )
        out.append({"date": row.game_date, "kind": kind, "text": row.description})

    if storyline.status == "resolved" and not any(b["kind"] == "end" for b in out):
        out.append({"date": storyline.end_date or "", "kind": "end",
                    "text": storyline.planned_blowoff or "The feud wound down."})
    order = {"start": 0, "promo": 1, "angle": 2, "turn": 3, "match": 4, "end": 5}
    out.sort(key=lambda beat: (beat["date"] or "", order[beat["kind"]]))
    return out[-MAX_BEATS:] if len(out) > MAX_BEATS else out


def record(beat_list: List[dict], people: List[GameWrestlerDB]) -> Dict[str, int]:
    """Head to head inside the feud: wins per side and matches with no winner."""
    tally = {w.id: 0 for w in people}
    other = 0
    for beat in beat_list:
        if beat["kind"] != "match":
            continue
        if beat.get("winner_id") in tally:
            tally[beat["winner_id"]] += 1
        else:
            other += 1
    return {**tally, "no_winner": other}


def story(db: Session, storyline: StorylineDB) -> dict:
    """Everything the feud page shows."""
    people = sides(db, storyline)
    beat_list = beats(db, storyline)
    packages = (storyline.ai_notes or {}).get("packages") or {}
    ordered_parts = sorted(storyline.participants, key=lambda p: (p.role != "protagonist", p.id or 0))
    wrestler_ids = [p.wrestler_id for p in ordered_parts]
    wrestler_names = {
        w.id: w.name
        for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(set(wrestler_ids))).all()
    } if wrestler_ids else {}
    participants = [
        {
            "wrestler_id": p.wrestler_id,
            "wrestler_name": wrestler_names.get(p.wrestler_id, "Unknown"),
            "role": p.role,
        }
        for p in ordered_parts
    ]
    return {
        "storyline_id": storyline.id, "world_id": storyline.world_id,
        "name": storyline.name, "status": storyline.status,
        "heat": storyline.heat, "storyline_type": storyline.storyline_type,
        "federation_id": storyline.federation_id,
        "description": storyline.description,
        "planned_blowoff": storyline.planned_blowoff,
        "resolution": storyline.planned_blowoff if storyline.status == "resolved" else None,
        "start_date": storyline.start_date,
        "end_date": storyline.end_date,
        "sides": [{"wrestler_id": w.id, "name": w.name} for w in people],
        "participants": participants,
        "record": record(beat_list, people),
        "beats": [{k: v for k, v in beat.items() if k != "winner_id"} for beat in beat_list],
        "packages": [{"show_id": show_id, **pkg} for show_id, pkg in sorted(
            packages.items(), key=lambda kv: kv[1].get("date") or "")],
        # The plan a feud template laid out when the feud was started (game_service.feud_template_service).
        "plan": (storyline.ai_notes or {}).get("template_plan"),
    }


# -- hype packages ------------------------------------------------------------------------

def _score_line(people: List[GameWrestlerDB], tally: Dict[str, int]) -> str:
    a, b = people
    wa, wb = tally.get(a.id, 0), tally.get(b.id, 0)
    if wa == wb == 0:
        return f"{a.name} and {b.name} have never settled it in the ring."
    if wa == wb:
        return f"They're even at {wa} win{'s' if wa != 1 else ''} each."
    lead, trail, hi, lo = (a, b, wa, wb) if wa > wb else (b, a, wb, wa)
    return f"{lead.name} leads {trail.name} {hi} to {lo}."


def template(storyline: StorylineDB, show: ShowDB, people: List[GameWrestlerDB], beat_list: List[dict]) -> str:
    a, b = people
    lines = [f"Previously, on the road to {show.name}: {a.name} and {b.name}."]
    start = next((beat for beat in beat_list if beat["kind"] == "start"), None)
    if start and start.get("date"):
        lines.append(f"It started on {start['date']}.")
    highlights = [beat for beat in beat_list if beat["kind"] in ("angle", "promo", "match")][-3:]
    lines += [beat["text"] for beat in highlights]
    lines.append(_score_line(people, record(beat_list, people)))
    lines.append(f"At {show.name}, they settle it.")
    return " ".join(lines)


def _prompt(storyline: StorylineDB, show: ShowDB, people: List[GameWrestlerDB], beat_list: List[dict]) -> str:
    facts = "\n".join(f"- {beat['date']}: {beat['text']}" for beat in beat_list[-12:])
    return (f"Write a 'previously on' hype package for the feud {storyline.name} between "
            f"{people[0].name} and {people[1].name}, airing before the pay-per-view {show.name}.\n"
            f"What happened, in order:\n{facts}\n"
            f"{_score_line(people, record(beat_list, people))}\n"
            f"Use only these facts. Name both wrestlers. Under {MAX_PACKAGE_WORDS} words, in the voice of a "
            "wrestling TV narrator. Don't name real people, companies or events. Plain text, no title.")


def write_package(db: Session, storyline: StorylineDB, show: ShowDB, *, commit: bool = False) -> Optional[dict]:
    """Write (or return the stored) package for this feud before this show."""
    from game_service import llm_client, llm_policy

    notes = dict(storyline.ai_notes or {})
    packages = dict(notes.get("packages") or {})
    if show.id in packages:
        return packages[show.id]
    people = sides(db, storyline)
    if len(people) != 2:
        return None
    beat_list = beats(db, storyline)
    text, source = template(storyline, show, people, beat_list), "template"
    if llm_policy.allowed(LLM_FEATURE):
        reply = (llm_client.llm_call(
            "You write short, vivid 'previously on' recaps for a pro wrestling TV show, in kayfabe.",
            _prompt(storyline, show, people, beat_list), fallback="", temperature=0.8, max_tokens=300,
            feature=LLM_FEATURE,
        ) or "").strip().strip('"')
        if reply and all(w.name in reply for w in people) and len(reply.split()) <= MAX_PACKAGE_WORDS + 20:
            text, source = reply, "llm"
    package = {"show_name": show.name, "date": show.game_date, "text": text, "source": source}
    packages[show.id] = package
    notes["packages"] = packages
    storyline.ai_notes = notes
    db.flush()
    if commit:
        db.commit()
    return package


def feuds_on_card(db: Session, show: ShowDB) -> List[StorylineDB]:
    """Running feuds whose two sides are booked in the same match on this card."""
    matches: Dict[str, set] = {}
    for match_id, wrestler_id in db.query(MatchParticipantDB.match_id, MatchParticipantDB.wrestler_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id,
    ).filter(ShowSegmentDB.show_id == show.id):
        matches.setdefault(match_id, set()).add(wrestler_id)
    if not matches:
        return []
    feuds = db.query(StorylineDB).filter(
        StorylineDB.world_id == show.world_id, StorylineDB.status.in_(FEUD_STATUSES),
        (StorylineDB.federation_id == show.federation_id) | StorylineDB.federation_id.is_(None),
    ).order_by(StorylineDB.heat.desc(), StorylineDB.id).all()
    out = []
    for feud in feuds:
        ids = [p.wrestler_id for p in sorted(feud.participants, key=lambda p: (p.role != "protagonist", p.id or 0))[:2]]
        if len(ids) == 2 and any(set(ids) <= people for people in matches.values()):
            out.append(feud)
    return out


def packages_for(db: Session, show: ShowDB) -> List[dict]:
    """The packages already written for this show, for its card."""
    out = []
    for feud in db.query(StorylineDB).filter(
        StorylineDB.world_id == show.world_id,
        (StorylineDB.federation_id == show.federation_id) | StorylineDB.federation_id.is_(None),
        StorylineDB.ai_notes.isnot(None),
    ).order_by(StorylineDB.heat.desc(), StorylineDB.id):
        pkg = ((feud.ai_notes or {}).get("packages") or {}).get(show.id)
        if pkg:
            out.append({"storyline_id": feud.id, "name": feud.name, "text": pkg["text"], "source": pkg["source"]})
    return out


def tick(db: Session, world: WorldDB, game_date: str, *, commit: bool = False) -> List[str]:
    """Write packages for pay-per-views coming up in the next few days."""
    if not enabled(world):
        return []
    until = (date.fromisoformat(game_date) + timedelta(days=LEAD_DAYS)).isoformat()
    shows = db.query(ShowDB).filter(
        ShowDB.world_id == world.id, ShowDB.show_type == "ppv", ShowDB.is_completed.is_(False),
        ShowDB.is_canceled.is_(False), ShowDB.game_date >= game_date, ShowDB.game_date <= until,
    ).order_by(ShowDB.game_date, ShowDB.id).all()
    lines = []
    for show in shows:
        for feud in feuds_on_card(db, show):
            if show.id in ((feud.ai_notes or {}).get("packages") or {}):
                continue
            if write_package(db, feud, show, commit=commit):
                fed = db.get(GameFederationDB, show.federation_id)
                lines.append(f"[HYPE] {fed.short_name or fed.name if fed else ''} {show.name}: "
                             f"'previously on' package for {feud.name} is ready.".replace("  ", " "))
    return lines
