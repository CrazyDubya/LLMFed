"""
Stable (faction) service — creation, membership, and the internal drama engine.

Stables are where wrestling's richest storylines live.  The internal politics
system tracks loyalty, influence, and cohesion.  When tensions rise, the
engine auto-seeds betrayal and power-struggle storylines — the same dynamics
that made the nWo, Evolution, and The Bloodline must-watch TV.
"""

import random
import logging
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from models.game_models import (
    StableDB, StableMemberDB, GameWrestlerDB, GameNarrativeLogDB,
    StorylineDB, StorylineParticipantDB, ManagerDB, ChampionshipDB,
)
from sqlalchemy import func, select

logger = logging.getLogger(__name__)


class AlreadyActiveMemberError(ValueError):
    pass


# ---------------------------------------------------------------------------
# CRUD — Create / Read / Update / Dissolve
# ---------------------------------------------------------------------------

async def create_stable(
    db: AsyncSession,
    world_id: str,
    federation_id: str,
    name: str,
    leader_id: str,
    founding_member_ids: list,
    alignment: str = "heel",
    short_name: str = None,
    catchphrase: str = None,
    group_finisher_name: str = None,
    manager_id: str = None,
    game_date: str = None,
    *,
    commit: bool = True,
) -> StableDB:
    """Form a new stable with founding members."""
    all_member_ids = set(founding_member_ids) | {leader_id}
    if len(all_member_ids) < 2:
        raise ValueError("A stable requires at least 2 distinct members")
    await _require_world_wrestlers(db, world_id, all_member_ids)

    stable = StableDB(
        world_id=world_id,
        federation_id=federation_id,
        name=name,
        short_name=short_name,
        alignment=alignment,
        catchphrase=catchphrase,
        group_finisher_name=group_finisher_name,
        manager_id=manager_id,
        formed_date=game_date,
        heat=30,
        prestige=20,
        cohesion=80,
    )
    db.add(stable)
    await db.flush()  # Get the stable.id

    # Add founding members
    for wid in all_member_ids:
        role = "leader" if wid == leader_id else "member"
        loyalty = 85 if wid == leader_id else 70
        influence = 80 if wid == leader_id else 30
        member = StableMemberDB(
            stable_id=stable.id,
            wrestler_id=wid,
            role=role,
            loyalty=loyalty,
            influence=influence,
            joined_date=game_date,
        )
        db.add(member)

    # Narrative log
    wrestler_names = await _get_wrestler_names(db, list(all_member_ids))
    leader_name = wrestler_names.get(leader_id, "Unknown")
    db.add(
        GameNarrativeLogDB(
            world_id=world_id,
            game_date=game_date or "",
            tick=0,
            event_type="stable_formed",
            description=f"{name} has formed! Led by {leader_name}, the group includes {', '.join(wrestler_names.values())}.",
            importance=8,
        ))

    await db.commit() if commit else await db.flush()
    logger.info("Stable '%s' formed with %d members in world %s", name, len(all_member_ids), world_id)
    return stable


async def add_member(
    db: AsyncSession,
    stable_id: str,
    wrestler_id: str,
    role: str = "recruit",
    game_date: str = None,
    *,
    commit: bool = True,
) -> StableMemberDB:
    """Add a wrestler to an existing stable.  New members start as recruits
    with modest loyalty — they need to prove themselves."""
    stable = await db.get(StableDB, stable_id)
    if not stable:
        raise ValueError("Stable not found")
    await _require_world_wrestlers(db, stable.world_id, {wrestler_id})

    member = (await db.scalars(select(StableMemberDB).filter_by(stable_id=stable_id, wrestler_id=wrestler_id))).first()
    if member is not None and member.is_active:
        raise AlreadyActiveMemberError("Wrestler is already an active member of this stable")
    if member is None:
        member = StableMemberDB(stable_id=stable_id, wrestler_id=wrestler_id)
        db.add(member)
    member.role = role
    member.loyalty = 50 if role == "recruit" else 65
    member.influence = 15 if role == "recruit" else 30
    member.joined_date = game_date
    member.left_date = None
    member.is_active = True

    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    db.add(GameNarrativeLogDB(
        world_id=stable.world_id,
        game_date=game_date or "",
        tick=0,
        event_type="stable_member_added",
        description=f"{wrestler.name} has joined {stable.name} as a {role}!",
        importance=6,
    ))

    await db.commit() if commit else await db.flush()
    return member


async def remove_member(
    db: AsyncSession,
    stable_id: str,
    wrestler_id: str,
    game_date: str = None,
    was_expelled: bool = False,
    *,
    commit: bool = True,
) -> bool:
    """Remove a wrestler from a stable.  If the leader is removed, the
    highest-influence remaining member becomes the new leader."""
    member = (await db.scalars(select(StableMemberDB).filter_by(stable_id=stable_id, wrestler_id=wrestler_id, is_active=True))).first()
    if not member:
        return False

    was_leader = member.role == "leader"
    member.is_active = False
    member.left_date = game_date
    # Sessions run with autoflush off; flush so the queries below no longer
    # see the departing member as active.
    await db.flush()

    stable = await db.get(StableDB, stable_id)
    if stable:
        wrestler = await db.get(GameWrestlerDB, wrestler_id)
        w_name = wrestler.name if wrestler else "Unknown"
        verb = "was expelled from" if was_expelled else "has left"
        db.add(GameNarrativeLogDB(
            world_id=stable.world_id,
            game_date=game_date or "",
            tick=0,
            event_type="stable_member_removed",
            description=f"{w_name} {verb} {stable.name}!",
            importance=7,
        ))

        active_count = (await db.scalar(select(func.count()).select_from(StableMemberDB).filter_by(stable_id=stable_id, is_active=True)) or 0)
        if active_count < 2:
            await dissolve_stable(db, stable_id, game_date, reason="too few members", commit=commit)
        elif was_leader:
            await _auto_promote_leader(db, stable, game_date)

    await db.commit() if commit else await db.flush()
    return True


async def promote_member(
    db: AsyncSession,
    stable_id: str,
    wrestler_id: str,
    new_role: str,
) -> bool:
    """Change a member's role within the stable."""
    member = (await db.scalars(select(StableMemberDB).filter_by(stable_id=stable_id, wrestler_id=wrestler_id, is_active=True))).first()
    if not member:
        return False

    old_role = member.role
    if old_role == "leader" and new_role != "leader":
        other_leader = (await db.scalars(select(StableMemberDB).where(StableMemberDB.stable_id == stable_id, StableMemberDB.role == "leader", StableMemberDB.is_active == True, StableMemberDB.wrestler_id != wrestler_id))).first()
        if not other_leader:
            raise ValueError("Cannot demote the stable's only active leader")
    member.role = new_role

    # If promoting to leader, demote current leader to lieutenant
    if new_role == "leader" and old_role != "leader":
        current_leader = (await db.scalars(select(StableMemberDB).where(StableMemberDB.stable_id == stable_id, StableMemberDB.role == "leader", StableMemberDB.is_active == True, StableMemberDB.wrestler_id != wrestler_id))).first()
        if current_leader:
            current_leader.role = "lieutenant"
            # Demoted leader loses loyalty
            current_leader.loyalty = max(0, current_leader.loyalty - 20)

    await db.commit()
    return True


async def dissolve_stable(
    db: AsyncSession,
    stable_id: str,
    game_date: str = None,
    reason: str = "disbanded",
    *,
    commit: bool = True,
) -> bool:
    """Dissolve a stable — all members are released."""
    stable = (await db.scalars(select(StableDB).filter_by(id=stable_id, is_active=True))).first()
    if not stable:
        return False

    stable.is_active = False
    stable.dissolved_date = game_date

    members = list((await db.scalars(select(StableMemberDB).filter_by(stable_id=stable_id, is_active=True))).all())
    for m in members:
        m.is_active = False
        m.left_date = game_date

    db.add(GameNarrativeLogDB(
        world_id=stable.world_id,
        game_date=game_date or "",
        tick=0,
        event_type="stable_dissolved",
        description=f"{stable.name} has disbanded! ({reason})",
        importance=8,
    ))

    await db.commit() if commit else await db.flush()
    logger.info("Stable '%s' dissolved: %s", stable.name, reason)
    return True


async def get_stable_with_members(db: AsyncSession, stable_id: str) -> dict:
    """Fetch a stable and its active members with wrestler names."""
    stable = await db.get(StableDB, stable_id)
    if not stable:
        return {}

    members = list((await db.scalars(select(StableMemberDB).filter_by(stable_id=stable_id, is_active=True))).all())

    wrestler_ids = [m.wrestler_id for m in members]
    wrestler_names = await _get_wrestler_names(db, wrestler_ids)

    manager_name = None
    if stable.manager_id:
        mgr = await db.get(ManagerDB, stable.manager_id)
        manager_name = mgr.name if mgr else None

    return {
        "stable": stable,
        "manager_name": manager_name,
        "members": [
            {
                "wrestler_id": m.wrestler_id,
                "wrestler_name": wrestler_names.get(m.wrestler_id, "Unknown"),
                "role": m.role,
                "loyalty": m.loyalty,
                "influence": m.influence,
                "joined_date": m.joined_date,
                "is_active": m.is_active,
            }
            for m in members
        ],
    }


async def list_stables(db: AsyncSession, world_id: str, federation_id: str = None, active_only: bool = True) -> list:
    """List all stables in a world, optionally filtered by federation."""
    return list((await db.scalars(_stables_stmt(world_id, federation_id, active_only))).all())


async def list_stables_with_members(
    db: AsyncSession, world_id: str, federation_id: str = None,
) -> tuple[list[StableDB], dict[str, str], dict[str, str]]:
    """List active stables with active members and bulk-loaded wrestler and manager names."""
    stables = list((await db.scalars(_stables_stmt(world_id, federation_id, active_only=True).options(
        selectinload(StableDB.members.and_(StableMemberDB.is_active.is_(True)))
    ))).all())
    wrestler_ids = {member.wrestler_id for stable in stables for member in stable.members}
    wrestler_names = await _get_wrestler_names(db, list(wrestler_ids))

    manager_ids = {stable.manager_id for stable in stables if stable.manager_id}
    manager_names = {}
    if manager_ids:
        manager_names = dict(list((await db.execute(select(ManagerDB.id, ManagerDB.name).where(ManagerDB.id.in_(manager_ids)))).all()))
    return stables, wrestler_names, manager_names


def _stables_stmt(world_id: str, federation_id: str, active_only: bool):
    stmt = select(StableDB).filter_by(world_id=world_id)
    if federation_id:
        stmt = stmt.filter_by(federation_id=federation_id)
    if active_only:
        stmt = stmt.filter_by(is_active=True)
    return stmt


async def get_wrestler_stable(db: AsyncSession, wrestler_id: str) -> dict:
    """Get the active stable membership for a wrestler, if any."""
    member = (await db.scalars(select(StableMemberDB).filter_by(wrestler_id=wrestler_id, is_active=True))).first()
    if not member:
        return {}
    stable = (await db.scalars(select(StableDB).filter_by(id=member.stable_id, is_active=True))).first()
    if not stable:
        return {}
    return {"stable": stable, "member": member}


# ---------------------------------------------------------------------------
# Internal Drama Engine — called daily from world_ticker
# ---------------------------------------------------------------------------

async def tick_stable_dynamics(db: AsyncSession, stable: StableDB, game_date: str = None, *, commit: bool = True):
    """Process one day of internal faction politics.

    This is the heart of the faction system — loyalty drifts, influence
    jockeys, and when things get bad enough, storylines auto-generate.
    """
    members = list((await db.scalars(select(StableMemberDB).filter_by(stable_id=stable.id, is_active=True))).all())
    if len(members) < 2:
        return

    leader = next((m for m in members if m.role == "leader"), None)
    wrestlers = []

    for member in members:
        wrestler = await db.get(GameWrestlerDB, member.wrestler_id)
        if not wrestler:
            continue
        wrestlers.append(wrestler)

        # --- Loyalty drift ---
        # Winners gain loyalty, losers while stablemates win lose it
        if wrestler.win_streak > 0:
            member.loyalty = min(100, member.loyalty + random.randint(1, 3))
        elif wrestler.win_streak < 0 and wrestler.win_streak <= -2:
            member.loyalty = max(0, member.loyalty - random.randint(2, 5))

        # Recruits slowly gain loyalty as they prove themselves
        if member.role == "recruit" and member.loyalty >= 65:
            member.role = "member"

        # --- Influence jockeying ---
        # High-charisma wrestlers slowly gain influence
        if wrestler.popularity > 70:
            member.influence = min(100, member.influence + random.randint(0, 2))

        # Low-card members with high influence create tension
        if member.role == "member" and member.influence > 60 and leader:
            if member.influence > leader.influence - 10:
                # This member is getting too big for the stable
                member.loyalty = max(0, member.loyalty - random.randint(1, 4))

    # --- Cohesion calculation ---
    avg_loyalty = sum(m.loyalty for m in members) / len(members) if members else 80
    stable.cohesion = int(avg_loyalty)

    # --- Dominance: how much this stable controls the federation ---
    if stable.federation_id:
        titles = list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.federation_id == stable.federation_id, ChampionshipDB.is_active == True))).all())
        member_ids = {m.wrestler_id for m in members}
        title_share = (
            sum(1 for t in titles if t.current_holder_id in member_ids) / len(titles) * 100
            if titles else 0
        )
        avg_popularity = sum(w.popularity for w in wrestlers) / len(wrestlers) if wrestlers else 0
        stable.dominance = int(max(0, min(100, title_share * 0.6 + avg_popularity * 0.4)))

    # --- Auto-generate storylines from tension ---
    if stable.cohesion < 40:
        await _check_power_struggle(db, stable, members, game_date)
    if stable.cohesion < 20:
        await _check_betrayal_seed(db, stable, members, game_date)

    await db.commit() if commit else await db.flush()


async def process_match_result_for_stables(
    db: AsyncSession,
    winner_id: str,
    loser_id: str,
    world_id: str,
    game_date: str = None,
    *,
    commit: bool = True,
):
    """Called after a match to update stable dynamics based on results.

    When a stable member wins, the whole faction benefits.
    When they lose — especially the leader — cracks form.
    """
    participant_ids = sorted({wid for wid in (winner_id, loser_id) if wid})
    if not participant_ids:
        await db.flush()
        return
    members = list((await db.scalars(select(StableMemberDB).where(StableMemberDB.wrestler_id.in_(participant_ids), StableMemberDB.is_active == True).order_by(StableMemberDB.id))).all())
    if not members:
        await db.flush()
        return
    memberships = {}
    for member in members:
        memberships.setdefault(member.wrestler_id, member)
    changed = False
    winner_member = memberships.get(winner_id)
    if winner_member:
        stable = (await db.scalars(select(StableDB).filter_by(id=winner_member.stable_id, is_active=True))).first()
        if stable:
            changed = True
            stable.heat = min(100, stable.heat + 2)
            stable.prestige = min(100, stable.prestige + 1)
            # All members get a small loyalty boost
            stablemates = list((await db.scalars(select(StableMemberDB).filter_by(stable_id=stable.id, is_active=True))).all())
            for m in stablemates:
                m.loyalty = min(100, m.loyalty + 1)

    # Check if loser is in a stable
    loser_member = memberships.get(loser_id)
    if loser_member:
        stable = (await db.scalars(select(StableDB).filter_by(id=loser_member.stable_id, is_active=True))).first()
        if stable:
            changed = True
            # Leader losing clean is devastating
            if loser_member.role == "leader":
                stablemates = list((await db.scalars(select(StableMemberDB).filter_by(stable_id=stable.id, is_active=True))).all())
                for m in stablemates:
                    if m.wrestler_id != loser_id:
                        m.loyalty = max(0, m.loyalty - random.randint(2, 5))
            else:
                loser_member.loyalty = max(0, loser_member.loyalty - 1)

    if changed and commit:
        await db.commit()
    else:
        await db.flush()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _require_world_wrestlers(db: AsyncSession, world_id: str, wrestler_ids) -> None:
    """Raise ValueError unless every wrestler exists in ``world_id``."""
    found = {
        wid for (wid,) in await db.execute(select(GameWrestlerDB.id).where(GameWrestlerDB.world_id == world_id, GameWrestlerDB.id.in_(wrestler_ids)))
    }
    missing = sorted(set(wrestler_ids) - found)
    if missing:
        raise ValueError(f"Wrestler not found in this world: {', '.join(missing)}")


async def _get_wrestler_names(db: AsyncSession, wrestler_ids: list) -> dict:
    """Fetch a {wrestler_id: name} mapping."""
    if not wrestler_ids:
        return {}
    wrestlers = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(wrestler_ids)))).all())
    return {w.id: w.name for w in wrestlers}


async def _auto_promote_leader(db: AsyncSession, stable: StableDB, game_date: str = None):
    """When the leader leaves, the highest-influence member takes over."""
    remaining = (await db.scalars(select(StableMemberDB).filter_by(stable_id=stable.id, is_active=True).order_by(StableMemberDB.influence.desc()))).first()
    if remaining:
        remaining.role = "leader"
        wrestler = await db.get(GameWrestlerDB, remaining.wrestler_id)
        w_name = wrestler.name if wrestler else "Unknown"
        db.add(GameNarrativeLogDB(
            world_id=stable.world_id,
            game_date=game_date or "",
            tick=0,
            event_type="stable_new_leader",
            description=f"{w_name} has taken over as leader of {stable.name}!",
            importance=7,
        ))


async def _check_power_struggle(db: AsyncSession, stable: StableDB, members: list, game_date: str = None):
    """When cohesion is low, check if a power struggle storyline should fire."""
    # Don't create if one already exists for this stable
    existing = (await db.scalars(select(StorylineDB).where(StorylineDB.world_id == stable.world_id, StorylineDB.federation_id == stable.federation_id, StorylineDB.storyline_type == "power_struggle", StorylineDB.status.in_(["brewing", "active"]), StorylineDB.name.contains(stable.name)))).first()
    if existing:
        return

    leader = next((m for m in members if m.role == "leader"), None)
    challenger = max(
        (m for m in members if m.role != "leader" and m.influence > 50),
        key=lambda m: m.influence,
        default=None,
    )
    if not leader or not challenger:
        return

    names = await _get_wrestler_names(db, [leader.wrestler_id, challenger.wrestler_id])
    leader_name = names.get(leader.wrestler_id, "the leader")
    challenger_name = names.get(challenger.wrestler_id, "a challenger")

    storyline = StorylineDB(
        world_id=stable.world_id,
        federation_id=stable.federation_id,
        name=f"Power Struggle in {stable.name}",
        storyline_type="power_struggle",
        status="brewing",
        description=f"Tensions inside {stable.name} — {challenger_name} is challenging {leader_name} for control.",
        heat=45,
        kayfabe_level=90,
        start_date=game_date,
    )
    db.add(storyline)
    await db.flush()

    for wid, role in [(leader.wrestler_id, "protagonist"), (challenger.wrestler_id, "antagonist")]:
        db.add(StorylineParticipantDB(
            storyline_id=storyline.id,
            wrestler_id=wid,
            role=role,
        ))

    db.add(GameNarrativeLogDB(
        world_id=stable.world_id,
        game_date=game_date or "",
        tick=0,
        event_type="power_struggle",
        description=f"Cracks are showing in {stable.name}! {challenger_name} appears to be eyeing leadership.",
        importance=7,
    ))
    logger.info("Power struggle storyline created in '%s'", stable.name)


async def _check_betrayal_seed(db: AsyncSession, stable: StableDB, members: list, game_date: str = None):
    """When cohesion is critically low and a popular member's loyalty
    has bottomed out, auto-generate a betrayal storyline."""
    traitor = max(
        (m for m in members if m.loyalty <= 15),
        key=lambda m: m.influence,
        default=None,
    )
    if not traitor:
        return

    # Don't create duplicate betrayal storylines
    existing = (await db.scalars(select(StorylineDB).where(StorylineDB.world_id == stable.world_id, StorylineDB.storyline_type == "betrayal", StorylineDB.status.in_(["brewing", "active"]), StorylineDB.name.contains(stable.name)))).first()
    if existing:
        return

    leader = next((m for m in members if m.role == "leader"), None)
    if not leader or leader.wrestler_id == traitor.wrestler_id:
        return

    names = await _get_wrestler_names(db, [traitor.wrestler_id, leader.wrestler_id])
    traitor_name = names.get(traitor.wrestler_id, "a member")
    leader_name = names.get(leader.wrestler_id, "the leader")

    storyline = StorylineDB(
        world_id=stable.world_id,
        federation_id=stable.federation_id,
        name=f"Betrayal: {traitor_name} vs {stable.name}",
        storyline_type="betrayal",
        status="brewing",
        description=f"{traitor_name} has had enough of {leader_name}'s {stable.name}. A betrayal is imminent.",
        heat=60,
        kayfabe_level=95,
        start_date=game_date,
    )
    db.add(storyline)
    await db.flush()

    db.add(StorylineParticipantDB(
        storyline_id=storyline.id,
        wrestler_id=traitor.wrestler_id,
        role="protagonist",
    ))
    db.add(StorylineParticipantDB(
        storyline_id=storyline.id,
        wrestler_id=leader.wrestler_id,
        role="antagonist",
    ))

    db.add(GameNarrativeLogDB(
        world_id=stable.world_id,
        game_date=game_date or "",
        tick=0,
        event_type="betrayal_brewing",
        description=f"Sources say {traitor_name} is planning to leave {stable.name} — and it won't be friendly.",
        importance=8,
    ))
    logger.info("Betrayal storyline seeded: %s leaving '%s'", traitor_name, stable.name)
