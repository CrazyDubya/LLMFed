"""The social feed: what wrestlers in a world are posting."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from models.game_models import ContractDB, GameWrestlerDB, PlayerDB, SocialMediaPostDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-social"])

POST_TYPES = ("kayfabe", "shoot", "worked_shoot", "personal")


def _serialize(post: SocialMediaPostDB, names: Dict[str, str], own: bool, numbers: bool) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": post.id,
        "wrestler_id": post.wrestler_id,
        "wrestler_name": names.get(post.wrestler_id, "Unknown"),
        "target_wrestler_id": post.target_wrestler_id,
        "target_wrestler_name": names.get(post.target_wrestler_id) if post.target_wrestler_id else None,
        "game_date": post.game_date,
        "platform": post.platform,
        "post_type": post.post_type,
        "content": post.content,
        "is_viral": bool(post.is_viral),
        "fan_reaction": post.fan_reaction,
        "is_own": own,
        "engagement": None,
    }
    if numbers:
        data["engagement"] = {
            "engagement_score": post.engagement_score,
            "controversy_level": post.controversy_level,
            "popularity_impact": post.popularity_impact,
        }
    return data


@router.get("/worlds/{world_id}/social")
def api_social_feed(
    world_id: str,
    federation_id: Optional[str] = None,
    wrestler_id: Optional[str] = None,
    post_type: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Posts in a world, newest first. Engagement numbers only on the caller's own wrestler's posts."""
    require_world_read_access(db, current_user, world_id, allow_spectator=True)
    if db.get(WorldDB, world_id) is None:
        raise HTTPException(status_code=404, detail="World not found")
    if post_type and post_type not in POST_TYPES:
        raise HTTPException(status_code=422, detail=f"post_type must be one of: {', '.join(POST_TYPES)}")

    query = db.query(SocialMediaPostDB).filter(SocialMediaPostDB.world_id == world_id)
    if wrestler_id:
        query = query.filter(SocialMediaPostDB.wrestler_id == wrestler_id)
    if post_type:
        query = query.filter(SocialMediaPostDB.post_type == post_type)
    if federation_id:
        roster = db.query(ContractDB.wrestler_id).filter(
            ContractDB.world_id == world_id,
            ContractDB.federation_id == federation_id,
            ContractDB.status == "active",
        )
        query = query.filter(SocialMediaPostDB.wrestler_id.in_(roster.scalar_subquery()))

    total = query.count()
    posts: List[SocialMediaPostDB] = query.order_by(
        SocialMediaPostDB.game_date.desc(), SocialMediaPostDB.created_at.desc(), SocialMediaPostDB.id,
    ).offset((page - 1) * page_size).limit(page_size).all()

    ids = {p.wrestler_id for p in posts} | {p.target_wrestler_id for p in posts if p.target_wrestler_id}
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids)).all()) \
        if ids else {}
    user_id = getattr(current_user, "user_id", None)
    own_ids = {
        row[0] for row in db.query(PlayerDB.wrestler_id).filter(
            PlayerDB.user_id == user_id,
            PlayerDB.world_id == world_id,
            PlayerDB.wrestler_id.isnot(None),
        )
    } if user_id else set()
    admin = getattr(current_user, "role", None) == "admin"

    return {
        "world_id": world_id,
        "page": page,
        "page_size": page_size,
        "total": total,
        "posts": [_serialize(p, names, p.wrestler_id in own_ids, admin or p.wrestler_id in own_ids)
                  for p in posts],
    }
