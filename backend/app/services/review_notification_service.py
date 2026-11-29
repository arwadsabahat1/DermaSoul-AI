"""Durable review email outbox, safe for multiple API workers and restarts."""
import asyncio
import logging
from datetime import timedelta

from sqlalchemy import or_

from app.config import settings
from app.database import SessionLocal
from app.models import User
from app.models.doctor_review import DoctorReview, ReviewNotification
from app.services.doctor_review_service import active_access, now
from app.services.notification_service import send_email
from app.services.review_events import MESSAGES, audit, target_path

logger = logging.getLogger("dermasoul.notifications")
RETRY_DELAYS = (30, 120, 600, 1800, 7200, 14400, 28800, 43200, 86400, 86400)


def deliver_review_notification(notification_id):
    # A DB lock spans SMTP. Other workers skip it; a crashed transaction rolls back.
    # SMTP is at-least-once: a crash after acceptance can still cause a duplicate email.
    try:
        with SessionLocal() as db:
            existing = db.get(ReviewNotification, notification_id)
            if not existing:
                return
            case = db.query(DoctorReview).filter_by(id=existing.review_id).with_for_update(read=True, key_share=True).first()
            if not case:
                return
            event = (db.query(ReviewNotification).filter_by(id=notification_id)
                     .with_for_update(skip_locked=True).populate_existing().first())
            if not event or event.email_status not in {"pending", "failed", "disabled"}:
                return
            from app.services.appointment_service import utc
            if event.next_attempt_at and utc(event.next_attempt_at) > now():
                return
            recipient = db.get(User, event.recipient_id)
            allowed = bool(recipient and recipient.is_active and event.kind in MESSAGES)
            if allowed and event.recipient_id == case.doctor_user_id:
                access = active_access(db, user_id=recipient.id)
                allowed = bool(access and access.dermatologist_id == case.dermatologist_id and case.status != "withdrawn")
            if not allowed:
                event.email_status, event.next_attempt_at = "cancelled", None
            elif not settings.SMTP_ENABLED:
                event.email_status = "disabled"
                event.next_attempt_at = now() + timedelta(minutes=5)
            elif event.attempt_count >= settings.REVIEW_EMAIL_MAX_ATTEMPTS:
                event.email_status, event.next_attempt_at = "exhausted", None
            else:
                event.attempt_count += 1
                event.last_attempt_at = now()
                link = f"{settings.FRONTEND_BASE_URL}{target_path(event)}"
                delivered = send_email("DermaSoul review update", f"{MESSAGES[event.kind]}\n\nSign in to view it: {link}\n", recipient.email)
                if delivered:
                    event.email_status, event.next_attempt_at = "sent", None
                elif event.attempt_count >= settings.REVIEW_EMAIL_MAX_ATTEMPTS:
                    event.email_status, event.next_attempt_at = "exhausted", None
                else:
                    event.email_status = "failed"
                    event.next_attempt_at = now() + timedelta(seconds=RETRY_DELAYS[min(event.attempt_count - 1, len(RETRY_DELAYS) - 1)])
                if not delivered:
                    audit(db, None, "notification.delivery_failed", case=case, resource_type="notification", resource_id=event.id)
            db.commit()
    except Exception:
        logger.warning("A review notification email could not be processed; the saved event will be checked again.")


def due_notification_ids(limit=20):
    with SessionLocal() as db:
        return [row[0] for row in db.query(ReviewNotification.id).filter(
            ReviewNotification.email_status.in_(["pending", "failed", "disabled"]),
            or_(ReviewNotification.next_attempt_at.is_(None), ReviewNotification.next_attempt_at <= now()),
        ).order_by(ReviewNotification.created_at).limit(limit).all()]


def deliver_due_review_notifications(limit=20):
    ids = due_notification_ids(limit)
    for event_id in ids:
        deliver_review_notification(event_id)
    return len(ids)


async def notification_worker(stop):
    while not stop.is_set():
        try:
            ids = await asyncio.to_thread(due_notification_ids)
            for event_id in ids:
                if stop.is_set():
                    return
                await asyncio.to_thread(deliver_review_notification, event_id)
        except Exception:
            logger.warning("Review delivery worker could not check the queue; it will retry.")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.REVIEW_EMAIL_POLL_SECONDS)
        except asyncio.TimeoutError:
            pass
