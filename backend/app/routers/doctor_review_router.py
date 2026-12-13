from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Dermatologist, User
from app.models.doctor_review import DoctorAccess, DoctorReview, ReviewNotification
from app.routers.auth_router import get_admin_user, get_current_user
from app.schemas.doctor_review_schema import ApproveDoctorRequest, CreateReviewRequest, SubmitReviewRequest
from app.services import doctor_review_service as service
from app.services.request_limit_service import get_rate_limiter
from app.services.review_notification_service import MESSAGES, deliver_review_notification
from app.services.review_events import audit, target_path
from app.schemas.assistant_case_schema import AssistantCaseContext, AssistantCaseSelection
from app.services import assistant_case_service
from app.services.assistant_read_service import AssistantRecordId, MAX_ASSISTANT_OFFSET, get_assistant_reader

def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/doctor-reviews", tags=["Doctor reviews"], dependencies=[Depends(private_response)])


@router.get('/assistant-selection', response_model=AssistantCaseSelection)
def assistant_selection(scope: Literal['sent', 'received'] = 'sent', offset: int = Query(0, ge=0, le=MAX_ASSISTANT_OFFSET),
                        user: User = Depends(get_assistant_reader), db: Session = Depends(get_db)):
    return assistant_case_service.selection(db, user, scope, offset)


@router.get('/cases/{case_id}/assistant-context', response_model=AssistantCaseContext)
def assistant_context(case_id: AssistantRecordId, user: User = Depends(get_assistant_reader), db: Session = Depends(get_db)):
    return assistant_case_service.context(db, user, case_id)


@router.get("/workspace")
def workspace(response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    access = service.active_access(db, user_id=user.id)
    unread = db.query(func.count(ReviewNotification.id)).filter(ReviewNotification.recipient_id == user.id,
                                                              ReviewNotification.read_at.is_(None)).scalar()
    return {"doctor": service.access_summary(db, access) if access else None, "unread_count": unread}


@router.get("/available")
def available(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (db.query(Dermatologist).join(DoctorAccess, DoctorAccess.dermatologist_id == Dermatologist.id)
            .join(User, User.id == DoctorAccess.user_id).filter(Dermatologist.is_active.is_(True),
             DoctorAccess.is_active.is_(True), User.is_active.is_(True)).order_by(Dermatologist.full_name).all())
    return [{"id": row.id, "full_name": row.full_name, "clinic_name": row.clinic_name,
             "city": row.city, "specialties": row.specialties} for row in rows]


@router.get("/admin/access")
def access_list(_: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    return [service.access_summary(db, row, admin=True) for row in db.query(DoctorAccess).order_by(DoctorAccess.approved_at.desc()).all()]


@router.post("/admin/access")
def approve(data: ApproveDoctorRequest, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    return service.access_summary(db, service.approve_doctor(db, data, admin), admin=True)


@router.delete("/admin/access/{access_id}")
def revoke(access_id: str, tasks: BackgroundTasks, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    access = db.query(DoctorAccess).filter(DoctorAccess.id == access_id).with_for_update().first()
    if not access:
        raise HTTPException(404, "Doctor access not found.")
    access.is_active, access.revoked_at = False, service.now()
    from app.services.review_workflow_service import cancel_case_appointments
    events = []
    for case in db.query(DoctorReview).filter_by(doctor_user_id=access.user_id, dermatologist_id=access.dermatologist_id).order_by(DoctorReview.id).with_for_update():
        events.extend(cancel_case_appointments(db, case, admin))
    audit(db, admin, "doctor.revoked", dermatologist_id=access.dermatologist_id, resource_type="doctor_access", resource_id=access.id)
    db.flush()
    event_ids = [event.id for event in events]
    db.commit()
    for event_id in event_ids:
        tasks.add_task(deliver_review_notification, event_id)
    return {"message": "Doctor access revoked. Existing account roles are unchanged."}


@router.get("/notifications")
def notifications(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(ReviewNotification).filter(ReviewNotification.recipient_id == user.id)
    return {"total": query.count(), "items": [{"id": row.id, "review_id": row.review_id,
            "message": MESSAGES[row.kind], "read_at": row.read_at, "created_at": row.created_at,
            "email_status": row.email_status, "target_path": target_path(row)} for row in query.order_by(ReviewNotification.created_at.desc()).offset(offset).limit(limit)]}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    event = db.query(ReviewNotification).filter(ReviewNotification.id == notification_id,
                                               ReviewNotification.recipient_id == user.id).first()
    if not event:
        raise HTTPException(404, "Notification not found.")
    if event.read_at is None:
        event.read_at = service.now()
        db.commit()
    return {"message": "Notification read."}


@router.get("/cases")
def list_cases(scope: Literal["sent", "received"] = "sent", consultation_id: str | None = None,
               limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(DoctorReview)
    if scope == "received":
        access = service.active_access(db, user_id=user.id)
        if not access:
            raise HTTPException(403, "An approved, active dermatologist account is required.")
        query = query.filter(DoctorReview.doctor_user_id == user.id,
                             DoctorReview.dermatologist_id == access.dermatologist_id, DoctorReview.status != "withdrawn")
    else:
        query = query.filter(DoctorReview.patient_id == user.id)
    if consultation_id:
        query = query.filter(DoctorReview.consultation_id == consultation_id)
    total = query.count()
    rows = query.order_by(DoctorReview.created_at.desc()).offset(offset).limit(limit).all()
    result = {"total": total, "items": [service.case_summary(row) for row in rows]}
    for row in rows:
        audit(db, user, "case.listed", case=row, role="doctor" if scope == "received" else "patient")
    db.commit()
    return result


@router.post("/cases", status_code=201)
def create_case(data: CreateReviewRequest, request: Request, tasks: BackgroundTasks,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("doctor-review-create", user.id, 10, 3600)
    case, event_id = service.create_case(db, data, user)
    tasks.add_task(deliver_review_notification, event_id)
    return service.case_summary(case)


@router.get("/cases/{case_id}")
def detail(case_id: str, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    case = service.authorised_case(db, case_id, user)
    result = service.case_detail(db, case, user)
    audit(db, user, "case.viewed", case=case, role="patient" if case.patient_id == user.id else "doctor")
    db.commit()
    return result


@router.get("/cases/{case_id}/image")
def image(case_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = service.authorised_case(db, case_id, user)
    path = service.image_path(db, case)
    audit(db, user, "case.image_viewed", case=case, role="patient" if case.patient_id == user.id else "doctor")
    db.commit()
    return FileResponse(path, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/cases/{case_id}/review")
def submit(case_id: str, data: SubmitReviewRequest, tasks: BackgroundTasks,
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case, event_id = service.submit_review(db, case_id, data, user)
    tasks.add_task(deliver_review_notification, event_id)
    return service.case_summary(case)


@router.post("/cases/{case_id}/withdraw")
def withdraw(case_id: str, tasks: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    event_ids = []
    try:
        case = db.query(DoctorReview).filter(DoctorReview.id == case_id, DoctorReview.patient_id == user.id).with_for_update().first()
        if not case:
            raise HTTPException(404, "Review request not found.")
        if case.status != "withdrawn":
            case.status, case.withdrawn_at = "withdrawn", service.now()
            from app.services.review_workflow_service import cancel_case_appointments
            events = cancel_case_appointments(db, case, user)
            audit(db, user, "case.withdrawn", case=case, role="patient")
            db.flush()
            event_ids = [event.id for event in events]
        result = service.case_summary(case)
        db.commit()
    except DBAPIError as error:
        db.rollback()
        if getattr(error.orig, "pgcode", None) in {"55P03", "40P01", "40001"}:
            raise HTTPException(409,
                "This case is being updated. Sharing has not been stopped. Please try again in a moment.",
                headers={"Retry-After": "1"}) from None
        raise
    for event_id in event_ids:
        tasks.add_task(deliver_review_notification, event_id)
    return result
