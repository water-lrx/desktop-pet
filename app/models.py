from __future__ import annotations

from typing import Optional
from uuid import UUID

from pydantic import BaseModel


class EntryIn(BaseModel):
    request_id: Optional[UUID] = None
    text: str = ""
    source_type: str = "text"
    source_ref: Optional[str] = None
    attachment: Optional[str] = None


class DeleteGuard(BaseModel, extra="forbid"):
    expected_status: str
    expected_updated_at: str


class EntryPatch(BaseModel):
    title: Optional[str] = None
    due_at: Optional[str] = None
    expected_status: Optional[str] = None
    expected_updated_at: Optional[str] = None
    status: Optional[str] = None
    answer: Optional[str] = None
    importance: Optional[str] = None
    urgency: Optional[str] = None
    quadrant: Optional[str] = None
