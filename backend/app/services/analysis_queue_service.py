"""PostgreSQL-backed queue with leases, bounded concurrency and fenced completion."""
import hashlib
import json
import re
import secrets
from datetime import timedelta
from io import BytesIO

from fastapi import HTTPException
from PIL import Image
from sqlalchemy import and_, delete, or_, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import undefer

from app.config import settings
from app.models import User, Consultation
from app.models.analysis_job import AnalysisJob, AnalysisWorker
from app.services.image_storage_service import save_uploaded_image_bytes, delete_uploaded_image
from app.services.report_service import save_consultation_result
from app.services.session_service import now, utc

ACTIVE = ("queued", "processing")
TERMINAL = ("completed", "failed")
GENERIC_ERROR = "The analysis could not finish. Please try again or contact support."


def lock_queue(db):
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || '/analysis-queue', 0))"))
    elif db.bind.dialect.name == "sqlite":
        # SQLite is supported for isolated tests; production uses PostgreSQL.
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")


def worker_health(db):
    rows = db.query(AnalysisWorker).filter(AnalysisWorker.last_seen_at > now() - timedelta(seconds=30)).all()
    ready = [row for row in rows if row.ready]
    return {"available": bool(ready), "ready_workers": len(ready),
            "models": ready[0].models if ready else [], "max_concurrent": settings.ANALYSIS_MAX_CONCURRENT}


def summary(db, job, health=None):
    return {"id": job.id, "status": job.status, "created_at": job.created_at,
            "started_at": job.started_at, "finished_at": job.finished_at,
            "attempts": job.attempts, "consultation_id": job.consultation_id,
            "error_message": job.error_message, "worker_available": (health if health is not None else worker_health(db))["available"]}


def owned_job(db, user_id, job_id):
    job = db.query(AnalysisJob).filter_by(id=job_id, user_id=user_id).first()
    if not job:
        raise HTTPException(404, "Analysis request not found.")
    return job


def enqueue(db, user_id, idempotency_key, payload, original_bytes, pil_image):
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", idempotency_key):
        raise HTTPException(400, "A valid Idempotency-Key header is required.")
    request_hash = hashlib.sha256(original_bytes + json.dumps(payload, sort_keys=True).encode()).hexdigest()
    # Release the read transaction opened by authentication before taking the queue lock.
    db.rollback()
    # Encoding can take time for a large photo; do it outside the global queue lock.
    clean = Image.frombytes("RGB", pil_image.size, pil_image.convert("RGB").tobytes())
    buffer = BytesIO(); clean.save(buffer, format="PNG")
    lock_queue(db)
    old = db.query(AnalysisJob).filter_by(user_id=user_id, idempotency_key=idempotency_key).first()
    if old:
        if old.request_hash != request_hash:
            raise HTTPException(409, "This submission key belongs to a different analysis. Start a new request.")
        return old
    user = db.query(User).filter_by(id=user_id, is_active=True).first()
    if not user:
        raise HTTPException(403, "This account is unavailable.")
    # Expire abandoned inputs even when the worker has been offline.
    expire_waiting_jobs(db)
    active = db.query(AnalysisJob).filter(AnalysisJob.status.in_(ACTIVE))
    if active.count() >= settings.ANALYSIS_MAX_PENDING:
        raise HTTPException(429, "The analysis queue is full. Please try again shortly.", headers={"Retry-After": "30"})
    if active.filter(AnalysisJob.user_id == user_id).count() >= settings.ANALYSIS_MAX_PENDING_PER_USER:
        raise HTTPException(429, "You already have analyses waiting. Please let one finish first.", headers={"Retry-After": "30"})
    # PNG preserves the exact oriented RGB pixels seen by the model, without camera metadata.
    timestamp = now()
    job = AnalysisJob(user_id=user_id, idempotency_key=idempotency_key, request_hash=request_hash,
                      payload=payload, image_bytes=buffer.getvalue(), status="queued", attempts=0,
                      created_at=timestamp, available_at=timestamp)
    db.add(job)
    try:
        db.commit(); db.refresh(job)
    except IntegrityError:
        db.rollback()
        old = db.query(AnalysisJob).filter_by(user_id=user_id, idempotency_key=idempotency_key).first()
        if not old or old.request_hash != request_hash:
            raise HTTPException(409, "This submission conflicts with an earlier request.")
        return old
    return job


def expire_waiting_jobs(db):
    timestamp = now()
    db.execute(update(AnalysisJob).where(
        AnalysisJob.status == "queued",
        AnalysisJob.created_at < timestamp - timedelta(hours=settings.ANALYSIS_QUEUE_TTL_HOURS),
    ).values(status="failed", finished_at=timestamp, image_bytes=None, payload={},
             error_message="This analysis expired before it could run. Please submit it again.").execution_options(synchronize_session=False))


def claim(factory):
    with factory() as db:
        lock_queue(db)
        timestamp = now()
        expire_waiting_jobs(db)
        db.execute(update(AnalysisJob).where(AnalysisJob.status == "processing",
            AnalysisJob.lease_expires_at <= timestamp, AnalysisJob.attempts >= settings.ANALYSIS_MAX_ATTEMPTS,
        ).values(status="failed", finished_at=timestamp, lease_token=None, lease_expires_at=None,
                 payload={}, image_bytes=None, error_message=GENERIC_ERROR))
        running = db.query(AnalysisJob).filter(AnalysisJob.status == "processing", AnalysisJob.lease_expires_at > timestamp).count()
        if running >= settings.ANALYSIS_MAX_CONCURRENT:
            db.commit(); return None
        job = (db.query(AnalysisJob).filter(or_(
            and_(AnalysisJob.status == "queued", AnalysisJob.available_at <= timestamp),
            and_(AnalysisJob.status == "processing", AnalysisJob.lease_expires_at <= timestamp)),
            AnalysisJob.attempts < settings.ANALYSIS_MAX_ATTEMPTS)
            .order_by(AnalysisJob.created_at, AnalysisJob.id).with_for_update(skip_locked=True).first())
        if not job:
            db.commit(); return None
        job.status = "processing"; job.attempts += 1
        job.started_at = job.started_at or timestamp
        job.lease_token = secrets.token_hex(24)
        job.lease_expires_at = timestamp + timedelta(seconds=settings.ANALYSIS_LEASE_SECONDS)
        job.error_message = None
        identity = (job.id, job.lease_token)
        db.commit()
        return identity


def renew(factory, job_id, token):
    with factory() as db:
        changed = db.execute(update(AnalysisJob).where(AnalysisJob.id == job_id,
            AnalysisJob.status == "processing", AnalysisJob.lease_token == token,
            AnalysisJob.lease_expires_at > now(),
        ).values(lease_expires_at=now() + timedelta(seconds=settings.ANALYSIS_LEASE_SECONDS))).rowcount
        db.commit()
        return bool(changed)


def fail(factory, job_id, token, error):
    with factory() as db:
        job = db.query(AnalysisJob).filter_by(id=job_id, status="processing", lease_token=token).with_for_update().first()
        if not job:
            return
        transient = isinstance(error, (OperationalError, TimeoutError, ConnectionError)) or isinstance(error, HTTPException) and error.status_code in {429, 502, 503, 504}
        if transient and job.attempts < settings.ANALYSIS_MAX_ATTEMPTS:
            job.status = "queued"; job.available_at = now() + timedelta(seconds=15 * 2 ** (job.attempts - 1))
            job.error_message = "Temporarily interrupted. Your analysis will retry automatically."
        else:
            job.status = "failed"; job.finished_at = now()
            job.payload = {}; job.image_bytes = None
            # Only controlled validation messages can reach the patient; never exception strings.
            job.error_message = error.detail if isinstance(error, HTTPException) and error.status_code == 400 and isinstance(error.detail, str) else GENERIC_ERROR
        job.lease_token = None; job.lease_expires_at = None
        db.commit()


def execute(factory, job_id, token, processor=None):
    """Compute outside the completion transaction; the lease fences stale workers."""
    if processor is None:
        from app.routers.diagnosis_router import analyze_skin_image
        from starlette.datastructures import Headers, UploadFile
        def processor(db, user, payload, content):
            return analyze_skin_image(request=None,
                image=UploadFile(BytesIO(content), filename="analysis.png", headers=Headers({"content-type": "image/png"})),
                current_user=user, db=db, _defer_save=True, **payload)
    with factory() as db:
        job = db.query(AnalysisJob).options(undefer(AnalysisJob.payload), undefer(AnalysisJob.image_bytes)).filter_by(id=job_id, status="processing", lease_token=token).first()
        if not job:
            return False
        user = db.get(User, job.user_id)
        if not user or not user.is_active:
            raise HTTPException(403, "This account is unavailable.")
        content, payload, user_id = job.image_bytes, job.payload, job.user_id
        result = processor(db, user, payload, content)
        # No clinical transaction or lock is kept across the completion step.
    stored_filename = None
    try:
        with factory() as db:
            # Account first: the same order used by password/account management.
            user = db.query(User).filter_by(id=user_id, is_active=True).with_for_update().first()
            job = db.query(AnalysisJob).filter_by(id=job_id, status="processing", lease_token=token).with_for_update().first()
            if not job or utc(job.lease_expires_at) <= now():
                return False
            if not user:
                raise HTTPException(403, "This account is unavailable.")
            stored_filename, _ = save_uploaded_image_bytes(content, "analysis.png", storage_key="analysis-" + job.id)
            result["image_filename"] = stored_filename
            consultation = save_consultation_result(db, user_id, result, commit=False)
            result["consultation_id"] = consultation.id
            from app.schemas.diagnosis_schema import DiagnosisBaseResponse
            result = DiagnosisBaseResponse.model_validate(result).model_dump(mode="json")
            job.result = result; job.consultation_id = consultation.id
            job.status = "completed"; job.finished_at = now()
            job.image_bytes = None; job.payload = {}; job.error_message = None
            job.lease_token = None; job.lease_expires_at = None
            recipient_email = user.email
            db.commit()
        # Email is outside the transaction. SMTP failure cannot rerun a completed analysis.
        if result["risk_level"].lower() == "high":
            from app.services.notification_service import send_high_risk_alert_email
            try:
                send_high_risk_alert_email(recipient_email, result["consultation_id"], result["predicted_disease"], result["risk_level"])
            except Exception:
                pass
        return True
    except Exception:
        if stored_filename:
            # A lost commit acknowledgement is ambiguous: never delete a committed photo.
            try:
                with factory() as verification:
                    committed = verification.query(Consultation.id).filter_by(image_filename=stored_filename).first()
                if not committed:
                    delete_uploaded_image(stored_filename)
            except Exception:
                pass
        raise


def heartbeat(factory, worker_id, ready, models):
    with factory() as db:
        row = db.get(AnalysisWorker, worker_id)
        if not row:
            row = AnalysisWorker(id=worker_id)
            db.add(row)
        row.last_seen_at = now(); row.ready = ready; row.models = models
        db.commit()


def cleanup(factory):
    with factory() as db:
        expire_waiting_jobs(db)
        # Recover files left between an atomic photo write and a process crash before commit.
        # This prefix is reserved for queue-owned photos; older uploads are never swept.
        failed = db.query(AnalysisJob).filter(AnalysisJob.status == "failed", AnalysisJob.photo_cleanup_done.is_(False)).limit(200).all()
        for job in failed:
            filename = "analysis-" + job.id + ".png"
            if not db.query(Consultation.id).filter_by(image_filename=filename).first():
                try:
                    delete_uploaded_image(filename)
                except OSError:
                    continue
            job.photo_cleanup_done = True
        db.execute(update(AnalysisJob).where(AnalysisJob.status.in_(TERMINAL),
            AnalysisJob.finished_at < now() - timedelta(days=7),
            or_(AnalysisJob.result.isnot(None), AnalysisJob.image_bytes.isnot(None))).values(result=None, payload={}, image_bytes=None).execution_options(synchronize_session=False))
        db.execute(delete(AnalysisWorker).where(AnalysisWorker.last_seen_at < now() - timedelta(days=1)))
        # Retain lightweight idempotency records for 30 days; clinical records have their own lifecycle.
        db.execute(delete(AnalysisJob).where(AnalysisJob.status.in_(TERMINAL), AnalysisJob.finished_at < now() - timedelta(days=30),
            or_(AnalysisJob.status == "completed", AnalysisJob.photo_cleanup_done.is_(True))).execution_options(synchronize_session=False))
        db.commit()
