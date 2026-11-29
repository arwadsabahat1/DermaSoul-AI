"""Real auth, conditional saves and concurrent updates in disposable storage."""
import os
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment
from session_helpers import SessionTestClient, session_headers
from app.models import Profile, User


class ProfileConflictTests(unittest.TestCase):
    def setUp(self):
        self.environment = IsolatedEnvironment(postgres_url=os.environ.get("DERMASOUL_TEST_POSTGRES"), users=0, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.client = SessionTestClient(self.environment.app)
        self.addCleanup(self.client.close)
        self.auth = session_headers(self.environment.sessions, "patient")

    def get(self, headers=None):
        response = self.client.get("/api/profile/me", headers=headers or self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save(self, value, revision=None, headers=None):
        return self.client.put("/api/profile/me", json=value, headers={**(headers or self.auth),
            **({"If-Match": '"' + revision + '"'} if revision is not None else {})})

    def test_revision_is_stable_for_reads_and_changes_on_save(self):
        first = self.get()
        self.assertRegex(first["revision"], r"^[a-f0-9]{64}$")
        self.assertEqual(self.get()["revision"], first["revision"])
        response = self.save({"known_allergies": " Synthetic allergy "}, first["revision"])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["known_allergies"], "Synthetic allergy")
        self.assertNotEqual(response.json()["revision"], first["revision"])

    def test_missing_revision_cannot_bypass_protection(self):
        original = self.get()
        self.assertEqual(self.save({"known_allergies": "Overwrite"}).status_code, 428)
        self.assertEqual(self.get(), original)

    def test_stale_full_form_cannot_erase_newer_allergy(self):
        stale = self.get()
        self.assertEqual(self.save({"known_allergies": "Synthetic allergy"}, stale["revision"]).status_code, 200)
        stale["phone"] = "5550101"
        rejected = self.save(stale, stale["revision"])
        self.assertEqual(rejected.status_code, 412, rejected.text)
        latest = self.get()
        self.assertEqual(latest["known_allergies"], "Synthetic allergy")
        self.assertIsNone(latest["phone"])

    def test_load_latest_then_save_preserves_other_changes(self):
        old = self.get()
        self.save({"known_allergies": "Synthetic allergy"}, old["revision"])
        self.assertEqual(self.save({"phone": "5550101"}, old["revision"]).status_code, 412)
        current = self.get()
        self.assertEqual(self.save({"phone": "5550101"}, current["revision"]).status_code, 200)
        self.assertEqual(self.get()["known_allergies"], "Synthetic allergy")

    def test_wildcard_weak_and_malformed_conditions_are_rejected(self):
        original = self.get()
        for token in ("*", 'W/"' + original["revision"] + '"', original["revision"], '"' + "0" * 64 + '"'):
            response = self.client.put("/api/profile/me", json={"phone": "5550101"}, headers={**self.auth, "If-Match": token})
            self.assertEqual(response.status_code, 412, response.text)
        self.assertEqual(self.get(), original)

    def test_another_users_revision_does_not_authorize_a_save(self):
        other_auth = session_headers(self.environment.sessions, "other")
        other = self.get(other_auth)
        self.assertEqual(self.save({"known_allergies": "Overwrite"}, other["revision"]).status_code, 412)
        self.assertIsNone(self.get()["known_allergies"])

    def test_invalid_gender_rolls_back_all_profile_fields(self):
        old = self.get()
        response = self.save({"full_name": "Unexpected name", "gender": "invalid"}, old["revision"])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get(), old)

    def test_body_cannot_change_owner_or_privileges(self):
        old = self.get()
        response = self.save({"phone": "5550101", "user_id": "other", "role": "admin"}, old["revision"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user_id"], "patient")
        with self.environment.sessions() as db: self.assertEqual(db.get(User, "patient").role, "user")

    def test_simultaneous_updates_using_same_revision_allow_only_one_save(self):
        revision = self.get()["revision"]
        barrier = threading.Barrier(2, timeout=10)
        def save(value):
            with SessionTestClient(self.environment.app) as client:
                barrier.wait()
                response = client.put("/api/profile/me", json={"known_allergies": value}, headers={**self.auth, "If-Match": '"' + revision + '"'})
                return response.status_code
        with ThreadPoolExecutor(max_workers=2) as pool: results = list(pool.map(save, ("Synthetic allergy alpha", "Synthetic allergy beta")))
        self.assertEqual(sorted(results), [200, 412])
        self.assertIn(self.get()["known_allergies"], {"Synthetic allergy alpha", "Synthetic allergy beta"})

    def test_concurrent_first_reads_create_one_profile(self):
        other_auth = session_headers(self.environment.sessions, "other")
        barrier = threading.Barrier(2, timeout=10)
        def read(_):
            with SessionTestClient(self.environment.app) as client:
                barrier.wait()
                response = client.get("/api/profile/me", headers=other_auth)
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()
        with ThreadPoolExecutor(max_workers=2) as pool: replies = list(pool.map(read, range(2)))
        self.assertEqual(replies[0], replies[1])
        with self.environment.sessions() as db: self.assertEqual(db.query(Profile).filter_by(user_id="other").count(), 1)
