"""World hosts and invites.

A world's host is the user who runs it. Anyone else needs an invite code
from the host to join. Codes expire, can be used a set number of times, and
the host can revoke them.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone


from models.core_models import PlayerDB, WorldDB, WorldInviteDB, WorldSpectatorDB
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_EXPIRY_DAYS = 7
MAX_EXPIRY_DAYS = 30
MAX_USES = 100
PLAY, WATCH = "player", "watch"


class InviteError(PermissionError):
    """Joining was refused: no invite, or one that can't be used."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_host(world: WorldDB, user_id: str) -> bool:
    return world.host_user_id is not None and world.host_user_id == user_id


async def create_invite(
    db: AsyncSession, world: WorldDB, user_id: str,
    expires_in_days: int = DEFAULT_EXPIRY_DAYS, max_uses: int = 1, role: str = PLAY,
) -> WorldInviteDB:
    if role not in (PLAY, WATCH):
        raise ValueError("role must be player or watch")
    if not 1 <= expires_in_days <= MAX_EXPIRY_DAYS:
        raise ValueError(f"expires_in_days must be 1-{MAX_EXPIRY_DAYS}")
    if not 1 <= max_uses <= MAX_USES:
        raise ValueError(f"max_uses must be 1-{MAX_USES}")
    invite = WorldInviteDB(
        world_id=world.id,
        code=secrets.token_urlsafe(9),
        created_by_user_id=user_id,
        expires_at=_now() + timedelta(days=expires_in_days),
        max_uses=max_uses,
        role=role,
    )
    db.add(invite)
    await db.flush()
    return invite


async def list_invites(db: AsyncSession, world_id: str) -> list[WorldInviteDB]:
    return list((await db.scalars(select(WorldInviteDB).where(WorldInviteDB.world_id == world_id).order_by(WorldInviteDB.created_at.desc(), WorldInviteDB.id))).all())


async def revoke_invite(db: AsyncSession, world_id: str, invite_id: str) -> WorldInviteDB:
    invite = (await db.scalars(select(WorldInviteDB).filter_by(id=invite_id, world_id=world_id))).first()
    if invite is None:
        raise ValueError("Invite not found")
    if invite.revoked_at is None:
        invite.revoked_at = _now()
    return invite


def invite_state(invite: WorldInviteDB) -> str:
    if invite.revoked_at is not None:
        return "revoked"
    if invite.uses >= invite.max_uses:
        return "used"
    if invite.expires_at <= _now():
        return "expired"
    return "open"


async def find_by_code(db: AsyncSession, code: str) -> WorldInviteDB | None:
    """The invite with this code, in any world. Codes are unique across worlds."""
    code = (code or "").strip()
    if not code:
        return None
    return (await db.scalars(select(WorldInviteDB).filter_by(code=code))).first()


async def standing(db: AsyncSession, world: WorldDB, user_id: str) -> str | None:
    """Where this user already stands in a world: host, player, watching, or not in it."""
    if is_host(world, user_id):
        return "host"
    if (await db.execute(select(PlayerDB.id).filter_by(world_id=world.id, user_id=user_id))).first():
        return "player"
    if await is_watching(db, world.id, user_id):
        return "watching"
    return None


async def _redeem(db: AsyncSession, world: WorldDB, code: str | None, role: str = PLAY) -> None:
    if not code:
        raise InviteError("This world is invite-only. Ask its host for an invite code.")
    invite = (await db.scalars(select(WorldInviteDB).filter_by(code=code.strip(), world_id=world.id))).first()
    if invite is None:
        raise InviteError("That invite code isn't for this world.")
    if (invite.role or PLAY) != role:
        raise InviteError(
            "That invite is for watching this world, not playing in it." if role == PLAY
            else "That invite is for playing in this world. Ask its host for a watch invite."
        )
    state = invite_state(invite)
    if state != "open":
        raise InviteError({
            "revoked": "That invite was cancelled by the host.",
            "used": "That invite has already been used.",
            "expired": "That invite has expired.",
        }[state])
    # Count the use in one statement, so two people can't share the last use.
    claimed = (await db.execute(update(WorldInviteDB).where(WorldInviteDB.id == invite.id, WorldInviteDB.uses < WorldInviteDB.max_uses, WorldInviteDB.revoked_at.is_(None)).values({WorldInviteDB.uses: WorldInviteDB.uses + 1}).execution_options(synchronize_session=False))).rowcount
    if claimed != 1:
        raise InviteError("That invite has already been used.")


async def check_join(db: AsyncSession, world: WorldDB, user_id: str, invite_code: str | None) -> None:
    """Let the host in, or anyone with a good invite; count the invite's use.

    A world nobody has joined yet has no host: the first person in becomes it.
    """
    if world.host_user_id is None:
        has_players = (await db.execute(select(PlayerDB.id).where(PlayerDB.world_id == world.id))).first()
        if not has_players:
            world.host_user_id = user_id
            return
    if is_host(world, user_id):
        return
    await _redeem(db, world, invite_code)


async def watch(db: AsyncSession, world: WorldDB, user_id: str, invite_code: str | None) -> WorldSpectatorDB:
    """Start watching a world with a watch invite. The host and its players are already in it."""
    if is_host(world, user_id) or (await db.execute(select(PlayerDB.id).filter_by(world_id=world.id, user_id=user_id))).first():
        raise ValueError("You're already in this world.")
    if (await db.execute(select(WorldSpectatorDB.id).filter_by(world_id=world.id, user_id=user_id))).first():
        raise ValueError("You're already watching this world.")
    await _redeem(db, world, invite_code, WATCH)
    spectator = WorldSpectatorDB(world_id=world.id, user_id=user_id)
    db.add(spectator)
    await db.flush()
    return spectator


async def spectators(db: AsyncSession, world_id: str) -> list[WorldSpectatorDB]:
    return list((await db.scalars(select(WorldSpectatorDB).filter_by(world_id=world_id).order_by(WorldSpectatorDB.created_at, WorldSpectatorDB.id))).all())


async def is_watching(db: AsyncSession, world_id: str, user_id: str) -> bool:
    return (await db.execute(select(WorldSpectatorDB.id).filter_by(world_id=world_id, user_id=user_id))).first() is not None


async def stop_watching(db: AsyncSession, world_id: str, user_id: str) -> bool:
    """Remove a watcher. True if they were watching."""
    return (await db.execute(delete(WorldSpectatorDB).filter_by(world_id=world_id, user_id=user_id).execution_options(synchronize_session=False))).rowcount == 1
