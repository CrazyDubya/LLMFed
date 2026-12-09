"""World hosts and invites.

A world's host is the user who runs it. Anyone else needs an invite code
from the host to join. Codes expire, can be used a set number of times, and
the host can revoke them.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from models.core_models import PlayerDB, WorldDB, WorldInviteDB

DEFAULT_EXPIRY_DAYS = 7
MAX_EXPIRY_DAYS = 30
MAX_USES = 100


class InviteError(PermissionError):
    """Joining was refused: no invite, or one that can't be used."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_host(world: WorldDB, user_id: str) -> bool:
    return world.host_user_id is not None and world.host_user_id == user_id


def create_invite(
    db: Session, world: WorldDB, user_id: str,
    expires_in_days: int = DEFAULT_EXPIRY_DAYS, max_uses: int = 1,
) -> WorldInviteDB:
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
    )
    db.add(invite)
    db.flush()
    return invite


def list_invites(db: Session, world_id: str) -> list[WorldInviteDB]:
    return db.query(WorldInviteDB).filter(WorldInviteDB.world_id == world_id).order_by(
        WorldInviteDB.created_at.desc(), WorldInviteDB.id,
    ).all()


def revoke_invite(db: Session, world_id: str, invite_id: str) -> WorldInviteDB:
    invite = db.query(WorldInviteDB).filter_by(id=invite_id, world_id=world_id).first()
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


def _redeem(db: Session, world: WorldDB, code: str | None) -> None:
    if not code:
        raise InviteError("This world is invite-only. Ask its host for an invite code.")
    invite = db.query(WorldInviteDB).filter_by(code=code.strip(), world_id=world.id).first()
    if invite is None:
        raise InviteError("That invite code isn't for this world.")
    state = invite_state(invite)
    if state != "open":
        raise InviteError({
            "revoked": "That invite was cancelled by the host.",
            "used": "That invite has already been used.",
            "expired": "That invite has expired.",
        }[state])
    # Count the use in one statement, so two people can't share the last use.
    claimed = db.query(WorldInviteDB).filter(
        WorldInviteDB.id == invite.id,
        WorldInviteDB.uses < WorldInviteDB.max_uses,
        WorldInviteDB.revoked_at.is_(None),
    ).update({WorldInviteDB.uses: WorldInviteDB.uses + 1}, synchronize_session=False)
    if claimed != 1:
        raise InviteError("That invite has already been used.")


def check_join(db: Session, world: WorldDB, user_id: str, invite_code: str | None) -> None:
    """Let the host in, or anyone with a good invite; count the invite's use.

    A world nobody has joined yet has no host: the first person in becomes it.
    """
    if world.host_user_id is None:
        has_players = db.query(PlayerDB.id).filter(PlayerDB.world_id == world.id).first()
        if not has_players:
            world.host_user_id = user_id
            return
    if is_host(world, user_id):
        return
    _redeem(db, world, invite_code)
