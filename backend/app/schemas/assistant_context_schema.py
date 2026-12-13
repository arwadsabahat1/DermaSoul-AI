"""Minimal owner-only projection. Never includes images, symptoms, profile or case notes."""
import math
from datetime import datetime
from pydantic import BaseModel, field_validator


class AssistantAssessmentContext(BaseModel):
    id: str
    created_at: datetime
    predicted_disease: str
    disease_confidence: float | None
    predicted_skin_type: str
    skin_type_confidence: float | None
    risk_level: str
    doctor_warning: str | None
    red_flags: list[str] | None
    recommendation_safety_note: str | None
    allergy_filter_applied: str | None
    ai_limitations: str | None

    @field_validator('disease_confidence', 'skin_type_confidence', mode='before')
    @classmethod
    def valid_model_score(cls, value):
        if isinstance(value, bool) or not isinstance(value, (float, int)):
            return None
        return value if math.isfinite(value) and 0 <= value <= 1 else None
