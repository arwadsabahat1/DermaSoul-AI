"""Durable review email outbox, safe for multiple API workers and restarts."""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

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
# SMTP has bounded socket timeouts. A persisted claim also recovers if its process
# exits before recording the outcome, without holding any row lock during SMTP.
DELIVERY_LEASE_SECONDS = 300
DELIVERABLE = {"pending", "failed", "disabled"}


@dataclass(frozen=True, repr=False)
class DeliveryClaim:
    notification_id: str
    attempt_count: int
    attempted_at: datetime
    recipient_email: str
    body: str


def allowed_recipient(db, event, case):
    if not case:
        return None
    recipient = db.get(User, event.recipient_id)
    if not recipient or not recipient.is_active or event.kind not in MESSAGES:
        return None
    if event.recipient_id == case.doctor_user_id:
        access = active_access(db, user_id=recipient.id)
        if not access or access.dermatologist_id != case.dermatologist_id or case.status == "withdrawn":
            return None
    return recipient


def owns_claim(event, claim):
    from app.services.appointment_service import utc
    return bool(event and event.email_status in DELIVERABLE and event.last_attempt_at
                and event.attempt_count == claim.attempt_count
                and utc(event.last_attempt_at) == utc(claim.attempted_at))


def claim_delivery(notification_id):
    from app.services.appointment_service import utc
    with SessionLocal() as db:
        event = (db.query(ReviewNotification).filter_by(id=notification_id)
                 .with_for_update(skip_locked=True).first())
        if not event or event.email_status not in DELIVERABLE:
            return None
        timestamp = now()
        if event.next_attempt_at and utc(event.next_attempt_at) > timestamp:
            return None
        case = db.get(DoctorReview, event.review_id)
        recipient = allowed_recipient(db, event, case)
        if not recipient:
            event.email_status, event.next_attempt_at = "cancelled", None
        elif not settings.SMTP_ENABLED:
            event.email_status = "disabled"
            event.next_attempt_at = timestamp + timedelta(minutes=5)
        elif event.attempt_count >= settings.REVIEW_EMAIL_MAX_ATTEMPTS:
            event.email_status, event.next_attempt_at = "exhausted", None
        else:
            # Existing admin retry controls reject pending work, including a
            # leased retry that was previously failed or disabled.
            event.email_status = "pending"
            event.attempt_count += 1
            event.last_attempt_at = timestamp
            event.next_attempt_at = timestamp + timedelta(seconds=DELIVERY_LEASE_SECONDS)
            link = f"{settings.FRONTEND_BASE_URL}{target_path(event)}"
            claim = DeliveryClaim(event.id, event.attempt_count, timestamp, recipient.email,
                                  f"{MESSAGES[event.kind]}\n\nSign in to view it: {link}\n")
            db.commit()
            return claim
        db.commit()
    return None


def ready_to_send(claim):
    # Fresh permission check after committing the claim. Queued doctor notices
    # must not start delivery after consent/access has already ended.
    from app.services.appointment_service import utc
    with SessionLocal() as db:
        event = (db.query(ReviewNotification).filter_by(id=claim.notification_id)
                 .with_for_update(skip_locked=True).first())
        if (not owns_claim(event, claim) or not event.next_attempt_at
                or utc(event.next_attempt_at) <= now()):
            return False
        if not allowed_recipient(db, event, db.get(DoctorReview, event.review_id)):
            event.email_status, event.next_attempt_at = "cancelled", None
            db.commit()
            return False
    return True


def finish_delivery(claim, delivered):
    with SessionLocal() as db:
        event = (db.query(ReviewNotification).filter_by(id=claim.notification_id)
                 .with_for_update().first())
        if not owns_claim(event, claim):
            return
        case = db.get(DoctorReview, event.review_id)
        if delivered:
            # A generic notice already handed to SMTP cannot be recalled. Its
            # link still enforces current case access, including withdrawal.
            event.email_status, event.next_attempt_at = "sent", None
        elif not allowed_recipient(db, event, case):
            event.email_status, event.next_attempt_at = "cancelled", None
        elif event.attempt_count >= settings.REVIEW_EMAIL_MAX_ATTEMPTS:
            event.email_status, event.next_attempt_at = "exhausted", None
        else:
            event.email_status = "failed"
            event.next_attempt_at = now() + timedelta(seconds=RETRY_DELAYS[min(event.attempt_count - 1, len(RETRY_DELAYS) - 1)])
        if not delivered and event.email_status in {"failed", "exhausted"}:
            audit(db, None, "notification.delivery_failed", case=case, resource_type="notification", resource_id=event.id)
        db.commit()


def deliver_review_notification(notification_id):
    # Claims are committed before network I/O: no case/notification locks or DB
    # connection are held while SMTP waits. Expired claims can be retried, and
    # attempt identity fences a late sender from overwriting a newer attempt.
    # SMTP remains at-least-once if acceptance precedes a process interruption.
    try:
        claim = claim_delivery(notification_id)
        if claim and ready_to_send(claim):
            delivered = send_email("DermaSoul review update", claim.body, claim.recipient_email)
            finish_delivery(claim, delivered)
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
