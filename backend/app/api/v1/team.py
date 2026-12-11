"""Administrative Team — a Resident's view of their society's Admin, Manager(s) and Sub-admins."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.team import TeamMemberOut
from app.services import team_service, upload_service

router = APIRouter(prefix="/administrative-team", tags=["administrative-team"])


@router.get("", response_model=list[TeamMemberOut])
async def list_team(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> list[TeamMemberOut]:
    """The Resident's society Admin, Manager(s) and Sub-admins — name, mobile, the
    Wings/Rows each Sub-admin covers, and whether they have a photo."""
    return await team_service.list_team(db, current.society_id, current.user_id)


@router.get("/{user_id}/photo")
async def team_member_photo(
    user_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> FileResponse:
    """A team member's photo, if they uploaded one — 404 for anyone who
    isn't this society's Admin/Manager/Sub-admin."""
    key = await team_service.team_member_photo_key(db, current.society_id, user_id)
    return FileResponse(upload_service.resolve_avatar_path(key))
