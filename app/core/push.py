"""Web Push Notification Manager.
Sends native Web Push notifications via VAPID to Service Workers
so notifications ring/vibrate even when the app is closed or screen is off.
"""

import asyncio
import json
from typing import Any, Optional
from pywebpush import webpush, WebPushException
from beanie import PydanticObjectId

from app.core.config import env
from app.core.logger import logger
from app.models.enums import UserRole
from app.models.user import User


def _send_sync(sub: dict, payload_str: str) -> bool:
    try:
        vapid_claims = {
            "sub": env.VAPID_ADMIN_EMAIL or "mailto:admin@sabji.com",
        }
        resp = webpush(
            subscription_info=sub,
            data=payload_str,
            vapid_private_key=env.VAPID_PRIVATE_KEY,
            vapid_claims=vapid_claims,
            ttl=86400,  # 24 hours
        )
        logger.info("✅ WebPush delivered to FCM: status=%s endpoint=%s...", resp.status_code, sub.get("endpoint", "")[:45])
        return True
    except WebPushException as ex:
        logger.warning("❌ WebPush failed: %s", ex)
        # 404/410: subscription expired or app uninstalled.
        # 403: subscription was created with a different VAPID key (stale after key rotation).
        # 400: malformed subscription. All of these can never succeed, so prune them.
        if ex.response and ex.response.status_code in (400, 403, 404, 410):
            return False
        return True
    except Exception as e:
        logger.warning("❌ Push send exception: %s", e)
        return True


async def send_to_subscription(sub: dict, payload: dict) -> bool:
    """Send push in background thread without blocking async loop."""
    payload_str = json.dumps(payload)
    return await asyncio.to_thread(_send_sync, sub, payload_str)


async def notify_users(
    user_ids: list[Any],
    title: str,
    body: str,
    data: Optional[dict] = None,
) -> None:
    """Send Web Push notification to a list of users."""
    if not env.VAPID_PRIVATE_KEY:
        return

    payload = {
        "title": title,
        "body": body,
        "tag": data.get("tag", f"sc-{DateNow()}") if data else f"sc-{DateNow()}",
        "url": data.get("url", "/orders") if data else "/orders",
        **(data or {}),
    }

    oids = []
    for uid in user_ids:
        if uid:
            try:
                oids.append(PydanticObjectId(str(uid)))
            except Exception:
                pass

    if not oids:
        return

    users = await User.find({"_id": {"$in": oids}, "is_active": True}).to_list()

    for user in users:
        subs = list(user.push_subscriptions or [])
        if not subs:
            continue

        valid_subs = []
        for sub in subs:
            success = await send_to_subscription(sub, payload)
            if success:
                valid_subs.append(sub)

        # Prune expired subscriptions if any failed with 410/404
        if len(valid_subs) != len(subs):
            await user.set({"push_subscriptions": valid_subs})


async def notify_family_roles(
    family_id: Any,
    roles: list[UserRole],
    title: str,
    body: str,
    data: Optional[dict] = None,
    exclude_user_id: Optional[Any] = None,
) -> None:
    """Find all users belonging to the family (or Admins globally) matching the roles, and send push."""
    fam_oid = None
    if family_id and str(family_id) != "__global__":
        try:
            fam_oid = PydanticObjectId(str(family_id))
        except Exception:
            fam_oid = None

    conditions = []
    # Any Admin matches
    if UserRole.ADMIN in roles:
        conditions.append({"role": UserRole.ADMIN})

    # Non-admin roles (e.g. Sethji or Hukum)
    non_admin_roles = [r for r in roles if r != UserRole.ADMIN]
    if non_admin_roles:
        target_fids = [fam_oid, str(family_id)] if fam_oid else [str(family_id)]
        conditions.append({
            "role": {"$in": non_admin_roles},
            "$or": [
                {"family_ids": {"$in": target_fids}},
                {"family_ids": {"$size": 0}},
                {"family_ids": []},
                {"family_ids": None},
            ],
        })

    if not conditions:
        return

    try:
        users = await User.find({"$or": conditions, "is_active": True}).to_list()
        target_ids = []
        for u in users:
            if exclude_user_id and str(u.id) == str(exclude_user_id):
                continue
            target_ids.append(u.id)

        logger.info("📢 notify_family_roles: family=%s target_users=%d (%s)", family_id, len(target_ids), [str(t) for t in target_ids])
        if target_ids:
            await notify_users(target_ids, title, body, data)
    except Exception:
        logger.exception("notify_family_roles failed for family=%s", family_id)



def DateNow() -> int:
    import time
    return int(time.time() * 1000)
