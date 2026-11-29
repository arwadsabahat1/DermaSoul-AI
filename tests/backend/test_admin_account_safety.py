"""Admin survival and account cleanup, using disposable databases and real auth."""
import os
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment, TEST_PASSWORD
from session_helpers import SessionTestClient
from app.models import User, Consultation
from app.models.auth_session import AuthSession
from app.services.auth_service import delete_user_account
from app.services.admin_account_service import update_account_status


class AdminAccountSafetyTests(unittest.TestCase):
    def setUp(self):
        self.environment = IsolatedEnvironment(postgres_url=os.environ.get("DERMASOUL_TEST_POSTGRES"), users=0, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.client = SessionTestClient(self.environment.app)
        self.addCleanup(self.client.close)
        with self.environment.sessions() as db:
            db.add(Consultation(id="admin-assessment", user_id="admin", image_filename="admin.png",
                symptoms="Synthetic admin symptoms", predicted_disease="Eczema", disease_confidence=.7,
                disease_confidence_level="Moderate", predicted_skin_type="Dry", skin_type_confidence=.8,
                skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic guidance"))
            db.commit()
        self.photo = self.environment.root / "uploads/admin.png"
        self.photo.write_bytes((self.environment.root / "uploads/sample.png").read_bytes())
        self.login()

    def login(self, name="admin"):
        response = self.client.post("/api/auth/login", json={"email": name + "@example.org", "password": TEST_PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)

    def second_admin(self, active=True):
        with self.environment.sessions() as db:
            other = db.get(User, "other"); other.role = "admin"; other.is_active = active; db.commit()

    def active_admins(self):
        with self.environment.sessions() as db:
            return db.query(User).filter_by(role="admin", is_active=True).count()

    def test_last_admin_deletion_keeps_account_sessions_records_and_photo(self):
        before_photo = self.photo.read_bytes()
        with self.environment.sessions() as db:
            before_sessions = db.query(AuthSession).filter_by(user_id="admin").count()
        with mock.patch("app.services.auth_service.delete_uploaded_image") as delete:
            response = self.client.post("/api/auth/delete-account", json={"password": TEST_PASSWORD})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("Another active admin", response.json()["detail"])
        delete.assert_not_called()
        self.assertEqual(self.active_admins(), 1)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.photo.read_bytes(), before_photo)
        with self.environment.sessions() as db:
            self.assertIsNotNone(db.get(Consultation, "admin-assessment"))
            self.assertEqual(db.query(AuthSession).filter_by(user_id="admin").count(), before_sessions)

    def test_disabled_admin_does_not_count_as_replacement(self):
        self.second_admin(active=False)
        self.assertEqual(self.client.post("/api/auth/delete-account", json={"password": TEST_PASSWORD}).status_code, 409)
        self.assertEqual(self.active_admins(), 1)

    def test_wrong_password_is_rejected_without_deleting_anything(self):
        self.assertEqual(self.client.post("/api/auth/delete-account", json={"password": "IncorrectPassword!"}).status_code, 401)
        self.assertTrue(self.photo.exists())
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

    def test_admin_deletion_with_replacement_cleans_only_own_data(self):
        self.second_admin()
        self.assertEqual(self.client.post("/api/auth/delete-account", json={"password": TEST_PASSWORD}).status_code, 200)
        self.assertEqual(self.active_admins(), 1)
        self.assertFalse(self.photo.exists())
        self.assertTrue((self.environment.root / "uploads/sample.png").exists())
        with self.environment.sessions() as db:
            self.assertIsNone(db.get(User, "admin"))
            self.assertIsNone(db.get(Consultation, "admin-assessment"))
            self.assertIsNotNone(db.get(Consultation, "saved-assessment"))
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_patient_deletion_does_not_require_another_admin(self):
        self.login("patient")
        self.assertEqual(self.client.post("/api/auth/delete-account", json={"password": TEST_PASSWORD}).status_code, 200)
        self.assertEqual(self.active_admins(), 1)
        self.assertTrue(self.photo.exists())

    def test_self_disable_is_still_rejected_and_normal_status_changes_work(self):
        self.assertEqual(self.client.patch("/api/admin/users/admin/status?is_active=false").status_code, 400)
        for active in ("false", "true"):
            self.assertEqual(self.client.patch("/api/admin/users/patient/status?is_active=" + active).status_code, 200)
        self.second_admin()
        self.assertEqual(self.client.patch("/api/admin/users/other/status?is_active=false").status_code, 200)
        self.assertEqual(self.active_admins(), 1)

    def race(self, left, right):
        barrier = threading.Barrier(2, timeout=15)
        def run(operation):
            with self.environment.sessions() as db:
                actor = db.get(User, operation[1])
                barrier.wait()
                try:
                    if operation[0] == "delete":
                        delete_user_account(db, actor, TEST_PASSWORD)
                    else:
                        update_account_status(db, operation[2], False, actor)
                    return 200
                except HTTPException as error:
                    db.rollback()
                    return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, (left, right)))

    def test_simultaneous_self_deletions_leave_exactly_one_admin(self):
        self.second_admin()
        results = self.race(("delete", "admin"), ("delete", "other"))
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(self.active_admins(), 1)

    def test_simultaneous_cross_disable_rechecks_waiting_actor(self):
        self.second_admin()
        results = self.race(("disable", "admin", "other"), ("disable", "other", "admin"))
        self.assertEqual(sorted(results), [200, 403])
        self.assertEqual(self.active_admins(), 1)

    def test_deletion_racing_disable_cannot_remove_both_admins(self):
        self.second_admin()
        results = self.race(("delete", "admin"), ("disable", "other", "admin"))
        self.assertTrue(all(result in {200, 404} for result in results), results)
        self.assertEqual(self.active_admins(), 1)

    def test_deletion_racing_other_admin_disable_preserves_remaining_admin(self):
        self.second_admin()
        results = self.race(("delete", "admin"), ("disable", "admin", "other"))
        self.assertEqual(sorted(results), [200, 403] if 403 in results else [200, 409])
        self.assertEqual(self.active_admins(), 1)
