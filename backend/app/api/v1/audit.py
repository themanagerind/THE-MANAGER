"""Audit trail — read-only (user-requested). Admin: own society. Platform
Owner: every society, or one. Nobody can edit or delete a row (the table
refuses it — app/models/audit.py)."""
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.audit import AuditCategory, AuditLogOut, AuditOutcome
from app.schemas.pagination import Page, Pagination, pagination_params
from app.services import audit_service

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut])
async def list_society_audit_logs(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
    category: AuditCategory | None = None,
    outcome: AuditOutcome | None = None,
    actor_user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[AuditLogOut]:
    """This society's audit trail, newest first. IP addresses are not shown here."""
    items, total = await audit_service.list_logs(
        db, society_id=current.society_id, skip=pagination.skip, limit=pagination.limit,
        category=category, outcome=outcome, actor_user_id=actor_user_id, date_from=date_from, date_to=date_to,
    )
    return Page(items=items, total=total, skip=pagination.skip, limit=pagination.limit)


@router.get("/platform", response_model=Page[AuditLogOut])
async def list_platform_audit_logs(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
    society_id: Annotated[uuid.UUID | None, Query(description="Leave out for every society")] = None,
    category: AuditCategory | None = None,
    outcome: AuditOutcome | None = None,
    actor_user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[AuditLogOut]:
    """Every society's audit trail (or one), newest first, with IP addresses."""
    items, total = await audit_service.list_logs(
        db, society_id=society_id, skip=pagination.skip, limit=pagination.limit,
        category=category, outcome=outcome, actor_user_id=actor_user_id, date_from=date_from, date_to=date_to,
        include_ip=True,
    )
    return Page(items=items, total=total, skip=pagination.skip, limit=pagination.limit)
