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

from pywebpush import WebPushException, webpush
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.notifications import PushSubscription

logger = logging.getLogger("app.push")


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
