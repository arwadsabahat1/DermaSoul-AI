"""Patient-owned summaries and a timeline derived from recorded events only.

These reads do not modify clinical records, notifications or audit history.
"""
from sqlalchemy import DateTime, cast, exists, func, literal, select, union_all

from app.models import Consultation, Dermatologist, User
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.models.doctor_workflow import (
    AppointmentSlot, ReviewAddendum, ReviewAppointment, ReviewAudit, ReviewProgress, ReviewQuestion,
)
from app.services.doctor_review_service import now

OPEN = ("accepted", "in_review", "reviewed")
ACTIVE = ("pending", *OPEN)
APPOINTMENT_ACTIONS = tuple("appointment." + state for state in ("confirmed", "declined", "cancelled", "completed", "expired", "not_attended"))


def available_doctor():
    return exists(select(DoctorAccess.id).join(Dermatologist, Dermatologist.id == DoctorAccess.dermatologist_id)
                  .join(User, User.id == DoctorAccess.user_id).where(
                      DoctorAccess.dermatologist_id == DoctorReview.dermatologist_id,
                      DoctorAccess.user_id == DoctorReview.doctor_user_id, DoctorAccess.is_active.is_(True),
                      Dermatologist.is_active.is_(True), User.is_active.is_(True)))


def recorded_events(case_ids):
    """One bounded/paginatable SQL feed; never select text, photo blobs or raw audit details."""
    # SQL CAST is required: PostgreSQL otherwise resolves the first NULL-only UNION branches as text.
    empty_date = cast(literal(None), DateTime(timezone=True))

    def columns(prefix, identifier, kind, timestamp, review_id, scheduled=empty_date):
        return [(literal(prefix) + identifier).label("id"),
                (literal(kind) if isinstance(kind, str) else kind).label("kind"),
                timestamp.label("occurred_at"), review_id.label("review_id"),
                identifier.label("resource_id"), scheduled.label("scheduled_at")]

    branches = []
    for kind, field in (("shared", "consented_at"), ("accepted", "accepted_at"),
                        ("started", "started_at"), ("feedback", "reviewed_at"),
                        ("declined", "declined_at"), ("withdrawn", "withdrawn_at")):
        timestamp = getattr(DoctorReview, field)
        branches.append(select(*columns(kind + ":", DoctorReview.id, kind, timestamp, DoctorReview.id))
                        .where(DoctorReview.id.in_(case_ids), timestamp.is_not(None)))
    branches.append(select(*columns("assessment:", Consultation.id, "assessment", Consultation.created_at, DoctorReview.id))
                    .join(DoctorReview, DoctorReview.consultation_id == Consultation.id)
                    .where(DoctorReview.id.in_(case_ids)))
    for model, kind, field in ((ReviewQuestion, "question", "created_at"), (ReviewQuestion, "answer", "answered_at"),
                               (ReviewAddendum, "correction", "created_at"), (ReviewProgress, "progress", "created_at")):
        timestamp = getattr(model, field)
        branches.append(select(*columns(kind + ":", model.id, kind, timestamp, model.review_id))
                        .where(model.review_id.in_(case_ids), timestamp.is_not(None)))
    branches.append(select(*columns("appointment_requested:", ReviewAppointment.id, "appointment_requested",
                                   ReviewAppointment.created_at, ReviewAppointment.review_id, AppointmentSlot.starts_at))
                    .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id)
                    .where(ReviewAppointment.review_id.in_(case_ids)))
    # Only known appointment changes are exposed, after matching the actual case and appointment.
    branches.append(select(*columns("appointment_event:", ReviewAudit.id,
                                    func.replace(ReviewAudit.action, ".", "_"), ReviewAudit.created_at,
                                    ReviewAudit.review_id, AppointmentSlot.starts_at))
                    .join(ReviewAppointment, (ReviewAppointment.id == ReviewAudit.resource_id)
                          & (ReviewAppointment.review_id == ReviewAudit.review_id))
                    .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id)
                    .where(ReviewAudit.review_id.in_(case_ids), ReviewAudit.resource_type == "appointment",
                           ReviewAudit.action.in_(APPOINTMENT_ACTIONS)))
    # A legacy record may only retain its latest status/time. Do not reconstruct missing transitions.
    recorded_change = exists(select(ReviewAudit.id).where(
        ReviewAudit.resource_id == ReviewAppointment.id, ReviewAudit.review_id == ReviewAppointment.review_id,
        ReviewAudit.resource_type == "appointment", ReviewAudit.action == literal("appointment.") + ReviewAppointment.status))
    branches.append(select(*columns("appointment_status:", ReviewAppointment.id,
                                    literal("appointment_") + ReviewAppointment.status, ReviewAppointment.updated_at,
                                    ReviewAppointment.review_id, AppointmentSlot.starts_at))
                    .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id)
                    .where(ReviewAppointment.review_id.in_(case_ids), ReviewAppointment.status != "requested",
                           ReviewAppointment.updated_at.is_not(None), ~recorded_change))
    return union_all(*branches).subquery("recorded_case_events")


def case_timeline(db, case_id, limit, offset):
    feed = recorded_events(select(DoctorReview.id).where(DoctorReview.id == case_id))
    total = db.scalar(select(func.count()).select_from(feed))
    rows = db.execute(select(feed).order_by(feed.c.occurred_at.desc(), feed.c.id).offset(offset).limit(limit)).mappings()
    unanswered = db.query(ReviewQuestion).filter(ReviewQuestion.review_id == case_id, ReviewQuestion.answer.is_(None)).count()
    return {"total": total, "unanswered_questions": unanswered, "items": [dict(row) for row in rows]}


def patient_dashboard(db, user):
    owned = select(DoctorReview.id).where(DoctorReview.patient_id == user.id)
    # Most new patients have no shared cases. Avoid building the event feed for an empty dashboard.
    if not db.scalar(select(exists(owned))):
        return {"unanswered_questions": 0, "new_feedback": 0, "active_review_count": 0,
                "attention": [], "active_reviews": [], "next_appointment": None}
    feed = recorded_events(owned.where(DoctorReview.status.in_(ACTIVE)))
    latest = select(feed.c.review_id, func.max(feed.c.occurred_at).label("latest_at")).group_by(feed.c.review_id).subquery()
    unanswered = (select(ReviewQuestion.review_id, func.count().label("count"))
                  .where(ReviewQuestion.answer.is_(None), ReviewQuestion.review_id.in_(owned))
                  .group_by(ReviewQuestion.review_id).subquery())
    needs_answer = (db.query(DoctorReview.id, DoctorReview.doctor_name, unanswered.c.count,
                            latest.c.latest_at)
                    .join(unanswered, unanswered.c.review_id == DoctorReview.id)
                    .outerjoin(latest, latest.c.review_id == DoctorReview.id)
                    .filter(DoctorReview.patient_id == user.id, DoctorReview.status.in_(OPEN), available_doctor()))
    question_count = (db.query(func.coalesce(func.sum(unanswered.c.count), 0))
                      .select_from(DoctorReview).join(unanswered, unanswered.c.review_id == DoctorReview.id)
                      .filter(DoctorReview.patient_id == user.id, DoctorReview.status.in_(OPEN), available_doctor()).scalar())
    attention = [{"id": "questions:" + row.id, "kind": "question", "review_id": row.id,
                  "doctor_name": row.doctor_name, "question_count": row.count, "created_at": row.latest_at,
                  "notification_id": None}
                 for row in needs_answer.order_by(latest.c.latest_at.desc(), DoctorReview.id).limit(3)]
    feedback = (db.query(ReviewNotification, DoctorReview.doctor_name)
                .join(DoctorReview, DoctorReview.id == ReviewNotification.review_id)
                .filter(DoctorReview.patient_id == user.id, ReviewNotification.recipient_id == user.id,
                        ReviewNotification.read_at.is_(None), ReviewNotification.kind.in_(("review_received", "addendum_received"))))
    feedback_count = feedback.count()
    for notification, name in feedback.order_by(ReviewNotification.created_at.desc(), ReviewNotification.id).limit(3):
        attention.append({"id": notification.id, "kind": "correction" if notification.kind == "addendum_received" else "feedback",
                          "review_id": notification.review_id, "doctor_name": name, "question_count": 0,
                          "created_at": notification.created_at, "notification_id": notification.id})
    cases = (db.query(DoctorReview.id, DoctorReview.doctor_name, DoctorReview.status,
                      available_doctor().label("doctor_available"), func.coalesce(unanswered.c.count, 0).label("question_count"),
                      latest.c.latest_at)
             .outerjoin(unanswered, unanswered.c.review_id == DoctorReview.id)
             .outerjoin(latest, latest.c.review_id == DoctorReview.id)
             .filter(DoctorReview.patient_id == user.id, DoctorReview.status.in_(ACTIVE)))
    total_active = db.query(DoctorReview).filter(DoctorReview.patient_id == user.id, DoctorReview.status.in_(ACTIVE)).count()
    active = [{"id": row.id, "doctor_name": row.doctor_name, "status": row.status,
               "doctor_available": row.doctor_available, "unanswered_questions": row.question_count,
               "latest_activity_at": row.latest_at}
              for row in cases.order_by(latest.c.latest_at.desc(), DoctorReview.id).limit(5)]
    # Include an appointment already in progress, but never show a past/cancelled slot as next.
    upcoming = (db.query(ReviewAppointment.id, ReviewAppointment.review_id, ReviewAppointment.status,
                         DoctorReview.doctor_name, AppointmentSlot.starts_at, AppointmentSlot.ends_at,
                         AppointmentSlot.mode)
                .join(DoctorReview, DoctorReview.id == ReviewAppointment.review_id)
                .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id)
                .filter(ReviewAppointment.patient_id == user.id, DoctorReview.patient_id == user.id,
                        ReviewAppointment.status.in_(("requested", "confirmed")), AppointmentSlot.ends_at > now())
                .order_by(AppointmentSlot.starts_at, ReviewAppointment.id).first())
    return {"unanswered_questions": question_count, "new_feedback": feedback_count,
            "active_review_count": total_active, "attention": attention, "active_reviews": active,
            "next_appointment": dict(upcoming._mapping) if upcoming else None}
