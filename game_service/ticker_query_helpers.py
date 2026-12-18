"""
Reusable query helpers for world_ticker and related tick modules.

These eliminate repeated filter patterns that appear throughout the
ticker pipeline (active wrestlers, NPC federations, etc.).
"""


from models.game_models import (
    GameWrestlerDB, GameFederationDB, ContractDB, GimmickHistoryDB,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def get_wrestler_federation(db: AsyncSession, wrestler_id: str):
    """Return the federation a wrestler currently holds an active contract with."""
    contract = (await db.scalars(select(ContractDB).where(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active"))).first()
    if not contract:
        return None
    return await db.get(GameFederationDB, contract.federation_id)


async def get_active_wrestlers(db: AsyncSession, world_id: str):
    """Return all active wrestlers in the given world."""
    return list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id, GameWrestlerDB.is_active))).all())


async def get_npc_federations(db: AsyncSession, world_id: str):
    """Return all active NPC-controlled federations in the given world."""
    return list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world_id, GameFederationDB.is_npc, GameFederationDB.is_active))).all())


async def get_active_gimmick(db: AsyncSession, wrestler_id: str):
    """Return a wrestler's current active gimmick, if any."""
    return (await db.scalars(select(GimmickHistoryDB).where(GimmickHistoryDB.wrestler_id == wrestler_id, GimmickHistoryDB.is_active == True))).first()


async def get_active_federations(db: AsyncSession, world_id: str):
    """Return all active federations (player + NPC) in the given world."""
    return list((await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world_id, GameFederationDB.is_active))).all())
