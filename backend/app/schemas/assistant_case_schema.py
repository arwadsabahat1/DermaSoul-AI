"""Read-only workflow metadata, deliberately excluding clinical and identity text."""
from datetime import datetime, timezone
from typing import Literal
from pydantic import BaseModel, field_validator


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


CaseStatus = Literal['pending', 'accepted', 'in_review', 'reviewed', 'declined']
Viewer = Literal['patient', 'doctor']


class AssistantCaseItem(BaseModel):
    id: str
    created_at: datetime
    status: CaseStatus

    _created_utc = field_validator('created_at')(_utc)


class AssistantCaseSelection(BaseModel):
    items: list[AssistantCaseItem]
    total: int


class AssistantCaseAppointment(BaseModel):
    status: Literal['requested', 'confirmed', 'declined', 'cancelled', 'completed', 'expired', 'not_attended']
    starts_at: datetime
    ends_at: datetime
    mode: Literal['in_person', 'video', 'phone']

    _slot_utc = field_validator('starts_at', 'ends_at')(_utc)


class AssistantCaseContext(AssistantCaseItem):
    viewer_role: Viewer
    doctor_available: bool
    unanswered_questions: int
    has_feedback: bool
    reviewed_at: datetime | None
    appointments: list[AssistantCaseAppointment]
    appointment_total: int
    checked_at: datetime

    _context_utc = field_validator('reviewed_at', 'checked_at')(_utc)
