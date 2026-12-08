"""Real online maintenance-due payments via Razorpay — replaces
PaymentMethod.MOCK_ONLINE as the actual "Online" option (Play Store
compliance audit finding: MOCK_ONLINE auto-PAIDs with zero money
collected and no verification, a financial-integrity bug and a
Deceptive-Behavior policy risk under that label).

Two-step flow, because a real gateway payment can't be a single call the
way MOCK_ONLINE was:
  1. create_razorpay_order — creates a Razorpay Order for the due's
     current total (base + any accrued penalty). Deliberately persists
     nothing to our own DB: an abandoned checkout (closed tab, declined
     card) then just leaves nothing behind to clean up, rather than a
     dangling PENDING_APPROVAL row blocking a retry.
  2. verify_razorpay_payment — called once the frontend's Razorpay
     Checkout actually completes, with the payment/order id pair and
     Razorpay's own signature over them. Only on a verified, genuinely
     captured payment does a Payment row get created at all, straight to
     PAID via the same finalize_paid chain MOCK_ONLINE and manual
     approval both use.
"""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rate_limit import enforce_rate_limit
from app.models.enums import MaintenanceDueStatus, PaymentAuditAction, PaymentMethod, PaymentStatus
from app.models.payments import MaintenanceDue, Payment, PaymentAuditLog
from app.schemas.payment import RazorpayOrderOut, RazorpayVerifyIn
from app.services import maintenance_service, razorpay_service
from app.services.payment_service._finalize import finalize_paid
from app.services.payment_service.submission import active_resident_authorized_for_property

_ORDER_MAX_PER_HOUR = 20
_ORDER_RATE_WINDOW_SECONDS = 3600


async def _due_total_amount(due: MaintenanceDue) -> float:
    return float(due.amount) + maintenance_service.compute_penalty(due)


async def create_razorpay_order(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, maintenance_due_id: uuid.UUID
) -> RazorpayOrderOut:
    if not razorpay_service.is_configured():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Online payment isn't set up yet for this society — pay by UPI or cash instead.",
        )

    await enforce_rate_limit(
        f"razorpay_order:rate:{resident_id}", _ORDER_MAX_PER_HOUR, _ORDER_RATE_WINDOW_SECONDS,
        "Too many payment attempts — try again in an hour",
    )

    due = (
        await db.execute(
            select(MaintenanceDue).where(
                MaintenanceDue.id == maintenance_due_id, MaintenanceDue.society_id == society_id
            )
        )
    ).scalar_one_or_none()
    if due is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Maintenance due not found in this society")
    if due.status == MaintenanceDueStatus.PAID:
        raise HTTPException(status.HTTP_409_CONFLICT, "This due is already paid")
    if not await active_resident_authorized_for_property(db, resident_id, due.property_id, society_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Resident is not actively linked to this property, or has no active Resident role",
        )

    total_amount = await _due_total_amount(due)
    order = razorpay_service.create_order(
        total_amount,
        receipt=f"due-{due.id}",
        notes={"maintenance_due_id": str(due.id), "resident_id": str(resident_id), "society_id": str(society_id)},
    )
    return RazorpayOrderOut(
        razorpay_order_id=order["id"], amount=total_amount, currency="INR",
        razorpay_key_id=get_settings().razorpay_key_id,
        maintenance_due_id=due.id,
    )


async def verify_razorpay_payment(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, body: RazorpayVerifyIn
) -> Payment:
    if not razorpay_service.is_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online payment isn't set up yet for this society")

    # Idempotent replay (the frontend retrying after a network hiccup, or
    # Razorpay's own handler firing twice) — the gateway's own payment id
    # is the natural, already-unique key here, not a client-supplied one.
    existing = (
        await db.execute(
            select(Payment).where(
                Payment.payment_method == PaymentMethod.RAZORPAY,
                Payment.reference_number == body.razorpay_payment_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    if not razorpay_service.verify_signature(
        body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Payment verification failed")

    due = (
        await db.execute(
            select(MaintenanceDue)
            .where(MaintenanceDue.id == body.maintenance_due_id, MaintenanceDue.society_id == society_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if due is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Maintenance due not found in this society")
    if due.status == MaintenanceDueStatus.PAID:
        raise HTTPException(status.HTTP_409_CONFLICT, "This due is already paid")
    if not await active_resident_authorized_for_property(db, resident_id, due.property_id, society_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Resident is not actively linked to this property, or has no active Resident role",
        )

    # Defense in depth beyond the signature: the signature only proves
    # Razorpay genuinely paired this order_id with this payment_id — not
    # that the order was ever actually created for THIS due at THIS
    # amount. order.fetch is Razorpay's own server-side record of what
    # create_razorpay_order set (notes/amount), which the client can't
    # spoof by sending a different maintenance_due_id in this request.
    order = razorpay_service.fetch_order(body.razorpay_order_id)
    if order.get("notes", {}).get("maintenance_due_id") != str(due.id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This payment doesn't match the specified due")
    if order.get("status") != "paid":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Razorpay hasn't confirmed this payment as captured yet")

    total_amount = await _due_total_amount(due)
    expected_paise = round(total_amount * 100)
    if int(order.get("amount_paid", 0)) != expected_paise:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Paid amount doesn't match what's due")

    penalty = maintenance_service.compute_penalty(due)
    now = datetime.now(timezone.utc)
    payment = Payment(
        society_id=society_id,
        maintenance_due_id=due.id,
        property_id=due.property_id,
        resident_id=resident_id,
        payment_method=PaymentMethod.RAZORPAY,
        amount=total_amount,
        penalty_amount=penalty,
        status=PaymentStatus.PENDING_APPROVAL,  # flipped to PAID by finalize_paid below
        reference_number=body.razorpay_payment_id,
        idempotency_key=uuid.uuid4(),  # idempotency here is reference_number, checked above
        paid_marked_at=now,
    )
    db.add(payment)

    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Another payment is already pending for this due") from exc

    db.add(
        PaymentAuditLog(
            payment_id=payment.id, action=PaymentAuditAction.CREATED,
            new_status=payment.status.value, new_amount=payment.amount, performed_by=resident_id,
        )
    )

    await finalize_paid(db, payment, due, approved_by=None)
    db.add(
        PaymentAuditLog(
            payment_id=payment.id, action=PaymentAuditAction.PAID_MARKED,
            old_status=PaymentStatus.PENDING_APPROVAL.value, new_status=PaymentStatus.PAID.value,
            performed_by=resident_id,
        )
    )

    await db.commit()
    await db.refresh(payment)
    return payment
