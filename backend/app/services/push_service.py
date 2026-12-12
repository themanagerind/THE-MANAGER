"""
Web Push gateway — delivers a push to every subscribed device of a user
(push_subscriptions table). Same pattern as sms_service.py: when VAPID
keys aren't configured, falls back to logging instead of crashing, so
local/dev/test works with no provider account; the blocking pywebpush
call is kept off the event loop with asyncio.to_thread, same as
sms_service.py does for the (also blocking) Twilio SDK.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from pywebpush import WebPushException, webpush
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.notifications import PushSubscription

logger = logging.getLogger("app.push")

# Security fix (audit finding): a client-supplied subscription.endpoint
# was stored and later trusted as-is — send_push_to_user makes an
# outbound HTTP request to whatever URL is on the row. With no check,
# a malicious user could register an internal/private URL as their own
# "subscription endpoint" and have the server SSRF itself the next time
# anyone pushes to that user (e.g. a Guard marking their visitor's
# entry). Restricted to the handful of real browser push vendors.
_ALLOWED_PUSH_ENDPOINT_HOSTS = {
    "fcm.googleapis.com",  # Chrome, Edge (Chromium), Opera, Samsung Internet
    "updates.push.services.mozilla.com",  # Firefox
    "web.push.apple.com",  # Safari / WebKit
}
_ALLOWED_PUSH_ENDPOINT_SUFFIXES = (
    ".notify.windows.com",  # legacy Edge / WNS — vendor uses per-region subdomains
)


def is_allowed_push_endpoint(endpoint: object) -> bool:
    if not isinstance(endpoint, str) or not endpoint:
        return False
    parsed = urlparse(endpoint)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return host in _ALLOWED_PUSH_ENDPOINT_HOSTS or host.endswith(_ALLOWED_PUSH_ENDPOINT_SUFFIXES)


def _send_one(subscription_data: str, payload: dict, vapid_private_key: str, vapid_claims_sub: str) -> None:
    webpush(
        subscription_info=json.loads(subscription_data),
        data=json.dumps(payload),
        vapid_private_key=vapid_private_key,
        vapid_claims={"sub": vapid_claims_sub},
    )


async def send_push_to_user(db: AsyncSession, user_id: uuid.UUID, payload: dict) -> None:
    """Best-effort, fans out to every active subscription for this user
    (a Resident may have more than one device). A single subscription's
    failure never blocks the rest; an expired/unsubscribed one (410/404
    from the push service) is revoked here so later sends stop retrying
    it — caller is responsible for committing that change."""
    settings = get_settings()
    if not (settings.web_push_vapid_public_key and settings.web_push_vapid_private_key):
        logger.info("[MOCK PUSH] to user %s: %s", user_id, payload)
        return

    subscriptions = (
        await db.execute(
            select(PushSubscription).where(
                PushSubscription.user_id == user_id, PushSubscription.revoked_at.is_(None)
            )
        )
    ).scalars().all()
    if subscriptions:
        payload = await with_society_label(db, user_id, payload)

    for subscription in subscriptions:
        try:
            await asyncio.to_thread(
                _send_one,
                subscription.subscription_data,
                payload,
                settings.web_push_vapid_private_key,
                settings.web_push_vapid_claims_sub,
            )
        except WebPushException as exc:
            status_code = getattr(exc.response, "status_code", None)
            if status_code in (404, 410):
                subscription.revoked_at = datetime.now(timezone.utc)
            else:
                logger.warning("Push send failed for subscription %s: %s", subscription.id, exc)
        except Exception:
            logger.exception("Unexpected push send failure for subscription %s", subscription.id)


async def with_society_label(db: AsyncSession, user_id: uuid.UUID, payload: dict) -> dict:
    """"[Green Park] New complaint assigned" — for someone whose mobile is
    on more than one society, so a push says which society it's from
    (user-requested). Unchanged for everyone else."""
    from app.models.enums import UserStatus
    from app.models.identity import Society, User

    me = (await db.execute(select(User.mobile, User.society_id).where(User.id == user_id))).first()
    if me is None or me.society_id is None:
        return payload
    societies = (
        await db.execute(
            select(func.count(func.distinct(User.society_id))).where(
                User.mobile == me.mobile, User.society_id.is_not(None), User.status == UserStatus.ACTIVE
            )
        )
    ).scalar_one()
    if societies < 2:
        return payload
    name = (await db.execute(select(Society.name).where(Society.id == me.society_id))).scalar_one_or_none()
    if not name:
        return payload
    return {**payload, "title": f"[{name}] {payload.get('title', '')}".strip()}
