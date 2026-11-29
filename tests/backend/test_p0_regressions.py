"""Regression cases reproduced during the P0 review; no database or model downloads."""

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from reportlab.platypus import Paragraph, Table

from app.models.consultation import Consultation
from app.models.product import Product
from app.routers import dermatologist_router
from app.services import nlp_entities_service
from app.services.nlp_pipeline import refresh_urgency, run_nlp_pipeline
from app.services.pdf_report_service import PDFReportGenerator
from app.services.recommendation_service import generate_safe_recommendations, load_safe_otc_products
from app.services.red_flag_service import calculate_risk_level, detect_red_flags


def assess(text, severity="unknown"):
    flags = detect_red_flags(text)
    with mock.patch.object(nlp_entities_service, "_model_entities", return_value=None):
        result = run_nlp_pipeline(
            symptoms_text=text, medical_history=None, supplied_duration=None,
            supplied_severity=severity, risk_level="Uncertain", red_flags=flags,
        )
    risk = calculate_risk_level("Acne", 0.9, flags, result["inferred_severity"])
    refresh_urgency(result, text=text, red_flags=flags, risk_level=risk)
    return result, flags, risk


class TriageRegressionTests(unittest.TestCase):
    def test_denied_urgent_symptoms_do_not_escalate(self):
        result, flags, risk = assess("Itchy rash; no bleeding and no difficulty breathing", "mild")
        self.assertEqual(flags, [])
        self.assertNotEqual(result["inferred_severity"], "severe")
        self.assertNotEqual(result["urgency_class"], "high")
        self.assertNotEqual(risk, "High")

    def test_unknown_or_mild_input_cannot_hide_affirmed_bleeding(self):
        for severity in ("unknown", "mild", None):
            with self.subTest(severity=severity):
                result, flags, risk = assess("My skin is bleeding", severity)
                self.assertEqual(result["inferred_severity"], "severe")
                self.assertIn("bleeding_lesion", flags)
                self.assertEqual((risk, result["urgency_class"]), ("High", "high"))

    def test_actual_frontend_change_pattern_escalates(self):
        result, flags, risk = assess("Itchy rash\nRecent pattern: spreading or changing quickly.")
        self.assertIn("rapidly_spreading", flags)
        self.assertEqual((risk, result["urgency_class"]), ("High", "high"))

    def test_negation_stops_at_contrast(self):
        result, _, _ = assess("No pain but burning rash on my arm")
        self.assertIn("pain", result["negated_entities"])
        self.assertIn("burning", result["extracted_symptoms"])
        self.assertIn("rash", result["extracted_symptoms"])
        self.assertNotIn("pain", result["extracted_symptoms"])

    def test_positive_repeated_mention_survives_negated_mention(self):
        result, _, _ = assess("No pain on my arm, but pain on my leg")
        self.assertIn("pain", result["extracted_symptoms"])

    def test_model_merge_keeps_both_symptom_mentions(self):
        text = "No pain, but pain on my leg"
        entity = dict(text="pain", label="SYMPTOM", normalized="pain", confidence=0.9,
                      start=3, end=7, source="model")
        with mock.patch.object(nlp_entities_service, "_model_entities", return_value=[entity]):
            result = run_nlp_pipeline(
                symptoms_text=text, medical_history=None, supplied_duration=None,
                supplied_severity=None, risk_level="Uncertain", red_flags=[],
            )
        self.assertIn("pain", result["extracted_symptoms"])

    def test_urgent_class_cannot_leave_risk_low_even_without_other_flags(self):
        self.assertEqual(calculate_risk_level("Acne", 0.9, [], "mild", urgency_class="high"), "High")

    def test_negation_does_not_cross_from_symptoms_into_history(self):
        self.assertIn("pus_or_infection", detect_red_flags("No pain", "Pus is present"))

    def test_denied_severity_words_do_not_raise_the_result(self):
        result, flags, risk = assess("No severe pain and no bleeding", "mild")
        self.assertEqual((result["inferred_severity"], flags, result["urgency_class"]), ("mild", [], "low"))
        self.assertEqual(risk, "Low to Moderate")

    def test_whole_words_do_not_match_pus_inside_lupus_or_push(self):
        for text in ("I have lupus and a rash", "I push the door", "No pus but a rash"):
            with self.subTest(text=text):
                self.assertNotIn("pus_or_infection", detect_red_flags(text))
        self.assertIn("pus_or_infection", detect_red_flags("No pus before, but pus is present now"))


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def order_by(self, *_):
        return self

    def all(self):
        return self.rows


class _DB:
    def __init__(self, rows):
        self.rows = rows

    def query(self, *_):
        return _Query(self.rows)


class ProductPolicyRegressionTests(unittest.TestCase):
    def recommend(self, products, disease="Acne", flags=None, allergies=None):
        return generate_safe_recommendations(
            predicted_disease=disease, predicted_skin_type="normal", risk_level="Moderate",
            red_flags=flags or [], known_allergies_text=allergies,
            max_recommendations=100, db=_DB(products),
        )["recommendations"]

    def seeded(self, item):
        return Product(
            id="db-" + item["id"], name=item["category"],
            category=item["product_type"].replace("_", "-"),
            supported_conditions=", ".join(item["recommended_for_conditions"]),
            suitable_skin_types="normal", avoid_if_allergic_to=None,
            contraindications="Additional catalog caution.",
        )

    def test_database_copies_cannot_bypass_any_curated_exclusion(self):
        for item in load_safe_otc_products():
            product = self.seeded(item)
            for disease in item.get("avoid_for_conditions", []):
                with self.subTest(product=product.name, disease=disease):
                    self.assertFalse(any(r["category"] in (product.category, product.name)
                                         for r in self.recommend([product], disease=disease)))
            for flag in item.get("avoid_if_red_flags", []):
                with self.subTest(product=product.name, flag=flag):
                    self.assertFalse(any(r["category"] in (product.category, product.name)
                                         for r in self.recommend([product], flags=[flag])))

    def test_database_copy_retains_curated_allergy_exclusions(self):
        item = next(p for p in load_safe_otc_products() if p["id"] == "salicylic_acid_low_strength")
        product = self.seeded(item)
        recs = self.recommend([product], allergies="aspirin")
        self.assertFalse(any(r["category"] in (product.category, product.name) for r in recs))

    def test_unreviewed_database_product_cannot_assume_supportive_safety(self):
        product = Product(id="unknown", name="Unreviewed active", category="moisturizer",
                          supported_conditions="Acne", suitable_skin_types="normal")
        self.assertFalse(any(r["category"] == "moisturizer" for r in self.recommend([product])))

    def test_reviewed_product_identity_purpose_and_both_cautions_survive_once(self):
        item = load_safe_otc_products()[0]
        recs = self.recommend([self.seeded(item)])
        matches = [r for r in recs if r["category"] == item["category"]]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["purpose"], item["purpose"])
        self.assertIn(item["safety_note"], matches[0]["safety_note"])
        self.assertIn("Additional catalog caution.", matches[0]["safety_note"])

    def test_skin_type_alone_cannot_recommend_an_active_for_an_unrelated_condition(self):
        recs = self.recommend([], disease="Moles")
        self.assertFalse(any(r["product_type"] in {"otc_active", "pharmacist_guided_otc"} for r in recs))


class DirectoryPrivacyRegressionTests(unittest.TestCase):
    def test_normal_directory_omits_notes_and_admin_can_still_edit_them(self):
        app = FastAPI()
        app.include_router(dermatologist_router.router)
        user = SimpleNamespace(role="user")
        app.dependency_overrides[dermatologist_router.get_current_user] = lambda: user
        app.dependency_overrides[dermatologist_router.get_db] = lambda: None
        now = datetime.now()
        doctor = dict(id="doctor", full_name="Dr Example", notes="PRIVATE ADMIN NOTE",
                      is_active=True, created_at=now, updated_at=now)
        with mock.patch.object(dermatologist_router, "list_dermatologists", return_value=[doctor]):
            with TestClient(app) as client:
                response = client.get("/api/dermatologists")
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("notes", response.json()[0])
                self.assertEqual(client.get("/api/dermatologists/admin").status_code, 403)
                user.role = "admin"
                response = client.get("/api/dermatologists/admin")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()[0]["notes"], doctor["notes"])


def section_text(elements):
    values = []
    for element in elements:
        if isinstance(element, Paragraph):
            values.append(element.getPlainText())
        elif isinstance(element, Table):
            for row in element._cellvalues:
                values.append(section_text(row))
    return " ".join(values)


class PdfAccuracyRegressionTests(unittest.TestCase):
    def test_real_recommendation_fields_and_full_caution_are_rendered(self):
        note = "Avoid broken skin. " + "Keep this full caution visible. " * 8
        consultation = Consultation(
            recommendations=[dict(category="Gentle cleanser", product_type="supportive_skincare",
                                  purpose="Cleanses without scrubbing.", safety_note=note)],
            allergy_filter_applied="False",
        )
        elements = PDFReportGenerator()._create_recommendations_section(consultation)
        text = section_text(elements)
        for expected in ("Gentle cleanser", "Cleanses without scrubbing.", note.strip()):
            self.assertIn(expected, text)
        for invented in ("Unknown", "Suitable treatment option", "All types", "Products filtered"):
            self.assertNotIn(invented, text)

    def test_string_false_never_claims_allergy_screening(self):
        for value in ("False", "false", "None", "", None):
            text = section_text(PDFReportGenerator()._create_recommendations_section(Consultation(
                recommendations=[dict(category="Cleanser", purpose="Gentle care")],
                allergy_filter_applied=value,
            )))
            self.assertNotIn("filtered based on", text)
            self.assertNotIn("Allergy screening was applied", text)

    def test_true_flag_reports_historical_screening_without_current_profile_claims(self):
        text = section_text(PDFReportGenerator()._create_recommendations_section(Consultation(
            recommendations=[dict(category="Cleanser", purpose="Gentle care")],
            allergy_filter_applied="True",
        )))
        self.assertIn("Allergy screening was applied", text)
        self.assertNotIn("None recorded", text)


if __name__ == "__main__":
    unittest.main()
