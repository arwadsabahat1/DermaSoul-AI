from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ApproveDoctorRequest(ReviewInput):
    dermatologist_id: str = Field(min_length=1, max_length=100)
    account_email: EmailStr
    credential_reference: str = Field(min_length=3, max_length=500)
    credentials_verified: Literal[True]


class CreateReviewRequest(ReviewInput):
    consultation_id: str = Field(min_length=1, max_length=100)
    dermatologist_id: str = Field(min_length=1, max_length=100)
    patient_message: str = Field(default="", max_length=2000)
    consent: Literal[True]


class SubmitReviewRequest(ReviewInput):
    assessment: str = Field(min_length=10, max_length=6000)
    advice: str = Field(min_length=10, max_length=6000)
    follow_up: str = Field(min_length=3, max_length=2000)

    @field_validator("assessment", "advice", "follow_up")
    @classmethod
    def require_visible_text(cls, value):
        if not value.strip():
            raise ValueError("Enter a written response.")
        return value


class SharedAssessment(BaseModel):
    """Only the selected saved assessment, never a patient's profile or other cases."""
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: datetime
    symptoms: str
    duration: str | None = None
    severity: str | None = None
    medical_history: str | None = None
    predicted_disease: str
    disease_confidence: float
    predicted_skin_type: str
    skin_type_confidence: float
    risk_level: str
    doctor_warning: str
    red_flags: list[str] | None = None
    urgency_class: str | None = None
    assessment_summary: str | None = None
    ai_limitations: str | None = None


class ReviewStatusRequest(ReviewInput):
    status: Literal["accepted", "in_review", "declined"]
    reason: str = Field(default="", max_length=2000)


class QuestionRequest(ReviewInput):
    question: str = Field(min_length=5, max_length=2000)


class AnswerRequest(ReviewInput):
    answer: str = Field(min_length=1, max_length=4000)


class AddendumRequest(ReviewInput):
    reason: str = Field(min_length=5, max_length=1000)
    correction: str = Field(min_length=10, max_length=6000)


class SlotRequest(ReviewInput):
    starts_at: datetime
    ends_at: datetime
    mode: Literal["in_person", "video", "phone"]
    location: str = Field(default="", max_length=300)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Include a timezone offset in appointment times.")
        return value.astimezone(timezone.utc)


class AppointmentRequest(ReviewInput):
    review_id: str = Field(min_length=1, max_length=100)
    slot_id: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=1000)


class AppointmentStatusRequest(ReviewInput):
    status: Literal["confirmed", "declined", "cancelled", "completed", "expired", "not_attended"]
    note: str = Field(default="", max_length=1000)
