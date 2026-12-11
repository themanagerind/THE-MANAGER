"""Notice schemas — Section 19 (society-wide only, no targeting)."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class NoticeCreateIn(BaseModel):
    title: str = Field(max_length=200)  # matches Notice.title's VARCHAR(200)
    content: str
    # Optional poster/photo — a storage key from POST /uploads/notice-image,
    # never a fetchable URL (same pattern as ExpenseBillCreateIn.bill_image_key).
    image_key: str | None = None


class NoticeOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    title: str
    content: str
    created_by: uuid.UUID
    created_at: datetime
    # Same shape as ExpenseBillOut.bill_image_key — the storage key itself,
    # not a fetchable URL; the frontend only calls GET /notices/{id}/image
    # when this is non-null.
    image_key: str | None

    model_config = {"from_attributes": True}
