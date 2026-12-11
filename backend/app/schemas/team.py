"""Administrative Team — the society's Admin, Manager(s) and Sub-admins as a Resident sees them."""
import uuid

from pydantic import BaseModel

from app.models.enums import Role


class TeamLocationOut(BaseModel):
    id: uuid.UUID
    name: str


class TeamMemberOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    mobile: str
    role: Role  # ADMIN, MANAGER or SUB_ADMIN
    # Wings/Rows a Sub-admin covers; empty for the Admin/Manager.
    locations: list[TeamLocationOut]
    # Photo is optional — only shown if they uploaded one themselves.
    has_photo: bool
    # A Sub-admin covering a Wing/Row the viewing Resident lives in.
    in_my_row: bool
