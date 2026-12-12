"""Expense bill schemas — Section 23."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import Decision, ExpenseBillStatus


class ExpenseBillCreateIn(BaseModel):
    # max_length matches the ExpenseBill model's VARCHAR columns — see
    # ComplaintCreateIn's comment for why this matters.
    title: str = Field(max_length=200)
    description: str | None = None
    amount: float
    category: str | None = Field(default=None, max_length=100)
    # Mandatory — a storage key from POST /uploads/expense-bill-image, not
    # a fetchable URL. Every new bill must carry a photo of the physical
    # bill/receipt (user-requested, reverses the old "never required" rule).
    bill_image_key: str = Field(max_length=300)


class ExpenseBillOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    title: str
    description: str | None
    amount: float
    category: str | None
    bill_image_key: str | None
    status: ExpenseBillStatus
    created_by: uuid.UUID
    finalized_by: uuid.UUID | None
    finalized_at: datetime | None
    created_at: datetime
    # The calling Sub-admin's own decision on this bill, if any (filled in
    # for Sub-admins) — so the list shows "You approved" instead of buttons
    # that would only fail a second time.
    my_decision: Decision | None = None

    model_config = {"from_attributes": True}


class ExpenseBillDecisionEntryOut(BaseModel):
    """One Sub-admin's decision, shown in the bill's details (user-requested:
    a rejection's reason was saved but never shown to anyone)."""

    sub_admin_name: str
    decision: Decision
    reason: str | None
    decided_at: datetime


class ExpenseBillDecisionIn(BaseModel):
    decision: Decision
    reason: str | None = None


class ExpenseBillApprovalOut(BaseModel):
    id: uuid.UUID
    expense_bill_id: uuid.UUID
    sub_admin_id: uuid.UUID
    decision: Decision
    reason: str | None
    decided_at: datetime

    model_config = {"from_attributes": True}


class ExpenseBillStatusDetailOut(BaseModel):
    bill: ExpenseBillOut
    approve_count: int
    active_subadmin_count: int
    approvals_needed: int
    decisions: list[ExpenseBillDecisionEntryOut] = []
    my_decision: Decision | None = None
