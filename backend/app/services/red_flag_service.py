from app.services.nlp_negation_service import has_affirmed_term


RED_FLAG_RULES = {
    "rapidly_spreading": [
        "rapidly spreading",
        "spreading fast",
        "spreading quickly",
        "spread very fast",
        "spreading or changing quickly",
    ],
    "fever_with_skin_issue": [
        "fever",
        "high temperature",
        "chills",
    ],
    "severe_pain": [
        "severe pain",
        "very painful",
        "unbearable pain",
        "extreme pain",
    ],
    "pus_or_infection": [
        "pus",
        "oozing",
        "yellow discharge",
        "green discharge",
        "infected",
    ],
    "bleeding_lesion": [
        "bleeding",
        "bleeding mole",
        "bleeding spot",
        "bleeding lesion",
        "bleeding skin",
    ],
    "changing_mole": [
        "changing mole",
        "mole changed",
        "irregular mole",
        "mole getting bigger",
        "mole changing color",
    ],
    "breathing_or_face_swelling": [
        "difficulty breathing",
        "shortness of breath",
        "swollen face",
        "face swelling",
        "swollen lips",
        "lip swelling",
    ],
    "open_wound": [
        "open wound",
        "deep wound",
        "skin ulcer",
        "ulcer",
    ],
}


HIGH_RISK_DISEASES = {
    "Skin Cancer",
    "Melanoma Warning Sign",
}


MODERATE_RISK_DISEASES = {
    "Eczema",
    "Psoriasis",
    "Rosacea",
    "Bullous",
    "Drug Eruption",
    "Vasculitis",
    "Lupus",
    "Tinea",
    "Candidiasis",
}


def detect_red_flags(
    symptoms_text: str,
    medical_history: str | None = None
) -> list[str]:
    combined_text = "\n".join(
        [symptoms_text or "", medical_history or ""]
    ).strip().lower()

    found_flags = []

    for flag_name, keywords in RED_FLAG_RULES.items():
        for keyword in keywords:
            if has_affirmed_term(combined_text, keyword):
                found_flags.append(flag_name)
                break

    return sorted(list(set(found_flags)))


def calculate_risk_level(
    predicted_disease: str,
    disease_confidence: float,
    red_flags: list[str],
    inferred_severity: str | None,
    urgency_class: str | None = None,
) -> str:
    if red_flags or (urgency_class or "").strip().lower() == "high":
        return "High"

    if predicted_disease in HIGH_RISK_DISEASES:
        return "High"

    if inferred_severity == "severe":
        return "High"

    if predicted_disease in MODERATE_RISK_DISEASES:
        if disease_confidence >= 0.50:
            return "Moderate"

    if inferred_severity == "moderate":
        return "Moderate"

    if disease_confidence < 0.50:
        return "Uncertain"

    return "Low to Moderate"


def build_global_skin_safety_note() -> str:
    """
    Inclusive safety guidance across diverse skin types and tones.
    """
    return (
        " Avoid using steroid-mixed creams or over-the-counter combination creams without proper medical guidance, "
        "as they can worsen skin conditions and cause long-term damage. "
        "Avoid unverified bleaching/lightening products, as they may irritate skin and lead to pigmentation issues. "
        "On melanin-rich skin, irritation or inflammation may lead to dark marks (post-inflammatory hyperpigmentation), "
        "so avoid aggressive treatments and harsh products."
    )


def generate_doctor_warning(
    risk_level: str,
    red_flags: list[str],
    predicted_disease: str
) -> str:
    if risk_level == "High":
        return (
            "Some symptoms or prediction results may require urgent medical attention. "
            "Please consult a dermatologist or qualified doctor as soon as possible."
            + build_global_skin_safety_note()
        )

    if risk_level == "Moderate":
        return (
            "Please monitor the condition carefully. Consult a dermatologist if symptoms persist, "
            "spread, become painful, or do not improve."
            + build_global_skin_safety_note()
        )

    if risk_level == "Uncertain":
        return (
            "The prediction confidence is low or uncertain. Please upload a clearer image or consult "
            "a dermatologist for proper evaluation."
            + build_global_skin_safety_note()
        )

    return (
        "This result is AI-based support only. Consult a dermatologist if symptoms worsen, spread, "
        "become painful, or persist."
        + build_global_skin_safety_note()
    )
