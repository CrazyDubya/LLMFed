"""Alerts: the bell inbox, alert settings and browser push sign-up."""

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway import websocket_hub
from api_gateway.security import TokenData, get_current_user
from game_service import notification_service

router = APIRouter(prefix="/game", tags=["game-notifications"])


class NotificationItem(BaseModel):
    id: str
    kind: str
    title: str
    body: str
    link: Optional[str] = None
    world_id: Optional[str] = None
    created_at: Optional[str] = None
    read: bool


class InboxResponse(BaseModel):
    unread: int
    items: List[NotificationItem]


class MarkReadRequest(BaseModel):
    ids: Optional[List[str]] = Field(default=None, description="Leave out to mark everything read")


class MarkReadResponse(BaseModel):
    marked: int


class PushKeyResponse(BaseModel):
    enabled: bool
    public_key: Optional[str] = None
    subscriptions: int = 0


class PushSubscriptionRequest(BaseModel):
    endpoint: str = Field(..., max_length=2000)
    p256dh: str = Field(..., max_length=200)
    auth: str = Field(..., max_length=100)


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(..., max_length=2000)


class PrefsResponse(BaseModel):
    kinds: Dict[str, bool]
    descriptions: Dict[str, str]


class PrefsRequest(BaseModel):
    kinds: Dict[str, bool]


@router.get("/notifications", response_model=InboxResponse)
def get_notifications(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> InboxResponse:
    return InboxResponse(**notification_service.inbox(db, current_user.user_id))


def _mark_read_sync(db: Session, user_id: str, ids: Optional[List[str]]) -> int:
    marked = notification_service.mark_read(db, user_id, ids)
    db.commit()
    return marked


@router.post("/notifications/read", response_model=MarkReadResponse)
async def read_notifications(
    request: MarkReadRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> MarkReadResponse:
    marked = await run_in_threadpool(_mark_read_sync, db, current_user.user_id, request.ids)
    if marked > 0:
        await websocket_hub.publish_user_event(
            current_user.user_id, "notifications_read", {"ids": request.ids, "marked": marked},
        )
    return MarkReadResponse(marked=marked)


@router.get("/notifications/push-key", response_model=PushKeyResponse)
def push_key(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> PushKeyResponse:
    if not notification_service.push_ready():
        return PushKeyResponse(enabled=False)
    return PushKeyResponse(
        enabled=True,
        public_key=notification_service.vapid_public_key(),
        subscriptions=notification_service.subscription_count(db, current_user.user_id),
    )


@router.post("/notifications/push-subscriptions", response_model=PushKeyResponse)
def add_push_subscription(
    request: PushSubscriptionRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> PushKeyResponse:
    if not notification_service.push_ready():
        raise HTTPException(status_code=409, detail="Browser alerts aren't set up on this server")
    try:
        notification_service.subscribe(db, current_user.user_id, request.endpoint, request.p256dh, request.auth)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return PushKeyResponse(
        enabled=True,
        public_key=notification_service.vapid_public_key(),
        subscriptions=notification_service.subscription_count(db, current_user.user_id),
    )


@router.delete("/notifications/push-subscriptions", response_model=PushKeyResponse)
def remove_push_subscription(
    request: PushUnsubscribeRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> PushKeyResponse:
    notification_service.unsubscribe(db, current_user.user_id, request.endpoint)
    db.commit()
    ready = notification_service.push_ready()
    return PushKeyResponse(
        enabled=ready,
        public_key=notification_service.vapid_public_key() if ready else None,
        subscriptions=notification_service.subscription_count(db, current_user.user_id),
    )


@router.get("/notifications/prefs", response_model=PrefsResponse)
def get_prefs(
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> PrefsResponse:
    return PrefsResponse(kinds=notification_service.prefs(db, current_user.user_id),
                         descriptions=dict(notification_service.KINDS))


@router.put("/notifications/prefs", response_model=PrefsResponse)
def put_prefs(
    request: PrefsRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> PrefsResponse:
    try:
        kinds = notification_service.set_prefs(db, current_user.user_id, request.kinds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return PrefsResponse(kinds=kinds, descriptions=dict(notification_service.KINDS))
