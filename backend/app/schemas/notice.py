"""Notice schemas — Section 19 (society-wide only, no targeting)."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class NoticeCreateIn(BaseModel):
    title: str = Field(max_length=200)  # matches Notice.title's VARCHAR(200)
    content: str


class NoticeOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    title: str
    content: str
    created_by: uuid.UUID
    created_at: datetime

    model_config = {"from_attributes": True}
