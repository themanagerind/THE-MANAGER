"""Payment/wallet schemas — Section 13.2, 14, 15."""
import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import (
    MaintenanceDueStatus,
    PaymentMethod,
    PaymentStatus,
    ProofType,
)


class GenerateMonthlyBillsIn(BaseModel):
    """Section 13.2 — Admin one-click monthly bill generation: two
    amounts (a society always has some vacant flats/houses alongside
    occupied ones) + month -> one bill per property, society-wide.
    "Occupied" means the property has at least one active Owner/Tenant
    link (property_residents.is_active) at generation time; everything
    else gets the vacant amount.

    due_date is explicit, separate from billing_month — Admin decides
    the actual payment deadline. penalty_enabled is an opt-in checkbox
    (never on by default); when true, penalty_per_day (required in that
    case, validated service-side since Pydantic alone can't express
    "required only if this other field is true") is added per day once
    due_date has passed, on top of the base amount, until paid or an
    Admin waives it (see MaintenanceDue.penalty_waived)."""

    occupied_amount: float
    vacant_amount: float
    billing_month: date  # any date within the month; normalized to 1st
    due_date: date
    penalty_enabled: bool = False
    penalty_per_day: float | None = None


class MaintenanceDueOut(BaseModel):
    """Not built via model_validate — penalty_amount/total_amount are
    computed on read (maintenance_service.compute_penalty), not columns;
    see maintenance_service.due_out, same "constructed as a plain dict/
    object" pattern as admin_change_service._as_dict."""

    id: uuid.UUID
    society_id: uuid.UUID
    property_id: uuid.UUID
    amount: float
    due_date: date
    status: MaintenanceDueStatus
    billing_month: date
    generated_at: datetime
    penalty_enabled: bool
    penalty_per_day: float | None
    penalty_waived: bool
    # Who waived it and when — the audit trail for an Admin's "forgive
    # this penalty" decision, same "who/when" shape as every other
    # override in this app (Payment.approved_by/rejected_by, etc.).
    penalty_waived_at: datetime | None
    penalty_waived_by: uuid.UUID | None
    # Accrued as of now — 0 if penalty isn't enabled/waived/not yet overdue.
    penalty_amount: float
    # amount + penalty_amount, for display convenience.
    total_amount: float
    # User-requested: a vacant property (zero active Residents) has no
    # one who can submit a Payment for this due — set when Admin instead
    # recorded that the owner paid in person (maintenance_service.
    # mark_due_paid_manually), same "who/when" shape as penalty_waived_*.
    manually_settled_at: datetime | None
    manually_settled_by: uuid.UUID | None
    manual_settlement_method: PaymentMethod | None
    manual_settlement_note: str | None
    # Who actually paid (user-requested). These three are only filled in
    # for Admin/Sub-admin — Manager's finance view is property-level only
    # (no names), and a Resident has no need for the owner's contact.
    manual_settlement_payer_name: str | None = None
    manual_settlement_payer_mobile: str | None = None
    manually_settled_by_name: str | None = None
    # True while a submitted payment for this due waits for Admin/Sub-admin
    # approval — the Resident's screen shows "Waiting for approval"
    # instead of another Pay button (user-requested).
    has_pending_payment: bool = False


class MarkDuePaidManuallyIn(BaseModel):
    """Admin settling a vacant property's due — see
    maintenance_service.mark_due_paid_manually. Only MANUAL_CASH/
    MANUAL_UPI make sense here (not MOCK_ONLINE/RAZORPAY, which only
    ever reach PAID through their own gateway/test flow)."""

    payment_method: PaymentMethod
    # User-requested: required, so it's always known who handed over the
    # money (the Admin who recorded it is kept separately).
    payer_name: str = Field(min_length=1, max_length=150)
    payer_mobile: str | None = Field(default=None, pattern=r"^[0-9]{10}$")
    note: str | None = Field(default=None, max_length=255)

    @field_validator("payer_name")
    @classmethod
    def _payer_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter the name of the person who paid")
        return value


class MaintenanceDueByLocationOut(BaseModel):
    """Manager's Wing/Row outstanding-dues view (Section 13.2 read scope):
    one row per PENDING due for every property in a Wing/Row, so a Manager
    doesn't have to open each property one at a time to find who's
    outstanding. property_house_number is included so a bare property_id
    UUID isn't the only way to tell which flat a row is — same "not
    built via model_validate" shape as MaintenanceDueOut, joined in from
    Property rather than a column on MaintenanceDue. Deliberately carries
    no resident_id/name: Manager's finance visibility is property-level
    only (finalized requirement, same as MaintenanceDueOut/by-property)."""

    id: uuid.UUID
    property_id: uuid.UUID
    property_house_number: str
    billing_month: date
    amount: float
    due_date: date
    status: MaintenanceDueStatus
    penalty_amount: float
    total_amount: float


class RazorpayStatusOut(BaseModel):
    """Lets the frontend hide the "Online" payment option entirely rather
    than offer it and fail — Razorpay is optional, including in
    production (a society can launch on Manual UPI/Cash alone)."""

    available: bool


class RazorpayOrderIn(BaseModel):
    maintenance_due_id: uuid.UUID


class RazorpayOrderOut(BaseModel):
    """Everything the frontend needs to open Razorpay Checkout —
    razorpay_key_id is the gateway's public key (safe to expose; the
    secret never leaves the backend)."""

    razorpay_order_id: str
    amount: float
    currency: str
    razorpay_key_id: str | None
    maintenance_due_id: uuid.UUID


class RazorpayVerifyIn(BaseModel):
    """What Razorpay Checkout's own success handler hands back to the
    frontend after a payment completes — passed through to the backend
    as-is so it can verify the signature itself (never trust the
    checkout's "success" callback alone)."""

    maintenance_due_id: uuid.UUID
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class SubmitPaymentIn(BaseModel):
    maintenance_due_id: uuid.UUID
    payment_method: PaymentMethod
    reference_number: str | None = Field(default=None, max_length=150)  # matches Payment.reference_number's VARCHAR(150)
    idempotency_key: uuid.UUID
    # for MANUAL_UPI/MANUAL_CASH — at least one proof required (Section 14.2/14.3)
    proof_type: ProofType | None = None
    proof_file_url: str | None = None


class PaymentOut(BaseModel):
    """Not built via model_validate — resident_name/property_house_number
    are joined in, not columns on Payment; see payment_service.payment_out,
    same "constructed as a plain object" pattern as maintenance_service.due_out."""

    id: uuid.UUID
    society_id: uuid.UUID
    maintenance_due_id: uuid.UUID
    property_id: uuid.UUID
    resident_id: uuid.UUID
    # Who's paying and which property — without these, an Admin/Sub-admin
    # approving a payment could only see raw UUIDs and had no way to tell
    # who the pending approval actually belonged to.
    resident_name: str
    property_house_number: str
    payment_method: PaymentMethod
    amount: float
    # How much of `amount` was a late-payment penalty (0 if none accrued).
    penalty_amount: float
    status: PaymentStatus
    reference_number: str | None
    paid_marked_at: datetime | None
    approved_at: datetime | None
    approved_by: uuid.UUID | None
    rejected_at: datetime | None
    rejected_by: uuid.UUID | None
    rejection_reason: str | None
    created_at: datetime


class PaymentProofOut(BaseModel):
    id: uuid.UUID
    payment_id: uuid.UUID
    proof_type: ProofType
    file_url: str
    uploaded_at: datetime
    uploaded_by: uuid.UUID

    model_config = {"from_attributes": True}


class UploadProofOut(BaseModel):
    file_url: str


class RejectPaymentIn(BaseModel):
    rejection_reason: str


class CorrectPaymentIn(BaseModel):
    # Audit fix: previously unvalidated, so a non-positive new_amount only
    # failed at commit via the DB's ck_payments_amount_positive constraint
    # — the whole transaction (wallet txn, ledger entry, correction row)
    # rolled back atomically either way, but as an unhandled 500 instead of
    # a clean 400.
    new_amount: float = Field(gt=0)
    reason: str


class WalletOut(BaseModel):
    id: uuid.UUID
    resident_id: uuid.UUID
    balance: float

    model_config = {"from_attributes": True}
