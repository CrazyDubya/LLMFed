"""
Viewership and fan engagement service for the wrestling simulator.

Replaces random.uniform() placeholders with a real model that derives
TV ratings, attendance, gate revenue, and PPV buys from federation prestige,
wrestler popularity, card quality, rivalries, and momentum.
"""

import logging
import math
import random
import zlib
from collections import defaultdict
from dataclasses import dataclass
from typing import List, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from game_service import lookups
from models.defaults import unless_none
from models.game_models import (
    GameFederationDB,
    GameWrestlerDB,
    ShowDB,
    ShowSegmentDB,
    MatchDB,
    MatchParticipantDB,
    ChampionshipDB,
    WrestlerRelationshipDB,
)
from models.ids import stable_key

logger = logging.getLogger(__name__)


@dataclass
class ShowDrawContext:
    """Draw inputs loaded after match aftermath, valid for one show only."""

    segments: list
    matches: dict
    participants: dict
    wrestlers: dict
    title_counts: dict
    high_rivalry_ids: set
    rivalry_pairs: set


def load_show_draw_context(db: Session, show: ShowDB) -> ShowDrawContext:
    segments = db.query(ShowSegmentDB).filter(
        ShowSegmentDB.show_id == show.id,
        ShowSegmentDB.segment_type == "match",
        ShowSegmentDB.match_id.isnot(None),
    ).order_by(ShowSegmentDB.position).all()
    match_ids = {s.match_id for s in segments}
    matches = {m.id: m for m in db.query(MatchDB).filter(
        MatchDB.id.in_(match_ids),
    ).all()} if match_ids else {}
    participants = defaultdict(list)
    if match_ids:
        for p in db.query(MatchParticipantDB).filter(
            MatchParticipantDB.match_id.in_(match_ids),
        ).all():
            participants[p.match_id].append(p)
    wrestler_ids = {p.wrestler_id for ps in participants.values() for p in ps}
    wrestlers = {}
    title_counts = {}
    high_rivalry_ids = set()
    rivalry_pairs = set()
    if wrestler_ids:
        wrestlers = {w.id: w for w in db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id.in_(wrestler_ids),
        ).all()}
        title_counts = dict(db.query(
            ChampionshipDB.current_holder_id, func.count(ChampionshipDB.id),
        ).filter(
            ChampionshipDB.current_holder_id.in_(wrestler_ids),
            ChampionshipDB.is_active.is_(True),
        ).group_by(ChampionshipDB.current_holder_id).all())
        relationships = db.query(WrestlerRelationshipDB).filter(
            or_(WrestlerRelationshipDB.wrestler1_id.in_(wrestler_ids),
                WrestlerRelationshipDB.wrestler2_id.in_(wrestler_ids)),
            WrestlerRelationshipDB.rivalry_heat > 30,
        ).all()
        for rel in relationships:
            pair = (rel.wrestler1_id, rel.wrestler2_id)
            rivalry_pairs.add(frozenset(pair))
            if rel.rivalry_heat > 50:
                high_rivalry_ids.update(pair)
    return ShowDrawContext(segments, matches, participants, wrestlers,
                           title_counts, high_rivalry_ids, rivalry_pairs)


# ---------------------------------------------------------------------------
# 1. Wrestler draw rating
# ---------------------------------------------------------------------------

def calculate_wrestler_draw(
    db: Session, wrestler_id: str, context: ShowDrawContext = None,
) -> float:
    """Return a draw rating (0-100) representing how many fans a wrestler brings.

    Factors:
      - Base popularity
      - Active title holdings (+10 each)
      - Win streak bonus (capped at +10)
      - Loss streak penalty (capped at -15)
      - High rivalry heat bonus (+5)
    """
    wrestler = (
        context.wrestlers.get(wrestler_id) if context is not None
        else lookups.by_id(db, GameWrestlerDB, wrestler_id)
    )
    if wrestler is None:
        logger.warning("calculate_wrestler_draw: wrestler %s not found", wrestler_id)
        return 0.0

    draw = float(wrestler.popularity)

    # Title bonus: +10 per active championship held
    titles_held = (
        context.title_counts.get(wrestler_id, 0) if context is not None
        else db.query(ChampionshipDB).filter(
            ChampionshipDB.current_holder_id == wrestler_id,
            ChampionshipDB.is_active.is_(True),
        ).count()
    )
    draw += titles_held * 10

    # Win/loss streak
    streak = wrestler.win_streak or 0
    if streak > 0:
        draw += min(streak * 2, 10)
    elif streak < 0:
        draw += max(streak * 3, -15)  # streak is negative, so this subtracts

    # Rivalry heat bonus: +5 if any relationship has rivalry_heat > 50
    high_rivalry = (
        wrestler_id in context.high_rivalry_ids if context is not None
        else db.query(WrestlerRelationshipDB).filter(
            or_(
                WrestlerRelationshipDB.wrestler1_id == wrestler_id,
                WrestlerRelationshipDB.wrestler2_id == wrestler_id,
            ),
            WrestlerRelationshipDB.rivalry_heat > 50,
        ).first()
    )
    if high_rivalry:
        draw += 5

    draw = max(0.0, min(100.0, draw))
    return draw


# ---------------------------------------------------------------------------
# 2. Card drawing power
# ---------------------------------------------------------------------------

def calculate_card_draw(
    db: Session, show: ShowDB, context: ShowDrawContext = None,
) -> float:
    """Return overall card drawing power on a 0-100 scale.

    - Main event (last match) wrestlers are weighted 2x.
    - Title matches apply a 1.3x multiplier on participant draw ratings.
    - A +5 bonus is added if any match features opponents with rivalry_heat > 30.
    """
    if context is None:
        context = load_show_draw_context(db, show)
    match_segments = context.segments

    if not match_segments:
        logger.debug("calculate_card_draw: no match segments for show %s", show.id)
        return 0.0

    last_segment = match_segments[-1]
    weighted_draws: List[float] = []
    rivalry_bonus = False

    for seg in match_segments:
        match = context.matches.get(seg.match_id)
        if match is None:
            continue

        participants = context.participants[match.id]

        is_main_event = seg.id == last_segment.id
        is_title = bool(match.is_title_match)
        weight = 2.0 if is_main_event else 1.0
        title_mult = 1.3 if is_title else 1.0

        participant_ids = [p.wrestler_id for p in participants]

        for p in participants:
            draw = calculate_wrestler_draw(db, p.wrestler_id, context)
            weighted_draws.append(draw * weight * title_mult)

        # Check rivalry heat between any pair of participants in this match
        if len(participant_ids) >= 2 and not rivalry_bonus:
            for i in range(len(participant_ids)):
                for j in range(i + 1, len(participant_ids)):
                    if frozenset((participant_ids[i], participant_ids[j])) in context.rivalry_pairs:
                        rivalry_bonus = True
                        break
                if rivalry_bonus:
                    break

    if not weighted_draws:
        return 0.0

    card_draw = sum(weighted_draws) / len(weighted_draws)
    if rivalry_bonus:
        card_draw += 5

    # Viral social media buzz bonus
    try:
        from game_service.social_media_service import get_viral_buzz_bonus
        all_wrestler_ids = []
        for seg in match_segments:
            match = context.matches.get(seg.match_id)
            if match:
                pids = [p.wrestler_id for p in context.participants[match.id]]
                all_wrestler_ids.extend(pids)
        if all_wrestler_ids:
            buzz = get_viral_buzz_bonus(db, show.world_id, show.game_date, all_wrestler_ids)
            card_draw *= (1.0 + buzz)
    except Exception:
        pass  # Social media system is optional

    return max(0.0, min(100.0, card_draw))


# ---------------------------------------------------------------------------
# 3. TV rating
# ---------------------------------------------------------------------------

def calculate_tv_rating(
    db: Session, show: ShowDB, fed: GameFederationDB,
    context: ShowDrawContext = None,
) -> float:
    """Calculate a realistic TV rating (roughly 0.3 - 5.0+).

    Components:
      - Base from federation prestige
      - Card quality factor
      - Momentum factor (hot/cold streak)
      - Recent show quality trend (last 4 shows)
      - Small random variance
    """
    card_draw = calculate_card_draw(db, show, context)
    variance_free = tv_rating_before_variance(db, show, fed, card_draw)
    variance = random.uniform(-TV_RATING_NOISE, TV_RATING_NOISE)
    return round(max(0.1, variance_free + variance), 2)


def tv_rating_before_variance(db: Session, show: ShowDB, fed: GameFederationDB, card_draw: float) -> float:
    """The TV rating's sum before its small random variance."""
    base = fed.prestige / 35.0
    card_factor = (card_draw / 100.0) * 0.6
    momentum_factor = ((fed.momentum - 50) / 100.0) * 0.5

    # Recent trend: average overall_rating of last 4 completed shows
    recent_shows = (
        db.query(ShowDB)
        .filter(
            ShowDB.federation_id == fed.id,
            ShowDB.is_completed.is_(True),
            ShowDB.overall_rating.isnot(None),
            ShowDB.id != show.id,
        )
        .order_by(ShowDB.game_date.desc())
        .limit(4)
        .all()
    )
    if recent_shows:
        avg_rating = sum(s.overall_rating for s in recent_shows) / len(recent_shows)
        recent_trend = (avg_rating / 5.0) * 0.3
    else:
        recent_trend = 0.15  # neutral default when no history

    return base + card_factor + momentum_factor + recent_trend


# ---------------------------------------------------------------------------
# 4. Attendance, ticket price, gate revenue
# ---------------------------------------------------------------------------

def calculate_attendance(
    db: Session,
    show: ShowDB,
    fed: GameFederationDB,
    card_draw: float,
) -> Tuple[int, float, float]:
    """Return (attendance, ticket_price, gate_revenue).

    Fill rate is derived from prestige, card draw, momentum, and show type.
    Ticket price scales with demand and prestige; PPVs carry a premium.
    """
    noise = random.uniform(-ATTENDANCE_NOISE, ATTENDANCE_NOISE)
    return attendance_for(db, show, fed, card_draw, noise)


ATTENDANCE_NOISE = 0.05
TV_RATING_NOISE = 0.1
PPV_BUYS_NOISE = 0.15  # as a share of the buys expected
PPV_FEWEST = 200
# Buys grow with the square of prestige: a local promotion sells hundreds, the biggest sells about 15,000.
PPV_BUYS_PER_PRESTIGE_SQUARED = 1.2
TICKET_BASE, TICKET_PRESTIGE = 12.0, 28.0  # the cheapest seat, and what a full 100 prestige adds


def attendance_for(
    db: Session,
    show: ShowDB,
    fed: GameFederationDB,
    card_draw: float,
    noise: float = 0.0,
) -> Tuple[int, float, float]:
    """(attendance, ticket_price, gate_revenue) for a given fill-rate noise.

    calculate_attendance draws the noise; the card forecast passes the ends
    of its range instead, so both use the same sums.
    """
    base_fill = fed.prestige / 120.0
    card_bonus = card_draw / 400.0
    momentum_bonus = max(0.0, (fed.momentum - 50)) / 250.0
    event_bonus = 0.15 if show.show_type == "ppv" else 0.0

    # A loyal fanbase sets a higher floor — diehards show up even on a
    # rough night, so the fill rate can't collapse all the way to bare
    # minimum the way it could for a fed with a shallow following.
    loyalty_floor = 0.15 + (unless_none(fed.fanbase_loyalty, 50) / 100.0) * 0.15

    region = show.region if show.show_type != "ppv" and show.region else fed.home_region
    market_strength = (fed.regional_strength or {}).get(region, 50)
    regional_bonus = (market_strength - 50) / 500.0
    from game_service import house_shows
    house = house_shows.is_house(show)
    if house:
        # Off TV, the local market decides who shows up.
        regional_bonus *= house_shows.REGION_WEIGHT

    # The business office's ticket prices: cheap seats fill, dear seats pay.
    from game_service import business_office
    levers = business_office.ticket_levers(db, fed.id if fed else None)

    # The market remembers the last show this promotion brought it.
    from game_service import crowd_memory_service
    remembered = crowd_memory_service.fill_change(db, show, fed)

    # Too many shows in this region this month thins the crowd (game_service.saturation_service).
    from game_service import saturation_service
    saturated = saturation_service.fill_change(db, show, fed)

    # Festival week: a travelling crowd, split between everyone in town.
    from game_service import festival_service
    festival = festival_service.fill_change(db, show) or 0.0

    fill_rate = (base_fill + card_bonus + momentum_bonus + event_bonus + regional_bonus + noise + levers["fill"]
                 + remembered + saturated + festival)
    # The business cycle: booms fill buildings, slumps empty them.
    from game_service import business_cycle_service
    from models.game_models import WorldDB
    world_id = getattr(show, "world_id", None)
    cycle = business_cycle_service.multiplier(
        db.get(WorldDB, world_id) if db is not None and world_id else None, getattr(show, "game_date", None))
    fill_rate = min(1.0, max(loyalty_floor, fill_rate * cycle))

    capacity = show.capacity or 5000
    attendance = int(capacity * fill_rate)

    # Ticket pricing
    base_ticket = TICKET_BASE + (fed.prestige / 100.0) * TICKET_PRESTIGE
    demand_multiplier = 0.8 + fill_rate * 0.4
    ppv_premium = 1.5 if show.show_type == "ppv" else 1.0
    house_discount = house_shows.TICKET_FACTOR if house else 1.0
    ticket_price = round(base_ticket * demand_multiplier * ppv_premium * house_discount * levers["price"], 2)

    gate_revenue = round(attendance * ticket_price, 2)
    return attendance, ticket_price, gate_revenue


# ---------------------------------------------------------------------------
# 5. PPV buys
# ---------------------------------------------------------------------------

def calculate_ppv_buys(
    db: Session,
    show: ShowDB,
    fed: GameFederationDB,
    card_draw: float,
) -> int:
    """Estimate PPV buy count based on brand strength, card quality, momentum,
    and main-event rivalry heat."""
    buys = ppv_buys_before_noise(db, show, fed, card_draw)
    return max(PPV_FEWEST, round(buys * (1 + random.uniform(-PPV_BUYS_NOISE, PPV_BUYS_NOISE))))


def ppv_buys_before_noise(db: Session, show: ShowDB, fed: GameFederationDB, card_draw: float) -> int:
    """PPV buys before the random swing of up to 15% either way."""
    base = PPV_BUYS_PER_PRESTIGE_SQUARED * (fed.prestige or 0) ** 2
    card_mult = 0.5 + (card_draw / 100.0) * 1.0
    momentum_mult = 0.7 + (fed.momentum / 100.0) * 0.6

    # Main-event rivalry heat bonus
    main_event_heat_bonus = 1.0
    last_match_seg = (
        db.query(ShowSegmentDB)
        .filter(
            ShowSegmentDB.show_id == show.id,
            ShowSegmentDB.segment_type == "match",
            ShowSegmentDB.match_id.isnot(None),
        )
        .order_by(ShowSegmentDB.position.desc())
        .first()
    )
    if last_match_seg is not None:
        participants = (
            db.query(MatchParticipantDB)
            .filter(MatchParticipantDB.match_id == last_match_seg.match_id)
            .all()
        )
        wrestler_ids = [p.wrestler_id for p in participants]
        max_heat = 0
        for i in range(len(wrestler_ids)):
            for j in range(i + 1, len(wrestler_ids)):
                rel = db.query(WrestlerRelationshipDB).filter(
                    or_(
                        (WrestlerRelationshipDB.wrestler1_id == wrestler_ids[i])
                        & (WrestlerRelationshipDB.wrestler2_id == wrestler_ids[j]),
                        (WrestlerRelationshipDB.wrestler1_id == wrestler_ids[j])
                        & (WrestlerRelationshipDB.wrestler2_id == wrestler_ids[i]),
                    ),
                ).first()
                if rel is not None and rel.rivalry_heat > max_heat:
                    max_heat = rel.rivalry_heat

        if max_heat > 60:
            main_event_heat_bonus = 1.2
        elif max_heat > 30:
            main_event_heat_bonus = 1.1

    from game_service import clash_service, event_prestige_service, kickoff_service
    clash = clash_service.buys_multiplier(db, show)
    kickoff = 1.0 + kickoff_service.buys_boost(db, show)
    # An annual event with great past editions sells more (game_service.event_prestige_service).
    legacy = event_prestige_service.buys_multiplier(db, show)
    return int(base * card_mult * momentum_mult * main_event_heat_bonus * clash * kickoff * legacy)


# ---------------------------------------------------------------------------
# 6. Post-show federation fanbase update
# ---------------------------------------------------------------------------

def whole_points(delta: float, show: ShowDB) -> int:
    """Prestige is a whole number, so half a point counts on every other show.

    Rounding used to send a half to the nearest even number, which gave a
    promotion on 51 the point and one on 50 nothing, every time. Which shows
    count comes from the show itself, so a replay gives the same answer.
    """
    whole = math.floor(delta)
    if delta == whole:
        return whole
    return whole + zlib.crc32(f"{stable_key(show.id)}:{show.game_date}".encode()) % 2


def update_federation_fanbase(db: Session, fed: GameFederationDB, show: ShowDB) -> None:
    """Adjust federation prestige based on show performance.

    Called after every completed show to make prestige dynamic.
    """
    prestige_delta = 0.0
    capacity = show.capacity or 1
    # The bigger the name, the more people expect: a great night for a small promotion is an ordinary one for the biggest.
    standing = fed.prestige or 0
    great = 4.0 + max(0, standing - 75) / 50  # 4.5 stars at 100
    poor = 2.0 + max(0, standing - 60) / 40  # 3 stars at 100

    # Great show with strong attendance
    if (show.overall_rating or 0) >= great and (show.attendance or 0) > capacity * 0.8:
        prestige_delta += 1
        logger.info(
            "Fed %s gains +1 prestige: strong show (%.1f stars, %d/%d attendance)",
            fed.short_name or fed.name,
            show.overall_rating,
            show.attendance,
            capacity,
        )

    # Poor show
    if (show.overall_rating or 0) < poor:
        prestige_delta -= 1
        logger.info(
            "Fed %s loses -1 prestige: weak show (%.1f stars)",
            fed.short_name or fed.name,
            show.overall_rating,
        )

    # TV rating vs recent average
    if show.tv_rating is not None:
        recent_shows = (
            db.query(ShowDB)
            .filter(
                ShowDB.federation_id == fed.id,
                ShowDB.is_completed.is_(True),
                ShowDB.tv_rating.isnot(None),
                ShowDB.id != show.id,
            )
            .order_by(ShowDB.game_date.desc())
            .limit(4)
            .all()
        )
        if recent_shows:
            avg_tv = sum(s.tv_rating for s in recent_shows) / len(recent_shows)
            if show.tv_rating > avg_tv and standing < 85:
                prestige_delta += 0.5
                logger.info(
                    "Fed %s gains +0.5 prestige: TV rating %.2f above avg %.2f",
                    fed.short_name or fed.name,
                    show.tv_rating,
                    avg_tv,
                )

    if prestige_delta != 0:
        new_prestige = int(max(1, min(100, fed.prestige + whole_points(prestige_delta, show))))
        if new_prestige != fed.prestige:
            logger.info(
                "Fed %s prestige: %d -> %d",
                fed.short_name or fed.name,
                fed.prestige,
                new_prestige,
            )
            fed.prestige = new_prestige
            db.add(fed)
