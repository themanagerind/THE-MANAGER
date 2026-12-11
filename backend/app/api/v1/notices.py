"""Notices endpoints — Section 19."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.notice import NoticeCreateIn, NoticeOut
from app.schemas.pagination import Page, Pagination, pagination_params
from app.services import notice_service, upload_service

router = APIRouter(prefix="/notices", tags=["notices"])


@router.post("", response_model=NoticeOut)
async def create(
    body: NoticeCreateIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN))],
) -> NoticeOut:
    notice = await notice_service.create_notice(
        db, current.society_id, current.user_id, body.title, body.content, body.image_key,
    )
    return NoticeOut.model_validate(notice)


@router.get("/{notice_id}/image")
async def get_notice_image(
    notice_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.MANAGER, Role.RESIDENT))
    ],
) -> FileResponse:
    """The only way to read a notice's poster/photo bytes — same
    authorization as the notice list itself (society-scoped, no public mount)."""
    notice = await notice_service.get_notice(db, current.society_id, notice_id)
    if not notice.image_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No image uploaded for this notice")
    path = upload_service.resolve_notice_image_path(notice.image_key)
    return FileResponse(path)


@router.get("", response_model=Page[NoticeOut])
async def list_all(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.MANAGER, Role.RESIDENT))
    ],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[NoticeOut]:
    # Security Guard excluded — Section 10: Guard only gets visitor/security
    # functionality, notices are outside that scope.
    notices, total = await notice_service.list_notices(db, current.society_id, pagination.skip, pagination.limit)
    return Page(items=[NoticeOut.model_validate(n) for n in notices], total=total, skip=pagination.skip, limit=pagination.limit)
