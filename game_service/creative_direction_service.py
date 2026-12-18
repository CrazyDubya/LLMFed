"""Creative Direction service: sanitized authoring for wrestler voices, backstories,
career memories, and federation commentary booths.

All player-supplied text is sanitized and length-limited before storage and
before injection into LLM system prompts.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import commentary_service
from game_service.character_prompts import build_character_system_prompt
from models.federation_models import GameFederationDB
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB
from models.wrestler_models import GameWrestlerDB, GimmickHistoryDB, WrestlerBackstoryDB

VOCABULARIES = ("simple", "elaborate", "street", "academic", "theatrical", "terse")
CADENCES = ("rapid_fire", "slow_burn", "staccato", "conversational", "measured")
PROMO_TEMPOS = ("aggressive", "methodical", "erratic", "cool", "escalating", "explosive")
SPEECH_PATTERNS = (
    "third_person",
    "whispering",
    "short_sentences",
    "rhetorical_questions",
    "crowd_callouts",
    "sarcastic_applause",
    "yelling",
    "monotone",
)
FAMILY_SITUATIONS = ("single", "married", "divorced", "kids", "estranged")
MOTIVATIONS = ("passion", "money", "legacy", "escape", "family_tradition", "revenge", "glory")

MAX_CATCHPHRASES = 5
MAX_CATCHPHRASE_LEN = 120
MAX_SHORT_FIELD_LEN = 100
MAX_ORIGIN_STORY_LEN = 800
MAX_MEMORY_SUMMARY_LEN = 600
MAX_ANNOUNCER_NAME_LEN = 60
MAX_ANNOUNCER_BIO_LEN = 240

# Strip control characters and prompt-injection delimiters.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_RE = re.compile(
    r"(?i)(<\|[^|]*\|>|```+|###\s*(?:system|instruction|assistant|user)\b|ignore\s+(?:all\s+)?previous\s+instructions)"
)


def sanitize_prompt_text(raw: Optional[str], max_len: int = 240) -> str:
    """Clean and length-limit player-supplied text before storing or prompting."""
    if not raw:
        return ""
    text = _CONTROL_RE.sub("", str(raw))
    text = _INJECTION_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len].strip()


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token) for prompt preview display."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _active_gimmick(db: Session, wrestler_id: str) -> Optional[GimmickHistoryDB]:
    return db.query(GimmickHistoryDB).filter(
        GimmickHistoryDB.wrestler_id == wrestler_id,
        GimmickHistoryDB.is_active == True,
    ).first()


def _serialize_voice_style(gimmick: Optional[GimmickHistoryDB], wrestler: GameWrestlerDB) -> Dict[str, Any]:
    vs = dict((gimmick.voice_style if gimmick and isinstance(gimmick.voice_style, dict) else {}) or {})
    catchphrases = [str(c) for c in (vs.get("catchphrases") or []) if str(c).strip()]
    if not catchphrases and wrestler.catchphrase:
        catchphrases = [wrestler.catchphrase]
    return {
        "gimmick_name": gimmick.gimmick_name if gimmick else wrestler.name,
        "archetype": gimmick.archetype if gimmick else "anti_hero",
        "vocabulary": vs.get("vocabulary") or "elaborate",
        "cadence": vs.get("cadence") or "measured",
        "promo_tempo": vs.get("promo_tempo") or "methodical",
        "speech_patterns": [str(p) for p in (vs.get("speech_patterns") or []) if str(p).strip()],
        "catchphrases": catchphrases[:MAX_CATCHPHRASES],
    }


def _serialize_backstory(backstory: Optional[WrestlerBackstoryDB]) -> Dict[str, Any]:
    if backstory is None:
        return {
            "origin_story": "",
            "family_situation": "single",
            "pre_wrestling_career": "",
            "wrestling_motivation": "passion",
            "personal_struggles": [],
            "real_personality": {},
        }
    return {
        "origin_story": backstory.origin_story or "",
        "family_situation": backstory.family_situation or "single",
        "pre_wrestling_career": backstory.pre_wrestling_career or "",
        "wrestling_motivation": backstory.wrestling_motivation or "passion",
        "personal_struggles": list(backstory.personal_struggles or []),
        "real_personality": dict(backstory.real_personality or {}),
    }


def _serialize_memory(m: WrestlerMemoryDB) -> Dict[str, Any]:
    return {
        "id": m.id,
        "tier": m.tier,
        "period_start": m.period_start,
        "period_end": m.period_end,
        "label": m.period_start[:4] if m.tier == MEMORY_TIER_YEAR else m.period_start[:7],
        "summary": m.summary,
        "source": m.source or "template",
        "created_date": m.created_date,
    }


def get_wrestler_creative_direction(db: Session, world_id: str, wrestler_id: str) -> Dict[str, Any]:
    """Return voice style, backstory, memories, and live assembled prompt preview."""
    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if wrestler is None:
        raise ValueError(f"Wrestler {wrestler_id} not found in world {world_id}")

    gimmick = _active_gimmick(db, wrestler.id)
    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler.id
    ).first()
    memories = (
        db.query(WrestlerMemoryDB)
        .filter(
            WrestlerMemoryDB.world_id == world_id,
            WrestlerMemoryDB.wrestler_id == wrestler.id,
        )
        .order_by(WrestlerMemoryDB.period_start.desc(), WrestlerMemoryDB.id.desc())
        .limit(24)
        .all()
    )

    assembled_prompt = build_character_system_prompt(db, wrestler.id)
    return {
        "wrestler": {
            "id": wrestler.id,
            "name": wrestler.name,
            "alignment": wrestler.alignment,
            "popularity": wrestler.popularity,
            "finisher_name": wrestler.finisher_name,
        },
        "voice_style": _serialize_voice_style(gimmick, wrestler),
        "backstory": _serialize_backstory(backstory),
        "memories": [_serialize_memory(m) for m in memories],
        "assembled_prompt": assembled_prompt,
        "estimated_tokens": estimate_tokens(assembled_prompt),
        "options": {
            "vocabularies": list(VOCABULARIES),
            "cadences": list(CADENCES),
            "promo_tempos": list(PROMO_TEMPOS),
            "speech_patterns": list(SPEECH_PATTERNS),
            "family_situations": list(FAMILY_SITUATIONS),
            "motivations": list(MOTIVATIONS),
        },
    }


def update_wrestler_voice_style(
    db: Session,
    world_id: str,
    wrestler_id: str,
    *,
    vocabulary: Optional[str] = None,
    cadence: Optional[str] = None,
    promo_tempo: Optional[str] = None,
    speech_patterns: Optional[List[str]] = None,
    catchphrases: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Update active gimmick voice_style with sanitized, length-limited values."""
    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if wrestler is None:
        raise ValueError(f"Wrestler {wrestler_id} not found in world {world_id}")

    gimmick = _active_gimmick(db, wrestler.id)
    if gimmick is None:
        gimmick = GimmickHistoryDB(
            wrestler_id=wrestler.id,
            gimmick_name=wrestler.name,
            archetype="anti_hero",
            alignment=wrestler.alignment or "face",
            voice_style={},
            is_active=True,
        )
        db.add(gimmick)
        db.flush()

    vs = dict(gimmick.voice_style or {})
    if vocabulary is not None:
        cleaned = sanitize_prompt_text(vocabulary, 40).lower().replace(" ", "_")
        if cleaned:
            vs["vocabulary"] = cleaned
    if cadence is not None:
        cleaned = sanitize_prompt_text(cadence, 40).lower().replace(" ", "_")
        if cleaned:
            vs["cadence"] = cleaned
    if promo_tempo is not None:
        cleaned = sanitize_prompt_text(promo_tempo, 40).lower().replace(" ", "_")
        if cleaned:
            vs["promo_tempo"] = cleaned
    if speech_patterns is not None:
        clean_patterns = []
        for p in speech_patterns[:8]:
            cp = sanitize_prompt_text(p, 40).lower().replace(" ", "_")
            if cp and cp not in clean_patterns:
                clean_patterns.append(cp)
        vs["speech_patterns"] = clean_patterns
    if catchphrases is not None:
        clean_phrases = []
        for phrase in catchphrases[:MAX_CATCHPHRASES]:
            cp = sanitize_prompt_text(phrase, MAX_CATCHPHRASE_LEN)
            if cp and cp not in clean_phrases:
                clean_phrases.append(cp)
        vs["catchphrases"] = clean_phrases
        if clean_phrases:
            wrestler.catchphrase = clean_phrases[0]

    gimmick.voice_style = vs
    db.flush()
    return get_wrestler_creative_direction(db, world_id, wrestler_id)


def update_wrestler_backstory(
    db: Session,
    world_id: str,
    wrestler_id: str,
    *,
    origin_story: Optional[str] = None,
    family_situation: Optional[str] = None,
    pre_wrestling_career: Optional[str] = None,
    wrestling_motivation: Optional[str] = None,
    personal_struggles: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Update or create WrestlerBackstoryDB with sanitized text."""
    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if wrestler is None:
        raise ValueError(f"Wrestler {wrestler_id} not found in world {world_id}")

    backstory = db.query(WrestlerBackstoryDB).filter(
        WrestlerBackstoryDB.wrestler_id == wrestler.id
    ).first()
    if backstory is None:
        backstory = WrestlerBackstoryDB(wrestler_id=wrestler.id)
        db.add(backstory)

    if origin_story is not None:
        backstory.origin_story = sanitize_prompt_text(origin_story, MAX_ORIGIN_STORY_LEN) or None
    if family_situation is not None:
        cleaned = sanitize_prompt_text(family_situation, 50)
        if cleaned:
            backstory.family_situation = cleaned
    if pre_wrestling_career is not None:
        backstory.pre_wrestling_career = sanitize_prompt_text(pre_wrestling_career, MAX_SHORT_FIELD_LEN) or None
    if wrestling_motivation is not None:
        cleaned = sanitize_prompt_text(wrestling_motivation, 50)
        if cleaned:
            backstory.wrestling_motivation = cleaned
    if personal_struggles is not None:
        backstory.personal_struggles = [
            sanitize_prompt_text(s, 60)
            for s in personal_struggles[:6]
            if sanitize_prompt_text(s, 60)
        ]

    db.flush()
    return get_wrestler_creative_direction(db, world_id, wrestler_id)


def update_wrestler_memory(
    db: Session,
    world_id: str,
    wrestler_id: str,
    memory_id: str,
    summary: str,
) -> Dict[str, Any]:
    """Edit a wrestler's career memory summary."""
    memory = db.query(WrestlerMemoryDB).filter(
        WrestlerMemoryDB.id == memory_id,
        WrestlerMemoryDB.world_id == world_id,
        WrestlerMemoryDB.wrestler_id == wrestler_id,
    ).first()
    if memory is None:
        raise ValueError(f"Memory {memory_id} not found for wrestler {wrestler_id}")

    cleaned = sanitize_prompt_text(summary, MAX_MEMORY_SUMMARY_LEN)
    if not cleaned:
        raise ValueError("Memory summary cannot be empty")
    memory.summary = cleaned
    memory.source = "edited"
    db.flush()
    return get_wrestler_creative_direction(db, world_id, wrestler_id)


def create_wrestler_memory(
    db: Session,
    world_id: str,
    wrestler_id: str,
    *,
    tier: int = MEMORY_TIER_MONTH,
    period_start: str,
    period_end: str,
    summary: str,
    created_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a custom career memory entry for a wrestler."""
    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if wrestler is None:
        raise ValueError(f"Wrestler {wrestler_id} not found in world {world_id}")
    if tier not in (MEMORY_TIER_MONTH, MEMORY_TIER_YEAR):
        raise ValueError("tier must be 1 (month) or 2 (year)")

    cleaned = sanitize_prompt_text(summary, MAX_MEMORY_SUMMARY_LEN)
    if not cleaned:
        raise ValueError("Memory summary cannot be empty")

    existing = db.query(WrestlerMemoryDB).filter(
        WrestlerMemoryDB.world_id == world_id,
        WrestlerMemoryDB.wrestler_id == wrestler_id,
        WrestlerMemoryDB.tier == tier,
        WrestlerMemoryDB.period_start == period_start,
    ).first()
    if existing is not None:
        existing.summary = cleaned
        existing.period_end = period_end
        existing.source = "edited"
    else:
        db.add(WrestlerMemoryDB(
            world_id=world_id,
            wrestler_id=wrestler_id,
            tier=tier,
            period_start=period_start[:10],
            period_end=period_end[:10],
            summary=cleaned,
            salient={},
            source="edited",
            created_date=(created_date or period_end)[:10],
        ))
    db.flush()
    return get_wrestler_creative_direction(db, world_id, wrestler_id)


def _commentary_booth_prompt_preview(fed: GameFederationDB, team: Dict[str, Dict[str, str]]) -> str:
    pbp = team["pbp"]
    color = team["color"]
    pbp_bio = f" — {pbp['bio']}" if pbp.get("bio") else ""
    color_bio = f" — {color['bio']}" if color.get("bio") else ""
    return (
        f"{commentary_service.SYSTEM_PROMPT}\n\n"
        f"Federation: {fed.name} ({fed.style or 'Pro Wrestling'}).\n"
        f"PBP: {pbp['name']} ({pbp['style']}{pbp_bio}).\n"
        f"COLOR: {color['name']} ({color['style']}, sides with the {color['lean']}s{color_bio})."
    )


def get_commentary_booth(db: Session, fed: GameFederationDB) -> Dict[str, Any]:
    team = commentary_service.team_for_federation(fed)
    db.flush()
    prompt_preview = _commentary_booth_prompt_preview(fed, team)
    return {
        "federation_id": fed.id,
        "federation_name": fed.name,
        "commentary_team": {
            "pbp": {
                "name": team["pbp"].get("name", ""),
                "style": team["pbp"].get("style", "measured"),
                "bio": team["pbp"].get("bio", ""),
            },
            "color": {
                "name": team["color"].get("name", ""),
                "style": team["color"].get("style", "analytical"),
                "lean": team["color"].get("lean", "heel"),
                "bio": team["color"].get("bio", ""),
            },
        },
        "options": {
            "pbp_styles": list(commentary_service.PBP_STYLES),
            "color_styles": list(commentary_service.COLOR_STYLES),
            "leans": list(commentary_service.LEANS),
        },
        "assembled_prompt": prompt_preview,
        "estimated_tokens": estimate_tokens(prompt_preview),
    }


def update_commentary_booth(
    db: Session,
    fed: GameFederationDB,
    *,
    pbp_name: str,
    pbp_style: str,
    pbp_bio: Optional[str] = None,
    color_name: str,
    color_style: str,
    color_lean: str,
    color_bio: Optional[str] = None,
) -> Dict[str, Any]:
    clean_pbp_name = sanitize_prompt_text(pbp_name, MAX_ANNOUNCER_NAME_LEN)
    clean_color_name = sanitize_prompt_text(color_name, MAX_ANNOUNCER_NAME_LEN)
    if not clean_pbp_name or not clean_color_name:
        raise ValueError("Both play-by-play and color announcer names are required.")

    clean_pbp_style = sanitize_prompt_text(pbp_style, 30).lower()
    if clean_pbp_style not in commentary_service.PBP_STYLES:
        raise ValueError(f"pbp style must be one of {', '.join(commentary_service.PBP_STYLES)}")

    clean_color_style = sanitize_prompt_text(color_style, 30).lower()
    if clean_color_style not in commentary_service.COLOR_STYLES:
        raise ValueError(f"color style must be one of {', '.join(commentary_service.COLOR_STYLES)}")

    clean_lean = sanitize_prompt_text(color_lean, 10).lower()
    if clean_lean not in commentary_service.LEANS:
        raise ValueError(f"color lean must be one of {', '.join(commentary_service.LEANS)}")

    pbp_entry: Dict[str, str] = {"name": clean_pbp_name, "style": clean_pbp_style}
    clean_pbp_bio = sanitize_prompt_text(pbp_bio, MAX_ANNOUNCER_BIO_LEN)
    if clean_pbp_bio:
        pbp_entry["bio"] = clean_pbp_bio

    color_entry: Dict[str, str] = {
        "name": clean_color_name,
        "style": clean_color_style,
        "lean": clean_lean,
    }
    clean_color_bio = sanitize_prompt_text(color_bio, MAX_ANNOUNCER_BIO_LEN)
    if clean_color_bio:
        color_entry["bio"] = clean_color_bio

    fed.commentary_team = {"pbp": pbp_entry, "color": color_entry}
    db.flush()
    return get_commentary_booth(db, fed)
