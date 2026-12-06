"""Privacy withdrawal must not wait for a slow external mail server."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import mock

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import test_reliability_postgres as previous
from app.config import settings
from app.models import User
from app.models.doctor_review import DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewAppointment
from app.routers import doctor_review_router
from app.schemas.doctor_review_schema import AppointmentRequest
from app.services import appointment_service, doctor_review_service
from app.services import review_notification_service as outbox


class NotificationConcurrencyTests(previous.PostgresReliabilityTests):
    def test_slow_email_does_not_block_withdrawal_or_keep_doctor_access(self):
        with self.factory() as db:
            appointment, _ = appointment_service.request_appointment(db,
                AppointmentRequest(review_id="patient-case", slot_id="slot"), db.get(User, "patient"))
            appointment_id = appointment.id
            db.add(ReviewNotification(id="slow-mail", review_id="patient-case", recipient_id="doctor", kind="request_received"))
            db.add(ReviewNotification(id="later-mail", review_id="patient-case", recipient_id="doctor", kind="answer_received"))
            db.commit()
        entered, release = threading.Event(), threading.Event()

        def slow_send(_subject, body, _recipient):
            self.assertNotIn("Eczema", body)
            self.assertNotIn("Synthetic rash", body)
            entered.set()
            self.assertTrue(release.wait(8), "Test mail was never released")
            return True

        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", side_effect=slow_send) as mail:
            with ThreadPoolExecutor(max_workers=1) as pool:
                delivery = pool.submit(outbox.deliver_review_notification, "slow-mail")
                try:
                    self.assertTrue(entered.wait(5), "Mail delivery did not start")
                    self.assertEqual(self.environment.pool_current, 0, "SMTP retained a database connection")
                    with self.factory() as db:
                        db.execute(text("SET LOCAL lock_timeout='200ms'"))
                        result = doctor_review_router.withdraw("patient-case", BackgroundTasks(), db.get(User, "patient"), db)
                    self.assertEqual(result["status"], "withdrawn")
                    with self.factory() as db:
                        self.assertEqual(db.get(ReviewAppointment, appointment_id).status, "cancelled")
                        with self.assertRaises(HTTPException) as denied:
                            doctor_review_service.authorised_case(db, "patient-case", db.get(User, "doctor"))
                        self.assertEqual(denied.exception.status_code, 404)
                    # A message not yet handed to SMTP must respect revoked sharing.
                    outbox.deliver_review_notification("later-mail")
                    self.assertEqual(mail.call_count, 1)
                finally:
                    release.set()
                delivery.result(timeout=5)
        with self.factory() as db:
            self.assertEqual(db.get(ReviewNotification, "slow-mail").email_status, "sent")
            self.assertEqual(db.get(ReviewNotification, "later-mail").email_status, "cancelled")

    def pending_mail(self):
        with self.factory() as db:
            db.add(ReviewNotification(id="mail-claim", review_id="patient-case", recipient_id="doctor", kind="request_received"))
            db.commit()

    def test_read_notification_remains_available_while_smtp_is_slow(self):
        self.pending_mail()
        entered, release = threading.Event(), threading.Event()
        def slow_send(*_args):
            entered.set()
            self.assertTrue(release.wait(8))
            return True
        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", side_effect=slow_send):
            with ThreadPoolExecutor(max_workers=1) as pool:
                delivery = pool.submit(outbox.deliver_review_notification, "mail-claim")
                try:
                    self.assertTrue(entered.wait(5))
                    with self.factory() as db:
                        db.execute(text("SET LOCAL lock_timeout='200ms'"))
                        doctor_review_router.mark_read("mail-claim", db.get(User, "doctor"), db)
                finally:
                    release.set()
                delivery.result(timeout=5)
        with self.factory() as db:
            event = db.get(ReviewNotification, "mail-claim")
            self.assertIsNotNone(event.read_at)
            self.assertEqual(event.email_status, "sent")

    def test_interrupted_delivery_waits_for_lease_then_recovers(self):
        self.pending_mail()
        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", side_effect=RuntimeError("simulated interruption")) as mail:
            outbox.deliver_review_notification("mail-claim")
            outbox.deliver_review_notification("mail-claim")
            self.assertEqual(mail.call_count, 1)
        with self.factory() as db:
            event = db.get(ReviewNotification, "mail-claim")
            self.assertEqual((event.email_status, event.attempt_count), ("pending", 1))
            self.assertGreater(event.next_attempt_at, doctor_review_service.now())
            event.next_attempt_at = doctor_review_service.now() - timedelta(seconds=1)
            db.commit()
        with mock.patch.object(settings, "SMTP_ENABLED", True), mock.patch.object(outbox, "send_email", return_value=True) as mail:
            outbox.deliver_due_review_notifications()
            self.assertEqual(mail.call_count, 1)
        with self.factory() as db:
            event = db.get(ReviewNotification, "mail-claim")
            self.assertEqual((event.email_status, event.attempt_count), ("sent", 2))

    def test_expired_sender_cannot_overwrite_newer_delivery_attempt(self):
        self.pending_mail()
        with mock.patch.object(settings, "SMTP_ENABLED", True):
            first = outbox.claim_delivery("mail-claim")
            with self.factory() as db:
                db.get(ReviewNotification, "mail-claim").next_attempt_at = doctor_review_service.now() - timedelta(seconds=1)
                db.commit()
            second = outbox.claim_delivery("mail-claim")
            self.assertEqual((first.attempt_count, second.attempt_count), (1, 2))
            self.assertFalse(outbox.ready_to_send(first))
            outbox.finish_delivery(second, True)
            outbox.finish_delivery(first, False)
        with self.factory() as db:
            event = db.get(ReviewNotification, "mail-claim")
            self.assertEqual((event.email_status, event.attempt_count, event.next_attempt_at), ("sent", 2, None))

    def test_withdrawal_between_claim_and_send_cancels_unsent_doctor_notice(self):
        self.pending_mail()
        with mock.patch.object(settings, "SMTP_ENABLED", True):
            claim = outbox.claim_delivery("mail-claim")
            with self.factory() as db:
                doctor_review_router.withdraw("patient-case", BackgroundTasks(), db.get(User, "patient"), db)
            self.assertFalse(outbox.ready_to_send(claim))
        with self.factory() as db:
            self.assertEqual(db.get(ReviewNotification, "mail-claim").email_status, "cancelled")

    def test_inflight_retry_cannot_be_reset_by_admin(self):
        self.pending_mail()
        with self.factory() as db:
            db.get(ReviewNotification, "mail-claim").email_status = "failed"
            db.commit()
        with mock.patch.object(settings, "SMTP_ENABLED", True):
            outbox.claim_delivery("mail-claim")
        from app.routers.review_workflow_router import retry_delivery
        with self.factory() as db:
            with self.assertRaises(HTTPException) as denied:
                retry_delivery("mail-claim", BackgroundTasks(), db.get(User, "admin"), db)
            self.assertEqual(denied.exception.status_code, 409)

    def test_blocked_withdrawal_rolls_back_and_returns_retryable_conflict(self):
        with self.factory() as blocker:
            blocker.query(DoctorReview).filter_by(id="patient-case").with_for_update().one()
            with self.factory() as db:
                db.execute(text("SET LOCAL lock_timeout='200ms'"))
                tasks = BackgroundTasks()
                with self.assertRaises(HTTPException) as busy:
                    doctor_review_router.withdraw("patient-case", tasks, db.get(User, "patient"), db)
                self.assertEqual(busy.exception.status_code, 409)
                self.assertEqual(busy.exception.headers, {"Retry-After": "1"})
                self.assertIn("Sharing has not been stopped", busy.exception.detail)
                self.assertEqual(tasks.tasks, [])
                self.assertEqual(db.get(DoctorReview, "patient-case").status, "accepted")
        # Unrelated database errors retain their normal handling, rather than
        # being mislabeled as a harmless concurrent update.
        database = mock.Mock()
        failure = OperationalError("controlled test", {}, RuntimeError("unrelated database failure"))
        database.query.side_effect = failure
        with self.assertRaises(OperationalError):
            doctor_review_router.withdraw("patient-case", BackgroundTasks(), mock.Mock(id="patient"), database)
        database.rollback.assert_called_once()

