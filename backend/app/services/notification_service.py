"""
Resident notification service — Phase 1 in-app notifications
(user-requested). generate_overdue_notifications is the batch job meant
to be run by scripts/generate_overdue_notifications.py (cron, no in-app
scheduler exists); everything else backs the Resident-facing bell icon.
"""
import json
import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.background import spawn_background
from app.core.db import AsyncSessionLocal
from app.core.security import device_is_approved
from app.models.enums import (
    MaintenanceDueStatus,
    NotificationType,
    Role,
    SocietyStatus,
    SubscriptionPlatform,
    UserStatus,
)
from app.models.identity import PropertyResident, Society, User, UserRole
from app.models.notifications import PushSubscription, ResidentNotification
from app.models.payments import MaintenanceDue
from app.services import push_service


async def generate_overdue_notifications(db: AsyncSession) -> int:
    """For every still-PENDING due whose due_date has passed, notify every
    active resident (Owner and/or Tenant, Section 12) on that property —
    once each, ever, per due. Dedup is a pre-check here (not a try/except
    around each insert) so one due's already-notified residents don't
    trip a rollback that would also undo other residents/dues already
    added earlier in the same run; the DB's own unique constraint
    (ux_resident_notifications_dedup) is still the backstop against a
    concurrent run."""
    today = clock.today_ist()
    overdue_dues = (
        await db.execute(
            select(MaintenanceDue).where(
                MaintenanceDue.status == MaintenanceDueStatus.PENDING,
                MaintenanceDue.due_date < today,
            )
        )
    ).scalars().all()

    created = 0
    for due in overdue_dues:
        active_resident_ids = set(
            (
                await db.execute(
                    select(PropertyResident.resident_id).where(
                        PropertyResident.property_id == due.property_id,
                        PropertyResident.is_active.is_(True),
                    )
                )
            ).scalars().all()
        )
        if not active_resident_ids:
            continue

        already_notified = set(
            (
                await db.execute(
                    select(ResidentNotification.resident_id).where(
                        ResidentNotification.related_due_id == due.id,
                        ResidentNotification.type == NotificationType.MAINTENANCE_OVERDUE,
                    )
                )
            ).scalars().all()
        )

        days_overdue = (today - due.due_date).days
        billing_label = due.billing_month.strftime("%B %Y")
        for resident_id in active_resident_ids - already_notified:
            db.add(
                ResidentNotification(
                    society_id=due.society_id,
                    resident_id=resident_id,
                    type=NotificationType.MAINTENANCE_OVERDUE,
                    title="Maintenance overdue",
                    message=(
                        f"Your maintenance of ₹{due.amount} for {billing_label} is "
                        f"{days_overdue} day(s) overdue."
                    ),
                    related_due_id=due.id,
                    created_at=datetime.now(timezone.utc),
                )
            )
            created += 1

    await db.commit()
    return created


async def _push_notification(user_id: uuid.UUID, notification_type: str, title: str, body: str) -> None:
    """Shared by every notify_* below — fire-and-forget via
    spawn_background so a slow/failed push never delays the caller's own
    response, and on its own session since it outlives this request's
    transaction (same pattern first established for notify_visitor_entered,
    factored out here so the audit's own finding — notifications only ever
    existed for the visitor module — doesn't repeat this boilerplate a
    fourth and fifth time)."""
    async with AsyncSessionLocal() as push_db:
        await push_service.send_push_to_user(push_db, user_id, {"type": notification_type, "title": title, "body": body})
        await push_db.commit()


async def notify_visitor_entered(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, visitor_name: str
) -> None:
    """User-requested: Resident gets an in-app notification the moment
    the Guard marks their (pre-approved or all-time) visitor's entry.
    Caller (visitor_service) commits — this only adds the row, same
    division of responsibility as generate_overdue_notifications's own
    commit happening in its caller context... except that one commits
    itself since it's a standalone batch job; here the entry/exit
    mutation and this notification belong in the same transaction, so no
    commit here.

    Also pushes (same "notification miss ho jaata hai" reasoning as the
    walk-in bell) — see _push_notification above."""
    title = "Visitor arrived"
    message = f"{visitor_name} has arrived at the gate."
    db.add(
        ResidentNotification(
            society_id=society_id,
            resident_id=resident_id,
            type=NotificationType.VISITOR_ENTERED,
            title=title,
            message=message,
            related_due_id=None,
            created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(resident_id, "VISITOR_ENTERED", title, message))


async def notify_complaint_assigned(
    db: AsyncSession, society_id: uuid.UUID, manager_id: uuid.UUID, complaint_title: str
) -> None:
    """Audit finding: assign_complaint flipped a complaint to IN_PROGRESS
    and created the ComplaintAssignment row, but never told the Manager
    they now have new work — they'd only find out by happening to open
    the Complaints tab. Caller (complaint_service) commits."""
    title = "New complaint assigned"
    message = f'You have been assigned: "{complaint_title}"'
    db.add(
        ResidentNotification(
            society_id=society_id, resident_id=manager_id, type=NotificationType.COMPLAINT_ASSIGNED,
            title=title, message=message, related_due_id=None, created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(manager_id, "COMPLAINT_ASSIGNED", title, message))


async def notify_complaint_status_changed(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, complaint_title: str, new_status: str
) -> None:
    """Audit finding: update_status (including the RESOLVED/CLOSED
    transition the Resident is actively waiting on) never told the
    Resident who raised it. Caller (complaint_service) commits."""
    title = "Complaint update"
    message = f'"{complaint_title}" is now {new_status.replace("_", " ").title()}.'
    db.add(
        ResidentNotification(
            society_id=society_id, resident_id=resident_id, type=NotificationType.COMPLAINT_STATUS_CHANGED,
            title=title, message=message, related_due_id=None, created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(resident_id, "COMPLAINT_STATUS_CHANGED", title, message))


async def notify_amenity_booking_decided(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, amenity_name: str, approved: bool
) -> None:
    """Audit finding: decide_booking flipped a booking to APPROVED/
    REJECTED with no notification to the Resident who requested it — risk
    of a no-show/confusion at the gate for a same-week rejection they
    never saw. Caller (amenity_service) commits."""
    title = "Booking decision"
    message = f"Your {amenity_name} booking was {'approved' if approved else 'rejected'}."
    db.add(
        ResidentNotification(
            society_id=society_id, resident_id=resident_id, type=NotificationType.AMENITY_BOOKING_DECIDED,
            title=title, message=message, related_due_id=None, created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(resident_id, "AMENITY_BOOKING_DECIDED", title, message))


async def notify_expense_bill_decided(
    db: AsyncSession, society_id: uuid.UUID, manager_id: uuid.UUID, bill_title: str, approved: bool
) -> None:
    """Audit finding: decide_approval flipped a Manager-drafted bill to
    APPROVED/REJECTED (REJECT always carries a mandatory reason) with no
    notification back to the Manager who drafted it. Caller
    (expense_bill_service) commits."""
    title = "Expense bill decision"
    message = f'Your draft "{bill_title}" was {"approved" if approved else "rejected"}.'
    db.add(
        ResidentNotification(
            society_id=society_id, resident_id=manager_id, type=NotificationType.EXPENSE_BILL_DECIDED,
            title=title, message=message, related_due_id=None, created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(manager_id, "EXPENSE_BILL_DECIDED", title, message))


def _rupees(amount: float) -> str:
    return f"{amount:,.2f}".removesuffix(".00")


async def notify_payment_decided(
    db: AsyncSession,
    society_id: uuid.UUID,
    resident_id: uuid.UUID,
    due_id: uuid.UUID,
    amount: float,
    billing_month: date,
    approved: bool,
    reason: str | None = None,
) -> None:
    """User-requested (business test finding): approving or rejecting a
    Resident's maintenance payment sent them nothing — a rejection (and
    its reason) was only discovered by opening the Dues page. Caller
    (payment_service approval/rejection) commits."""
    month = billing_month.strftime("%b %Y")
    if approved:
        ntype, title = NotificationType.PAYMENT_APPROVED, "Payment approved"
        message = f"Your payment of ₹{_rupees(amount)} for {month} maintenance was approved."
    else:
        ntype, title = NotificationType.PAYMENT_REJECTED, "Payment rejected"
        message = f"Your payment of ₹{_rupees(amount)} for {month} maintenance was rejected"
        message += f": {reason}. Please pay again." if reason else ". Please pay again."
    db.add(
        ResidentNotification(
            society_id=society_id, resident_id=resident_id, type=ntype,
            title=title, message=message, related_due_id=due_id, created_at=datetime.now(timezone.utc),
        )
    )
    spawn_background(_push_notification(resident_id, ntype.value, title, message))


async def _same_person_accounts(db: AsyncSession, user_id: uuid.UUID) -> list[User]:
    """The caller's own account plus every other active society account on
    the same mobile (same verified person, user-requested multi-society
    push). The Platform Owner account only ever covers itself."""
    me = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
    if me.society_id is None:
        return [me]
    return list(
        (
            await db.execute(
                select(User)
                .join(Society, Society.id == User.society_id)
                .where(User.mobile == me.mobile, User.status == UserStatus.ACTIVE, Society.status == SocietyStatus.ACTIVE)
            )
        ).scalars().all()
    )


async def _phone_allowed_for(db: AsyncSession, user: User, device_id: str | None) -> bool:
    """A Manager account only gets this phone's pushes once the society
    has allowed this phone (same rule as logging in there)."""
    roles = (
        await db.execute(select(UserRole.role).where(UserRole.user_id == user.id, UserRole.revoked_at.is_(None)))
    ).scalars().all()
    if Role.MANAGER not in roles:
        return True
    return bool(device_id) and await device_is_approved(db, user.id, device_id)


async def save_push_subscription(
    db: AsyncSession, user_id: uuid.UUID, subscription_data: str, platform: SubscriptionPlatform,
    device_id: str | None = None,
) -> int:
    """Registers this phone for push on the caller's account AND on every
    other society account of the same person that allows this phone, so a
    Manager running several societies gets every society's pushes, not
    just the first one they enabled notifications in (user-requested).
    Idempotent per account (re-subscribing un-revokes the existing row).
    Returns how many accounts are now registered.

    Security fix (audit finding): reject anything whose endpoint isn't a
    known browser push vendor BEFORE storing it — send_push_to_user later
    makes an outbound HTTP request to this exact URL with no further
    checks, so an unvalidated endpoint here is a stored SSRF waiting for
    the next push (see push_service.is_allowed_push_endpoint)."""
    try:
        endpoint = json.loads(subscription_data).get("endpoint")
    except (json.JSONDecodeError, AttributeError):
        endpoint = None
    if not push_service.is_allowed_push_endpoint(endpoint):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unrecognized push subscription endpoint")

    registered = 0
    for account in await _same_person_accounts(db, user_id):
        if account.id != user_id and not await _phone_allowed_for(db, account, device_id):
            continue
        existing = (
            await db.execute(
                select(PushSubscription).where(
                    PushSubscription.user_id == account.id,
                    PushSubscription.subscription_data == subscription_data,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.revoked_at = None
            existing.device_id = device_id or existing.device_id
        else:
            db.add(
                PushSubscription(
                    user_id=account.id, subscription_data=subscription_data, platform=platform,
                    device_id=device_id, created_at=datetime.now(timezone.utc),
                )
            )
        registered += 1
    await db.commit()
    return registered


async def revoke_push_subscription(db: AsyncSession, user_id: uuid.UUID, subscription_data: str) -> None:
    """This phone stops getting pushes for the caller's account and every
    other account of the same person (used on logout — user-requested: a
    logged-out phone must not keep receiving the account's pushes)."""
    ids = [a.id for a in await _same_person_accounts(db, user_id)]
    await db.execute(
        update(PushSubscription)
        .where(
            PushSubscription.user_id.in_(ids),
            PushSubscription.subscription_data == subscription_data,
            PushSubscription.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))
    )
    await db.commit()


async def list_my_notifications(
    db: AsyncSession, resident_id: uuid.UUID, skip: int = 0, limit: int = 20
) -> tuple[list[ResidentNotification], int]:
    total = (
        await db.execute(
            select(func.count()).select_from(ResidentNotification).where(
                ResidentNotification.resident_id == resident_id
            )
        )
    ).scalar_one()
    rows = (
        await db.execute(
            select(ResidentNotification).where(ResidentNotification.resident_id == resident_id)
            .order_by(ResidentNotification.created_at.desc()).offset(skip).limit(limit)
        )
    ).scalars().all()
    return rows, total


async def unread_count(db: AsyncSession, resident_id: uuid.UUID) -> int:
    return (
        await db.execute(
            select(func.count()).select_from(ResidentNotification).where(
                ResidentNotification.resident_id == resident_id, ResidentNotification.is_read.is_(False)
            )
        )
    ).scalar_one()


async def mark_read(
    db: AsyncSession, resident_id: uuid.UUID, notification_id: uuid.UUID
) -> ResidentNotification:
    notification = (
        await db.execute(
            select(ResidentNotification).where(
                ResidentNotification.id == notification_id, ResidentNotification.resident_id == resident_id
            )
        )
    ).scalar_one_or_none()
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    notification.is_read = True
    await db.commit()
    await db.refresh(notification)
    return notification


async def mark_all_read(db: AsyncSession, resident_id: uuid.UUID) -> int:
    result = await db.execute(
        update(ResidentNotification)
        .where(ResidentNotification.resident_id == resident_id, ResidentNotification.is_read.is_(False))
        .values(is_read=True)
    )
    await db.commit()
    return result.rowcount
