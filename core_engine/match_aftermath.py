"""
Match aftermath processing — the cascading effects of every match result.

Handles: title changes, win/loss records, popularity/morale shifts,
wrestler relationships/chemistry, history entries, and storyline triggers.
"""

import random
import logging
from sqlalchemy.orm import Session

from game_service import card_spot, lookups
from core_engine import match_rules
from models.defaults import unless_none
from models.game_models import (
    MatchDB, MatchParticipantDB, GameWrestlerDB, WrestlerStatsDB,
    ChampionshipDB, ChampionshipHistoryDB, WrestlerHistoryDB,
    WrestlerRelationshipDB, GameNarrativeLogDB, TagTeamDB,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Aftermath constants — tunable parameters for post-match effects
# ---------------------------------------------------------------------------

# Popularity / morale shifts
POP_WINNER_BASE = 2
POP_WINNER_RATING_SCALE = 3       # * rating_factor
POP_CLEAN_FINISH_BONUS = 2
MORALE_WINNER_RANGE = (3, 5)
POP_LOSER_BASE = 3
POP_LOSER_RATING_SCALE = 2        # * rating_factor
MORALE_LOSER_RANGE = (2, 4)

# Rivalry heat
HEAT_OPPOSING_ALIGNMENT = 5
HEAT_TITLE_MATCH = 3
HEAT_STORYLINE_LINK = 2
HEAT_MAX = 100
HEAT_NATURAL_DECAY = 1

# Tag team chemistry
TAG_CHEM_WIN_BONUS = 5
TAG_CHEM_LOSS_BONUS = 2
TAG_CHEM_MAX = 100

# Alignment momentum
MOMENTUM_CLEAN_WIN = 2
MOMENTUM_DIRTY_WIN = -3
MOMENTUM_SYMPATHY = 1
MOMENTUM_BITTER = -2
MORALE_THRESHOLD_BITTER = 40
MOMENTUM_MAX = 100

# A belt can't change hands on these: beat the champion this way and they keep it.
TITLE_SAFE_FINISHES = ("count_out", "countout", "disqualification", "dq")

# Alignment turn
FACE_TO_HEEL_THRESHOLD = -60
HEEL_TO_FACE_THRESHOLD = 60
TURN_POPULARITY_BONUS = 5

# Title change
TITLE_WIN_POP_BONUS = 10
TITLE_WIN_MORALE_BONUS = 10
TITLE_LOSS_POP_PENALTY = 5
TITLE_LOSS_MORALE_PENALTY = 8

# Botch consequences
BOTCH_TRUST_DROP_MINOR = 5
BOTCH_TRUST_DROP_SEVERE = 15
BOTCH_BASE_INJURY_RISK = 0.125
BOTCH_INJURY_PRONE_DIVISOR = 400
BOTCH_WEEKS_RANGE = (1, 8)
BOTCH_CONDITION_LOSS_RANGE = (15, 35)

# Shoot consequences
SHOOT_TRUST_DROP = 40
SHOOT_TRUST_MAX_AFTER = 10
SHOOT_HEAT_INCREASE = 30
SHOOT_FINE_MULTIPLIER = 2
KAYFABE_STRICTNESS_THRESHOLD = 60
SHOOT_SUSPENSION_WEEKS_RANGE = (2, 6)
VICTIM_MORALE_LOSS_RANGE = (10, 20)
SHOOTER_POP_BOOST_RANGE = (2, 8)

# Chemistry bonus
CHEMISTRY_MIN_MATCHES = 3
CHEMISTRY_SCALE = 0.2
CHEMISTRY_MAX = 1.0

# Match rating defaults
DEFAULT_MATCH_RATING = 3.0
MATCH_RATING_SCALE = 5.0

# Locker room standing progression (downgrade order). "toxic" maps to
# itself — it's the bottom rung (see GameWrestlerDB.locker_room_standing),
# and .get()'s fallback default must never be used for it, or a repeat
# botch would incorrectly rehabilitate a toxic wrestler back to neutral.
STANDING_DOWNGRADE = {
    "leader": "neutral",
    "respected": "neutral",
    "neutral": "disliked",
    "disliked": "disliked",
    "toxic": "toxic",
}


def _get_wrestler(db: Session, wrestler_id: str):
    """Fetch a wrestler by ID.

    Uses Session.get() rather than a filtered query: process_match_aftermath
    re-fetches the same one or two wrestlers repeatedly across its many
    sub-steps (title handling, popularity/morale, streaks, history,
    relationships, ...) — get() checks the session's identity map first,
    so the same row is only actually queried once per match, not ~6x.
    """
    if not wrestler_id:
        return None
    return db.get(GameWrestlerDB, wrestler_id)


def _get_relationship(db: Session, world_id: str, id1: str, id2: str):
    """Get a relationship between two wrestlers (order-independent)."""
    w1, w2 = sorted([id1, id2])
    return lookups.one(db, WrestlerRelationshipDB, world_id=world_id, wrestler1_id=w1, wrestler2_id=w2)


def process_match_aftermath(
    db: Session, match: MatchDB, game_date: str, *, alignment_turns: list[GameNarrativeLogDB] | None = None,
) -> GameNarrativeLogDB | None:
    """Process all consequences of a completed match and return its title-change event, if any."""
    if not match.is_completed:
        return

    participants = db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id,
        MatchParticipantDB.role == "competitor",
    ).all()

    if len(participants) < 2:
        return

    if not match.winner_id:
        _process_draw(db, match, participants, game_date)
        return

    winners = [p for p in participants if p.is_winner]
    losers = [p for p in participants if not p.is_winner]

    # 1. Title change handling
    title_change = None
    if match.is_title_match and match.championship_id:
        title_change = _handle_title_result(db, match, winners, losers, game_date)
        if not belt_is_safe(match) and (match.notes or {}).get("unify_with"):
            from game_service import unification_service
            unification_service.settle(db, match, game_date)

    # 2. Popularity & morale shifts
    _update_popularity_morale(db, match, winners, losers)

    # 3. Win/loss streak tracking
    _update_streaks(db, winners, losers)

    # 4. Record last booked date
    for p in participants:
        w = _get_wrestler(db, p.wrestler_id)
        if w:
            w.last_booked_date = game_date

    # 5. Wrestler history entries
    _record_history(db, match, winners, losers, game_date)

    # 6. Update wrestler relationships / chemistry
    rels_by_pair = _update_relationships(db, match, participants, game_date)

    # 7. Update tag team records
    _update_tag_team_records(db, match, participants)

    # 8. Alignment momentum shifts
    turns = _update_alignment_momentum(db, match, winners, losers, game_date)
    if alignment_turns is not None:
        alignment_turns.extend(turns)

    # 9. Career highlights (Group 5) and specialization growth (Group 6)
    _post_match_lifecycle(db, match, participants, game_date)

    # 10. Botch consequences — trust degradation, injury, history entries
    _process_botch_consequences(db, match, game_date, rels_by_pair=rels_by_pair)

    # 11. Going-into-business consequences — discipline, locker room heat, trust destruction
    _process_shoot_consequences(db, match, game_date, rels_by_pair=rels_by_pair)

    # 12. Stakes: loser leaves town, career against career, hair against hair
    from game_service import stakes_service
    stakes_service.settle(db, match, winners, losers, game_date)

    # _get_wrestler() now uses Session.get(), which (unlike the filtered
    # queries used elsewhere in this module) does not autoflush — flush
    # explicitly so every wrestler mutation above is visible to callers
    # that refresh() or re-query these rows before the caller commits.
    db.flush()
    return title_change


def _process_draw(db: Session, match: MatchDB, participants: list, game_date: str) -> None:
    """Nobody won, but they did wrestle: the ring rust, history and chemistry of any other match.

    A draw ends a winning or a losing run, moves nobody's popularity, and
    leaves a title where it was. Botches and refusals still have consequences.
    """
    rating = match.match_rating or 0
    for p in participants:
        w = _get_wrestler(db, p.wrestler_id)
        if not w:
            continue
        w.last_booked_date = game_date
        w.win_streak = 0
        db.add(WrestlerHistoryDB(
            wrestler_id=p.wrestler_id, game_date=game_date, event_type="match_draw",
            description=f"Fought to a draw ({rating:.1f} stars)",
            details={"match_id": match.id, "rating": match.match_rating, "finish": match.finish_type},
        ))
    rels_by_pair = _update_relationships(db, match, participants, game_date)
    _post_match_lifecycle(db, match, participants, game_date)
    _process_botch_consequences(db, match, game_date, rels_by_pair=rels_by_pair)
    _process_shoot_consequences(db, match, game_date, rels_by_pair=rels_by_pair)
    db.flush()


def belt_is_safe(match: MatchDB) -> bool:
    """Whether this finish leaves the title where it is, whoever won."""
    return (match.finish_type or "") in TITLE_SAFE_FINISHES


def _handle_title_result(db: Session, match: MatchDB,
                         winners: list, losers: list, game_date: str) -> GameNarrativeLogDB | None:
    """Handle championship title change or successful defense."""
    champ = db.query(ChampionshipDB).filter(
        ChampionshipDB.id == match.championship_id,
        ChampionshipDB.world_id == match.world_id,
    ).first()
    if not champ:
        return

    winner_id = match.winner_id
    if not winner_id:
        return

    if champ.is_tag_team:
        ordered_winner_ids = [winner_id]
        for wp in winners:
            if wp.wrestler_id and wp.wrestler_id not in ordered_winner_ids:
                ordered_winner_ids.append(wp.wrestler_id)
        winner_ids = ordered_winner_ids[:2]
    else:
        winner_ids = [winner_id]

    winner1_id = winner_ids[0]
    winner2_id = winner_ids[1] if len(winner_ids) > 1 else None
    winner_objs = [w for wid in winner_ids if (w := _get_wrestler(db, wid)) is not None]

    matched_team = None
    if champ.is_tag_team and winner1_id and winner2_id:
        from game_service.tag_team_service import find_active_team_for_pair
        matched_team = find_active_team_for_pair(db, match.world_id, winner1_id, winner2_id)

    if winner_objs:
        pair_label = " & ".join(w.name for w in winner_objs)
        winner_name = f"{matched_team.name} ({pair_label})" if matched_team else pair_label
        avg_pop = sum(unless_none(w.popularity, 50) for w in winner_objs) / len(winner_objs)
    else:
        winner_name = "Unknown"
        avg_pop = 50

    old_holder_ids = [wid for wid in (champ.current_holder_id, champ.current_holder2_id) if wid]
    active_reign = None
    if old_holder_ids:
        active_reign = db.query(ChampionshipHistoryDB).filter(
            ChampionshipHistoryDB.championship_id == champ.id,
            ChampionshipHistoryDB.reign_end.is_(None),
        ).order_by(ChampionshipHistoryDB.id.desc()).first()

    from game_service import title_prestige
    is_ppv, is_main = _match_stage(db, match)
    rating = match.match_rating or 0.0

    is_defense = (
        (set(old_holder_ids) == set(winner_ids) and bool(old_holder_ids))
        if champ.is_tag_team
        else (champ.current_holder_id == winner1_id)
    )

    # A tag champion recorded before co-champions existed has no partner on file; winning
    # alongside one is a defense, and the partner joins the reign.
    if champ.is_tag_team and len(old_holder_ids) == 1 and old_holder_ids[0] in winner_ids and winner2_id:
        is_defense = True
        champ.current_holder_id, champ.current_holder2_id = winner1_id, winner2_id
        if active_reign:
            active_reign.wrestler_id, active_reign.wrestler2_id = winner1_id, winner2_id
            if matched_team is not None:
                active_reign.tag_team_id = matched_team.id

    if is_defense:
        # Successful title defense
        moved = title_prestige.apply(champ, title_prestige.defense_change(
            rating, avg_pop,
            is_ppv=is_ppv, is_main_event=is_main,
        ))
        if moved:
            _note_prestige(match, champ, moved)
        champ.defenses += 1
        if champ.is_tag_team and matched_team is not None:
            champ.current_holder_team_id = matched_team.id
        if active_reign:
            active_reign.defenses = champ.defenses
        db.add(GameNarrativeLogDB(
            world_id=match.world_id,
            game_date=game_date, tick=0,
            event_type="title_defense",
            description=f"{winner_name} successfully defends the {champ.name} ({champ.defenses} defenses)",
            involved_entities=winner_ids + [champ.id],
            importance=7,
        ))
    elif belt_is_safe(match):
        # Beaten, but not for the belt.
        how = "count-out" if "count" in match.finish_type else "disqualification"
        old_holders = [w for wid in old_holder_ids if (w := _get_wrestler(db, wid)) is not None]
        if len(old_holders) > 1:
            kept = f"{' & '.join(w.name for w in old_holders)} keep"
        elif old_holders:
            kept = f"{old_holders[0].name} keeps"
        else:
            kept = "Nobody wins"
        match.notes = {**(match.notes or {}), "title_kept": how}
        db.add(GameNarrativeLogDB(
            world_id=match.world_id, game_date=game_date, tick=0, event_type="title_retained",
            description=f"{winner_name} wins by {how}, so {kept} the {champ.name}",
            involved_entities=winner_ids + old_holder_ids + [champ.id], importance=6,
        ))
    else:
        # Title change!
        old_holders = [w for wid in old_holder_ids if (w := _get_wrestler(db, wid)) is not None]

        # End old reign
        if active_reign:
            active_reign.defenses = champ.defenses
            active_reign.reign_end = game_date
            active_reign.how_lost = match.finish_type or "pinfall"

        reign_days = None
        if active_reign and active_reign.reign_start:
            reign_days = title_prestige.days_between(active_reign.reign_start, game_date)
        moved = title_prestige.apply(champ, title_prestige.change_delta(
            reign_days, rating, avg_pop,
        ))
        if moved:
            _note_prestige(match, champ, moved)

        # Start new reign
        db.add(ChampionshipHistoryDB(
            championship_id=champ.id,
            wrestler_id=winner1_id,
            wrestler2_id=winner2_id,
            tag_team_id=matched_team.id if matched_team else None,
            reign_start=game_date,
            defenses=0,
            how_won=match.finish_type or "pinfall",
        ))

        champ.current_holder_id = winner1_id
        champ.current_holder2_id = winner2_id
        champ.current_holder_team_id = matched_team.id if matched_team else None
        champ.current_reign_start = game_date
        champ.defenses = 0

        # Title change popularity/morale bonuses for all winning partners
        pop_bonus = title_prestige.win_popularity(champ.prestige, TITLE_WIN_POP_BONUS)
        for w in winner_objs:
            w.popularity = min(100, w.popularity + pop_bonus)
            w.morale = min(100, w.morale + TITLE_WIN_MORALE_BONUS)

        for old_h in old_holders:
            old_h.popularity = max(0, old_h.popularity - TITLE_LOSS_POP_PENALTY)
            old_h.morale = max(0, old_h.morale - TITLE_LOSS_MORALE_PENALTY)

        # History entries for all winning partners and former holders
        for wid in winner_ids:
            db.add(WrestlerHistoryDB(
                wrestler_id=wid, game_date=game_date,
                event_type="title_win",
                description=f"Won the {champ.name}",
                details={"championship_id": champ.id, "finish": match.finish_type},
            ))
        for old_hid in old_holder_ids:
            db.add(WrestlerHistoryDB(
                wrestler_id=old_hid, game_date=game_date,
                event_type="title_loss",
                description=f"Lost the {champ.name} to {winner_name}",
                details={"championship_id": champ.id},
            ))

        old_name = " & ".join(h.name for h in old_holders) if old_holders else "the previous champion"
        title_change = GameNarrativeLogDB(
            world_id=match.world_id,
            game_date=game_date, tick=0,
            event_type="title_change",
            description=f"NEW CHAMPION! {winner_name} defeats {old_name} for the {champ.name}!",
            involved_entities=winner_ids + [champ.id],
            importance=9,
        )
        db.add(title_change)
        return title_change


def _match_stage(db: Session, match: MatchDB) -> tuple[bool, bool]:
    """(is_ppv, is_main_event) for the show a match ran on."""
    seg = card_spot.segment_of(db, match)
    if seg is None:
        return False, False
    show = card_spot.show_of(db, match)
    return bool(show and show.show_type == "ppv"), card_spot.is_main_event(db, match, seg)


def _note_prestige(match: MatchDB, champ, moved: int) -> None:
    """Remember how this match moved the belt, for the show page and the title screen."""
    notes = dict(match.notes or {})
    notes["title_prestige"] = {"championship_id": champ.id, "change": moved, "prestige": champ.prestige}
    match.notes = notes


def _update_popularity_morale(db: Session, match: MatchDB,
                              winners: list, losers: list):
    """Shift popularity and morale based on match result."""
    rating = match.match_rating or DEFAULT_MATCH_RATING
    rating_factor = rating / MATCH_RATING_SCALE

    for wp in winners:
        w = _get_wrestler(db, wp.wrestler_id)
        if not w:
            continue
        pop_gain = int(POP_WINNER_BASE + POP_WINNER_RATING_SCALE * rating_factor)
        morale_gain = random.randint(*MORALE_WINNER_RANGE)

        # Clean finish bonus
        if match.finish_type in ("pinfall", "submission"):
            pop_gain += POP_CLEAN_FINISH_BONUS

        w.popularity = min(100, w.popularity + pop_gain)
        w.morale = min(100, w.morale + morale_gain)

    for lp in losers:
        w = _get_wrestler(db, lp.wrestler_id)
        if not w:
            continue
        # Good matches soften the loss
        pop_loss = max(1, int(POP_LOSER_BASE - POP_LOSER_RATING_SCALE * rating_factor))
        morale_loss = random.randint(*MORALE_LOSER_RANGE)

        w.popularity = max(0, w.popularity - pop_loss)
        w.morale = max(0, w.morale - morale_loss)


def _update_streaks(db: Session, winners: list, losers: list):
    """Update win/loss streak counters."""
    for wp in winners:
        w = _get_wrestler(db, wp.wrestler_id)
        if w:
            w.win_streak = max(0, w.win_streak) + 1  # Reset if was negative

    for lp in losers:
        w = _get_wrestler(db, lp.wrestler_id)
        if w:
            w.win_streak = min(0, w.win_streak) - 1  # Reset if was positive


def _record_history(db: Session, match: MatchDB, winners: list, losers: list,
                    game_date: str):
    """Create wrestler history entries for match results."""
    finish = match.finish_type or "pinfall"
    rating = match.match_rating or 0

    for is_winner, participants in [(True, winners), (False, losers)]:
        event_type = "match_win" if is_winner else "match_loss"
        desc = f"Defeated opponent via {finish}" if is_winner else f"Lost via {finish}"
        for p in participants:
            if _get_wrestler(db, p.wrestler_id):
                db.add(WrestlerHistoryDB(
                    wrestler_id=p.wrestler_id, game_date=game_date,
                    event_type=event_type,
                    description=f"{desc} ({rating:.1f} stars)",
                    details={"match_id": match.id, "rating": match.match_rating},
                ))


def _update_relationships(db: Session, match: MatchDB,
                          participants: list, game_date: str) -> dict:
    """Update or create relationship records between all match participants."""
    wrestler_ids = [p.wrestler_id for p in participants]
    if len(wrestler_ids) < 2:
        return {}
    rating = match.match_rating or DEFAULT_MATCH_RATING

    # Pre-fetch wrestler alignment data for rivalry_heat calculations
    wrestlers_by_id = {wid: w for wid in wrestler_ids if (w := _get_wrestler(db, wid))}

    # Batch-read existing relationships and live feuds without triggering
    # autoflushes of pending history/wrestler/relationship rows.
    with db.no_autoflush:
        existing_rels = db.query(WrestlerRelationshipDB).filter(
            WrestlerRelationshipDB.world_id == match.world_id,
            WrestlerRelationshipDB.wrestler1_id.in_(wrestler_ids),
            WrestlerRelationshipDB.wrestler2_id.in_(wrestler_ids),
        ).all()
        rels_by_pair = {
            (rel.wrestler1_id, rel.wrestler2_id): rel
            for rel in existing_rels
        }

        # Feuds running between any two of them right now
        from game_service.show_reaction_service import feuds_between
        feuds = feuds_between(db, match.world_id, wrestlers_by_id)

    for i in range(len(wrestler_ids)):
        for j in range(i + 1, len(wrestler_ids)):
            w1, w2 = sorted([wrestler_ids[i], wrestler_ids[j]])
            rel = rels_by_pair.get((w1, w2))

            if rel:
                rel.matches_together += 1
                rel.total_rating += rating
                rel.chemistry_score = round(rel.total_rating / rel.matches_together, 2)
                rel.last_match_date = game_date
            else:
                rel = WrestlerRelationshipDB(
                    world_id=match.world_id,
                    wrestler1_id=w1, wrestler2_id=w2,
                    matches_together=1,
                    total_rating=rating,
                    chemistry_score=round(rating, 2),
                    last_match_date=game_date,
                    rivalry_heat=0,
                )
                db.add(rel)
                rels_by_pair[(w1, w2)] = rel

            # --- rivalry_heat update ---
            heat_increase = 0

            wr1 = wrestlers_by_id.get(w1)
            wr2 = wrestlers_by_id.get(w2)
            if wr1 and wr2:
                alignments = {wr1.alignment, wr2.alignment}
                if alignments == {"face", "heel"}:
                    heat_increase += HEAT_OPPOSING_ALIGNMENT

            if match.is_title_match:
                heat_increase += HEAT_TITLE_MATCH

            if frozenset((w1, w2)) in feuds:
                heat_increase += HEAT_STORYLINE_LINK

            current_heat = rel.rivalry_heat or 0
            if heat_increase > 0:
                rel.rivalry_heat = min(HEAT_MAX, current_heat + heat_increase)
            else:
                rel.rivalry_heat = max(0, current_heat - HEAT_NATURAL_DECAY)

    return rels_by_pair


def _update_tag_team_records(db: Session, match: MatchDB, participants: list):
    """Update tag team win/loss records after any match fought side against side."""
    if not match_rules.wins_as_side(match.match_type):
        return

    winners = {p.wrestler_id for p in participants if p.is_winner}
    losers = {p.wrestler_id for p in participants if not p.is_winner}

    # Find tag teams involved
    all_ids = [p.wrestler_id for p in participants]
    teams = db.query(TagTeamDB).filter(
        TagTeamDB.is_active,
        TagTeamDB.wrestler1_id.in_(all_ids),
        TagTeamDB.wrestler2_id.in_(all_ids),
    ).all()

    for team in teams:
        members = {team.wrestler1_id, team.wrestler2_id}
        if members <= winners:
            team.wins += 1
            team.team_chemistry = min(TAG_CHEM_MAX, team.team_chemistry + TAG_CHEM_WIN_BONUS)
        elif members <= losers:
            team.losses += 1
            team.team_chemistry = min(TAG_CHEM_MAX, team.team_chemistry + TAG_CHEM_LOSS_BONUS)


def _update_alignment_momentum(db: Session, match: MatchDB,
                               winners: list, losers: list, game_date: str) -> list[GameNarrativeLogDB]:
    """Shift alignment momentum based on how the match played out."""
    # Clean wins push toward face, dirty finishes push toward heel
    is_clean = match.finish_type in ("pinfall", "submission")
    turns = []

    for wp in winners:
        w = _get_wrestler(db, wp.wrestler_id)
        if not w:
            continue
        if is_clean:
            w.alignment_momentum = min(MOMENTUM_MAX, (w.alignment_momentum or 0) + MOMENTUM_CLEAN_WIN)
        else:
            w.alignment_momentum = max(-MOMENTUM_MAX, (w.alignment_momentum or 0) + MOMENTUM_DIRTY_WIN)

        if turn := _check_alignment_turn(db, w, game_date):
            turns.append(turn)

    for lp in losers:
        w = _get_wrestler(db, lp.wrestler_id)
        if not w:
            continue
        # Losing can push either way - sympathy (face) or bitterness (heel)
        if w.morale and w.morale < MORALE_THRESHOLD_BITTER:
            w.alignment_momentum = max(-MOMENTUM_MAX, (w.alignment_momentum or 0) + MOMENTUM_BITTER)
        else:
            w.alignment_momentum = min(MOMENTUM_MAX, (w.alignment_momentum or 0) + MOMENTUM_SYMPATHY)

        if turn := _check_alignment_turn(db, w, game_date):
            turns.append(turn)
    return turns


def execute_alignment_turn(db: Session, wrestler: GameWrestlerDB,
                           new_alignment: str, game_date: str) -> GameNarrativeLogDB:
    """Execute an alignment turn — shared logic for face/heel transitions."""
    wrestler.alignment = new_alignment
    wrestler.alignment_momentum = 0
    wrestler.popularity = min(100, wrestler.popularity + TURN_POPULARITY_BONUS)

    if new_alignment == "heel":
        event_type = "heel_turn"
        narrative = f"SHOCKING HEEL TURN! {wrestler.name} has turned their back on the fans!"
    else:
        event_type = "face_turn"
        narrative = f"THE CROWD GOES WILD! {wrestler.name} has turned babyface!"

    event = GameNarrativeLogDB(
        world_id=wrestler.world_id, game_date=game_date, tick=0,
        event_type=event_type,
        description=narrative,
        involved_entities=[wrestler.id], importance=9,
    )
    db.add(event)
    db.add(WrestlerHistoryDB(
        wrestler_id=wrestler.id, game_date=game_date,
        event_type=event_type,
        description=f"{wrestler.name} turned {new_alignment}",
    ))
    return event


def _check_alignment_turn(db: Session, wrestler: GameWrestlerDB,
                          game_date: str) -> GameNarrativeLogDB | None:
    """Check if alignment momentum has crossed the threshold for a turn."""
    momentum = wrestler.alignment_momentum or 0

    if wrestler.alignment == "face" and momentum <= FACE_TO_HEEL_THRESHOLD:
        return execute_alignment_turn(db, wrestler, "heel", game_date)
    if wrestler.alignment == "heel" and momentum >= HEEL_TO_FACE_THRESHOLD:
        return execute_alignment_turn(db, wrestler, "face", game_date)
    return None


def chemistry_bonus_from_relationship(rel: WrestlerRelationshipDB | None) -> float:
    """Compute chemistry bonus from an already-fetched relationship row."""
    if not rel or rel.matches_together < CHEMISTRY_MIN_MATCHES:
        return 0.0

    return min(CHEMISTRY_MAX, rel.chemistry_score * CHEMISTRY_SCALE)


def get_chemistry_bonus(db: Session, world_id: str,
                        wrestler1_id: str, wrestler2_id: str) -> float:
    """Get chemistry bonus for a pair of wrestlers. Returns 0.0-1.0."""
    w1, w2 = sorted([wrestler1_id, wrestler2_id])
    rel = lookups.one(db, WrestlerRelationshipDB, world_id=world_id, wrestler1_id=w1, wrestler2_id=w2)

    return chemistry_bonus_from_relationship(rel)


def _post_match_lifecycle(db: Session, match: MatchDB,
                          participants: list, game_date: str):
    """Post-match lifecycle hooks: career highlights and specialization growth."""
    try:
        from game_service.wrestler_lifecycle_service import (
            check_match_highlights, grow_specialization, specialist_skill,
        )

        stats_by_id = {}
        has_specialist_skill = bool(specialist_skill(match.match_type, match.stipulation))
        if has_specialist_skill and participants:
            participant_ids = [p.wrestler_id for p in participants]
            stats_by_id = {
                s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(
                    WrestlerStatsDB.wrestler_id.in_(participant_ids)
                ).all()
            }

        for p in participants:
            check_match_highlights(db, match, p.wrestler_id, game_date)

            # Grow specialization from cage, ladder and hardcore matches
            if has_specialist_skill:
                stats = stats_by_id.get(p.wrestler_id)
                if stats:
                    grow_specialization(stats, match.match_type, match.stipulation)
    except Exception as e:
        logger.warning(f"Lifecycle post-match hook failed: {e}")


def compute_win_loss(db: Session, wrestler_id: str) -> dict:
    """Compute win/loss/draw record from match participation."""
    wins = db.query(MatchParticipantDB).filter(
        MatchParticipantDB.wrestler_id == wrestler_id,
        MatchParticipantDB.role == "competitor",
        MatchParticipantDB.is_winner,
    ).count()

    total = db.query(MatchParticipantDB).join(MatchDB).filter(
        MatchParticipantDB.wrestler_id == wrestler_id,
        MatchParticipantDB.role == "competitor",
        MatchDB.is_completed,
    ).count()

    draws = db.query(MatchParticipantDB).join(MatchDB).filter(
        MatchParticipantDB.wrestler_id == wrestler_id,
        MatchParticipantDB.role == "competitor",
        MatchDB.is_completed,
        MatchDB.winner_id == None,
    ).count()

    losses = total - wins - draws
    return {"wins": wins, "losses": losses, "draws": draws}


# ---------------------------------------------------------------------------
# Botch consequences
# ---------------------------------------------------------------------------

def _process_botch_consequences(
    db: Session, match: MatchDB, game_date: str, *, rels_by_pair: dict | None = None,
):
    """Handle the aftermath of botched moves.

    Dangerous botches (severity 3):
    - Victim may be injured
    - Trust between wrestlers degrades
    - History entry recorded for both wrestlers (memory for character agent)
    - Locker room standing drops for the botcher

    Bad botches (severity 2):
    - Minor trust degradation
    - History entry for the botcher
    """
    # The match result's botch_events are stored in simulation_log
    sim_log = match.simulation_log or []
    botch_events = [s for s in sim_log if s.get("is_botch")]
    if not botch_events:
        return

    for botch in botch_events:
        severity = botch.get("botch_severity", 0)
        if severity < 2:
            continue  # Minor stumbles don't have lasting consequences

        attacker_id = botch.get("attacker")
        victim_id = botch.get("defender")
        move_name = botch.get("move", "unknown move")

        attacker = _get_wrestler(db, attacker_id)
        victim = _get_wrestler(db, victim_id)
        if not attacker or not victim:
            continue

        # --- Trust degradation between these wrestlers ---
        pair_key = tuple(sorted([attacker_id, victim_id]))
        rel = rels_by_pair.get(pair_key) if rels_by_pair is not None else None
        if rel is None:
            rel = _get_relationship(db, match.world_id, attacker_id, victim_id)
        if rel:
            trust_drop = BOTCH_TRUST_DROP_MINOR if severity == 2 else BOTCH_TRUST_DROP_SEVERE
            rel.trust_level = max(0, unless_none(rel.trust_level, 50) - trust_drop)
            logger.info("Trust between %s and %s dropped by %d to %d (botch on %s)",
                        attacker.name, victim.name, trust_drop, rel.trust_level, move_name)

        # --- History entries: both wrestlers remember ---
        if severity >= 3:
            # Dangerous botch — victim remembers being hurt
            db.add(WrestlerHistoryDB(
                wrestler_id=victim_id,
                game_date=game_date,
                event_type="botch_victim",
                description=f"Was hurt by a botched {move_name} from {attacker.name}",
                details={"caused_by": attacker_id, "caused_by_name": attacker.name,
                         "move": move_name, "severity": severity, "match_id": match.id},
            ))
            # Attacker remembers hurting someone
            db.add(WrestlerHistoryDB(
                wrestler_id=attacker_id,
                game_date=game_date,
                event_type="botch_perpetrator",
                description=f"Botched {move_name} and hurt {victim.name}",
                details={"victim": victim_id, "victim_name": victim.name,
                         "move": move_name, "severity": severity, "match_id": match.id},
            ))

            # Injury check from dangerous botch
            stats = lookups.one(db, WrestlerStatsDB, wrestler_id=victim_id)
            injury_risk = BOTCH_BASE_INJURY_RISK + (stats.injury_prone if stats else 30) / BOTCH_INJURY_PRONE_DIVISOR
            from core_engine.match_db_integration import doctor_steps_in
            if random.random() < injury_risk and not doctor_steps_in(match, victim):
                weeks_out = random.randint(*BOTCH_WEEKS_RANGE)
                from game_service import injuries
                kind = botch.get("move_type")
                injuries.injure(victim, game_date, weeks_out, cause="botch",
                                part=injuries.body_part([kind] if kind else []))
                victim.condition = max(0, victim.condition - random.randint(*BOTCH_CONDITION_LOSS_RANGE))

                db.add(
                    GameNarrativeLogDB(
                        world_id=match.world_id,
                        game_date=game_date,
                        tick=0,
                        event_type="botch_injury",
                        description=f"{victim.name} injured by botched {move_name} from {attacker.name}! Out {weeks_out} weeks.",
                        involved_entities=[
                            victim_id,
                            attacker_id],
                        importance=8,
                    ))
                logger.info("BOTCH INJURY: %s hurt by %s's %s, out %d weeks",
                            victim.name, attacker.name, move_name, weeks_out)

            # Locker room standing drops for the botcher
            attacker.locker_room_standing = STANDING_DOWNGRADE.get(
                attacker.locker_room_standing, "neutral")

        elif severity == 2:
            # Bad botch — attacker remembers
            db.add(WrestlerHistoryDB(
                wrestler_id=attacker_id,
                game_date=game_date,
                event_type="botch_perpetrator",
                description=f"Botched {move_name} against {victim.name}",
                details={"victim": victim_id, "victim_name": victim.name,
                         "move": move_name, "severity": severity, "match_id": match.id},
            ))


# ---------------------------------------------------------------------------
# Going-into-business consequences
# ---------------------------------------------------------------------------

def _process_shoot_consequences(
    db: Session, match: MatchDB, game_date: str, *, rels_by_pair: dict | None = None,
):
    """Handle consequences when a wrestler goes into business for themselves.

    This is the nuclear option — a wrestler refused to do the planned job.
    Consequences are severe and long-lasting:
    - Trust with opponent DESTROYED
    - Locker room standing tanks
    - Federation may fine/suspend
    - History entry creates a permanent memory
    - Morale impact on the victim (humiliated, angry)
    - The shooter gets a temporary popularity boost (controversy sells)
    """
    sim_log = match.simulation_log or []
    shoot_spots = [s for s in sim_log if s.get("is_shoot")]
    if not shoot_spots:
        return

    shoot_spot = shoot_spots[0]
    shooter_id = shoot_spot.get("attacker")
    victim_id = shoot_spot.get("defender")

    shooter = _get_wrestler(db, shooter_id)
    victim = _get_wrestler(db, victim_id)
    if not shooter or not victim:
        return

    # --- Trust DESTROYED between these wrestlers ---
    pair_key = tuple(sorted([shooter_id, victim_id]))
    rel = rels_by_pair.get(pair_key) if rels_by_pair is not None else None
    if rel is None:
        rel = _get_relationship(db, match.world_id, shooter_id, victim_id)
    if rel:
        rel.trust_level = max(0, min(SHOOT_TRUST_MAX_AFTER, unless_none(rel.trust_level, 50) - SHOOT_TRUST_DROP))
        rel.rivalry_heat = min(HEAT_MAX, (rel.rivalry_heat or 0) + SHOOT_HEAT_INCREASE)
        rel.real_relationship = "enemies"  # This is personal now
        logger.info("SHOOT: Trust between %s and %s DESTROYED (now %d)",
                    shooter.name, victim.name, rel.trust_level)

    # --- Locker room standing tanks for the shooter ---
    shooter.locker_room_standing = "toxic"

    # --- Federation discipline ---
    from models.game_models import ContractDB, GameFederationDB
    contract = db.query(ContractDB).filter(
        ContractDB.wrestler_id == shooter_id,
        ContractDB.status == "active",
    ).first()
    if contract:
        fed = lookups.by_id(db, GameFederationDB, contract.federation_id)
        if fed:
            fine = contract.salary_weekly * SHOOT_FINE_MULTIPLIER
            fed.budget += fine  # Federation collects the fine
            db.add(GameNarrativeLogDB(
                world_id=match.world_id,
                game_date=game_date, tick=0,
                event_type="discipline_fine",
                description=f"{shooter.name} fined ${fine:,.0f} for going into business for themselves!",
                involved_entities=[shooter_id, fed.id],
                importance=9,
            ))

            # Strict federations may also suspend
            if unless_none(fed.kayfabe_strictness, 50) > KAYFABE_STRICTNESS_THRESHOLD:
                from game_service.world_ticker import advance_game_date
                suspension_weeks = random.randint(*SHOOT_SUSPENSION_WEEKS_RANGE)
                if shooter.is_injured and (shooter.injury_return_date or "") > game_date:
                    # Hurt in the same match: the suspension runs while they heal.
                    shooter.injury_return_date = max(
                        shooter.injury_return_date, advance_game_date(game_date, suspension_weeks * 7))
                else:
                    shooter.is_injured = True  # off the roster like the injured, but not hurt
                    shooter.injury_return_date = advance_game_date(game_date, suspension_weeks * 7)
                    shooter.injury = {
                        "plan": "suspended", "weeks": suspension_weeks, "since": game_date, "cause": "suspension",
                        "body_part": None, "severity": None,
                    }
                db.add(GameNarrativeLogDB(
                    world_id=match.world_id,
                    game_date=game_date, tick=0,
                    event_type="discipline_suspension",
                    description=f"{shooter.name} SUSPENDED for {suspension_weeks} weeks! Management is furious!",
                    involved_entities=[shooter_id, fed.id],
                    importance=9,
                ))

    # --- History entries: permanent memory for both wrestlers ---
    db.add(WrestlerHistoryDB(
        wrestler_id=shooter_id,
        game_date=game_date,
        event_type="went_into_business",
        description=f"Went into business for themselves against {victim.name} — refused to do the job",
        details={"victim": victim_id, "victim_name": victim.name,
                 "match_id": match.id, "was_title_match": match.is_title_match},
    ))
    db.add(WrestlerHistoryDB(
        wrestler_id=victim_id,
        game_date=game_date,
        event_type="business_victim",
        description=f"{shooter.name} went into business for themselves — refused to lose to you",
        details={"shooter": shooter_id, "shooter_name": shooter.name,
                 "match_id": match.id},
    ))

    # --- Morale impact ---
    victim.morale = max(0, victim.morale - random.randint(*VICTIM_MORALE_LOSS_RANGE))
    shooter.morale = max(0, min(100, shooter.morale + random.randint(-5, 5)))  # Mixed feelings

    # --- Controversial popularity boost for shooter (controversy sells) ---
    shooter.popularity = min(100, shooter.popularity + random.randint(*SHOOTER_POP_BOOST_RANGE))

    # --- Narrative log for the world ---
    db.add(GameNarrativeLogDB(
        world_id=match.world_id,
        game_date=game_date, tick=0,
        event_type="went_into_business",
        description=(
            f"BACKSTAGE CHAOS: {shooter.name} went into business for themselves against {victim.name}! "
            f"The planned finish was thrown out the window. Management is LIVID."
        ),
        involved_entities=[shooter_id, victim_id],
        importance=10,  # Maximum importance — this is a defining event
    ))

    logger.info("SHOOT: %s went into business against %s!", shooter.name, victim.name)
