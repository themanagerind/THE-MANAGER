"""
Razorpay gateway — the only place that knows how to talk to Razorpay;
nothing in the payment flow depends on its SDK directly (same shape as
sms_service.py for Twilio). Unconfigured (no RAZORPAY_KEY_ID/SECRET) means
local/dev/test — payment_service.payment_service.razorpay_flow refuses to
create a real order in that case, and PaymentMethod.MOCK_ONLINE covers
testing instead. ENVIRONMENT=production refuses to even boot without both
set (app/core/config.py), so an unconfigured Razorpay in production is not
a state this app can reach.
"""
from typing import Any

from app.core.config import get_settings


def is_configured() -> bool:
    settings = get_settings()
    return bool(settings.razorpay_key_id and settings.razorpay_key_secret)


def _client():
    # Imported lazily: only needed once Razorpay is actually configured and
    # called, same reasoning as sms_service._send_via_twilio's lazy Twilio
    # SDK import.
    import razorpay

    settings = get_settings()
    return razorpay.Client(auth=(settings.razorpay_key_id, settings.razorpay_key_secret))


def create_order(amount_rupees: float, receipt: str, notes: dict[str, str]) -> dict[str, Any]:
    """Amount is converted to paise (Razorpay's base unit) and rounded to
    the nearest integer — a fractional paisa isn't a real amount."""
    amount_paise = round(amount_rupees * 100)
    return _client().order.create(
        {"amount": amount_paise, "currency": "INR", "receipt": receipt, "notes": notes}
    )


def fetch_order(razorpay_order_id: str) -> dict[str, Any]:
    """Authoritative, server-side Razorpay state for an order — used as a
    defense-in-depth check beyond the signature (which only proves
    order_id+payment_id were genuinely paired by Razorpay, not that the
    order itself was for the due/amount the client now claims). `status`
    is "paid" once a payment against it has actually been captured, and
    `notes`/`amount` are exactly what create_order set at creation time —
    neither can be spoofed by whatever the client sends to /verify."""
    return _client().order.fetch(razorpay_order_id)


def verify_signature(razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str) -> bool:
    """Returns False on a bad signature rather than letting
    razorpay.errors.SignatureVerificationError escape — the caller only
    ever cares about yes/no here, and payment_service.razorpay_flow turns a
    False into its own clear HTTP error instead of leaking an SDK
    exception type up through the API."""
    import razorpay.errors

    try:
        _client().utility.verify_payment_signature(
            {
                "razorpay_order_id": razorpay_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            }
        )
        return True
    except razorpay.errors.SignatureVerificationError:
        return False
