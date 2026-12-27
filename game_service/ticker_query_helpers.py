"""
Reusable query helpers for world_ticker and related tick modules.

These eliminate repeated filter patterns that appear throughout the
ticker pipeline (active wrestlers, NPC federations, etc.).
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from game_service import lookups
from models.game_models import (
    GameWrestlerDB, GameFederationDB, ContractDB, GimmickHistoryDB, MatchParticipantDB,
)


def get_wrestler_federation(db: Session, wrestler_id: str):
    """Return the federation a wrestler currently holds an active contract with."""
    contract = db.query(ContractDB).filter(
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()
    if not contract:
        return None
    return lookups.by_id(db, GameFederationDB, contract.federation_id)


def get_active_wrestlers(db: Session, world_id: str):
    """Return all active wrestlers in the given world."""
    return lookups.rows(db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.is_active,
    ))


def get_npc_federations(db: Session, world_id: str):
    """Return all active NPC-controlled federations in the given world."""
    return db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world_id,
        GameFederationDB.is_npc,
        GameFederationDB.is_active,
    ).all()


def get_active_gimmick(db: Session, wrestler_id: str):
    """Return a wrestler's current active gimmick, if any."""
    return db.query(GimmickHistoryDB).filter(
        GimmickHistoryDB.wrestler_id == wrestler_id,
        GimmickHistoryDB.is_active == True,
    ).first()


def get_active_federations(db: Session, world_id: str):
    """Return all active federations (player + NPC) in the given world."""
    return db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world_id,
        GameFederationDB.is_active,
    ).all()


def get_wrestler_names(db: Session, wrestler_ids: Iterable[Optional[str]]) -> Dict[str, str]:
    """Batch-fetch wrestler names by ID using a two-column projection."""
    ids = {wrestler_id for wrestler_id in wrestler_ids if wrestler_id}
    if not ids:
        return {}
    return dict(
        db.query(GameWrestlerDB.id, GameWrestlerDB.name)
        .filter(GameWrestlerDB.id.in_(ids))
        .all()
    )


def get_match_competitors(db: Session, match_id: str) -> List[MatchParticipantDB]:
    """Return competitor MatchParticipantDB rows for a match, ordered by participant ID."""
    return (
        db.query(MatchParticipantDB)
        .filter(
            MatchParticipantDB.match_id == match_id,
            MatchParticipantDB.role == "competitor",
        )
        .order_by(MatchParticipantDB.id)
        .all()
    )


def get_match_competitor_wrestlers(db: Session, match_id: str) -> List[GameWrestlerDB]:
    """Return competitor GameWrestlerDB rows for a match, ordered by participant ID."""
    return (
        db.query(GameWrestlerDB)
        .join(MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id)
        .filter(
            MatchParticipantDB.match_id == match_id,
            MatchParticipantDB.role == "competitor",
        )
        .order_by(MatchParticipantDB.id)
        .all()
    )


def _apply_roster_filters(
    query,
    federation_id: str,
    *,
    world_id: Optional[str] = None,
    active_only: bool = False,
    exclude_inactive: bool = False,
    exclude_loans: bool = False,
    npc_only: bool = False,
    exclude_injured: bool = False,
):
    query = query.filter(
        ContractDB.federation_id == federation_id,
        ContractDB.status == "active",
    )
    if world_id is not None:
        query = query.filter(ContractDB.world_id == world_id)
    if exclude_loans:
        query = query.filter(ContractDB.loan_deal_id.is_(None))
    if active_only:
        query = query.filter(GameWrestlerDB.is_active.is_(True))
    if exclude_inactive:
        query = query.filter(GameWrestlerDB.is_active.isnot(False))
    if npc_only:
        query = query.filter(GameWrestlerDB.is_npc.isnot(False))
    if exclude_injured:
        query = query.filter(GameWrestlerDB.is_injured.isnot(True))
    return query


def get_federation_roster(
    db: Session,
    federation_id: str,
    *,
    world_id: Optional[str] = None,
    active_only: bool = False,
    exclude_inactive: bool = False,
    exclude_loans: bool = False,
    npc_only: bool = False,
    exclude_injured: bool = False,
    distinct: bool = False,
    order_by: Optional[Sequence[Any]] = None,
) -> List[GameWrestlerDB]:
    """Return GameWrestlerDB rows on a federation's active roster."""
    query = db.query(GameWrestlerDB).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    )
    query = _apply_roster_filters(
        query,
        federation_id,
        world_id=world_id,
        active_only=active_only,
        exclude_inactive=exclude_inactive,
        exclude_loans=exclude_loans,
        npc_only=npc_only,
        exclude_injured=exclude_injured,
    )
    if order_by:
        query = query.order_by(*order_by)
    rows = query.all()
    if not distinct:
        return rows
    seen = set()
    out: List[GameWrestlerDB] = []
    for wrestler in rows:
        if wrestler.id not in seen:
            seen.add(wrestler.id)
            out.append(wrestler)
    return out


def get_federation_roster_ids(
    db: Session,
    federation_id: str,
    *,
    world_id: Optional[str] = None,
    active_only: bool = False,
    exclude_inactive: bool = False,
    exclude_loans: bool = False,
    npc_only: bool = False,
    exclude_injured: bool = False,
    distinct: bool = False,
    order_by: Optional[Sequence[Any]] = None,
) -> List[str]:
    """Return wrestler IDs on a federation's active roster."""
    needs_wrestler_join = (
        active_only or exclude_inactive or npc_only or exclude_injured or bool(order_by)
    )
    query = db.query(ContractDB.wrestler_id)
    if needs_wrestler_join:
        query = query.join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
    query = _apply_roster_filters(
        query,
        federation_id,
        world_id=world_id,
        active_only=active_only,
        exclude_inactive=exclude_inactive,
        exclude_loans=exclude_loans,
        npc_only=npc_only,
        exclude_injured=exclude_injured,
    )
    if order_by:
        query = query.order_by(*order_by)
    ids = [row[0] for row in query.all()]
    if not distinct:
        return ids
    return list(dict.fromkeys(ids))


def get_federation_roster_contracts(
    db: Session,
    federation_id: str,
    *,
    world_id: Optional[str] = None,
    active_only: bool = False,
    exclude_inactive: bool = False,
    exclude_loans: bool = False,
    npc_only: bool = False,
    exclude_injured: bool = False,
    distinct: bool = False,
    order_by: Optional[Sequence[Any]] = None,
) -> List[Tuple[ContractDB, GameWrestlerDB]]:
    """Return (ContractDB, GameWrestlerDB) pairs on a federation's active roster.

    When ``distinct=True``, keeps only the first contract seen per wrestler ID.
    """
    query = db.query(ContractDB, GameWrestlerDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id,
    )
    query = _apply_roster_filters(
        query,
        federation_id,
        world_id=world_id,
        active_only=active_only,
        exclude_inactive=exclude_inactive,
        exclude_loans=exclude_loans,
        npc_only=npc_only,
        exclude_injured=exclude_injured,
    )
    if order_by:
        query = query.order_by(*order_by)
    rows = query.all()
    if not distinct:
        return rows
    seen = set()
    out: List[Tuple[ContractDB, GameWrestlerDB]] = []
    for contract, wrestler in rows:
        if wrestler.id not in seen:
            seen.add(wrestler.id)
            out.append((contract, wrestler))
    return out
