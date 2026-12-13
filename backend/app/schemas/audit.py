import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

AuditOutcome = Literal["SUCCESS", "DENIED", "FAILED"]
AuditCategory = Literal[
    "auth", "subadmin", "staff", "accounts", "expense", "payments", "wallet",
    "residents", "admins", "users", "society", "access",
]


class AuditLogOut(BaseModel):
    """One audit row. `ip` is filled only for the Platform Owner's view."""

    id: uuid.UUID
    created_at: datetime
    society_id: uuid.UUID | None
    society_name: str | None = None
    actor_user_id: uuid.UUID | None
    actor_name: str | None = None
    actor_role: str | None
    action: str
    category: str
    outcome: AuditOutcome
    summary: str
    target_type: str | None
    target_id: str | None
    target_name: str | None = None
    details: dict | None
    method: str | None
    path: str | None
    status_code: int | None
    ip: str | None = None
