"""Notification routes for Web Push subscriptions."""

from typing import Any
from fastapi import APIRouter
from pydantic import BaseModel

from app.core.auth.dependencies import CurrentUser
from app.core.config import env

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class PushSubscriptionSchema(BaseModel):
    endpoint: str
    keys: dict[str, Any]
    expirationTime: Any = None


@router.get("/vapid-public-key")
async def get_vapid_public_key():
    """Return public VAPID key for frontend Service Worker push registration."""
    return {"publicKey": env.VAPID_PUBLIC_KEY}


@router.post("/subscribe")
async def subscribe_push(body: PushSubscriptionSchema, user: CurrentUser):
    """Register or update a Web Push subscription for the authenticated user."""
    subs = list(user.push_subscriptions or [])
    sub_dict = body.model_dump()

    # Avoid duplicate subscriptions for the same endpoint
    exists = False
    for s in subs:
        if s.get("endpoint") == body.endpoint:
            s["keys"] = body.keys
            exists = True
            break

    if not exists:
        subs.append(sub_dict)

    await user.set({"push_subscriptions": subs})
    return {"status": "subscribed", "total": len(subs)}


@router.post("/unsubscribe")
async def unsubscribe_push(body: PushSubscriptionSchema, user: CurrentUser):
    """Remove a Web Push subscription."""
    subs = [s for s in (user.push_subscriptions or []) if s.get("endpoint") != body.endpoint]
    await user.set({"push_subscriptions": subs})
    return {"status": "unsubscribed", "total": len(subs)}
