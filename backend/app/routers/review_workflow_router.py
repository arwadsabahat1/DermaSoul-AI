from io import BytesIO
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.models.doctor_review import DoctorReview, ReviewNotification
from app.models.doctor_workflow import ReviewQuestion, ReviewAddendum, ReviewProgress, AppointmentSlot, ReviewAppointment, ReviewAudit
from app.routers.auth_router import get_admin_user, get_current_user
from app.routers.doctor_review_router import private_response
from app.schemas.doctor_review_schema import (ReviewStatusRequest, QuestionRequest, AnswerRequest, AddendumRequest,
                                            SlotRequest, AppointmentRequest, AppointmentStatusRequest)
from app.services import review_workflow_service as workflow, appointment_service as appointments
from app.services.doctor_review_service import authorised_case, case_summary, now
from app.services.image_validation_service import validate_uploaded_image
from app.services.review_events import audit, MESSAGES
from app.services.review_notification_service import deliver_review_notification
from app.services.request_limit_service import get_rate_limiter
from app.services.patient_dashboard_service import patient_dashboard, case_timeline

router = APIRouter(prefix="/api/doctor-reviews", tags=["Doctor workflow"], dependencies=[Depends(private_response)])


@router.get("/patient-dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return patient_dashboard(db, user)


@router.get("/cases/{case_id}/timeline")
def timeline(case_id: str, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    authorised_case(db, case_id, user)
    return case_timeline(db, case_id, limit, offset)


def queue(tasks, ids):
    for event_id in ids if isinstance(ids, list) else [ids]:
        if event_id:
            tasks.add_task(deliver_review_notification, event_id)


@router.post("/cases/{case_id}/status")
def status(case_id: str, data: ReviewStatusRequest, tasks: BackgroundTasks,
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row, ids = workflow.change_status(db, case_id, data, user)
    queue(tasks, ids)
    return case_summary(row)


@router.get("/cases/{case_id}/questions")
def questions(case_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), unanswered: bool = False,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = authorised_case(db, case_id, user)
    query = db.query(ReviewQuestion).filter_by(review_id=case.id)
    if unanswered:
        query = query.filter(ReviewQuestion.answer.is_(None))
    result = {"total": query.count(), "items": [workflow.question_summary(row) for row in query.order_by(ReviewQuestion.created_at).offset(offset).limit(limit)]}
    audit(db, user, "case.questions_viewed", case=case); db.commit()
    return result


@router.post("/cases/{case_id}/questions", status_code=201)
def ask(case_id: str, data: QuestionRequest, tasks: BackgroundTasks, request: Request,
        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("review-question", user.id, 30, 3600)
    row, event_id = workflow.ask_question(db, case_id, data, user)
    queue(tasks, event_id)
    return workflow.question_summary(row)


@router.post("/cases/{case_id}/questions/{question_id}/answer")
def answer(case_id: str, question_id: str, data: AnswerRequest, tasks: BackgroundTasks,
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row, event_id = workflow.answer_question(db, case_id, question_id, data, user)
    queue(tasks, event_id)
    return workflow.question_summary(row)


@router.get("/cases/{case_id}/addenda")
def corrections(case_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = authorised_case(db, case_id, user)
    query = db.query(ReviewAddendum).filter_by(review_id=case.id)
    result = {"total": query.count(), "items": [workflow.correction_summary(row) for row in query.order_by(ReviewAddendum.created_at).offset(offset).limit(limit)]}
    audit(db, user, "case.addenda_viewed", case=case); db.commit()
    return result


@router.post("/cases/{case_id}/addenda", status_code=201)
def addendum(case_id: str, data: AddendumRequest, tasks: BackgroundTasks, request: Request,
             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("review-addendum", user.id, 20, 3600)
    row, event_id = workflow.add_correction(db, case_id, data, user)
    queue(tasks, event_id)
    return workflow.correction_summary(row)


@router.get("/cases/{case_id}/progress")
def progress(case_id: str, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = authorised_case(db, case_id, user)
    query = db.query(ReviewProgress).filter_by(review_id=case.id)
    total = query.count()
    rows = query.add_columns(ReviewProgress.photo_data.is_not(None)).order_by(ReviewProgress.created_at.desc()).offset(offset).limit(limit).all()
    result = {"total": total, "items": [workflow.progress_summary(row, photo) for row, photo in rows]}
    audit(db, user, "case.progress_viewed", case=case); db.commit()
    return result


@router.post("/cases/{case_id}/progress", status_code=201)
def share_progress(case_id: str, tasks: BackgroundTasks, request: Request, symptoms: str = Form(..., max_length=2000),
                   consent: bool = Form(False), photo: UploadFile | None = File(None),
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("review-progress", user.id, 20, 86400)
    case = authorised_case(db, case_id, user)
    if case.patient_id != user.id:
        raise HTTPException(403, "Only the patient can share a progress update.")
    if consent is not True:
        raise HTTPException(422, "Confirm that you agree to share this update with the assigned doctor.")
    content = None
    if photo and photo.filename:
        try:
            raw = photo.file.read(settings.MAX_IMAGE_SIZE_MB * 1024 * 1024 + 1)
            image = validate_uploaded_image(photo, raw)
            image.thumbnail((1600, 1600))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=85, optimize=True)
            content = buffer.getvalue()
            if len(content) > 2 * 1024 * 1024:
                raise HTTPException(413, "Please resize the follow-up photo to a smaller image.")
        finally:
            photo.file.close()
    row, event_id = workflow.add_progress(db, case_id, symptoms, consent, content, user)
    queue(tasks, event_id)
    return workflow.progress_summary(row, content is not None)


@router.get("/cases/{case_id}/progress/{progress_id}/image")
def progress_image(case_id: str, progress_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = authorised_case(db, case_id, user)
    row = db.query(ReviewProgress).filter_by(id=progress_id, review_id=case.id).first()
    if not row or row.photo_data is None:
        raise HTTPException(404, "Follow-up image not found.")
    content = row.photo_data
    audit(db, user, "progress.image_viewed", case=case, resource_type="progress", resource_id=row.id); db.commit()
    return Response(content, media_type="image/jpeg", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/slots")
def slots(dermatologist_id: str, limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
          _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = appointments.available_slots(db, dermatologist_id)
    return {"total": query.count(), "items": [appointments.slot_summary(row) for row in query.order_by(AppointmentSlot.starts_at).offset(offset).limit(limit)]}


@router.get("/slots/mine")
def my_slots(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access = appointments.require_doctor(db, user)
    query = db.query(AppointmentSlot).filter_by(doctor_user_id=user.id, dermatologist_id=access.dermatologist_id, is_active=True).filter(AppointmentSlot.ends_at > now())
    return {"total": query.count(), "items": [appointments.slot_summary(row) for row in query.order_by(AppointmentSlot.starts_at).offset(offset).limit(limit)]}


@router.post("/slots", status_code=201)
def create_slot(data: SlotRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return appointments.slot_summary(appointments.create_slot(db, data, user))


@router.post("/slots/{slot_id}/remove")
def remove_slot(slot_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    appointments.remove_slot(db, slot_id, user)
    return {"message": "Slot removed."}


@router.get("/appointments")
def appointment_list(scope: Literal["patient", "doctor"] = "patient", review_id: str | None = None,
                     limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Fetch each page's case/slot in the same query, rather than two reads per row.
    query = (db.query(ReviewAppointment, DoctorReview, AppointmentSlot)
             .join(DoctorReview, DoctorReview.id == ReviewAppointment.review_id)
             .join(AppointmentSlot, AppointmentSlot.id == ReviewAppointment.slot_id))
    if scope == "doctor":
        access = appointments.require_doctor(db, user)
        query = query.filter(AppointmentSlot.doctor_user_id == user.id,
                  AppointmentSlot.dermatologist_id == access.dermatologist_id)
    else:
        query = query.filter(ReviewAppointment.patient_id == user.id)
    if review_id:
        authorised_case(db, review_id, user)
        query = query.filter(ReviewAppointment.review_id == review_id)
    total = query.count()
    rows = query.order_by(ReviewAppointment.created_at.desc()).offset(offset).limit(limit).all()
    result = {"total": total, "items": [appointments.appointment_summary(db, row, user, case=case, slot=slot) for row, case, slot in rows]}
    audit(db, user, "appointments.viewed", resource_type="appointments", role="patient" if scope == "patient" else "doctor"); db.commit()
    return result


@router.post("/appointments", status_code=201)
def book(data: AppointmentRequest, tasks: BackgroundTasks, request: Request,
         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("review-booking", user.id, 20, 3600)
    row, event_id = appointments.request_appointment(db, data, user)
    queue(tasks, event_id)
    return appointments.appointment_summary(db, row, user)


@router.post("/appointments/{appointment_id}/status")
def appointment_status(appointment_id: str, data: AppointmentStatusRequest, tasks: BackgroundTasks,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row, event_id = appointments.change_appointment(db, appointment_id, data, user)
    queue(tasks, event_id)
    return appointments.appointment_summary(db, row, user)


@router.get("/admin/activity")
def activity(action: str | None = None, review_id: str | None = None,
             limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
             _: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    query = db.query(ReviewAudit, User.email).outerjoin(User, User.id == ReviewAudit.actor_id)
    if action:
        query = query.filter(ReviewAudit.action == action)
    if review_id:
        query = query.filter(ReviewAudit.review_id == review_id)
    total = query.count()
    rows = query.order_by(ReviewAudit.created_at.desc()).offset(offset).limit(limit).all()
    return {"total": total, "items": [{"id": row.id, "actor_email": email, "actor_role": row.actor_role,
            "action": row.action, "review_id": row.review_id, "resource_type": row.resource_type,
            "resource_id": row.resource_id, "created_at": row.created_at} for row, email in rows]}


@router.get("/admin/delivery")
def delivery(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
             _: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    query = db.query(ReviewNotification)
    counts = dict(db.query(ReviewNotification.email_status, func.count(ReviewNotification.id)).group_by(ReviewNotification.email_status).all())
    return {"total": query.count(), "counts": counts, "items": [{"id": row.id, "kind": row.kind, "message": MESSAGES.get(row.kind, "Review update"),
            "email_status": row.email_status, "attempt_count": row.attempt_count,
            "next_attempt_at": row.next_attempt_at, "created_at": row.created_at}
            for row in query.order_by(ReviewNotification.created_at.desc()).offset(offset).limit(limit)]}


@router.post("/admin/delivery/{notification_id}/retry")
def retry_delivery(notification_id: str, tasks: BackgroundTasks, user: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    existing = db.get(ReviewNotification, notification_id)
    if not existing:
        raise HTTPException(404, "Notification not found.")
    case = db.query(DoctorReview).filter_by(id=existing.review_id).with_for_update(read=True, key_share=True).first()
    row = db.query(ReviewNotification).filter_by(id=notification_id).with_for_update().populate_existing().first()
    if not row:
        raise HTTPException(404, "Notification not found.")
    if row.email_status not in {"failed", "disabled", "exhausted"}:
        raise HTTPException(409, "Only undelivered email can be retried.")
    row.email_status, row.next_attempt_at, row.attempt_count = "pending", None, 0
    audit(db, user, "notification.retry_requested", case=case, resource_type="notification", resource_id=row.id)
    db.commit()
    queue(tasks, row.id)
    return {"message": "Email retry queued. The in-app notification is unchanged."}
