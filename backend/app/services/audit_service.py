"""Reading the audit trail (writing is app/core/audit.py's middleware)."""
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import IST
from app.models.audit import AuditLog
from app.models.identity import Society, User
from app.schemas.audit import AuditLogOut


def _ist_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST)


async def list_logs(
    db: AsyncSession,
    *,
    society_id: uuid.UUID | None,
    skip: int,
    limit: int,
    category: str | None = None,
    outcome: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    include_ip: bool = False,
) -> tuple[list[AuditLogOut], int]:
    """Newest first. `society_id=None` means every society (Platform Owner
    only — the API layer decides). Dates are India dates, inclusive."""
    query = select(AuditLog)
    if society_id is not None:
        query = query.where(AuditLog.society_id == society_id)
    if category:
        query = query.where(AuditLog.action.like(f"{category}.%"))
    if outcome:
        query = query.where(AuditLog.outcome == outcome)
    if actor_user_id:
        query = query.where(AuditLog.actor_user_id == actor_user_id)
    if date_from:
        query = query.where(AuditLog.created_at >= _ist_start(date_from))
    if date_to:
        query = query.where(AuditLog.created_at < _ist_start(date_to + timedelta(days=1)))

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (
        await db.execute(query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset(skip).limit(limit))
    ).scalars().all()

    user_ids = {r.actor_user_id for r in rows if r.actor_user_id}
    for r in rows:
        if r.target_type == "user" and r.target_id:
            try:
                user_ids.add(uuid.UUID(r.target_id))
            except ValueError:
                pass
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids)))).all()) if user_ids else {}
    society_ids = {r.society_id for r in rows if r.society_id}
    societies = (
        dict((await db.execute(select(Society.id, Society.name).where(Society.id.in_(society_ids)))).all())
        if society_ids else {}
    )

    out = []
    for r in rows:
        target_name = None
        if r.target_type == "user" and r.target_id:
            try:
                target_name = names.get(uuid.UUID(r.target_id))
            except ValueError:
                target_name = None
        out.append(
            AuditLogOut(
                id=r.id, created_at=r.created_at, society_id=r.society_id, society_name=societies.get(r.society_id),
                actor_user_id=r.actor_user_id, actor_name=names.get(r.actor_user_id), actor_role=r.actor_role,
                action=r.action, category=r.action.split(".", 1)[0], outcome=r.outcome, summary=r.summary,
                target_type=r.target_type, target_id=r.target_id, target_name=target_name, details=r.details,
                method=r.method, path=r.path, status_code=r.status_code, ip=r.ip if include_ip else None,
            )
        )
    return out, total
