"""
Storyline engine - creates and evolves feuds, alliances, and narrative arcs.

Storylines are created from triggers (match results, title changes, betrayals)
and evolve over time through shows and promos. Heat builds toward a blowoff
match at a PPV.
"""

import random
import logging
from typing import Optional
from sqlalchemy.orm import Session

from game_service import card_spot, divisions, lookups

from models.defaults import unless_none
from models.game_models import (
    StorylineDB, StorylineParticipantDB, StorylineType, GameWrestlerDB, GameFederationDB,
    ContractDB, MatchDB, MatchParticipantDB, GameNarrativeLogDB,
    LifeEventDB, WrestlerRelationshipDB, WorldDB,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Storyline templates
# ---------------------------------------------------------------------------

FEUD_TRIGGERS = [
    "{w1} attacked {w2} after their match!",
    "{w1} cost {w2} the championship opportunity!",
    "{w1} called out {w2} in a scathing promo!",
    "Tensions between {w1} and {w2} finally boiled over!",
    "{w1} stole {w2}'s finishing move, leading to a heated confrontation!",
]

ALLIANCE_TRIGGERS = [
    "{w1} and {w2} joined forces to take on a common enemy!",
    "{w1} came to the rescue of {w2} during a beatdown!",
    "{w1} and {w2} formed a new tag team!",
]

BETRAYAL_TRIGGERS = [
    "{w1} turned on longtime partner {w2} with a devastating attack!",
    "{w1} revealed they were behind {w2}'s recent misfortunes!",
    "{w1} walked out on {w2} during a title match, costing them the gold!",
]

STORYLINE_NAMES = {
    "feud": [
        "War of Wills", "Bad Blood", "The Grudge", "No Mercy",
        "Unfinished Business", "Path of Destruction", "Personal Vendetta",
        "The Rivalry", "Collision Course", "Score to Settle",
    ],
    "alliance": [
        "The Alliance", "Brothers in Arms", "United Front", "Power Pact",
        "The Partnership", "Dynamic Duo",
    ],
    "betrayal": [
        "The Betrayal", "Backstabbed", "Trust No One", "Fallen Alliance",
        "Broken Bond", "The Turn",
    ],
    "championship_chase": [
        "Road to Gold", "Championship Pursuit", "Title or Bust",
        "The Contender", "Golden Opportunity",
    ],
    "faction_war": [
        "War Games", "Gang Warfare", "Hostile Takeover", "Turf War",
        "The Invasion", "All-Out War", "Blood & Gold",
    ],
    "power_struggle": [
        "Civil War", "The Coup", "Throne Games", "Crown or Nothing",
        "House Divided", "Internal Combustion",
    ],
    "manager_betrayal": [
        "The Snake Sheds Its Skin", "Business Decision", "Free Agent",
        "Behind My Back", "Sold Out", "New Management",
    ],
}

FACTION_WAR_TRIGGERS = [
    "{s1} and {s2} erupted into an all-out brawl to close the show!",
    "{s1} invaded {s2}'s locker room, leaving destruction in their wake!",
    "The rivalry between {s1} and {s2} has reached a boiling point!",
    "{s1} issued a challenge to {s2} — winner takes all!",
]

MANAGER_BETRAYAL_TRIGGERS = [
    "{mgr} turned on {client}, revealing a secret alliance with their opponent!",
    "{mgr} walked out on {client} mid-match, leaving them to lose the championship!",
    "{mgr} announced they're done with {client} — and introduced their NEW client!",
    "Shocking betrayal! {mgr} hit {client} with a low blow and sided with the enemy!",
]


# ---------------------------------------------------------------------------
# Create storylines
# ---------------------------------------------------------------------------

LEGACY_STORYLINE_TYPE_ALIASES = {
    "title_chase": StorylineType.CHAMPIONSHIP_CHASE.value,
}
VALID_STORYLINE_TYPES = {st.value for st in StorylineType}
VALID_STORYLINE_STATUSES = ("brewing", "active", "climax", "resolved")


def normalize_storyline_type(storyline_type: str, *, strict: bool = False) -> str:
    """Normalize legacy storyline type aliases to canonical StorylineType values."""
    normalized = (storyline_type or "").strip().lower()
    normalized = LEGACY_STORYLINE_TYPE_ALIASES.get(normalized, normalized)
    if strict and normalized not in VALID_STORYLINE_TYPES:
        raise ValueError(f"Invalid storyline type: {storyline_type}")
    return normalized or StorylineType.FEUD.value


def validate_storyline_wrestler_ids(wrestler_ids: list[str]) -> set[str]:
    participant_ids = set(wrestler_ids)
    if len(participant_ids) != len(wrestler_ids):
        raise ValueError("Storyline wrestler IDs must be unique")
    return participant_ids


def create_storyline(db: Session, world_id: str, federation_id: str,
                     wrestler_ids: list, storyline_type: str = "feud",
                     name: str = None, description: str = None,
                     game_date: str = None,
                     kayfabe_level: int = 100) -> StorylineDB:
    """Create a new storyline between wrestlers."""
    world = db.get(WorldDB, world_id)
    if world is None:
        raise ValueError("World not found")
    storyline_type = normalize_storyline_type(storyline_type, strict=True)
    participant_ids = validate_storyline_wrestler_ids(wrestler_ids)
    wrestlers = db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.id.in_(participant_ids),
    ).all() if participant_ids else []
    if len(wrestlers) != len(participant_ids):
        raise ValueError("Wrestler not found in this world")

    if not name:
        names = STORYLINE_NAMES.get(storyline_type, STORYLINE_NAMES["feud"])
        name = random.choice(names)

    authored_description = bool(description)
    if not authored_description:
        w_names = dict(wrestlers)

        if storyline_type == "feud" and len(wrestler_ids) >= 2:
            template = random.choice(FEUD_TRIGGERS)
            description = template.format(
                w1=w_names.get(wrestler_ids[0], "???"),
                w2=w_names.get(wrestler_ids[1], "???"),
            )
        elif storyline_type == "betrayal" and len(wrestler_ids) >= 2:
            template = random.choice(BETRAYAL_TRIGGERS)
            description = template.format(
                w1=w_names.get(wrestler_ids[0], "???"),
                w2=w_names.get(wrestler_ids[1], "???"),
            )
        elif storyline_type == "alliance" and len(wrestler_ids) >= 2:
            template = random.choice(ALLIANCE_TRIGGERS)
            description = template.format(
                w1=w_names.get(wrestler_ids[0], "???"),
                w2=w_names.get(wrestler_ids[1], "???"),
            )
        else:
            description = f"A new {storyline_type} storyline unfolds."

    # Intents and initial world rivalries also reach this service directly.
    # Apply their world's policy here, reusing an outer tick/route scope.
    from game_service import llm_policy
    if not authored_description:
        with llm_policy.world_scope(db, world):
            if llm_policy.allowed("storyline_booker"):
                try:
                    from game_service.character_agent import booker_decide_storyline
                    names = [w_names.get(wid, "Unknown") for wid in wrestler_ids[:2]]
                    booker_result = booker_decide_storyline(
                        db, federation_id,
                        names[0] if names else "Unknown",
                        names[1] if len(names) > 1 else "Unknown",
                        context=f"Creating a {storyline_type} storyline.",
                    )
                    if booker_result.get("name"):
                        name = booker_result["name"]
                    if booker_result.get("description"):
                        description = booker_result["description"]
                    if booker_result.get("storyline_type"):
                        candidate = normalize_storyline_type(booker_result["storyline_type"])
                        if candidate in VALID_STORYLINE_TYPES:
                            storyline_type = candidate
                except Exception:
                    pass  # Keep template values

    storyline = StorylineDB(
        world_id=world_id,
        federation_id=federation_id,
        name=name,
        storyline_type=storyline_type,
        status="brewing",
        description=description,
        heat=random.randint(30, 50),
        start_date=game_date,
        kayfabe_level=kayfabe_level,
    )
    db.add(storyline)
    db.flush()

    # Add participants
    roles = ["protagonist", "antagonist"] + ["ally"] * (len(wrestler_ids) - 2)
    for i, wid in enumerate(wrestler_ids):
        role = roles[i] if i < len(roles) else "ally"
        db.add(StorylineParticipantDB(
            storyline_id=storyline.id,
            wrestler_id=wid,
            role=role,
            joined_date=game_date,
        ))

    return storyline


# ---------------------------------------------------------------------------
# Storyline progression
# ---------------------------------------------------------------------------

def progress_storyline(db: Session, storyline: StorylineDB, event_type: str,
                       heat_delta: int = 5, description: str = None):
    """Advance a storyline based on an event."""
    storyline.heat = max(0, min(100, storyline.heat + heat_delta))

    # Auto-escalate based on heat
    if storyline.status == "brewing" and storyline.heat >= 55:
        storyline.status = "active"
    elif storyline.status == "active" and storyline.heat >= 80:
        storyline.status = "climax"

    if description:
        world = db.get(WorldDB, storyline.world_id)
        db.add(GameNarrativeLogDB(
            world_id=storyline.world_id,
            game_date=world.current_game_date,
            tick=world.current_tick,
            event_type="storyline",
            description=description,
            involved_entities=[storyline.id],
            importance=6,
        ))


def resolve_storyline(db: Session, storyline: StorylineDB, resolution: str = None,
                      game_date: str = None):
    """Mark a storyline as resolved."""
    storyline.status = "resolved"
    if resolution:
        storyline.planned_blowoff = resolution
    if game_date and not storyline.end_date:
        storyline.end_date = game_date


def _normalize_participant_updates(participants: list) -> list[tuple[str, str | None]]:
    """Normalize participant update entries into (wrestler_id, optional role) pairs."""
    normalized: list[tuple[str, str | None]] = []
    for item in participants:
        if isinstance(item, str):
            wid, role = item, None
        elif isinstance(item, dict):
            wid = item.get("wrestler_id", "")
            role = item.get("role")
        else:
            wid = getattr(item, "wrestler_id", "")
            role = getattr(item, "role", None)
        if not wid:
            raise ValueError("Participant wrestler_id is required")
        normalized.append((wid, role.strip() if isinstance(role, str) and role.strip() else None))
    return normalized


def update_storyline(
    db: Session,
    storyline: StorylineDB,
    *,
    status: str | None = None,
    heat_boost: int = 0,
    name: str | None = None,
    description: str | None = None,
    storyline_type: str | None = None,
    planned_blowoff: str | None = None,
    resolution: str | None = None,
    participants: list | None = None,
    game_date: str | None = None,
    tick: int | None = None,
) -> StorylineDB:
    """Edit storyline metadata, participants, status, heat, or manually resolve it."""
    # Validate all inputs before mutating so failures leave DB state untouched.
    if status is not None:
        if status not in VALID_STORYLINE_STATUSES:
            raise ValueError(f"Invalid storyline status: {status}")
        if storyline.status == "resolved" and status != "resolved":
            raise ValueError("Resolved storylines cannot be reopened")

    cleaned_name: str | None = None
    if name is not None:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("Storyline name cannot be empty")
        cleaned_name = cleaned_name[:100]

    normalized_type: str | None = None
    if storyline_type is not None:
        normalized_type = normalize_storyline_type(storyline_type, strict=True)

    normalized_participants: list[tuple[str, str | None]] | None = None
    if participants is not None:
        normalized_participants = _normalize_participant_updates(participants)
        wrestler_ids = [wid for wid, _ in normalized_participants]
        if len(wrestler_ids) < 2:
            raise ValueError("Storyline requires at least 2 unique wrestlers")
        participant_ids = validate_storyline_wrestler_ids(wrestler_ids)
        found = db.query(GameWrestlerDB.id).filter(
            GameWrestlerDB.world_id == storyline.world_id,
            GameWrestlerDB.id.in_(participant_ids),
        ).all()
        if len(found) != len(participant_ids):
            raise ValueError("Wrestler not found in this world")

    # Apply metadata updates
    if cleaned_name is not None:
        storyline.name = cleaned_name
    if description is not None:
        storyline.description = description.strip() or None
    if normalized_type is not None:
        storyline.storyline_type = normalized_type
    if planned_blowoff is not None:
        storyline.planned_blowoff = planned_blowoff.strip() or None

    # Update participants atomically, preserving existing roles unless changed
    if normalized_participants is not None:
        existing_rows = db.query(StorylineParticipantDB).filter(
            StorylineParticipantDB.storyline_id == storyline.id,
        ).all()
        existing_by_wid = {row.wrestler_id: row for row in existing_rows}
        target_ids = {wid for wid, _ in normalized_participants}

        # Determine roles first so newly added wrestlers fill protagonist/antagonist if vacant
        assigned_roles: list[tuple[str, str]] = []
        used_roles: set[str] = set()
        for wid, explicit_role in normalized_participants:
            if explicit_role:
                used_roles.add(explicit_role)
            elif wid in existing_by_wid and existing_by_wid[wid].role:
                used_roles.add(existing_by_wid[wid].role)

        for wid, explicit_role in normalized_participants:
            if explicit_role:
                role = explicit_role
            elif wid in existing_by_wid and existing_by_wid[wid].role:
                role = existing_by_wid[wid].role
            elif "protagonist" not in used_roles:
                role = "protagonist"
                used_roles.add(role)
            elif "antagonist" not in used_roles:
                role = "antagonist"
                used_roles.add(role)
            else:
                role = "ally"
            assigned_roles.append((wid, role))

        for row in existing_rows:
            if row.wrestler_id not in target_ids:
                db.delete(row)
        db.flush()

        for wid, role in assigned_roles:
            existing = existing_by_wid.get(wid)
            if existing is not None:
                existing.role = role
                existing.left_date = None
            else:
                db.add(StorylineParticipantDB(
                    storyline_id=storyline.id,
                    wrestler_id=wid,
                    role=role,
                    joined_date=game_date,
                ))
        db.flush()

    # Apply heat boost
    if heat_boost:
        storyline.heat = max(0, min(100, (storyline.heat or 0) + heat_boost))

    # Apply status and resolution
    was_resolved = storyline.status == "resolved"
    resolution_text = resolution.strip() if isinstance(resolution, str) else None
    if resolution_text == "":
        resolution_text = None

    if status == "resolved":
        resolve_storyline(
            db,
            storyline,
            resolution=resolution_text,
            game_date=game_date,
        )
        if not was_resolved:
            current_parts = db.query(StorylineParticipantDB.wrestler_id).filter(
                StorylineParticipantDB.storyline_id == storyline.id,
            ).all()
            involved = [storyline.id] + [wid for (wid,) in current_parts]
            ending = storyline.planned_blowoff or "The storyline was resolved."
            db.add(GameNarrativeLogDB(
                world_id=storyline.world_id,
                game_date=game_date or storyline.end_date or "",
                tick=tick or 0,
                event_type="storyline_resolved",
                description=f"{storyline.name}: {ending}",
                involved_entities=involved,
                importance=7,
            ))
    elif status is not None:
        storyline.status = status
    elif was_resolved and resolution is not None:
        storyline.planned_blowoff = resolution_text

    db.flush()
    return storyline


# ---------------------------------------------------------------------------
# Blowoffs: a feud ends on a match, not only by fading away
# ---------------------------------------------------------------------------

# Storyline types settled by a match between the two sides. Alliances end
# some other way (a betrayal storyline usually takes their place).
BLOWOFF_TYPES = {
    "feud", "betrayal", "championship_chase", "title_chase",
    "faction_war", "power_struggle", "manager_betrayal",
}

# What a blowoff pays. The winner's popularity gain grows with the feud's heat.
WINNER_POPULARITY_PER_10_HEAT = 1   # 80 heat -> +8
WINNER_MORALE = 8
# Taste call (asked of the user): a loser who lost a great blowoff keeps their
# standing; otherwise they give up a little popularity and morale.
LOSER_POPULARITY_PENALTY = 3
LOSER_MORALE_PENALTY = 5
LOSER_PROTECTED_RATING = 4.0


def is_blowoff(storyline: StorylineDB, *, is_ppv: bool, is_main_event: bool,
               has_stipulation: bool) -> bool:
    """Whether a match between a storyline's two sides settles it.

    A feud at its climax ends on its next big stage: a PPV, a main event or a
    stipulation match. A hot feud that is merely active can still end at a PPV.
    """
    stype = normalize_storyline_type(storyline.storyline_type)
    if stype not in BLOWOFF_TYPES:
        return False
    if storyline.status == "climax":
        return is_ppv or is_main_event or has_stipulation
    if storyline.status == "active":
        return is_ppv and (storyline.heat or 0) >= 65
    return False


def blowoff_storyline(db: Session, storyline: StorylineDB, match: MatchDB,
                      winner: GameWrestlerDB, loser: GameWrestlerDB,
                      game_date: str, venue: str | None = None) -> dict:
    """Settle a storyline with the match that just finished, and pay it off."""
    heat = storyline.heat or 0
    rating = match.match_rating or 0.0

    winner_gain = max(1, round(heat / 10) * WINNER_POPULARITY_PER_10_HEAT)
    winner.popularity = min(100, unless_none(winner.popularity, 50) + winner_gain)
    winner.morale = min(100, unless_none(winner.morale, 75) + WINNER_MORALE)

    loser_protected = rating >= LOSER_PROTECTED_RATING
    loser_loss = 0 if loser_protected else LOSER_POPULARITY_PENALTY
    loser.popularity = max(0, unless_none(loser.popularity, 50) - loser_loss)
    if not loser_protected:
        loser.morale = max(0, unless_none(loser.morale, 75) - LOSER_MORALE_PENALTY)

    # The two have settled it, so their personal rivalry cools.
    rel = db.query(WrestlerRelationshipDB).filter(
        ((WrestlerRelationshipDB.wrestler1_id == winner.id) & (WrestlerRelationshipDB.wrestler2_id == loser.id))
        | ((WrestlerRelationshipDB.wrestler1_id == loser.id) & (WrestlerRelationshipDB.wrestler2_id == winner.id))
    ).first()
    if rel is not None and rel.rivalry_heat:
        rel.rivalry_heat = rel.rivalry_heat // 2

    if normalize_storyline_type(storyline.storyline_type) == "championship_chase" and match.is_title_match:
        resolution = (f"{winner.name} won the title from {loser.name}"
                      if _won_title(db, match, winner.id) else
                      f"{winner.name} turned back {loser.name}'s title chase")
    else:
        resolution = f"{winner.name} beat {loser.name} to end it"
    if venue:
        resolution += f" at {venue}"

    notes = dict(storyline.ai_notes or {})
    notes["blowoff"] = {
        "match_id": match.id, "winner_id": winner.id, "loser_id": loser.id,
        "rating": round(rating, 2), "heat": heat, "date": game_date,
        "winner_popularity": winner_gain, "loser_popularity": -loser_loss,
        "loser_protected": loser_protected,
    }
    storyline.ai_notes = notes
    resolve_storyline(db, storyline, resolution, game_date=game_date)

    world = db.get(WorldDB, storyline.world_id)
    db.add(GameNarrativeLogDB(
        world_id=storyline.world_id,
        game_date=game_date,
        tick=world.current_tick if world else 0,
        event_type="storyline_blowoff",
        description=f"{storyline.name}: {resolution}.",
        involved_entities=[storyline.id, winner.id, loser.id],
        importance=8,
    ))
    return notes["blowoff"]


def _won_title(db: Session, match: MatchDB, wrestler_id: str) -> bool:
    if not match.championship_id:
        return False
    from models.game_models import ChampionshipDB
    title = db.get(ChampionshipDB, match.championship_id)
    return bool(title and title.current_holder_id == wrestler_id)


def has_blowoff_stipulation(match: MatchDB) -> bool:
    """A real stipulation (a cage, a street fight), not just a title on the line or a cash-in."""
    stip = (match.stipulation or "").strip()
    return bool(stip) and stip.lower() not in ("title match", "briefcase cash-in")


def _match_stage(db: Session, match: MatchDB) -> tuple[bool, bool, str | None]:
    """(is_ppv, is_main_event, show name) for the show a match ran on."""
    segment, show = card_spot.segment_of(db, match), card_spot.show_of(db, match)
    if segment is None or show is None:
        return False, False, None
    is_main = card_spot.is_main_event(db, match, segment)
    return show.show_type == "ppv", is_main, show.name


# ---------------------------------------------------------------------------
# Auto-generate storylines for NPC federations
# ---------------------------------------------------------------------------

def auto_generate_storylines(db: Session, world_id: str, game_date: str):
    """Generate new storylines for NPC federations that need them.

    Called periodically from the world ticker.
    """
    npc_feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world_id,
        GameFederationDB.is_npc,
        GameFederationDB.is_active,
    ).all()

    new_storylines = []
    for fed in npc_feds:
        # Count active storylines
        active_count = db.query(StorylineDB).filter(
            StorylineDB.federation_id == fed.id,
            StorylineDB.status.in_(["brewing", "active", "climax"]),
        ).count()

        if active_count >= 3:
            continue  # Enough storylines already

        # Get roster
        contracts = db.query(ContractDB).filter(
            ContractDB.federation_id == fed.id,
            ContractDB.status == "active",
        ).all()
        wrestler_ids = [c.wrestler_id for c in contracts]

        if len(wrestler_ids) < 2:
            continue

        # Get wrestlers not already in active storylines
        in_storylines = set()
        active_sl = db.query(StorylineDB).filter(
            StorylineDB.federation_id == fed.id,
            StorylineDB.status.in_(["brewing", "active", "climax"]),
        ).all()
        for sl in active_sl:
            parts = db.query(StorylineParticipantDB).filter(
                StorylineParticipantDB.storyline_id == sl.id
            ).all()
            for p in parts:
                in_storylines.add(p.wrestler_id)

        available = [wid for wid in wrestler_ids if wid not in in_storylines]
        if len(available) < 2:
            continue

        # Pick two wrestlers for a new storyline, from one division unless the world mixes them
        mixed = divisions.intergender(db.get(WorldDB, world_id))
        if mixed:
            pair = random.sample(available, 2)
        else:
            people = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(available))}
            first = random.choice(available)
            partners = [wid for wid in available if wid != first
                        and divisions.can_face(people.get(first), people.get(wid), mixed)]
            if not partners:
                continue
            pair = [first, random.choice(partners)]
        stype = random.choices(
            ["feud", "championship_chase", "alliance", "betrayal"],
            weights=[50, 25, 15, 10],
            k=1,
        )[0]

        sl = create_storyline(
            db, world_id, fed.id, pair,
            storyline_type=stype,
            game_date=game_date,
        )
        new_storylines.append(sl)

    return new_storylines


# ---------------------------------------------------------------------------
# Match result → storyline trigger
# ---------------------------------------------------------------------------

def check_match_storyline_triggers(db: Session, match: MatchDB, game_date: str):
    """After a match completes, check if it should spawn or progress storylines."""
    if not match.is_completed:
        return

    participants = db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id,
        MatchParticipantDB.role == "competitor",
    ).all()

    if len(participants) < 2:
        return

    winner = next((p for p in participants if p.wrestler_id == match.winner_id), None)
    loser = next((p for p in participants if not p.is_winner), None)

    if not winner or not loser or winner.wrestler_id == loser.wrestler_id:
        return

    # Check existing storyline between these wrestlers
    existing = _find_storyline_between(db, winner.wrestler_id, loser.wrestler_id, match.world_id)

    if existing:
        # Progress existing storyline — heat scales with match quality
        rating = unless_none(match.match_rating, 3.0)
        base_heat = 8 if match.is_title_match else 6
        quality_bonus = max(0, int((rating - 3.0) * 3))  # +3 per star above 3.0
        card_bonus = 3 if getattr(match, 'card_position', '') == 'main_event' else 0
        heat_delta = base_heat + quality_bonus + card_bonus

        # Seasonal heat multiplier: storylines get a boost during PPV build windows
        try:
            from game_service.ppv_calendar_service import get_next_ppv, is_build_window
            show = card_spot.show_of(db, match)
            if show:
                next_ppv = get_next_ppv(db, show.federation_id, show.game_date)
                if next_ppv and is_build_window(show.game_date, next_ppv.scheduled_date):
                    if getattr(next_ppv, 'is_crown_jewel', False):
                        heat_delta = int(heat_delta * 2.0)  # Crown Jewel build: +100%
                    else:
                        heat_delta = int(heat_delta * 1.5)  # Regular PPV build: +50%
        except Exception:
            pass  # PPV calendar system is optional

        is_ppv, is_main, venue = _match_stage(db, match)
        if is_blowoff(existing, is_ppv=is_ppv, is_main_event=is_main,
                      has_stipulation=has_blowoff_stipulation(match)):
            w = db.get(GameWrestlerDB, winner.wrestler_id)
            lo = db.get(GameWrestlerDB, loser.wrestler_id)
            if w is not None and lo is not None:
                blowoff_storyline(db, existing, match, w, lo, game_date, venue)
                return

        progress_storyline(
            db, existing, "match_result", heat_delta,
            description=f"Their rivalry intensified after a {rating:.1f}-star match!",
        )
    else:
        # Small chance a competitive match spawns a new feud
        if match.match_rating and match.match_rating >= 3.5 and random.random() < 0.25:
            # Get federation from show segment
            show = card_spot.show_of(db, match)
            fed_id = show.federation_id if show else None

            # Two who shook hands after their last feud don't start another yet (respect_service).
            from game_service import respect_service
            if fed_id and not respect_service.at_peace(db, winner.wrestler_id, loser.wrestler_id, game_date):
                create_storyline(
                    db, match.world_id, fed_id,
                    [winner.wrestler_id, loser.wrestler_id],
                    storyline_type="feud",
                    game_date=game_date,
                )


def casts(db: Session, storyline_ids) -> dict[str, list[str]]:
    """storyline id -> the wrestlers in it, in the order they joined."""
    out: dict[str, list[str]] = {}
    ids = list(storyline_ids)
    if ids:
        for storyline_id, wrestler_id in db.query(
            StorylineParticipantDB.storyline_id, StorylineParticipantDB.wrestler_id,
        ).filter(StorylineParticipantDB.storyline_id.in_(ids)).order_by(StorylineParticipantDB.id):
            out.setdefault(storyline_id, []).append(wrestler_id)
    return out


def _find_storyline_between(
    db: Session, w1_id: str, w2_id: str, world_id: str, federation_id: Optional[str] = None
):
    """Find an active storyline involving both wrestlers."""
    involved: dict[str, set] = {w1_id: set(), w2_id: set()}
    for storyline_id, wrestler_id in db.query(
        StorylineParticipantDB.storyline_id, StorylineParticipantDB.wrestler_id,
    ).filter(StorylineParticipantDB.wrestler_id.in_(involved)):
        involved[wrestler_id].add(storyline_id)

    common = involved[w1_id] & involved[w2_id]
    if not common:
        return None

    query = db.query(StorylineDB).filter(
        StorylineDB.world_id == world_id,
        StorylineDB.id.in_(common),
        StorylineDB.status.in_(["brewing", "active", "climax"]),
    )
    if federation_id is not None:
        query = query.filter(StorylineDB.federation_id == federation_id)
    return query.first()


# ---------------------------------------------------------------------------
# Kayfabe spectrum: worked-shoot storylines from real events
# ---------------------------------------------------------------------------

WORKED_SHOOT_NAMES = [
    "Breaking Point", "Shoot to Kill", "Off Script", "Real Talk",
    "Behind the Curtain", "No Character Required", "The Unscripted",
]

WORKED_SHOOT_DESCRIPTIONS = [
    "What started as a real backstage conflict has become the hottest angle in the company.",
    "The lines between real life and storyline have blurred beyond recognition.",
    "Nobody is sure what's real and what's a work anymore — and that's the point.",
    "A personal grievance has spilled over into the ring.",
]


def check_life_event_storylines(db: Session, world_id: str, game_date: str):
    """Check if any public life events should become worked-shoot storylines.

    Only fires for federations with low-to-medium kayfabe strictness.
    """
    new_storylines = []

    # Find public, storyline-potential life events not yet used
    events = db.query(LifeEventDB).filter(
        LifeEventDB.world_id == world_id,
        LifeEventDB.is_public,
        LifeEventDB.storyline_potential,
        LifeEventDB.was_used_in_storyline.is_(False),
        LifeEventDB.is_active,
    ).all()

    for event in events:
        wrestler = lookups.by_id(db, GameWrestlerDB, event.wrestler_id)
        if not wrestler:
            continue

        # Find the wrestler's federation
        contract = db.query(ContractDB).filter(
            ContractDB.wrestler_id == wrestler.id,
            ContractDB.status == "active",
        ).first()
        if not contract:
            continue

        fed = lookups.by_id(db, GameFederationDB, contract.federation_id)
        if not fed:
            continue

        # Only low-to-medium kayfabe federations use real events
        strictness = unless_none(fed.kayfabe_strictness, 50)
        if strictness > 60:
            continue

        # Probability based on severity and fed's openness
        probability = (event.severity / 10.0) * ((100 - strictness) / 100.0) * 0.3
        if random.random() > probability:
            continue

        # Find a foil — someone the wrestler has a relationship with
        rel = db.query(WrestlerRelationshipDB).filter(
            ((WrestlerRelationshipDB.wrestler1_id == wrestler.id) |
             (WrestlerRelationshipDB.wrestler2_id == wrestler.id)),
            WrestlerRelationshipDB.rivalry_heat > 30,
        ).first()

        if rel:
            foil_id = rel.wrestler2_id if rel.wrestler1_id == wrestler.id else rel.wrestler1_id
        else:
            # Pick a random roster member
            roster = db.query(ContractDB).filter(
                ContractDB.federation_id == fed.id,
                ContractDB.status == "active",
                ContractDB.wrestler_id != wrestler.id,
            ).all()
            if not roster:
                continue
            foil_id = random.choice(roster).wrestler_id

        # Determine kayfabe level based on how "real" the source material is
        kayfabe_level = max(10, 50 - event.severity * 4)

        sl = create_storyline(
            db, world_id, fed.id,
            [wrestler.id, foil_id],
            storyline_type="feud",
            name=random.choice(WORKED_SHOOT_NAMES),
            description=random.choice(WORKED_SHOOT_DESCRIPTIONS),
            game_date=game_date,
            kayfabe_level=kayfabe_level,
        )
        event.was_used_in_storyline = True
        new_storylines.append(sl)
        logger.info("Created worked-shoot storyline '%s' from life event for %s",
                    sl.name, wrestler.name)

    return new_storylines


def check_relationship_collision_storylines(db: Session, world_id: str, game_date: str):
    """Check for real-vs-kayfabe relationship collisions that could become storylines.

    Detects: real friends booked as rivals, real enemies booked as allies.
    """
    new_storylines = []

    # Find relationships where real and kayfabe are in tension
    rels: list[WrestlerRelationshipDB] = lookups.rows(db.query(WrestlerRelationshipDB).filter(
        WrestlerRelationshipDB.world_id == world_id,
    ))

    for rel in rels:
        real = rel.real_relationship
        kayfabe = rel.kayfabe_alignment
        if not real or not kayfabe:
            continue

        # Real friends, kayfabe rivals — potential worked-shoot tension
        is_collision = (
            (real == "friends" and kayfabe == "rivals") or
            (real == "enemies" and kayfabe in ("allies", "tag_partners"))
        )
        if not is_collision:
            continue

        # Low probability per check — this is a slow-burn trigger
        if random.random() > 0.05:
            continue

        # Check if they already have an active storyline
        existing = _find_storyline_between(db, rel.wrestler1_id, rel.wrestler2_id, world_id)
        if existing:
            continue

        # Find federation
        contract = db.query(ContractDB).filter(
            ContractDB.wrestler_id == rel.wrestler1_id,
            ContractDB.status == "active",
        ).first()
        if not contract:
            continue

        fed = lookups.by_id(db, GameFederationDB, contract.federation_id)
        if not fed or unless_none(fed.kayfabe_strictness, 50) > 70:
            continue

        collision_type = "feud" if real == "enemies" else "betrayal"
        sl = create_storyline(
            db, world_id, fed.id,
            [rel.wrestler1_id, rel.wrestler2_id],
            storyline_type=collision_type,
            name=random.choice(WORKED_SHOOT_NAMES),
            description="The tension between these two has become impossible to contain.",
            game_date=game_date,
            kayfabe_level=30,
        )
        new_storylines.append(sl)

    return new_storylines
