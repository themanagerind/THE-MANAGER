"""
All PostgreSQL ENUM types used across the schema.
Every value here is traceable to an explicit rule in the Master Requirements —
see FINAL PROMPT Step 1/2. Do not add values without updating the source spec.
"""
import enum


class SocietyStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class UserStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"
    INACTIVE = "INACTIVE"


class Role(str, enum.Enum):
    PLATFORM_OWNER = "PLATFORM_OWNER"
    ADMIN = "ADMIN"
    SUB_ADMIN = "SUB_ADMIN"
    MANAGER = "MANAGER"
    RESIDENT = "RESIDENT"
    SECURITY_GUARD = "SECURITY_GUARD"


class LocationType(str, enum.Enum):
    WING = "WING"
    ROW = "ROW"


class HouseType(str, enum.Enum):
    FLAT = "FLAT"
    BUNGALOW = "BUNGALOW"


class PropertyStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class RelationshipType(str, enum.Enum):
    OWNER = "OWNER"
    TENANT = "TENANT"


class RoleRequestType(str, enum.Enum):
    SUB_ADMIN_RESIGNATION = "SUB_ADMIN_RESIGNATION"  # only value — Section 49.6


class RoleRequestStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class MaintenanceDueStatus(str, enum.Enum):
    PENDING = "PENDING"
    PAID = "PAID"  # exactly 2 values — Section 49.9, no OVERDUE


class PaymentMethod(str, enum.Enum):
    # Test-only stand-in for a real gateway — auto-PAID with no money
    # collected (payment_service.submission). Blocked outright once
    # ENVIRONMENT=production (that same production config also refuses to
    # boot without Razorpay configured — app/core/config.py), so this can
    # never reach a real deployment.
    MOCK_ONLINE = "MOCK_ONLINE"
    # Real gateway (Razorpay) — the actual "Online" option once deployed.
    # Only ever reaches PAID after payment_service.razorpay_flow verifies
    # the gateway's own signature and re-fetches the payment to confirm it
    # was actually captured; never set directly from client input.
    RAZORPAY = "RAZORPAY"
    MANUAL_UPI = "MANUAL_UPI"
    MANUAL_CASH = "MANUAL_CASH"


class PaymentStatus(str, enum.Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    PAID = "PAID"
    REJECTED = "REJECTED"  # exactly 3 values — Section 14, no separate APPROVED


class ProofType(str, enum.Enum):
    UPI_SCREENSHOT = "UPI_SCREENSHOT"
    CASH_RECEIPT = "CASH_RECEIPT"


class PaymentAuditAction(str, enum.Enum):
    CREATED = "CREATED"
    PAID_MARKED = "PAID_MARKED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CORRECTED = "CORRECTED"  # REVERSED removed — v1.1 fix


class WalletTxnType(str, enum.Enum):
    MAINTENANCE_CREDIT = "MAINTENANCE_CREDIT"
    ADJUSTMENT = "ADJUSTMENT"
    # A resident spending their own points — e.g. a future Ecom PWA
    # discount redemption (user-requested, not built yet). Kept distinct
    # from ADJUSTMENT (an Admin's correction) so the two never look the
    # same in a resident's transaction history.
    REDEMPTION = "REDEMPTION"


class EntryType(str, enum.Enum):
    INCOME = "INCOME"
    EXPENSE = "EXPENSE"


class EntrySource(str, enum.Enum):
    MANUAL = "MANUAL"
    MAINTENANCE_PAYMENT = "MAINTENANCE_PAYMENT"
    EXPENSE_BILL = "EXPENSE_BILL"
    ADJUSTMENT = "ADJUSTMENT"
    # User-requested: a vacant property (zero active Residents) has
    # nobody who can submit a Payment for its maintenance due — this is
    # Admin recording that the (non-resident) owner paid in person
    # (cash/UPI), via maintenance_service.mark_due_paid_manually, never
    # through the Resident Payment flow.
    VACANT_DUE_SETTLEMENT = "VACANT_DUE_SETTLEMENT"


class TodoStatus(str, enum.Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


class ComplaintStatus(str, enum.Enum):
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class VisitorStatus(str, enum.Enum):
    PRE_APPROVED = "PRE_APPROVED"
    EXPECTED = "EXPECTED"
    ENTERED = "ENTERED"
    EXITED = "EXITED"
    CANCELLED = "CANCELLED"


class VisitorApprovalType(str, enum.Enum):
    """ONE_TIME (default): a single visit, the existing PRE_APPROVED ->
    ENTERED -> EXITED state machine applies as before. ALL_TIME
    (user-requested — recurring visitors like domestic help/drivers): the
    Resident approves once and the Guard can mark entry/exit any number
    of times without a fresh pre-approval each time; status stays at
    PRE_APPROVED/EXPECTED and "currently inside" is tracked per-visit via
    VisitorLog instead of the Visitor's own status."""

    ONE_TIME = "ONE_TIME"
    ALL_TIME = "ALL_TIME"


class WalkInRequestStatus(str, enum.Enum):
    """User-requested: a Guard-initiated walk-in (no prior Resident
    pre-approval) — the Guard types the visitor's name + flat number and
    the Resident is pushed an Allow/Deny prompt. PENDING is the only
    non-terminal state; EXPIRED is set by the resend loop if no Resident
    responds within its window."""

    PENDING = "PENDING"
    ALLOWED = "ALLOWED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"


class BookingStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ProposalScope(str, enum.Enum):
    SOCIETY = "SOCIETY"
    WING = "WING"
    ROW = "ROW"


class ProposalStatus(str, enum.Enum):
    OPEN = "OPEN"
    APPROVED = "APPROVED"
    WITHDRAWN = "WITHDRAWN"  # no auto-EXPIRED — Section 21


class VoterRole(str, enum.Enum):
    RESIDENT = "RESIDENT"
    SUB_ADMIN = "SUB_ADMIN"


class Vote(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ExpenseBillStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Decision(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class SubscriptionPlatform(str, enum.Enum):
    WEB = "WEB"
    ANDROID = "ANDROID"
    IOS = "IOS"


class NotificationType(str, enum.Enum):
    MAINTENANCE_OVERDUE = "MAINTENANCE_OVERDUE"
    VISITOR_ENTERED = "VISITOR_ENTERED"
    VISITOR_WALK_IN_REQUEST = "VISITOR_WALK_IN_REQUEST"
    COMPLAINT_ASSIGNED = "COMPLAINT_ASSIGNED"
    COMPLAINT_STATUS_CHANGED = "COMPLAINT_STATUS_CHANGED"
    AMENITY_BOOKING_DECIDED = "AMENITY_BOOKING_DECIDED"
    EXPENSE_BILL_DECIDED = "EXPENSE_BILL_DECIDED"
    MANAGER_LOGIN_REQUEST = "MANAGER_LOGIN_REQUEST"
    PAYMENT_APPROVED = "PAYMENT_APPROVED"
    PAYMENT_REJECTED = "PAYMENT_REJECTED"
