"""Audit trail for sensitive actions outside payments (user-requested;
CLAUDE.md rule 3: accounts, sub-admin permission changes, auth, staff
phone approvals — and every denied (403) attempt — used to leave no
trace). Payments keep their own PaymentAuditLog; their decisions are also
written here so an Admin sees one complete feed.

Immutable: INSERT/SELECT only. A database trigger refuses UPDATE and
DELETE on this table (created by the migration, and by create_all via the
DDL listener below so the test database has it too).

No personal data is copied in: people are referenced by id (names are
joined live when read, so a purged account shows as purged), and mobile
numbers are masked.
"""
import uuid

from sqlalchemy import (
    DDL,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import CreatedAtOnlyMixin, UUIDPKMixin

AUDIT_OUTCOMES = ("SUCCESS", "DENIED", "FAILED")


class AuditLog(Base, UUIDPKMixin, CreatedAtOnlyMixin):
    __tablename__ = "audit_logs"

    society_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("societies.id"), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    method: Mapped[str | None] = mapped_column(String(8), nullable=True)
    path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        CheckConstraint(f"outcome IN {AUDIT_OUTCOMES}", name="ck_audit_logs_outcome"),
        Index("ix_audit_logs_society_created", "society_id", "created_at"),
        Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_logs_created", "created_at"),
    )


IMMUTABLE_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION audit_logs_immutable() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only: % is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql;
"""
IMMUTABLE_TRIGGER_SQL = """
CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION audit_logs_immutable();
"""

# DDL() treats "%" as a format marker; the plpgsql message needs a literal one.
event.listen(AuditLog.__table__, "after_create", DDL(IMMUTABLE_FUNCTION_SQL.replace("%", "%%")))
event.listen(AuditLog.__table__, "after_create", DDL(IMMUTABLE_TRIGGER_SQL))
