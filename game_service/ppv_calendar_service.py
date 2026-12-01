"""
PPV Calendar Service — manages the yearly PPV schedule and build cycles.

PPVs are the destination; weekly TV exists to build toward them.
Federations get a calendar based on prestige:
  - High prestige (70+): 8-12 PPVs/year
  - Mid prestige (40-69): 4-6 PPVs/year
  - Low prestige (<40): 2-3 PPVs/year

Each PPV has:
  - A name, theme, and scheduled date
  - One designated "crown jewel" (the WrestleMania equivalent)
  - Penciled-in matches that become ink as the build progresses
  - A build cycle window (typically 4-6 weeks of weekly TV before the PPV)
"""

import random
import logging
from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy import update
from sqlalchemy.orm import Session

from models.game_models import (
    ChampionshipDB, PPVEventDB, BookingVisionDB, GameFederationDB,
    GameWrestlerDB, ShowDB, WorldDB, WrestlerPushDB,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PPV name pools by theme
# ---------------------------------------------------------------------------

PPV_NAMES_CROWN_JEWEL = [
    "WrestleRama", "Clash of Champions", "FinalDestination",
    "The Grand Spectacle", "Championship Showcase", "Legends Night",
    "SuperClash", "The Main Event", "GloryBound",
]

PPV_NAMES_GENERAL = [
    "Bad Blood", "No Mercy", "Backlash", "Vengeance",
    "Breaking Point", "Judgment Day", "Battleground",
    "Collision Course", "Showdown", "Payback",
    "No Way Out", "Lockdown", "Overdrive", "Breakdown",
    "King of the Ring", "Night of Champions",
    "Street Fight", "Extreme Rules", "Money in the Bank",
    "Steel Cage Chaos", "Last Stand", "Uprising",
]

PPV_THEMES = [
    "grudge_matches",    # Blowoff feuds
    "tournament",        # King of the Ring style
    "showcase",          # Best matches possible
    "extreme",           # Gimmick matches
    "championship",      # Every title defended
    "grudge_matches",    # More feuds (weighted higher)
]


def lock_ppv_calendar_world(db: Session, world_id: str) -> WorldDB | None:
    """Serialize PPV calendar writes with the world's daily tick."""
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores SELECT FOR UPDATE; acquire its write lock without changing the world.
        db.execute(update(WorldDB).where(WorldDB.id == world_id).values(
            current_tick=WorldDB.current_tick, updated_at=WorldDB.updated_at,
        ).execution_options(synchronize_session=False))
    return db.query(WorldDB).filter_by(id=world_id).populate_existing().with_for_update().one_or_none()


def list_announced_ppvs(db: Session, world: WorldDB) -> list[dict]:
    events = db.query(PPVEventDB, GameFederationDB.name).join(
        GameFederationDB, GameFederationDB.id == PPVEventDB.federation_id,
    ).filter(
        PPVEventDB.world_id == world.id,
        GameFederationDB.world_id == world.id,
        PPVEventDB.scheduled_date >= world.current_game_date,
        PPVEventDB.show_id.is_(None),
        PPVEventDB.is_completed.is_(False),
    ).order_by(PPVEventDB.scheduled_date, PPVEventDB.name, PPVEventDB.id).all()
    cards = {}
    wrestler_ids = set()
    for event, _ in events:
        card = [
            (match, is_main_event)
            for match, is_main_event in (
                [(event.planned_main_event or {}, True)]
                + [(match, False) for match in event.planned_matches or []]
            )
            if match.get("status") == "ink" and match.get("wrestler_ids")
        ]
        cards[event.id] = card
        for match, _ in card:
            wrestler_ids.update(match["wrestler_ids"])

    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.id.in_(wrestler_ids),
    ).all()) if wrestler_ids else {}
    return [
        {
            "id": event.id,
            "name": event.name,
            "theme": event.theme,
            "scheduled_date": event.scheduled_date,
            "federation_id": event.federation_id,
            "federation_name": federation_name,
            "announced_matches": [
                {
                    "wrestler_names": [names[wrestler_id] for wrestler_id in match["wrestler_ids"]],
                    "match_type": match.get("match_type") or "singles",
                    "is_main_event": is_main_event,
                }
                for match, is_main_event in cards[event.id]
                if all(wrestler_id in names for wrestler_id in match["wrestler_ids"])
            ],
        }
        for event, federation_name in events
    ]


def schedule_ppv(
    db: Session, world: WorldDB, federation_id: str, name: str, theme: str | None, scheduled_date: str,
) -> PPVEventDB:
    from game_service.show_service import validate_show_date

    name = name.strip()
    theme = theme.strip() if theme else None
    if not name or len(name) > 100:
        raise ValueError("PPV name must be between 1 and 100 characters")
    if theme and len(theme) > 50:
        raise ValueError("PPV theme must be at most 50 characters")
    validate_show_date(scheduled_date)
    if scheduled_date <= world.current_game_date:
        raise ValueError("PPV date must be after the current game date")
    if db.query(PPVEventDB.id).filter_by(
        world_id=world.id, federation_id=federation_id, name=name, scheduled_date=scheduled_date,
    ).first() or db.query(ShowDB.id).filter_by(
        world_id=world.id, federation_id=federation_id, name=name, game_date=scheduled_date, show_type="ppv",
    ).first():
        raise ValueError("A PPV with that name is already scheduled for that date")
    event = PPVEventDB(
        world_id=world.id, federation_id=federation_id, name=name, theme=theme or None,
        scheduled_date=scheduled_date,
    )
    db.add(event)
    db.flush()
    return event


# ---------------------------------------------------------------------------
# Calendar generation
# ---------------------------------------------------------------------------

def generate_ppv_calendar(
    db: Session,
    federation: GameFederationDB,
    year_start_date: str,
) -> List[PPVEventDB]:
    """Generate a full year of PPV events for a federation.

    The first bookable day is the day after year_start_date.

    Number of PPVs scales with prestige:
      70+: 8-12
      40-69: 4-6
      <40: 2-3

    Returns created PPVEventDB records.
    """
    prestige = federation.prestige or 50

    if prestige >= 70:
        num_ppvs = random.randint(8, 12)
    elif prestige >= 40:
        num_ppvs = random.randint(4, 6)
    else:
        num_ppvs = random.randint(2, 3)

    # Spread PPVs roughly evenly across the year
    start = datetime.strptime(year_start_date, "%Y-%m-%d")
    year_days = 365
    spacing = year_days // max(num_ppvs, 1)

    # Pick PPV names (no duplicates)
    crown_jewel_name = random.choice(PPV_NAMES_CROWN_JEWEL)
    available_names = list(PPV_NAMES_GENERAL)
    random.shuffle(available_names)
    ppv_names = available_names[:num_ppvs - 1]  # Reserve slot for crown jewel

    # Crown jewel goes near end of year (last quarter)
    crown_jewel_month = random.randint(10, 12)

    ppvs = []
    name_idx = 0

    for i in range(num_ppvs):
        # Crown jewel is the last or second-to-last PPV
        if i == num_ppvs - 1:
            # Pinned to the last-quarter month picked above, not the
            # even spacing used for the rest of the calendar.
            ppv_date = datetime(start.year, crown_jewel_month, random.randint(1, 28))
        else:
            day_offset = max(1, spacing * i + random.randint(-7, 7))
            ppv_date = start + timedelta(days=day_offset)
        date_str = ppv_date.strftime("%Y-%m-%d")

        if i == num_ppvs - 1:
            name = crown_jewel_name
            is_crown_jewel = True
            theme = "showcase"
            # Crown jewel gets biggest venue
            capacity = random.randint(15000, 50000) if prestige >= 60 else random.randint(8000, 20000)
        else:
            name = ppv_names[name_idx] if name_idx < len(ppv_names) else f"Special Event {i+1}"
            name_idx += 1
            is_crown_jewel = False
            theme = random.choice(PPV_THEMES)
            capacity = random.randint(5000, 20000) if prestige >= 50 else random.randint(2000, 8000)

        ppv = PPVEventDB(
            world_id=federation.world_id,
            federation_id=federation.id,
            name=f"{federation.short_name or federation.name} {name}",
            theme=theme,
            scheduled_date=date_str,
            is_crown_jewel=is_crown_jewel,
            capacity=capacity,
            venue=f"{federation.home_region} Arena" if not is_crown_jewel else f"{federation.home_region} Stadium",
            planned_main_event={},
            planned_matches=[],
        )
        db.add(ppv)
        ppvs.append(ppv)

    db.flush()
    logger.info(
        "Generated %d PPV events for %s (crown jewel: %s)",
        len(ppvs), federation.short_name or federation.name, crown_jewel_name,
    )
    return ppvs


# ---------------------------------------------------------------------------
# Build cycle management
# ---------------------------------------------------------------------------

def get_next_ppv(db: Session, federation_id: str, current_date: str) -> Optional[PPVEventDB]:
    """Get the next upcoming PPV for a federation."""
    return (
        db.query(PPVEventDB)
        .filter(
            PPVEventDB.federation_id == federation_id,
            PPVEventDB.scheduled_date > current_date,
            PPVEventDB.is_completed.is_(False),
        )
        .order_by(PPVEventDB.scheduled_date)
        .first()
    )


def get_weeks_until_ppv(current_date: str, ppv_date: str) -> int:
    """Calculate weeks between two dates."""
    current = datetime.strptime(current_date, "%Y-%m-%d")
    ppv = datetime.strptime(ppv_date, "%Y-%m-%d")
    delta = ppv - current
    return max(0, delta.days // 7)


def is_build_window(current_date: str, ppv_date: str) -> bool:
    """Check if we're in the build window (6 weeks or fewer) for a PPV."""
    return get_weeks_until_ppv(current_date, ppv_date) <= 6


def is_go_home_week(current_date: str, ppv_date: str) -> bool:
    """Check if this is the final week before a PPV (go-home show)."""
    return get_weeks_until_ppv(current_date, ppv_date) <= 1


# ---------------------------------------------------------------------------
# PPV card planning
# ---------------------------------------------------------------------------

def pencil_in_ppv_match(
    db: Session,
    ppv: PPVEventDB,
    wrestler_ids: List[str],
    match_type: str = "singles",
    title_id: str = None,
    storyline_id: str = None,
    is_main_event: bool = False,
    for_vacant_title: bool = False,
):
    """Pencil in a match for a PPV card."""
    match_plan = {
        "wrestler_ids": wrestler_ids,
        "match_type": match_type,
        "title_id": title_id,
        "storyline_id": storyline_id,
        "status": "penciled",
    }
    if for_vacant_title:
        match_plan["for_vacant_title"] = True

    if is_main_event:
        ppv.planned_main_event = match_plan
    else:
        matches = list(ppv.planned_matches or [])
        matches.append(match_plan)
        ppv.planned_matches = matches

    db.add(ppv)


def ink_ppv_match(ppv: PPVEventDB, wrestler_ids: List[str]):
    """Convert a penciled match to ink (publicly announced/building toward it)."""
    # Check main event
    me = ppv.planned_main_event or {}
    if set(me.get("wrestler_ids", [])) == set(wrestler_ids):
        ppv.planned_main_event = {**me, "status": "ink"}
        return

    # Check undercard
    matches = list(ppv.planned_matches or [])
    for index, m in enumerate(matches):
        if set(m.get("wrestler_ids", [])) == set(wrestler_ids):
            matches[index] = {**m, "status": "ink"}
            ppv.planned_matches = matches
            return


def plan_ppv_card_from_vision(
    db: Session,
    ppv: PPVEventDB,
    vision: BookingVisionDB,
):
    """Auto-plan a PPV card from the booking vision.

    Uses title pipelines, push tiers, and planned storylines to build
    a full card. Called when entering the build window for a PPV.
    """
    # Main event: title match with top contenders from the pipeline
    pipelines = vision.title_pipelines or {}
    main_event_set = False

    for champ_id, pipeline in pipelines.items():
        holder = pipeline.get("current_holder")
        challengers = pipeline.get("next_challengers", [])

        if holder and challengers:
            wrestler_ids = [holder, challengers[0]]
        elif not holder and len(challengers) >= 2:
            # The booking vision may still show a vacancy after TV crowns a champion.
            championship = db.get(ChampionshipDB, champ_id)
            if not championship or championship.current_holder_id is not None:
                continue
            wrestler_ids = challengers[:2]
        else:
            continue

        pencil_in_ppv_match(
            db, ppv,
            wrestler_ids=wrestler_ids,
            match_type="singles",
            title_id=champ_id,
            is_main_event=not main_event_set,
            for_vacant_title=not holder,
        )
        main_event_set = True

    # Crown jewels get the promoter's dream match — the whole reason this
    # is the biggest show of the year. Book it as the main event if no
    # title match claimed that slot, otherwise as a second marquee bout —
    # unless one of the dream wrestlers is already booked in a title match.
    if ppv.is_crown_jewel:
        dream = (vision.crown_jewel_vision or {}).get("ideal_wrestlers", [])
        already_booked = set((ppv.planned_main_event or {}).get("wrestler_ids", []))
        for m in (ppv.planned_matches or []):
            already_booked.update(m.get("wrestler_ids", []))

        if len(dream) >= 2 and not already_booked.intersection(dream[:2]):
            pencil_in_ppv_match(
                db, ppv,
                wrestler_ids=dream[:2],
                match_type="singles",
                is_main_event=not main_event_set,
            )
            main_event_set = True

    # Add matches from planned storylines at climax
    planned_sls = vision.planned_storylines or []
    for sl in planned_sls:
        if sl.get("status") == "cancelled":
            continue
        wrestler_ids = sl.get("wrestler_ids", [])
        if len(wrestler_ids) >= 2:
            pencil_in_ppv_match(
                db, ppv,
                wrestler_ids=wrestler_ids,
                match_type="singles",
                storyline_id=sl.get("storyline_id"),
            )

    # Fill remaining card with upper midcard matches
    used = set()
    for m in (ppv.planned_matches or []):
        used.update(m.get("wrestler_ids", []))
    me = ppv.planned_main_event or {}
    used.update(me.get("wrestler_ids", []))

    # Get upper midcard and midcard wrestlers for undercard
    upper = db.query(WrestlerPushDB).filter(
        WrestlerPushDB.federation_id == ppv.federation_id,
        WrestlerPushDB.push_tier.in_(["upper_midcard", "midcard"]),
    ).all()

    available = [p.wrestler_id for p in upper if p.wrestler_id not in used]
    random.shuffle(available)

    # Add 2-3 more matches
    for i in range(0, min(len(available) - 1, 6), 2):
        pencil_in_ppv_match(
            db, ppv,
            wrestler_ids=[available[i], available[i + 1]],
            match_type="singles",
        )

    db.add(ppv)
    db.flush()
    logger.info("Planned card for PPV %s: %d matches", ppv.name,
                len(ppv.planned_matches or []) + (1 if ppv.planned_main_event else 0))


# ---------------------------------------------------------------------------
# Annual rollover
# ---------------------------------------------------------------------------

def rollover_ppv_calendar(
    db: Session,
    federation: GameFederationDB,
    new_year_start: str,
):
    """Generate next year's PPV calendar. Called when current year's events are done."""
    # Check if next year's PPVs already exist
    existing = db.query(PPVEventDB).filter(
        PPVEventDB.federation_id == federation.id,
        PPVEventDB.scheduled_date >= new_year_start,
    ).count()

    if existing > 0:
        return  # Already have next year planned

    return generate_ppv_calendar(db, federation, new_year_start)
