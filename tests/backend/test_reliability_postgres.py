"""Simultaneous clinical workflow requests on real, disposable PostgreSQL."""
import io
import os
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest import mock

from fastapi import BackgroundTasks, HTTPException
from PIL import Image
from sqlalchemy import event as sqlalchemy_event, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support.isolated_environment import IsolatedEnvironment
from support.analysis_fixture import photo_bytes
from app.config import settings
from app.models import User, Consultation, Dermatologist
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.models.doctor_workflow import AppointmentSlot, ReviewAppointment, ReviewQuestion
from app.models.analysis_job import AnalysisJob
from app.routers import doctor_review_router
from app.schemas.doctor_review_schema import (AppointmentRequest, AppointmentStatusRequest, SlotRequest,
    CreateReviewRequest, SubmitReviewRequest, AnswerRequest, ReviewStatusRequest)
from app.services import appointment_service as appointments, doctor_review_service as reviews
from app.services import review_workflow_service as workflow, review_notification_service as outbox
from app.services import analysis_queue_service as queue
from app.services.request_limit_service import DatabaseRateLimiter
from app.models.request_rate_limit import RequestRateLimit


@unittest.skipUnless(os.environ.get("DERMASOUL_TEST_POSTGRES"), "Requires disposable PostgreSQL")
class PostgresReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.environment = IsolatedEnvironment(postgres_url=os.environ["DERMASOUL_TEST_POSTGRES"], users=1, include_analysis_routes=False)
        self.addCleanup(self.environment.close)
        self.factory = self.environment.sessions
        with self.factory() as db:
            for owner in ("patient", "other"):
                self.assessment(db, owner + "-assessment", owner)
            db.flush()
            for owner in ("patient", "other"):
                db.add(DoctorReview(id=owner + "-case", consultation_id=owner + "-assessment", patient_id=owner,
                    dermatologist_id="doctor-profile", doctor_user_id="doctor", doctor_name="Synthetic doctor",
                    patient_name="Synthetic patient", status="accepted", accepted_at=reviews.now()))
            self.starts = (reviews.now() + timedelta(days=2)).replace(second=0, microsecond=0)
            db.add(AppointmentSlot(id="slot", dermatologist_id="doctor-profile", doctor_user_id="doctor",
                starts_at=self.starts, ends_at=self.starts + timedelta(minutes=30), mode="video", location="Synthetic clinic"))
            db.commit()

    def assessment(self, db, identifier, owner):
        db.add(Consultation(id=identifier, user_id=owner, image_filename="sample.png", symptoms="Synthetic rash",
            predicted_disease="Eczema", disease_confidence=.7, disease_confidence_level="Moderate", predicted_skin_type="Dry",
            skin_type_confidence=.8, skin_type_confidence_level="High", risk_level="Moderate", doctor_warning="Synthetic guidance"))

    def race(self, operations):
        barrier = threading.Barrier(len(operations), timeout=15)
        def run(operation):
            with self.factory() as db:
                db.execute(text("SET LOCAL statement_timeout='8s'"))
                actor = db.get(User, operation[0])
                barrier.wait()
                try:
                    operation[1](db, actor)
                    return 200
                except HTTPException as error:
                    db.rollback(); return error.status_code
        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(run, operations))

    def book(self, owner, slot="slot", case=None):
        return (owner, lambda db, actor: appointments.request_appointment(db,
            AppointmentRequest(review_id=case or owner + "-case", slot_id=slot), actor))

    def test_two_patients_cannot_book_same_slot(self):
        self.assertEqual(sorted(self.race([self.book("patient"), self.book("other")])), [200, 409])
        with self.factory() as db:
            self.assertEqual(db.query(ReviewAppointment).count(), 1)
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="appointment_requested").count(), 1)

    def test_duplicate_booking_does_not_duplicate_appointment_or_event(self):
        self.assertEqual(sorted(self.race([self.book("patient"), self.book("patient")])), [200, 409])
        with self.factory() as db:
            self.assertEqual(db.query(ReviewAppointment).count(), 1)
            self.assertEqual(db.query(ReviewNotification).count(), 1)

    def test_patient_cannot_book_overlapping_visits_across_doctors(self):
        with self.factory() as db:
            db.add(Dermatologist(id="second-profile", full_name="Second synthetic doctor", city="Test", is_active=True)); db.flush()
            db.add(DoctorAccess(id="second-access", user_id="load0", dermatologist_id="second-profile", credential_reference="Synthetic verification", is_active=True))
            db.add(DoctorReview(id="second-case", consultation_id="patient-assessment", patient_id="patient",
                dermatologist_id="second-profile", doctor_user_id="load0", doctor_name="Second doctor", patient_name="Patient",
                status="accepted", accepted_at=reviews.now()))
            db.add(AppointmentSlot(id="second-slot", dermatologist_id="second-profile", doctor_user_id="load0",
                starts_at=self.starts, ends_at=self.starts + timedelta(minutes=30), mode="video")); db.commit()
        self.assertEqual(sorted(self.race([self.book("patient"), self.book("patient", "second-slot", "second-case")])), [200, 409])
        with self.factory() as db: self.assertEqual(db.query(ReviewAppointment).count(), 1)

    def test_overlapping_slot_creation_is_serialized(self):
        data = SlotRequest(starts_at=self.starts + timedelta(days=1), ends_at=self.starts + timedelta(days=1, minutes=30), mode="video")
        operation = ("doctor", lambda db, actor: appointments.create_slot(db, data, actor))
        self.assertEqual(sorted(self.race([operation, operation])), [200, 409])
        with self.factory() as db: self.assertEqual(db.query(AppointmentSlot).count(), 2)

    def test_repeated_sharing_creates_one_case_and_notification(self):
        data = CreateReviewRequest(consultation_id="saved-assessment", dermatologist_id="doctor-profile", consent=True)
        operation = ("patient", lambda db, actor: reviews.create_case(db, data, actor))
        self.assertEqual(sorted(self.race([operation, operation])), [200, 409])
        with self.factory() as db:
            self.assertEqual(db.query(DoctorReview).filter_by(consultation_id="saved-assessment").count(), 1)
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="request_received").count(), 1)

    def test_conflicting_review_publications_preserve_first_committed_feedback(self):
        def operation(label):
            data = SubmitReviewRequest(assessment="Synthetic assessment " + label, advice="Synthetic advice " + label, follow_up="One week")
            return ("doctor", lambda db, actor: reviews.submit_review(db, "patient-case", data, actor))
        self.assertEqual(sorted(self.race([operation("alpha"), operation("beta")])), [200, 409])
        with self.factory() as db:
            case = db.get(DoctorReview, "patient-case")
            self.assertEqual(case.status, "reviewed")
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="review_received").count(), 1)

    def test_question_cannot_receive_two_conflicting_answers(self):
        with self.factory() as db:
            db.add(ReviewQuestion(id="question", review_id="patient-case", question="When did symptoms start?")); db.commit()
        def operation(answer):
            return ("patient", lambda db, actor: workflow.answer_question(db, "patient-case", "question", AnswerRequest(answer=answer), actor))
        self.assertEqual(sorted(self.race([operation("Yesterday"), operation("Last week")])), [200, 409])
        with self.factory() as db:
            self.assertIn(db.get(ReviewQuestion, "question").answer, {"Yesterday", "Last week"})
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="answer_received").count(), 1)

    def test_replayed_status_change_has_one_notification(self):
        operation = ("doctor", lambda db, actor: workflow.change_status(db, "patient-case", ReviewStatusRequest(status="in_review"), actor))
        self.assertEqual(self.race([operation, operation]), [200, 200])
        with self.factory() as db:
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="review_started").count(), 1)

    def test_withdrawal_racing_booking_leaves_no_active_appointment(self):
        withdraw = ("patient", lambda db, actor: doctor_review_router.withdraw("patient-case", BackgroundTasks(), actor, db))
        results = self.race([self.book("patient"), withdraw])
        self.assertIn(results[0], {200, 409}); self.assertEqual(results[1], 200)
        with self.factory() as db:
            self.assertEqual(db.get(DoctorReview, "patient-case").status, "withdrawn")
            self.assertEqual(db.query(ReviewAppointment).filter(ReviewAppointment.status.in_(["requested", "confirmed"])).count(), 0)

    def test_withdrawal_and_booking_forced_lock_interleaving_does_not_deadlock(self):
        user_locked = threading.Event(); case_locked = threading.Event()
        def synchronize(_connection, _cursor, statement, _parameters, _context, _executemany):
            if "FROM users" in statement and ("FOR UPDATE" in statement or "FOR NO KEY UPDATE" in statement):
                user_locked.set()
                self.assertTrue(case_locked.wait(5), "Withdrawal never locked the case")
            elif "FROM doctor_reviews" in statement and "FOR UPDATE" in statement:
                case_locked.set()
                self.assertTrue(user_locked.wait(5), "Booking never locked the patient")
        sqlalchemy_event.listen(self.environment.engine, "after_cursor_execute", synchronize)
        try:
            withdraw = ("patient", lambda db, actor: doctor_review_router.withdraw("patient-case", BackgroundTasks(), actor, db))
            results = self.race([self.book("patient"), withdraw])
        finally:
            sqlalchemy_event.remove(self.environment.engine, "after_cursor_execute", synchronize)
        self.assertEqual(results, [409, 200])
        with self.factory() as db:
            self.assertEqual(db.get(DoctorReview, "patient-case").status, "withdrawn")
            self.assertEqual(db.query(ReviewAppointment).count(), 0)

    def test_revocation_racing_booking_leaves_no_active_appointment(self):
        revoke = ("admin", lambda db, actor: doctor_review_router.revoke("doctor-access", BackgroundTasks(), actor, db))
        results = self.race([self.book("patient"), revoke])
        self.assertIn(results[0], {200, 409}); self.assertEqual(results[1], 200)
        with self.factory() as db:
            self.assertFalse(db.get(DoctorAccess, "doctor-access").is_active)
            self.assertEqual(db.query(ReviewAppointment).filter(ReviewAppointment.status.in_(["requested", "confirmed"])).count(), 0)

    def test_conflicting_appointment_changes_are_rejected_or_recorded_in_order(self):
        with self.factory() as db:
            row, _ = appointments.request_appointment(db, AppointmentRequest(review_id="patient-case", slot_id="slot"), db.get(User, "patient"))
            identifier = row.id
        confirm = ("doctor", lambda db, actor: appointments.change_appointment(db, identifier, AppointmentStatusRequest(status="confirmed"), actor))
        cancel = ("patient", lambda db, actor: appointments.change_appointment(db, identifier, AppointmentStatusRequest(status="cancelled"), actor))
        results = self.race([confirm, cancel])
        self.assertIn(results[0], {200, 409}); self.assertEqual(results[1], 200)
        with self.factory() as db:
            self.assertEqual(db.get(ReviewAppointment, identifier).status, "cancelled")

    def test_parallel_email_delivery_sends_once_and_keeps_one_event(self):
        with self.factory() as db:
            db.add(ReviewNotification(id="mail", review_id="patient-case", recipient_id="patient", kind="question_received")); db.commit()
        entered = threading.Event(); release = threading.Event()
        def send(*args, **kwargs):
            entered.set(); self.assertTrue(release.wait(8)); return True
        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", side_effect=send) as mail:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(outbox.deliver_review_notification, "mail")
                self.assertTrue(entered.wait(8))
                second = pool.submit(outbox.deliver_review_notification, "mail")
                try: second.result(timeout=5)
                finally: release.set()
                first.result(timeout=5)
            self.assertEqual(mail.call_count, 1)
        with self.factory() as db:
            row = db.get(ReviewNotification, "mail")
            self.assertEqual((row.email_status, row.attempt_count), ("sent", 1))

    def while_notification_sends(self, operation):
        with self.factory() as db:
            db.add(ReviewNotification(id="sending-mail", review_id="patient-case",
                recipient_id="patient", kind="question_received"))
            db.commit()
        entered = threading.Event()
        release = threading.Event()

        def send(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(8), "Notification test did not release SMTP")
            return True

        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", side_effect=send):
            with ThreadPoolExecutor(max_workers=1) as pool:
                delivery = pool.submit(outbox.deliver_review_notification, "sending-mail")
                try:
                    self.assertTrue(entered.wait(5), "Notification did not reach SMTP")
                    operation()
                finally:
                    release.set()
                delivery.result(timeout=5)

    def test_status_update_does_not_wait_for_notification_smtp(self):
        def update():
            with self.factory() as db:
                db.execute(text("SET LOCAL lock_timeout='300ms'"))
                workflow.change_status(db, "patient-case", ReviewStatusRequest(status="in_review"), db.get(User, "doctor"))
        self.while_notification_sends(update)
        with self.factory() as db:
            self.assertEqual(db.get(DoctorReview, "patient-case").status, "in_review")
            self.assertEqual(db.query(ReviewNotification).filter_by(kind="review_started").count(), 1)

    def test_feedback_publication_does_not_wait_for_notification_smtp(self):
        def publish():
            with self.factory() as db:
                db.execute(text("SET LOCAL lock_timeout='300ms'"))
                reviews.submit_review(db, "patient-case", SubmitReviewRequest(
                    assessment="Synthetic assessment", advice="Synthetic advice", follow_up="One week"), db.get(User, "doctor"))
        self.while_notification_sends(publish)
        with self.factory() as db:
            self.assertEqual(db.get(DoctorReview, "patient-case").status, "reviewed")

    def test_booking_does_not_wait_for_notification_smtp(self):
        def book():
            with self.factory() as db:
                db.execute(text("SET LOCAL lock_timeout='300ms'"))
                appointments.request_appointment(db, AppointmentRequest(review_id="patient-case", slot_id="slot"), db.get(User, "patient"))
        self.while_notification_sends(book)
        with self.factory() as db:
            self.assertEqual(db.query(ReviewAppointment).count(), 1)

    def test_withdrawal_still_waits_for_inflight_notification(self):
        attempted = threading.Event()
        backend_pid = []

        def observe(connection, _cursor, statement, _parameters, _context, _executemany):
            if "FROM doctor_reviews" in statement and "FOR UPDATE" in statement:
                backend_pid.append(connection.connection.driver_connection.get_backend_pid())
                attempted.set()

        def withdraw():
            with self.factory() as db:
                db.execute(text("SET LOCAL lock_timeout='5s'"))
                doctor_review_router.withdraw("patient-case", BackgroundTasks(), db.get(User, "patient"), db)

        def check_guard():
            sqlalchemy_event.listen(self.environment.engine, "before_cursor_execute", observe)
            pool = ThreadPoolExecutor(max_workers=1)
            future = pool.submit(withdraw)
            try:
                self.assertTrue(attempted.wait(2), "Withdrawal did not request its exclusive case lock")
                deadline = time.monotonic() + 2
                waiting = False
                while time.monotonic() < deadline:
                    with self.environment.engine.connect() as connection:
                        waiting = connection.scalar(text("SELECT wait_event_type='Lock' FROM pg_stat_activity WHERE pid=:pid"),
                            {"pid": backend_pid[0]})
                    if waiting:
                        break
                    time.sleep(.01)
                self.assertTrue(waiting, "Withdrawal did not retain the notification privacy lock")
                self.assertFalse(future.done())
            finally:
                sqlalchemy_event.remove(self.environment.engine, "before_cursor_execute", observe)
                # The outer helper releases SMTP after this callback returns.
                pool.shutdown(wait=False)
            self.withdrawal_future = future

        self.while_notification_sends(check_guard)
        self.withdrawal_future.result(timeout=5)
        with self.factory() as db:
            self.assertEqual(db.get(DoctorReview, "patient-case").status, "withdrawn")

    def test_parallel_new_jobs_respect_global_and_per_patient_queue_limits(self):
        content = photo_bytes()
        def operation(index):
            owner = ["patient", "other", "load0"][index % 3]
            return (owner, lambda db, actor: queue.enqueue(db, actor.id, f"capacity-submission-{index:04}",
                {"symptoms": "Synthetic rash"}, content, Image.open(io.BytesIO(content))))
        with mock.patch.object(settings, "ANALYSIS_MAX_PENDING", 3), mock.patch.object(settings, "ANALYSIS_MAX_PENDING_PER_USER", 2):
            results = self.race([operation(index) for index in range(9)])
        self.assertEqual(results.count(200), 3)
        self.assertEqual(results.count(429), 6)
        with self.factory() as db:
            self.assertEqual(db.query(AnalysisJob).count(), 3)
            for owner in ("patient", "other", "load0"):
                self.assertLessEqual(db.query(AnalysisJob).filter_by(user_id=owner).count(), 2)
        self.assertEqual([path.name for path in (self.environment.root / "uploads").iterdir()], ["sample.png"])

    def test_transient_retries_back_off_then_exhaust_without_leaking_inputs(self):
        content = photo_bytes()
        with self.factory() as db:
            identifier = queue.enqueue(db, "patient", "retry-submission-0001", {"symptoms": "Synthetic rash"}, content, Image.open(io.BytesIO(content))).id
        with mock.patch.object(settings, "ANALYSIS_MAX_ATTEMPTS", 3):
            for attempt in range(1, 4):
                identity = queue.claim(self.factory)
                self.assertIsNotNone(identity)
                queue.fail(self.factory, *identity, TimeoutError("PRIVATE diagnostic must not escape"))
                with self.factory() as db:
                    row = db.get(AnalysisJob, identifier)
                    self.assertNotIn("PRIVATE", row.error_message)
                    if attempt < 3:
                        self.assertEqual(row.status, "queued")
                        self.assertGreater((queue.utc(row.available_at) - queue.now()).total_seconds(), 15 * 2 ** (attempt - 1) - 2)
                        self.assertIsNotNone(row.image_bytes)
                    else:
                        self.assertEqual(row.status, "failed")
                        self.assertIsNone(row.image_bytes); self.assertEqual(row.payload, {})
                self.assertIsNone(queue.claim(self.factory))
                if attempt < 3:
                    with self.factory() as db:
                        db.get(AnalysisJob, identifier).available_at = queue.now(); db.commit()
        with self.factory() as db: self.assertEqual(db.query(Consultation).count(), 3)  # only seeded records

    def test_independent_rate_limiters_share_atomic_budget_under_contention(self):
        barrier = threading.Barrier(8, timeout=10)
        def check(_):
            limiter = DatabaseRateLimiter(self.factory, clock=lambda: 12001)
            barrier.wait()
            try:
                limiter.check("batch2", "synthetic-account", 3, 60)
                return 200
            except HTTPException as error:
                self.assertEqual(error.headers["Retry-After"], "59")
                return error.status_code
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(check, range(8)))
        self.assertEqual(results.count(200), 3); self.assertEqual(results.count(429), 5)
        with self.factory() as db:
            row = db.query(RequestRateLimit).filter_by(scope="batch2").one()
            self.assertEqual(row.request_count, 3)

    def test_full_queue_returns_retry_hint_and_does_not_accept_an_extra_job(self):
        content = photo_bytes()
        with mock.patch.object(settings, "ANALYSIS_MAX_PENDING", 1):
            with self.factory() as db:
                queue.enqueue(db, "patient", "full-queue-original-0001", {"symptoms": "Synthetic rash"}, content, Image.open(io.BytesIO(content)))
            with self.factory() as db:
                with self.assertRaises(HTTPException) as caught:
                    queue.enqueue(db, "other", "full-queue-rejected-0002", {"symptoms": "Synthetic rash"}, content, Image.open(io.BytesIO(content)))
                self.assertEqual(caught.exception.status_code, 429)
                self.assertEqual(caught.exception.headers, {"Retry-After": "30"})
        with self.factory() as db: self.assertEqual(db.query(AnalysisJob).count(), 1)
