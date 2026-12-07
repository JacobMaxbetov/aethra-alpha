"""Web Push subscribe / unsubscribe / VAPID public key."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.services import push_service

router = APIRouter(prefix="/push", tags=["push"])


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscribeBody(BaseModel):
    endpoint: str = Field(..., min_length=8)
    keys: PushKeys


@router.get("/vapid-public-key")
async def vapid_public_key():
    if not push_service.push_enabled():
        raise HTTPException(503, "Web Push not configured (set VAPID_* in .env)")
    return {"publicKey": settings.VAPID_PUBLIC_KEY}


@router.post("/subscribe")
async def subscribe(
    body: PushSubscribeBody,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not push_service.push_enabled():
        raise HTTPException(503, "Web Push not configured")
    ua = request.headers.get("user-agent")
    await push_service.save_subscription(
        db,
        current_user.id,
        body.endpoint,
        body.keys.p256dh,
        body.keys.auth,
        ua,
    )
    return {"status": "subscribed"}


@router.delete("/subscribe")
async def unsubscribe(
    body: PushSubscribeBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    removed = await push_service.remove_subscription(db, current_user.id, body.endpoint)
    return {"status": "unsubscribed" if removed else "not_found"}
