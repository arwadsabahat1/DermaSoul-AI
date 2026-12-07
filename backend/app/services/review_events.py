from app.models.doctor_review import ReviewNotification
from app.models.doctor_workflow import ReviewAudit

MESSAGES = {
    "request_received": "A patient has shared an assessment for your review.",
    "review_received": "Your dermatologist has posted feedback on your review request.",
    "request_accepted": "Your dermatologist has accepted your review request.",
    "review_started": "Your dermatologist has started reviewing your case.",
    "request_declined": "Your dermatologist has declined your request. Sign in to read the reason.",
    "question_received": "Your dermatologist has a question about your shared case.",
    "answer_received": "A patient has answered your case question.",
    "addendum_received": "Your dermatologist has added a dated correction to your review.",
    "followup_received": "A patient has shared a follow-up update.",
    "appointment_requested": "A patient has requested an appointment.",
    "appointment_confirmed": "Your appointment has been confirmed.",
    "appointment_declined": "Your appointment request has been declined.",
    "appointment_cancelled": "An appointment has been cancelled.",
    "appointment_completed": "Your appointment has been marked completed.",
    "appointment_expired": "Your unconfirmed appointment request has been closed as expired.",
    "appointment_not_attended": "Your dermatologist has marked the appointment as not attended. Sign in to view the details.",
}


def event(db, case, recipient_id, kind, key):
    row = ReviewNotification(review_id=case.id, recipient_id=recipient_id, kind=kind, event_key=key)
    db.add(row)
    return row


def audit(db, actor, action, *, case=None, dermatologist_id=None, resource_type="case", resource_id=None, role=None):
    # Only identifiers, fixed action names and times; never clinical text, credentials or photo content.
    db.add(ReviewAudit(actor_id=actor.id if actor else None, actor_role=role or (actor.role if actor else "system"),
                       action=action, review_id=case.id if case else None,
                       dermatologist_id=case.dermatologist_id if case else dermatologist_id,
                       resource_type=resource_type, resource_id=resource_id or (case.id if case else None)))


def target_path(notification):
    return "/app/appointments" if notification.kind.startswith("appointment_") else f"/app/reviews/{notification.review_id}"
