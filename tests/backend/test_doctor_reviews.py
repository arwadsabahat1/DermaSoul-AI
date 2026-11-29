"""Patient/doctor boundaries, durable notifications and non-destructive review workflow.

All records, files and email delivery are isolated from the configured live database.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from session_helpers import SessionTestClient as TestClient, session_headers
from PIL import Image
from sqlalchemy import create_engine, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.middleware.request_limits import RequestLimitsMiddleware
from app.models import Consultation, Dermatologist, Profile, User
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.routers import auth_router, consultation_router, dermatologist_router, doctor_review_router
from app.scripts.migrate_doctor_reviews import migrate
from app.services import review_notification_service as notifications
from app.services.request_limit_service import DatabaseRateLimiter
from app.utils.security import hash_password


@compiles(JSONB, "sqlite")
def sqlite_jsonb_for_review_tests(_type, _compiler, **_kwargs):
    return "JSON"


class DoctorReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = hash_password("ExistingPassword123!")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = create_engine("sqlite:///" + str(Path(self.temp.name) / "reviews.sqlite"), connect_args={"check_same_thread": False})
        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        self.app = FastAPI()
        self.app.state.rate_limiter = DatabaseRateLimiter(self.sessions)
        self.app.add_middleware(RequestLimitsMiddleware)
        for router in (auth_router.router, consultation_router.router, dermatologist_router.router, doctor_review_router.router):
            self.app.include_router(router)
        def isolated_db():
            with self.sessions() as db:
                yield db
        self.app.dependency_overrides[get_db] = isolated_db
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        for target, attribute, value in ((settings, "UPLOAD_DIR", self.temp.name), (settings, "SMTP_ENABLED", True),
                                         (notifications, "SessionLocal", self.sessions)):
            patcher = mock.patch.object(target, attribute, value)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(notifications, "send_email", return_value=True)
        self.mail = patcher.start(); self.addCleanup(patcher.stop)
        with self.sessions() as db:
            for name in ("patient", "other", "doctor", "doctor2", "admin"):
                db.add(User(id=name, email=f"{name}@example.org", hashed_password=self.password_hash,
                            role="admin" if name == "admin" else "user", is_active=True))
            db.flush()
            db.add(Profile(user_id="patient", full_name="Patient Display", medical_history="PRIVATE PROFILE NOT SHARED"))
            for index in (1, 2):
                db.add(Dermatologist(id=f"doc{index}", full_name=f"Dr Review {index}", notes="ADMIN PRIVATE NOTE", is_active=True))
            db.add(self.consultation("case1"))
            db.add(self.consultation("unshared"))
            db.add(self.consultation("othercase", "other"))
            db.commit()
        Image.new("RGB", (8, 8), "teal").save(Path(self.temp.name) / "case1.png")
        self.assertEqual(self.approve().status_code, 200)
        self.assertEqual(self.approve("doc2", "doctor2").status_code, 200)
        self.mail.reset_mock()

    def consultation(self, case_id, owner="patient"):
        return Consultation(id=case_id, user_id=owner, symptoms="Itching on forearm", duration="2 weeks", severity="mild",
                            medical_history="History shared for this case", image_filename="case1.png",
                            predicted_disease="Eczema", disease_confidence=0.72, disease_confidence_level="Moderate",
                            predicted_skin_type="Dry", skin_type_confidence=0.8, skin_type_confidence_level="High",
                            risk_level="Moderate", doctor_warning="Seek medical advice if symptoms persist.",
                            trace_id="INTERNAL TRACE NOT SHARED", referral_note="Existing referral preserved")

    def headers(self, user):
        if not hasattr(self, "_session_headers"):
            self._session_headers = {}
        if user not in self._session_headers:
            self._session_headers[user] = session_headers(self.sessions, user)
        return self._session_headers[user]

    def approve(self, doctor="doc1", user="doctor", actor="admin", **extra):
        data = {"dermatologist_id": doctor, "account_email": f"{user}@example.org",
                "credential_reference": "Verified professional registration and account ownership", "credentials_verified": True}
        return self.client.post("/api/doctor-reviews/admin/access", headers=self.headers(actor), json={**data, **extra})

    def create(self, actor="patient", **extra):
        return self.client.post("/api/doctor-reviews/cases", headers=self.headers(actor), json={
            "consultation_id": "case1", "dermatologist_id": "doc1", "patient_message": "Please review my symptoms.", "consent": True, **extra})

    def publish(self, case_id, actor="doctor", **extra):
        return self.client.post(f"/api/doctor-reviews/cases/{case_id}/review", headers=self.headers(actor), json={
            "assessment": "Clinical assessment from the reviewing doctor.", "advice": "Arrange an in-person assessment if this persists.",
            "follow_up": "Contact the clinic for follow-up.", **extra})

    def test_complete_flow_preserves_ai_record_roles_passwords_and_other_cases(self):
        with self.sessions() as db:
            before = dict(db.execute(text("SELECT * FROM consultations WHERE id='case1'")).mappings().one())
            users_before = list(db.execute(text("SELECT id,role,hashed_password,token_version FROM users ORDER BY id")))
        created = self.create(); self.assertEqual(created.status_code, 201, created.text)
        case_id = created.json()["id"]
        self.assertEqual(self.publish(case_id).status_code, 200)
        patient = self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("patient"))
        self.assertEqual(patient.status_code, 200)
        self.assertEqual(patient.json()["status"], "reviewed")
        self.assertIn("Clinical assessment", patient.json()["assessment"])
        with self.sessions() as db:
            after = dict(db.execute(text("SELECT * FROM consultations WHERE id='case1'")).mappings().one())
            self.assertEqual(before, after)
            self.assertEqual(users_before, list(db.execute(text("SELECT id,role,hashed_password,token_version FROM users ORDER BY id"))))
            self.assertEqual(db.query(Consultation).count(), 3)
            self.assertEqual(db.query(ReviewNotification).count(), 2)
        self.assertEqual(self.mail.call_count, 2)

    def test_only_explicitly_shared_case_and_selected_fields_are_exposed(self):
        case_id = self.create().json()["id"]
        detail = self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("doctor"))
        self.assertEqual(detail.status_code, 200)
        for private in ("PRIVATE PROFILE", "INTERNAL TRACE", "ADMIN PRIVATE NOTE", "hashed_password", "doctor_user_id", "patient_id"):
            self.assertNotIn(private, detail.text)
        self.assertNotIn("image_filename", detail.json()["consultation"])
        self.assertEqual(detail.json()["consultation"]["medical_history"], "History shared for this case")
        for actor in ("other", "doctor2", "admin"):
            self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers(actor)).status_code, 404)
            self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}/image", headers=self.headers(actor)).status_code, 404)
        self.assertEqual(self.client.get("/api/consultations/case1", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.get("/api/consultations/unshared/image", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.get("/api/consultations/case1/download-pdf", headers=self.headers("doctor")).status_code, 404)
        received = self.client.get("/api/doctor-reviews/cases?scope=received", headers=self.headers("doctor")).json()
        self.assertEqual([row["id"] for row in received["items"]], [case_id])

    def test_shared_image_requires_the_patient_or_assigned_active_doctor(self):
        case_id = self.create().json()["id"]
        for actor in ("patient", "doctor"):
            response = self.client.get(f"/api/doctor-reviews/cases/{case_id}/image", headers=self.headers(actor))
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["cache-control"])
        self.assertIn(self.client.get(f"/api/doctor-reviews/cases/{case_id}/image").status_code, (401, 403))

    def test_consent_and_verified_credentials_are_required_without_mass_assignment(self):
        for extra in ({"consent": False}, {"status": "reviewed"}, {"doctor_user_id": "other"}):
            self.assertEqual(self.create(**extra).status_code, 422)
        self.assertEqual(self.approve(credentials_verified=False).status_code, 422)
        self.assertEqual(self.approve(actor="patient").status_code, 403)
        self.assertEqual(self.approve(user="unknown").status_code, 400)
        self.assertEqual(self.approve("doc1", "doctor2").status_code, 409)
        self.assertEqual(self.approve("doc2", "doctor").status_code, 409)
        self.mail.assert_not_called()

    def test_other_patients_consultations_cannot_be_shared(self):
        self.assertEqual(self.create(consultation_id="othercase").status_code, 404)
        self.assertEqual(self.create(actor="other").status_code, 404)
        self.mail.assert_not_called()

    def test_duplicate_request_is_rejected_without_another_notification(self):
        self.assertEqual(self.create().status_code, 201)
        self.assertEqual(self.create().status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.query(DoctorReview).count(), 1)
            self.assertEqual(db.query(ReviewNotification).count(), 1)
        self.assertEqual(self.mail.call_count, 1)

    def test_only_assigned_doctor_can_publish_and_feedback_is_immutable(self):
        case_id = self.create().json()["id"]
        self.assertEqual(self.publish(case_id, "patient").status_code, 403)
        for actor in ("doctor2", "other", "admin"):
            self.assertEqual(self.publish(case_id, actor).status_code, 404)
        self.assertEqual(self.publish(case_id, assessment="   ").status_code, 422)
        self.assertEqual(self.publish(case_id).status_code, 200)
        self.assertEqual(self.publish(case_id, advice="Attempt to replace the published feedback.").status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="review_received").count(), 1)

    def test_patient_can_withdraw_before_review_and_doctor_immediately_loses_access(self):
        case_id = self.create().json()["id"]
        url = f"/api/doctor-reviews/cases/{case_id}"
        self.assertEqual(self.client.post(url + "/withdraw", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.post(url + "/withdraw", headers=self.headers("patient")).status_code, 200)
        self.assertEqual(self.client.get(url, headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.get(url + "/image", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.publish(case_id).status_code, 404)
        self.assertEqual(self.client.get("/api/doctor-reviews/cases?scope=received", headers=self.headers("doctor")).json()["total"], 0)
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual(self.client.get("/api/consultations/case1", headers=self.headers("patient")).status_code, 200)

    def test_withdrawing_after_review_preserves_the_patients_feedback(self):
        case_id = self.create().json()["id"]
        self.publish(case_id)
        self.client.post(f"/api/doctor-reviews/cases/{case_id}/withdraw", headers=self.headers("patient"))
        response = self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("patient"))
        self.assertEqual(response.json()["status"], "withdrawn")
        self.assertIsNotNone(response.json()["assessment"])

    def test_revocation_removes_doctor_access_without_changing_login_or_roles(self):
        case_id = self.create().json()["id"]
        with self.sessions() as db:
            access_id = db.query(DoctorAccess).filter_by(user_id="doctor").one().id
        response = self.client.delete(f"/api/doctor-reviews/admin/access/{access_id}", headers=self.headers("admin"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.get("/api/doctor-reviews/cases?scope=received", headers=self.headers("doctor")).status_code, 403)
        self.assertEqual(self.create(consultation_id="unshared").status_code, 409)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers("doctor")).json()["role"], "user")
        self.assertEqual(self.approve().status_code, 200)
        self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("doctor")).status_code, 200)

    def test_inactive_listing_and_disabled_account_block_doctor_access(self):
        case_id = self.create().json()["id"]
        with self.sessions() as db:
            db.get(Dermatologist, "doc1").is_active = False; db.commit()
        self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.create(consultation_id="unshared").status_code, 409)
        with self.sessions() as db:
            db.get(Dermatologist, "doc1").is_active = True
            db.get(User, "doctor").is_active = False; db.commit()
        self.assertEqual(self.client.get(f"/api/doctor-reviews/cases/{case_id}", headers=self.headers("doctor")).status_code, 403)
        self.assertEqual(self.create(consultation_id="unshared").status_code, 409)

    def test_notifications_are_recipient_scoped_and_emails_contain_no_clinical_information(self):
        case_id = self.create().json()["id"]
        rows = self.client.get("/api/doctor-reviews/notifications", headers=self.headers("doctor")).json()["items"]
        self.assertEqual(len(rows), 1)
        event_id = rows[0]["id"]
        self.assertEqual(self.client.get("/api/doctor-reviews/notifications", headers=self.headers("other")).json()["total"], 0)
        self.assertEqual(self.client.post(f"/api/doctor-reviews/notifications/{event_id}/read", headers=self.headers("other")).status_code, 404)
        self.assertEqual(self.client.get("/api/doctor-reviews/workspace", headers=self.headers("doctor")).json()["unread_count"], 1)
        self.assertEqual(self.client.post(f"/api/doctor-reviews/notifications/{event_id}/read", headers=self.headers("doctor")).status_code, 200)
        self.assertEqual(self.client.get("/api/doctor-reviews/workspace", headers=self.headers("doctor")).json()["unread_count"], 0)
        body = self.mail.call_args.args[1]
        for secret in ("Eczema", "Itching", "Patient Display", "History shared", "Please review", ".png"):
            self.assertNotIn(secret, body)
        self.assertIn(f"/app/reviews/{case_id}", body)

    def test_email_outage_does_not_lose_request_or_review(self):
        self.mail.return_value = False
        case_id = self.create().json()["id"]
        self.assertEqual(self.publish(case_id).status_code, 200)
        with self.sessions() as db:
            self.assertEqual([row.email_status for row in db.query(ReviewNotification)], ["failed", "failed"])
            self.assertEqual(db.get(DoctorReview, case_id).status, "reviewed")

    def test_notifications_are_retained_when_email_is_disabled(self):
        with mock.patch.object(settings, "SMTP_ENABLED", False):
            self.assertEqual(self.create().status_code, 201)
        self.mail.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewNotification).one().email_status, "disabled")

    def test_queued_request_email_is_cancelled_if_patient_withdraws(self):
        with mock.patch.object(doctor_review_router, "deliver_review_notification"):
            case_id = self.create().json()["id"]
        self.client.post(f"/api/doctor-reviews/cases/{case_id}/withdraw", headers=self.headers("patient"))
        with self.sessions() as db:
            event_id = db.query(ReviewNotification).one().id
        notifications.deliver_review_notification(event_id)
        self.mail.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewNotification, event_id).email_status, "cancelled")

    def test_deleting_assessment_cascades_reviews_and_notifications(self):
        self.create()
        response = self.client.delete("/api/consultations/case1", headers=self.headers("patient"))
        self.assertEqual(response.status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.query(DoctorReview).count(), 0)
            self.assertEqual(db.query(ReviewNotification).count(), 0)
        self.assertFalse((Path(self.temp.name) / "case1.png").exists())

    def test_deleting_listing_with_feedback_is_blocked_and_disabling_is_supported(self):
        self.create()
        response = self.client.delete("/api/dermatologists/doc1", headers=self.headers("admin"))
        self.assertEqual(response.status_code, 409)
        response = self.client.put("/api/dermatologists/doc1", headers=self.headers("admin"), json={"is_active": False})
        self.assertEqual(response.status_code, 200)

    def test_removing_doctor_account_preserves_feedback_and_removes_access(self):
        case_id = self.create().json()["id"]
        self.publish(case_id)
        response = self.client.post("/api/auth/delete-account", headers=self.headers("doctor"), json={"password": "ExistingPassword123!"})
        self.assertEqual(response.status_code, 200)
        with self.sessions() as db:
            self.assertIsNone(db.get(DoctorReview, case_id).doctor_user_id)
            self.assertIsNotNone(db.get(DoctorReview, case_id).assessment)
            self.assertIsNone(db.query(DoctorAccess).filter_by(user_id="doctor").first())

    def test_patient_account_deletion_cascades_only_their_reviews(self):
        self.create()
        response = self.client.post("/api/auth/delete-account", headers=self.headers("patient"), json={"password": "ExistingPassword123!"})
        self.assertEqual(response.status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.query(DoctorReview).count(), 0)
            self.assertIsNotNone(db.get(Consultation, "othercase"))

    def test_rate_and_body_limits_apply_before_creating_cases(self):
        response = self.create(patient_message="x" * 70000)
        self.assertEqual(response.status_code, 413)
        for _ in range(10):
            self.assertEqual(self.create(consultation_id="missing").status_code, 404)
        self.assertEqual(self.create().status_code, 429)

    def test_public_directory_and_available_doctors_do_not_leak_account_credentials(self):
        for url in ("/api/dermatologists", "/api/doctor-reviews/available", "/api/doctor-reviews/workspace"):
            response = self.client.get(url, headers=self.headers("patient"))
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("credential_reference", response.text)
            self.assertNotIn("doctor@example.org", response.text)
        self.assertEqual(self.client.get("/api/doctor-reviews/admin/access", headers=self.headers("doctor")).status_code, 403)

    def test_migration_is_idempotent_and_does_not_change_existing_records(self):
        with self.engine.begin() as connection:
            before = list(connection.execute(text("SELECT id,email,role,hashed_password FROM users ORDER BY id")))
            migrate(connection); migrate(connection)
            self.assertEqual(before, list(connection.execute(text("SELECT id,email,role,hashed_password FROM users ORDER BY id"))))


if __name__ == "__main__":
    unittest.main()
