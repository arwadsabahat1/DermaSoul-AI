"""Synthetic inputs and results for control-flow tests, not model-accuracy claims."""
import random
import time
from io import BytesIO
from PIL import Image


def photo_bytes():
    generator = random.Random(42)
    content = bytes(max(0, min(255, base + generator.randint(-30, 30)))
                    for _ in range(256 * 256) for base in (195, 145, 115))
    output = BytesIO()
    Image.frombytes("RGB", (256, 256), content).save(output, format="PNG")
    return output.getvalue()


def synthetic_result(payload):
    return {
        "message": "Synthetic analysis completed.", "symptoms": payload["symptoms"],
        "duration": payload.get("duration"), "severity": payload.get("severity"), "medical_history": payload.get("medical_history"),
        "skin_tone": payload.get("skin_tone"), "fitzpatrick_type": payload.get("fitzpatrick_type"), "ethnicity_region": payload.get("ethnicity_region"),
        "melanin_context_note": "Synthetic context", "skin_tone_considerations": [], "blur_score": 50.0, "skin_check": {},
        "predicted_disease": "Eczema", "disease_confidence": .7, "disease_confidence_level": "Moderate",
        "predicted_skin_type": "Dry", "skin_type_confidence": .8, "skin_type_confidence_level": "High",
        "extracted_symptoms": ["itching"], "symptom_keyword_hits": {}, "clinical_entities": [], "negated_entities": [],
        "inferred_severity": "mild", "severity_rationale": "Synthetic context", "severity_confidence": .5,
        "urgency_class": "low", "urgency_confidence": .5, "urgency_rationale": "Synthetic context", "followup_candidates": [], "nlp_model_version": "test-only",
        "red_flags": [], "risk_level": "Moderate", "doctor_warning": "Educational information; consult a dermatologist.",
        "assessment_summary": "Synthetic assessment for testing.", "condition_explanation": "Synthetic explanation", "symptom_context": "Synthetic context", "skin_type_context": "Synthetic context",
        "general_care_guidance": [], "otc_support_guidance": [], "what_to_avoid": [], "safety_precautions": [],
        "when_to_seek_doctor": "Seek medical care if symptoms worsen.", "professional_note": "Consult a clinician.", "ai_limitations": "Not a diagnosis.",
        "retrieved_knowledge": [], "knowledge_sources": [], "recommendations": [], "recommendation_safety_note": "Synthetic test", "allergy_filter_applied": False,
        "retrieval_trace": [], "retrieval_confidence": 0.0, "retrieval_status": {}, "retrieval_metrics": {},
        "llm_differential_notes": [], "llm_next_steps": [], "llm_followup_questions": [], "referred_dermatologists": [],
    }


def synthetic_processor(db, user, payload, content):
    time.sleep(.25)
    return synthetic_result(payload)
