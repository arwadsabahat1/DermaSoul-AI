"""Patient dashboard/timeline coverage using disposable databases and mocked email."""
import unittest
from datetime import timedelta
from sqlalchemy import event

import test_review_workflow as workflow_tests
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.models.doctor_workflow import AppointmentSlot, ReviewAppointment, ReviewAudit, ReviewQuestion
from app.services.doctor_review_service import now
from app.services.patient_dashboard_service import patient_dashboard
from app.models import User


class PatientDashboardTests(unittest.TestCase):
    headers = workflow_tests.ReviewWorkflowTests.headers
    consultation = workflow_tests.ReviewWorkflowTests.consultation
    approve = workflow_tests.ReviewWorkflowTests.approve
    create = workflow_tests.ReviewWorkflowTests.create
    publish = workflow_tests.ReviewWorkflowTests.publish
    post = workflow_tests.ReviewWorkflowTests.post
    accept = workflow_tests.ReviewWorkflowTests.accept
    slot = workflow_tests.ReviewWorkflowTests.slot
    book = workflow_tests.ReviewWorkflowTests.book
    appointment_status = workflow_tests.ReviewWorkflowTests.appointment_status
    setUpClass = classmethod(workflow_tests.ReviewWorkflowTests.setUpClass.__func__)
    setUp = workflow_tests.ReviewWorkflowTests.setUp

    def dashboard(self, actor="patient"):
        return self.client.get("/api/doctor-reviews/patient-dashboard", headers=self.headers(actor))

    def timeline(self, actor="patient", **params):
        return self.client.get(self.url + "/timeline", headers=self.headers(actor), params=params)

    def test_empty_dashboard_skips_history_queries_and_remains_empty_with_other_patients_cases(self):
        calls = []
        def count(_connection, _cursor, statement, _parameters, _context, _many):
            calls.append(statement)
        with self.sessions() as db:
            other = db.get(User, "other")
            event.listen(self.engine, "before_cursor_execute", count)
            try:
                data = patient_dashboard(db, other)
            finally:
                event.remove(self.engine, "before_cursor_execute", count)
        self.assertEqual(data, {"unanswered_questions": 0, "new_feedback": 0, "active_review_count": 0,
                                "attention": [], "active_reviews": [], "next_appointment": None})
        self.assertLessEqual(len(calls), 1, "An empty dashboard should not query the complete case event feed")

    def test_dashboard_uses_only_current_patients_records_and_no_private_fields(self):
        self.accept()
        self.post(self.url + "/questions", {"question": "When did the symptoms start?"})
        self.publish(self.case_id)
        result = self.dashboard()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        data = result.json()
        self.assertEqual(data["unanswered_questions"], 1)
        self.assertEqual(data["new_feedback"], 1)
        self.assertEqual(data["active_review_count"], 1)
        self.assertEqual(data["active_reviews"][0]["id"], self.case_id)
        self.assertEqual({item["kind"] for item in data["attention"]}, {"question", "feedback"})
        for private in ("When did", "Clinical assessment", "patient_name", "hashed_password", "ADMIN PRIVATE", "photo_data", "actor_email"):
            self.assertNotIn(private, result.text)
        for actor in ("other", "doctor", "admin"):
            other = self.dashboard(actor).json()
            self.assertEqual(other["active_review_count"], 0)
            self.assertEqual(other["attention"], [])

    def test_attention_disappears_after_answer_and_read_but_reads_do_not_mark_it(self):
        self.accept()
        question = self.post(self.url + "/questions", {"question": "Which products do you use?"}).json()
        self.publish(self.case_id)
        data = self.dashboard().json()
        notification = next(item for item in data["attention"] if item["kind"] == "feedback")["notification_id"]
        self.assertEqual(self.dashboard().json()["new_feedback"], 1)
        self.post(self.url + f"/questions/{question['id']}/answer", {"answer": "An unscented moisturiser."}, "patient")
        self.client.post(f"/api/doctor-reviews/notifications/{notification}/read", headers=self.headers("patient"))
        data = self.dashboard().json()
        self.assertEqual(data["unanswered_questions"], 0)
        self.assertEqual(data["new_feedback"], 0)
        self.assertEqual(data["attention"], [])

    def test_closed_or_unavailable_cases_do_not_ask_patient_for_unusable_actions(self):
        self.accept()
        self.post(self.url + "/questions", {"question": "When did you notice the change?"})
        with self.sessions() as db:
            db.query(DoctorAccess).filter_by(user_id="doctor").one().is_active = False
            db.commit()
        data = self.dashboard().json()
        self.assertEqual(data["unanswered_questions"], 0)
        self.assertFalse(data["active_reviews"][0]["doctor_available"])
        self.post(self.url + "/withdraw", actor="patient")
        self.assertEqual(self.dashboard().json()["active_review_count"], 0)

    def test_next_appointment_selects_soonest_future_active_owned_slot(self):
        self.accept()
        later = self.book(self.slot(delta=3).json()["id"]).json()
        earlier = self.book(self.slot(delta=1).json()["id"]).json()
        self.appointment_status(earlier["id"], "confirmed")
        data = self.dashboard().json()["next_appointment"]
        self.assertEqual(data["id"], earlier["id"])
        self.assertEqual(data["status"], "confirmed")
        self.appointment_status(earlier["id"], "cancelled", "patient")
        self.assertEqual(self.dashboard().json()["next_appointment"]["id"], later["id"])
        self.assertIsNone(self.dashboard("other").json()["next_appointment"])
        with self.sessions() as db:
            slot = db.get(AppointmentSlot, later["slot"]["id"])
            slot.starts_at, slot.ends_at = now() - timedelta(hours=2), now() - timedelta(hours=1)
            db.commit()
        self.assertIsNone(self.dashboard().json()["next_appointment"])

    def test_timeline_records_real_events_without_admin_activity_or_clinical_text(self):
        self.accept()
        self.post(self.url + "/status", {"status": "in_review"})
        question = self.post(self.url + "/questions", {"question": "Which products have been used?"}).json()
        self.post(self.url + f"/questions/{question['id']}/answer", {"answer": "Private answer."}, "patient")
        self.publish(self.case_id)
        self.post(self.url + "/addenda", {"reason": "Clarify original advice", "correction": "Private clinical correction text."})
        self.client.post(self.url + "/progress", headers=self.headers("patient"), data={"symptoms": "Private progress symptoms", "consent": "true"})
        booked = self.book(self.slot().json()["id"]).json()
        self.appointment_status(booked["id"], "confirmed")
        self.appointment_status(booked["id"], "cancelled", "patient")
        with self.sessions() as db:
            db.add(ReviewAudit(actor_id="admin", actor_role="admin", action="notification.retry_requested",
                               review_id=self.case_id, resource_type="notification", resource_id="PRIVATE-ID"))
            db.commit()
        result = self.timeline()
        self.assertEqual(result.status_code, 200, result.text)
        items = result.json()["items"]
        kinds = [item["kind"] for item in items]
        self.assertTrue({"assessment", "shared", "accepted", "started", "question", "answer", "feedback", "correction",
                         "progress", "appointment_requested", "appointment_confirmed", "appointment_cancelled"} <= set(kinds))
        self.assertEqual(kinds.count("appointment_confirmed"), 1)
        self.assertEqual(kinds.count("appointment_cancelled"), 1)
        dates = [item["occurred_at"] for item in items]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertTrue(next(item for item in items if item["kind"] == "appointment_confirmed")["scheduled_at"])
        for private in ("Private", "Which products", "actor_id", "actor_role", "email", "retry_requested"):
            self.assertNotIn(private, result.text)

    def test_timeline_access_denied_for_unassigned_accounts_and_after_withdrawal(self):
        for actor in ("other", "doctor2", "admin"):
            self.assertEqual(self.timeline(actor).status_code, 404)
        self.assertEqual(self.timeline("doctor").status_code, 200)
        self.post(self.url + "/withdraw", actor="patient")
        self.assertEqual(self.timeline("doctor").status_code, 404)
        self.assertIn("withdrawn", [item["kind"] for item in self.timeline().json()["items"]])
        self.assertEqual(self.client.get(self.url + "/timeline").status_code, 401)
        self.assertEqual(self.client.get("/api/doctor-reviews/patient-dashboard").status_code, 401)

    def test_legacy_history_does_not_fabricate_acceptance_or_earlier_appointment_transitions(self):
        self.publish(self.case_id)
        booked = self.book(self.slot().json()["id"]).json()
        with self.sessions() as db:
            case = db.get(DoctorReview, self.case_id)
            case.accepted_at = case.started_at = None
            row = db.get(ReviewAppointment, booked["id"])
            row.status, row.updated_at = "cancelled", now()
            db.commit()
        kinds = [item["kind"] for item in self.timeline().json()["items"]]
        self.assertNotIn("accepted", kinds)
        self.assertNotIn("started", kinds)
        self.assertNotIn("appointment_confirmed", kinds)
        self.assertEqual(kinds.count("appointment_cancelled"), 1)

    def test_pagination_and_unanswered_filter_are_scoped(self):
        self.accept()
        first = self.post(self.url + "/questions", {"question": "First question about the symptoms?"}).json()
        self.post(self.url + "/questions", {"question": "Second question about the symptoms?"})
        self.post(self.url + f"/questions/{first['id']}/answer", {"answer": "A recorded answer."}, "patient")
        data = self.client.get(self.url + "/questions?unanswered=true", headers=self.headers("patient")).json()
        self.assertEqual(data["total"], 1)
        self.assertIsNone(data["items"][0]["answer"])
        first_page, second_page = self.timeline(limit=2).json(), self.timeline(limit=2, offset=2).json()
        self.assertEqual(first_page["total"], self.timeline().json()["total"])
        self.assertFalse({item["id"] for item in first_page["items"]} & {item["id"] for item in second_page["items"]})
        self.assertEqual(self.timeline(limit=101).status_code, 422)
        self.assertEqual(self.timeline(offset=-1).status_code, 422)

    def test_polling_reads_do_not_create_records_or_send_email(self):
        with self.sessions() as db:
            before = [db.query(model).count() for model in (DoctorReview, ReviewNotification, ReviewAudit)]
        self.mail.reset_mock()
        for _ in range(3):
            self.assertEqual(self.dashboard().status_code, 200)
            self.assertEqual(self.timeline().status_code, 200)
        with self.sessions() as db:
            self.assertEqual(before, [db.query(model).count() for model in (DoctorReview, ReviewNotification, ReviewAudit)])
        self.mail.assert_not_called()


if __name__ == "__main__":
    unittest.main()
