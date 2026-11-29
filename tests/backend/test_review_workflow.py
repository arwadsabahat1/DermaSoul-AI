"""Isolated tests for review lifecycle, collaboration, scheduling, retries and audit privacy."""
import asyncio
import io
import json
import unittest
from datetime import timedelta
from unittest import mock

from PIL import Image
from sqlalchemy import text

import test_doctor_reviews as previous
from app.config import settings
from app.models import Consultation
from app.models.doctor_review import DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewQuestion, ReviewAddendum, ReviewProgress, ReviewAppointment, ReviewAudit
from app.routers import review_workflow_router
from app.services import review_notification_service as outbox, appointment_service
from app.services.doctor_review_service import now
from app.utils.security import hash_password


class ReviewWorkflowTests(unittest.TestCase):
    headers = previous.DoctorReviewTests.headers
    consultation = previous.DoctorReviewTests.consultation
    approve = previous.DoctorReviewTests.approve
    create = previous.DoctorReviewTests.create
    publish = previous.DoctorReviewTests.publish

    @classmethod
    def setUpClass(cls):
        cls.password_hash = hash_password("ExistingPassword123!")

    def setUp(self):
        previous.DoctorReviewTests.setUp(self)
        self.app.include_router(review_workflow_router.router)
        self.case_id = self.create().json()["id"]
        self.url = f"/api/doctor-reviews/cases/{self.case_id}"
        self.mail.reset_mock()

    def post(self, path, data=None, actor="doctor"):
        return self.client.post(path, headers=self.headers(actor), json=data)

    def accept(self):
        response = self.post(self.url + "/status", {"status": "accepted"})
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def slot(self, actor="doctor", delta=1, minutes=30, **extra):
        start = (now() + timedelta(days=delta)).replace(second=0, microsecond=0)
        response = self.post("/api/doctor-reviews/slots", {"starts_at": start.isoformat(),
             "ends_at": (start + timedelta(minutes=minutes)).isoformat(), "mode": "in_person", "location": "Test clinic", **extra}, actor)
        return response

    def book(self, slot_id, case_id=None, actor="patient"):
        return self.post("/api/doctor-reviews/appointments", {"review_id": case_id or self.case_id, "slot_id": slot_id, "note": "Please confirm the time."}, actor)

    def appointment_status(self, appointment_id, status, actor="doctor", note=""):
        return self.post(f"/api/doctor-reviews/appointments/{appointment_id}/status", {"status": status, "note": note}, actor)

    def photo(self):
        content = io.BytesIO(); Image.new("RGB", (160, 160), "teal").save(content, format="PNG")
        return content.getvalue()

    def test_lifecycle_accept_start_publish_preserves_original_assessment(self):
        self.accept()
        start = self.post(self.url + "/status", {"status": "in_review"})
        self.assertEqual(start.status_code, 200)
        self.assertEqual(self.publish(self.case_id).status_code, 200)
        with self.sessions() as db:
            case = db.get(DoctorReview, self.case_id)
            self.assertIsNotNone(case.accepted_at); self.assertIsNotNone(case.started_at)
            self.assertEqual(db.get(Consultation, "case1").predicted_disease, "Eczema")
            kinds = {row.kind for row in db.query(ReviewNotification)}
            self.assertTrue({"request_received", "request_accepted", "review_started", "review_received"} <= kinds)

    def test_status_changes_require_assigned_doctor_and_follow_state_machine(self):
        for actor, status in (("patient", 403), ("other", 404), ("doctor2", 404), ("admin", 404)):
            self.assertEqual(self.post(self.url + "/status", {"status": "accepted"}, actor).status_code, status)
        self.assertEqual(self.post(self.url + "/status", {"status": "in_review"}).status_code, 409)
        self.accept()
        self.assertEqual(self.post(self.url + "/status", {"status": "accepted"}).status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="request_accepted").count(), 1)

    def test_decline_requires_reason_and_ends_writing(self):
        self.assertEqual(self.post(self.url + "/status", {"status": "declined"}).status_code, 422)
        response = self.post(self.url + "/status", {"status": "declined", "reason": "Please choose an appropriate specialist."})
        self.assertEqual(response.status_code, 200)
        self.assertIn("appropriate", response.json()["decline_reason"])
        self.assertEqual(self.publish(self.case_id).status_code, 409)
        self.assertEqual(self.post(self.url + "/status", {"status": "accepted"}).status_code, 409)

    def test_questions_and_answers_are_scoped_and_recorded_once(self):
        self.accept()
        question = self.post(self.url + "/questions", {"question": "Which products have you used?"})
        self.assertEqual(question.status_code, 201, question.text)
        qid = question.json()["id"]
        answer = self.post(self.url + f"/questions/{qid}/answer", {"answer": "A fragrance-free moisturiser."}, "patient")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(self.post(self.url + f"/questions/{qid}/answer", {"answer": "Replace it"}, "patient").status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewQuestion).one().answer, "A fragrance-free moisturiser.")
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="answer_received").count(), 1)

    def test_question_permissions_and_pending_case_restriction(self):
        self.assertEqual(self.post(self.url + "/questions", {"question": "Please provide more information."}).status_code, 409)
        self.accept()
        self.assertEqual(self.post(self.url + "/questions", {"question": "Patient impersonating a doctor"}, "patient").status_code, 403)
        row = self.post(self.url + "/questions", {"question": "When did these symptoms begin?"}).json()
        self.assertEqual(self.post(self.url + f"/questions/{row['id']}/answer", {"answer": "Not the patient"}).status_code, 403)
        self.assertEqual(self.post(self.url + "/questions/missing/answer", {"answer": "Answer"}, "patient").status_code, 404)
        for actor in ("other", "doctor2", "admin"):
            self.assertEqual(self.client.get(self.url + "/questions", headers=self.headers(actor)).status_code, 404)

    def test_multiple_questions_each_have_separate_notifications(self):
        self.accept()
        for index in range(2):
            self.assertEqual(self.post(self.url + "/questions", {"question": f"Question number {index}: please explain."}).status_code, 201)
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="question_received").count(), 2)

    def test_addenda_preserve_the_published_review_and_require_doctor(self):
        self.publish(self.case_id)
        with self.sessions() as db:
            original = db.get(DoctorReview, self.case_id).assessment
        data = {"reason": "Clarify the original wording", "correction": "This is a dated clarification of my original feedback."}
        self.assertEqual(self.post(self.url + "/addenda", data, "patient").status_code, 403)
        self.assertEqual(self.post(self.url + "/addenda", data).status_code, 201)
        with self.sessions() as db:
            self.assertEqual(db.get(DoctorReview, self.case_id).assessment, original)
            self.assertEqual(db.query(ReviewAddendum).one().author_name, "Dr Review 1")
        self.assertEqual(self.client.put(self.url + "/addenda", headers=self.headers("doctor"), json=data).status_code, 405)

    def test_correction_requires_a_published_review_and_remains_after_withdrawal(self):
        data = {"reason": "Clarification", "correction": "A dated correction for this review."}
        self.assertEqual(self.post(self.url + "/addenda", data).status_code, 409)
        self.publish(self.case_id)
        self.assertEqual(self.post(self.url + "/addenda", data).status_code, 201)
        self.post(self.url + "/withdraw", actor="patient")
        self.assertEqual(self.client.get(self.url + "/addenda", headers=self.headers("patient")).json()["total"], 1)
        self.assertEqual(self.client.get(self.url + "/addenda", headers=self.headers("doctor")).status_code, 404)

    def test_progress_photo_is_normalised_and_never_embedded_in_list(self):
        self.accept()
        response = self.client.post(self.url + "/progress", headers=self.headers("patient"), data={"symptoms": "Symptoms are unchanged today.", "consent": "true"}, files={"photo": ("followup.png", self.photo(), "image/png")})
        self.assertEqual(response.status_code, 201, response.text)
        progress_id = response.json()["id"]
        self.assertTrue(response.json()["has_photo"])
        photo = self.client.get(self.url + f"/progress/{progress_id}/image", headers=self.headers("doctor"))
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.headers["content-type"], "image/jpeg")
        self.assertIn("no-store", photo.headers["cache-control"])
        self.assertEqual(Image.open(io.BytesIO(photo.content)).format, "JPEG")
        listing = self.client.get(self.url + "/progress", headers=self.headers("doctor"))
        self.assertNotIn("photo_data", listing.text)
        self.assertNotIn("base64", listing.text)

    def test_progress_needs_consent_valid_photo_and_patient_identity(self):
        self.accept()
        data = {"symptoms": "New symptom update", "consent": "false"}
        self.assertEqual(self.client.post(self.url + "/progress", headers=self.headers("patient"), data=data).status_code, 422)
        data["consent"] = "true"
        self.assertEqual(self.client.post(self.url + "/progress", headers=self.headers("doctor"), data=data).status_code, 403)
        invalid = self.client.post(self.url + "/progress", headers=self.headers("patient"), data=data, files={"photo": ("bad.png", b"not an image", "image/png")})
        self.assertEqual(invalid.status_code, 400)
        with self.sessions() as db:
            self.assertEqual(db.query(ReviewProgress).count(), 0)

    def test_followup_image_is_denied_after_withdrawal_and_to_other_accounts(self):
        self.accept()
        row = self.client.post(self.url + "/progress", headers=self.headers("patient"), data={"symptoms": "Update today", "consent": "true"}, files={"photo": ("followup.png", self.photo(), "image/png")}).json()
        path = self.url + f"/progress/{row['id']}/image"
        for actor in ("other", "doctor2", "admin"):
            self.assertEqual(self.client.get(path, headers=self.headers(actor)).status_code, 404)
        self.post(self.url + "/withdraw", actor="patient")
        self.assertEqual(self.client.get(path, headers=self.headers("doctor")).status_code, 404)
        self.assertEqual(self.client.get(path, headers=self.headers("patient")).status_code, 200)

    def test_slot_permissions_timezone_duration_and_overlap(self):
        self.assertEqual(self.slot(actor="patient").status_code, 403)
        self.assertEqual(self.slot(delta=-1).status_code, 422)
        self.assertEqual(self.slot(minutes=5).status_code, 422)
        self.assertEqual(self.slot(minutes=181).status_code, 422)
        self.assertEqual(self.slot(delta=181).status_code, 422)
        self.assertEqual(self.slot(starts_at="2030-01-01T10:00:00", ends_at="2030-01-01T11:00:00").status_code, 422)
        self.assertEqual(self.slot().status_code, 201)
        self.assertEqual(self.slot().status_code, 409)
        self.assertEqual(self.slot(actor="doctor2").status_code, 201)

    def test_request_reserves_slot_and_only_doctor_can_confirm(self):
        self.accept()
        slot = self.slot().json()
        row = self.book(slot["id"])
        self.assertEqual(row.status_code, 201, row.text)
        self.assertEqual(row.json()["status"], "requested")
        appointment_id = row.json()["id"]
        self.assertEqual(self.book(slot["id"]).status_code, 409)
        self.assertEqual(self.appointment_status(appointment_id, "confirmed", "patient").status_code, 403)
        self.assertEqual(self.appointment_status(appointment_id, "confirmed", "doctor2").status_code, 404)
        self.assertEqual(self.appointment_status(appointment_id, "confirmed").status_code, 200)
        self.assertEqual(self.client.get("/api/doctor-reviews/slots?dermatologist_id=doc1", headers=self.headers("other")).json()["total"], 0)

    def test_pending_cases_cannot_book_and_other_accounts_cannot_use_case(self):
        slot = self.slot().json()
        self.assertEqual(self.book(slot["id"]).status_code, 409)
        self.accept()
        self.assertEqual(self.book(slot["id"], actor="other").status_code, 404)
        self.assertEqual(self.book(slot["id"], actor="doctor").status_code, 404)

    def test_patient_cancellation_frees_slot_and_reserved_slots_cannot_be_removed(self):
        self.accept(); slot = self.slot().json(); row = self.book(slot["id"]).json()
        path = f"/api/doctor-reviews/slots/{slot['id']}/remove"
        self.assertEqual(self.post(path).status_code, 409)
        self.assertEqual(self.appointment_status(row["id"], "cancelled", "patient").status_code, 200)
        self.assertEqual(self.client.get("/api/doctor-reviews/slots?dermatologist_id=doc1", headers=self.headers("other")).json()["total"], 1)
        self.assertEqual(self.post(path).status_code, 200)

    def test_patient_cannot_book_overlapping_visits_with_different_doctors(self):
        self.accept()
        second = self.create(dermatologist_id="doc2").json()["id"]
        self.assertEqual(self.post(f"/api/doctor-reviews/cases/{second}/status", {"status": "accepted"}, "doctor2").status_code, 200)
        first_slot = self.slot().json(); second_slot = self.slot(actor="doctor2").json()
        self.assertEqual(self.book(first_slot["id"]).status_code, 201)
        self.assertEqual(self.book(second_slot["id"], second).status_code, 409)

    def test_appointment_decline_completion_and_terminal_states(self):
        self.accept(); row = self.book(self.slot().json()["id"]).json()
        self.assertEqual(self.appointment_status(row["id"], "declined").status_code, 422)
        self.assertEqual(self.appointment_status(row["id"], "declined", note="Please select another time.").status_code, 200)
        self.assertEqual(self.appointment_status(row["id"], "confirmed").status_code, 409)
        row = self.book(self.slot(delta=2).json()["id"]).json()
        self.appointment_status(row["id"], "confirmed")
        self.assertEqual(self.appointment_status(row["id"], "completed").status_code, 409)
        with mock.patch.object(appointment_service, "now", return_value=now() + timedelta(days=3)):
            self.assertEqual(self.appointment_status(row["id"], "completed").status_code, 200)

    def test_withdrawal_cancels_outstanding_appointments(self):
        self.accept(); row = self.book(self.slot().json()["id"]).json()
        self.post(self.url + "/withdraw", actor="patient")
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewAppointment, row["id"]).status, "cancelled")
        listing = self.client.get("/api/doctor-reviews/appointments?scope=doctor", headers=self.headers("doctor"))
        self.assertEqual(listing.json()["items"][0]["patient_name"], "Sharing ended")
        self.assertEqual(listing.json()["items"][0]["patient_note"], "")

    def test_revocation_cancels_appointments_and_stops_collaboration(self):
        self.accept(); row = self.book(self.slot().json()["id"]).json()
        with self.sessions() as db:
            from app.models.doctor_review import DoctorAccess
            access_id = db.query(DoctorAccess).filter_by(user_id="doctor").one().id
        self.assertEqual(self.client.delete(f"/api/doctor-reviews/admin/access/{access_id}", headers=self.headers("admin")).status_code, 200)
        self.assertEqual(self.post(self.url + "/questions", {"question": "Should be blocked now"}).status_code, 404)
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewAppointment, row["id"]).status, "cancelled")

    def test_email_retry_waits_then_succeeds_without_duplicate_in_app_event(self):
        self.mail.return_value = False; self.accept()
        with self.sessions() as db:
            row = db.query(ReviewNotification).filter_by(kind="request_accepted").one()
            event_id = row.id; self.assertEqual(row.attempt_count, 1)
        outbox.deliver_review_notification(event_id)
        self.assertEqual(self.mail.call_count, 1)
        with self.sessions() as db:
            db.get(ReviewNotification, event_id).next_attempt_at = now() - timedelta(seconds=1); db.commit()
        self.mail.return_value = True
        outbox.deliver_due_review_notifications()
        with self.sessions() as db:
            row = db.get(ReviewNotification, event_id)
            self.assertEqual((row.email_status, row.attempt_count), ("sent", 2))
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="request_accepted").count(), 1)
        outbox.deliver_review_notification(event_id)
        self.assertEqual(self.mail.call_count, 2)

    def test_exhausted_email_can_be_retried_by_admin_only(self):
        self.mail.return_value = False
        with mock.patch.object(settings, "REVIEW_EMAIL_MAX_ATTEMPTS", 1):
            self.accept()
        with self.sessions() as db:
            row = db.query(ReviewNotification).filter_by(kind="request_accepted").one()
            event_id = row.id; self.assertEqual(row.email_status, "exhausted")
        path = f"/api/doctor-reviews/admin/delivery/{event_id}/retry"
        self.assertEqual(self.post(path, actor="doctor").status_code, 403)
        self.mail.return_value = True
        self.assertEqual(self.post(path, actor="admin").status_code, 200)
        self.assertEqual(self.post(path, actor="admin").status_code, 409)
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewNotification, event_id).email_status, "sent")

    def test_admin_activity_is_private_and_excludes_clinical_text(self):
        self.accept(); self.publish(self.case_id)
        self.post(self.url + "/addenda", {"reason": "CONFIDENTIAL REASON", "correction": "CONFIDENTIAL CLINICAL CORRECTION"})
        response = self.client.get("/api/doctor-reviews/admin/activity", headers=self.headers("admin"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("review.corrected", response.text)
        self.assertIn("doctor@example.org", response.text)
        for secret in ("CONFIDENTIAL", "Itching", "Eczema", "Clinical assessment", "registration and account"):
            self.assertNotIn(secret, response.text)
        self.assertEqual(self.client.get("/api/doctor-reviews/admin/activity", headers=self.headers("patient")).status_code, 403)
        self.assertEqual(self.client.get("/api/doctor-reviews/admin/delivery", headers=self.headers("doctor")).status_code, 403)

    def test_deleting_assessment_cascades_new_records_and_retains_nonclinical_activity(self):
        self.accept(); self.publish(self.case_id)
        self.post(self.url + "/questions", {"question": "A recorded clinical question"})
        self.post(self.url + "/addenda", {"reason": "Clarification", "correction": "A clinical correction retained with the case"})
        self.client.post(self.url + "/progress", headers=self.headers("patient"), data={"symptoms": "Symptoms today", "consent": "true"})
        row = self.book(self.slot().json()["id"]).json()
        self.assertEqual(self.client.delete("/api/consultations/case1", headers=self.headers("patient")).status_code, 200)
        with self.sessions() as db:
            for model in (ReviewQuestion, ReviewAddendum, ReviewProgress, ReviewAppointment):
                self.assertEqual(db.query(model).count(), 0)
            self.assertGreater(db.query(ReviewAudit).count(), 0)
            self.assertEqual(db.query(ReviewAudit).filter(ReviewAudit.review_id.is_not(None)).count(), 0)

    def test_notification_targets_and_appointment_lists_are_recipient_scoped(self):
        self.accept(); self.book(self.slot().json()["id"])
        notifications = self.client.get("/api/doctor-reviews/notifications", headers=self.headers("doctor")).json()["items"]
        self.assertTrue(any(row["target_path"] == "/app/appointments" for row in notifications))
        self.assertEqual(self.client.get("/api/doctor-reviews/appointments", headers=self.headers("other")).json()["total"], 0)
        self.assertEqual(self.client.get("/api/doctor-reviews/appointments?scope=doctor", headers=self.headers("doctor2")).json()["total"], 0)

    def test_departing_doctor_cancels_bookings_but_preserves_patient_records(self):
        self.accept(); row = self.book(self.slot().json()["id"]).json()
        response = self.client.post("/api/auth/delete-account", headers=self.headers("doctor"), json={"password": "ExistingPassword123!"})
        self.assertEqual(response.status_code, 200)
        with self.sessions() as db:
            self.assertEqual(db.get(ReviewAppointment, row["id"]).status, "cancelled")
            self.assertIsNotNone(db.get(Consultation, "case1"))
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="appointment_cancelled", recipient_id="patient").count(), 1)


if __name__ == "__main__":
    unittest.main()
