"""Admin (database) products must follow the same high-risk and red-flag rules as the curated product list."""

import unittest

from app.models.product import Product
from app.services.recommendation_service import generate_safe_recommendations, product_type_from_category


class _FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def order_by(self, *args):
        return self

    def all(self):
        return self.rows


class _FakeSession:
    def __init__(self, rows):
        self.rows = rows

    def query(self, model):
        return _FakeQuery(self.rows)


RETINOID = Product(id="db-retinoid", name="Adapalene 0.1% night gel", category="pharmacist-guided-otc",
                   supported_conditions="Acne", suitable_skin_types="oily")
ACTIVE = Product(id="db-active", name="Low-strength benzoyl peroxide acne product", category="otc-active",
                 supported_conditions="Acne", suitable_skin_types="oily")
CLEANSER = Product(id="db-cleanser", name="Gentle cleanser", category="supportive-skincare",
                   supported_conditions="Acne", suitable_skin_types="oily")


class ProductTypeMappingTests(unittest.TestCase):
    def test_categories_map_to_product_types(self):
        self.assertEqual(product_type_from_category("pharmacist-guided-otc"), "pharmacist_guided_otc")
        self.assertEqual(product_type_from_category("otc-active"), "otc_active")
        self.assertEqual(product_type_from_category("Preventive Skincare"), "preventive_skincare")
        self.assertEqual(product_type_from_category("cleanser"), "supportive_skincare")
        self.assertEqual(product_type_from_category(None), "supportive_skincare")


class DatabaseProductSafetyTests(unittest.TestCase):
    def _recommendations(self, risk_level, red_flags):
        result = generate_safe_recommendations(
            predicted_disease="Acne", predicted_skin_type="oily", risk_level=risk_level, red_flags=red_flags,
            db=_FakeSession([RETINOID, ACTIVE, CLEANSER]),
            max_recommendations=100,
        )
        return result["recommendations"]

    def test_high_risk_blocks_active_and_pharmacist_guided_database_products(self):
        recommendations = self._recommendations("High", [])
        types = {item["product_type"] for item in recommendations}
        self.assertNotIn("otc_active", types)
        self.assertNotIn("pharmacist_guided_otc", types)
        self.assertIn("Gentle cleanser", {item["category"] for item in recommendations})

    def test_red_flag_blocks_database_otc_actives(self):
        self.assertNotIn("otc_active", {item["product_type"] for item in
                                      self._recommendations("Low to Moderate", ["pus_or_infection"])})

    def test_reviewed_actives_remain_available_for_matching_low_risk_conditions(self):
        names = {item["category"] for item in self._recommendations("Low to Moderate", [])}
        self.assertIn(ACTIVE.name, names)
        self.assertIn(RETINOID.name, names)


if __name__ == "__main__":
    unittest.main()
