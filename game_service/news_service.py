"""
News generation service — creates kayfabe and dirt sheet news from world events.

Generates headlines and articles from show results, title changes, injuries,
signings, and weekly industry roundups.
"""

import random
import logging
from collections.abc import Iterable

from sqlalchemy.orm import Session

from models.defaults import unless_none
from models.game_models import (
    WorldNewsDB, ShowDB, ShowSegmentDB, MatchParticipantDB,
    GameFederationDB, GameWrestlerDB,
    GameNarrativeLogDB, SocialMediaPostDB, LifeEventDB,
)
from game_service.persona_service import POSITIVE_LIFE_EVENT_TYPES

logger = logging.getLogger(__name__)

# Fictional outlets. No real publication's name belongs in generated news.
OUTLETS = {
    "dirt_sheet": "The Ringside Ledger",
    "year_end": "The Ringside Ledger Year-End Issue",
    "newswire": "Turnbuckle Wire",
    "insider": "Backstage Pass Weekly",
    "fan_review": "The Cheap Seats",
    "fan_mail": "Fan Mail",
}


def generate_show_news(db: Session, show: ShowDB, match_ratings: list,
                       fed: GameFederationDB = None, *,
                       title_changes: Iterable[GameNarrativeLogDB] = (),
                       alignment_turns: Iterable[GameNarrativeLogDB] | None = None):
    """Generate news headlines from a completed show."""
    fed_name = (fed.short_name or fed.name) if fed else "Unknown Promotion"
    rating = show.overall_rating or 0
    attendance = show.attendance or 0

    # Main show results headline
    if rating >= 4.0:
        headline = f"{fed_name} delivers a CLASSIC with {show.name}!"
        body = (f"{show.name} received rave reviews with an overall rating of "
                f"{rating:.1f} stars. {attendance} fans were in attendance at {show.venue}.")
    elif rating >= 3.0:
        headline = f"{fed_name}'s {show.name} delivers solid action"
        body = (f"{show.name} was a solid night of wrestling, earning a {rating:.1f} "
                f"star rating. {attendance} fans filled {show.venue}.")
    else:
        headline = f"{fed_name}'s {show.name} falls flat"
        body = (f"{show.name} struggled to connect with the audience, earning just "
                f"{rating:.1f} stars. Only {attendance} fans attended at {show.venue}.")

    db.add(WorldNewsDB(
        world_id=show.world_id,
        headline=headline,
        body=body,
        category="show_results",
        game_date=show.game_date,
        is_kayfabe=True,
        source=f"{fed_name} Report",
    ))

    for event in title_changes:
        db.add(WorldNewsDB(
            world_id=show.world_id,
            headline=event.description,
            body=f"In a shocking development at {show.name}, {event.description.lower()}",
            category="title_change",
            game_date=show.game_date,
            is_kayfabe=True,
            source="Breaking News",
        ))

    if alignment_turns is None:
        # Legacy callers can only attribute existing logs to wrestlers on the card.
        show_wrestler_ids = {
            wrestler_id for (wrestler_id,) in db.query(MatchParticipantDB.wrestler_id).join(
                ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id,
            ).filter(ShowSegmentDB.show_id == show.id)
        }
        alignment_turns = [
            event for event in _events_on_show_date(db, show, ["heel_turn", "face_turn"])
            if show_wrestler_ids.intersection(event.involved_entities or [])
        ]

    for event in alignment_turns:
        db.add(WorldNewsDB(
            world_id=show.world_id,
            headline=event.description,
            body=f"The wrestling world was rocked tonight: {event.description}",
            category="alignment_turn",
            game_date=show.game_date,
            is_kayfabe=True,
            source=OUTLETS["insider"],
        ))


def _events_on_show_date(db: Session, show: ShowDB, event_types: list) -> list:
    return db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == show.world_id,
        GameNarrativeLogDB.game_date == show.game_date,
        GameNarrativeLogDB.event_type.in_(event_types),
    ).all()


def generate_injury_news(db: Session, world_id: str, wrestler: GameWrestlerDB,
                         weeks_out: int, game_date: str):
    """Generate news about a wrestler injury."""
    db.add(WorldNewsDB(
        world_id=world_id,
        headline=f"INJURY REPORT: {wrestler.name} sidelined for {weeks_out} weeks",
        body=(f"{wrestler.name} has been placed on the shelf after sustaining an injury. "
              f"The expected recovery timeline is approximately {weeks_out} weeks."),
        category="injury",
        game_date=game_date,
        is_kayfabe=True,
        source="Medical Update",
    ))


def generate_signing_news(db: Session, world_id: str, wrestler_name: str,
                          fed_name: str, game_date: str):
    """Generate news about a talent signing."""
    db.add(WorldNewsDB(
        world_id=world_id,
        headline=f"BREAKING: {wrestler_name} signs with {fed_name}!",
        body=(f"In a move that sends shockwaves through the industry, {wrestler_name} "
              f"has officially signed with {fed_name}."),
        category="signing",
        game_date=game_date,
        is_kayfabe=False,
        source=OUTLETS["newswire"],
    ))


MAX_DIRT_ITEMS = 6
CONTRACT_WARNING_DAYS = 30
INTENT_LABELS = {
    "match_request": "a match",
    "challenge": "a match with {target}",
    "title_shot": "a title shot",
    "feud_proposal": "a program with {target}",
    "alliance_proposal": "to team up with {target}",
    "raise_request": "a raise",
    "release_request": "their release",
    "time_off": "time off",
    "gimmick_change": "a new gimmick",
    "booking_complaint": "more TV time",
}


def _date_offset(game_date: str, days: int) -> str:
    from datetime import datetime, timedelta
    return (datetime.strptime(game_date, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


def _denied_request_items(db: Session, fed, fed_name: str, since: str, game_date: str) -> list:
    from models.game_models import WrestlerIntentDB
    denied = db.query(WrestlerIntentDB).filter(
        WrestlerIntentDB.federation_id == fed.id,
        WrestlerIntentDB.status == "denied",
        WrestlerIntentDB.resolved_date >= since,
        WrestlerIntentDB.resolved_date <= game_date,
    ).order_by(WrestlerIntentDB.resolved_date.desc()).limit(2).all()
    items = []
    for intent in denied:
        wrestler = db.get(GameWrestlerDB, intent.wrestler_id)
        if not wrestler:
            continue
        target = db.get(GameWrestlerDB, intent.target_wrestler_id) if intent.target_wrestler_id else None
        what = INTENT_LABELS.get(intent.intent_type, "something").format(
            target=target.name if target else "a rival")
        items.append(f"{wrestler.name} reportedly asked {fed_name} for {what} this week and was turned down.")
    return items


def _politics_items(roster: list, fed_name: str) -> list:
    """One rumour about whoever has the most creative pull, if anyone has a lot."""
    if not roster:
        return []
    top = max(roster, key=lambda w: (w.creative_influence or 0, w.name))
    if (top.creative_influence or 0) < 60 and top.locker_room_standing != "leader":
        return []
    return [f"{top.name} is said to have the booker's ear at {fed_name}, and not everyone is happy about it."]


def _expiring_contract_items(db: Session, fed, fed_name: str, game_date: str) -> list:
    from models.game_models import ContractDB
    soon = _date_offset(game_date, CONTRACT_WARNING_DAYS)
    rows = db.query(ContractDB, GameWrestlerDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id,
    ).filter(
        ContractDB.federation_id == fed.id,
        ContractDB.status == "active",
        ContractDB.end_date.isnot(None),
        ContractDB.end_date >= game_date,
        ContractDB.end_date <= soon,
    ).order_by(GameWrestlerDB.popularity.desc()).limit(2).all()
    return [f"{w.name}'s deal with {fed_name} is up within the month, and other promotions are said to be watching."
            for _contract, w in rows]


def _feud_exchange_items(db: Session, world_id: str, since: str, game_date: str) -> list:
    posts = db.query(SocialMediaPostDB).filter(
        SocialMediaPostDB.world_id == world_id,
        SocialMediaPostDB.target_wrestler_id.isnot(None),
        SocialMediaPostDB.game_date >= since,
        SocialMediaPostDB.game_date <= game_date,
    ).order_by(SocialMediaPostDB.engagement_score.desc()).all()
    seen, items = set(), []
    for post in posts:
        pair = frozenset((post.wrestler_id, post.target_wrestler_id))
        if pair in seen or len(pair) < 2:
            continue
        seen.add(pair)
        a, b = db.get(GameWrestlerDB, post.wrestler_id), db.get(GameWrestlerDB, post.target_wrestler_id)
        if a and b:
            items.append(f"{a.name} and {b.name} have been trading shots online all week.")
        if len(items) >= 2:
            break
    return items


def generate_weekly_dirt_sheet(db: Session, world_id: str, game_date: str):
    """Generate a weekly behind-the-scenes dirt sheet report (one per world per week)."""
    from models.game_models import GameFederationDB, ContractDB

    since = _date_offset(game_date, -6)
    already = db.query(WorldNewsDB).filter(
        WorldNewsDB.world_id == world_id,
        WorldNewsDB.category == "dirt_sheet",
        WorldNewsDB.game_date >= since,
        WorldNewsDB.game_date <= game_date,
    ).first()
    if already:
        return None

    feds = db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world_id,
        GameFederationDB.is_active,
    ).all()

    dirt_items = []

    for fed in feds:
        fed_name = fed.short_name or fed.name

        # Financial health
        if fed.budget < 20000:
            dirt_items.append(
                f"Sources say {fed_name} is having serious financial difficulties "
                f"and may need to release talent soon."
            )
        elif fed.budget > 500000:
            dirt_items.append(
                f"{fed_name} is flush with cash and reportedly looking to "
                f"make some big signings."
            )

        # Momentum
        momentum = unless_none(fed.momentum, 50)
        if momentum > 75:
            dirt_items.append(
                f"{fed_name} is red hot right now. Everything they touch turns to gold."
            )
        elif momentum < 25:
            dirt_items.append(
                f"Backstage sources say morale is low at {fed_name}. "
                f"Several talents are said to be unhappy."
            )

        # Low morale wrestlers
        contracts = db.query(ContractDB).filter(
            ContractDB.federation_id == fed.id,
            ContractDB.status == "active",
        ).all()
        wrestler_ids = [c.wrestler_id for c in contracts]
        roster = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id.in_(wrestler_ids),
            GameWrestlerDB.is_active,
        ).all() if wrestler_ids else []
        unhappy = [w for w in roster if (w.morale if w.morale is not None else 50) < 30]

        if len(unhappy) >= 2:
            names = ", ".join(w.name for w in unhappy[:3])
            dirt_items.append(
                f"Multiple {fed_name} talents ({names}) are reportedly unhappy backstage."
            )

        dirt_items.extend(_denied_request_items(db, fed, fed_name, since, game_date))
        dirt_items.extend(_politics_items(roster, fed_name))
        dirt_items.extend(_expiring_contract_items(db, fed, fed_name, game_date))

    dirt_items.extend(_feud_exchange_items(db, world_id, since, game_date))

    if not dirt_items:
        dirt_items.append("It's been a quiet week behind the scenes in the wrestling world.")

    selected = random.sample(dirt_items, min(MAX_DIRT_ITEMS, len(dirt_items)))
    body = "\n\n".join(f"- {item}" for item in selected)

    article = WorldNewsDB(
        world_id=world_id,
        headline="Weekly Dirt Sheet: Behind the Curtain",
        body=body,
        category="dirt_sheet",
        game_date=game_date,
        is_kayfabe=False,
        source=OUTLETS["dirt_sheet"],
    )
    db.add(article)
    return article


def generate_social_media_news(db: Session, world_id: str, game_date: str):
    """Generate news from viral social media posts."""
    viral_posts = db.query(SocialMediaPostDB).filter(
        SocialMediaPostDB.world_id == world_id,
        SocialMediaPostDB.game_date == game_date,
        SocialMediaPostDB.is_viral,
    ).all()

    for post in viral_posts:
        wrestler = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id == post.wrestler_id,
        ).first()
        if not wrestler:
            continue

        name = wrestler.name
        if post.post_type == "shoot":
            headline = f"VIRAL: {name}'s shoot post breaks the internet!"
            body = (f'{name} posted what appears to be a genuine, unscripted message '
                    f'on {post.platform} that has the wrestling world buzzing. '
                    f'The post has generated massive engagement and debate among fans.')
        elif post.post_type == "worked_shoot":
            headline = f"Is {name}'s viral post a work or a shoot? Fans debate"
            body = (f'A cryptic post from {name} on {post.platform} has fans '
                    f'divided on whether it\'s a storyline tease or a genuine grievance. '
                    f'The ambiguity has only fueled more discussion.')
        else:
            headline = f"{name}'s {post.platform} post goes viral"
            body = (f'{name} is trending after a {post.platform} post caught fire. '
                    f'Fan reaction has been {post.fan_reaction}.')

        db.add(WorldNewsDB(
            world_id=world_id,
            headline=headline,
            body=body,
            category="social_media",
            game_date=game_date,
            is_kayfabe=False,
            source="Social Media Report",
            related_entities=[wrestler.id],
        ))


def generate_life_event_news(db: Session, world_id: str, game_date: str):
    """Generate news from public life events."""
    public_events = db.query(LifeEventDB).filter(
        LifeEventDB.world_id == world_id,
        LifeEventDB.game_date == game_date,
        LifeEventDB.is_public,
    ).all()

    for event in public_events:
        wrestler = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.id == event.wrestler_id,
        ).first()
        if not wrestler:
            continue

        name = wrestler.name
        if event.event_type in POSITIVE_LIFE_EVENT_TYPES:
            headline = f"Congratulations! {name} shares personal good news"
            source = OUTLETS["insider"]
        else:
            headline = f"Sources say {name} dealing with personal issues"
            source = OUTLETS["dirt_sheet"]

        db.add(WorldNewsDB(
            world_id=world_id,
            headline=headline,
            body=event.description,
            category="personal",
            game_date=game_date,
            is_kayfabe=False,
            source=source,
            related_entities=[wrestler.id],
        ))


def generate_gimmick_change_news(db: Session, world_id: str, wrestler: GameWrestlerDB,
                                 old_gimmick: str, new_gimmick: str, game_date: str):
    """Generate news about a wrestler's gimmick change/repackaging."""
    db.add(WorldNewsDB(
        world_id=world_id,
        headline=f"REPACKAGE: {wrestler.name} debuts new character!",
        body=(f'{wrestler.name} has been repackaged with a new gimmick. '
              f'The previous "{old_gimmick}" character has been retired. '
              f'Fans will see the new persona on the next show.'),
        category="repackage",
        game_date=game_date,
        is_kayfabe=False,
        source=OUTLETS["newswire"],
        related_entities=[wrestler.id],
    ))
