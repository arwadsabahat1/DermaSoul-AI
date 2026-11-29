from __future__ import annotations

from dataclasses import dataclass

from app.services.nlp_negation_service import has_affirmed_term


@dataclass
class ClassificationResult:
    label: str
    confidence: float
    rationale: str


SEVERE_TERMS = {
    "unbearable",
    "severe pain",
    "difficulty breathing",
    "rapidly spreading",
    "bleeding",
    "high fever",
    "spreading or changing quickly",
}
MODERATE_TERMS = {
    "painful",
    "burning",
    "swelling",
    "pus",
    "oozing",
    "moderate",
}

URGENT_TERMS = {
    "difficulty breathing",
    "face swelling",
    "lip swelling",
    "high fever",
    "rapidly spreading",
    "bleeding",
    "spreading or changing quickly",
}


def classify_severity(text: str, extracted_symptoms: list[str]) -> ClassificationResult:
    if any(has_affirmed_term(text, term) for term in SEVERE_TERMS):
        return ClassificationResult("severe", 0.88, "Detected severe symptom phrases in narrative.")
    if any(has_affirmed_term(text, term) for term in MODERATE_TERMS) or extracted_symptoms:
        return ClassificationResult("moderate", 0.7, "Detected moderate risk indicators or symptom evidence.")
    return ClassificationResult("unknown", 0.45, "Insufficient signal to infer severity confidently.")


def classify_urgency(text: str, red_flags: list[str], risk_level: str) -> ClassificationResult:
    if red_flags or risk_level.lower() == "high" or any(has_affirmed_term(text, term) for term in URGENT_TERMS):
        return ClassificationResult("high", 0.9, "Red-flag or urgent-risk indicators detected.")
    if risk_level.lower() in {"moderate", "uncertain"}:
        return ClassificationResult("moderate", 0.68, "Follow-up advised due to moderate/uncertain risk profile.")
    return ClassificationResult("low", 0.75, "No urgent narrative or rule-based escalation indicators detected.")
