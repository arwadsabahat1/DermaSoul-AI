"""Email ownership checks; existing accounts are never silently marked verified."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import delete

from app.config import settings
from app.models.auth_challenge import AuthChallenge
from app.models.user import User
from app.services.notification_service import send_email_verification

REQUEST_MESSAGE = "If this address belongs to an active account that needs verification, a verification link will be sent."
INVALID_MESSAGE = "This verification link is invalid or has expired. Please request a new one."


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def require_verified_email(user):
    if user.email_verification_required and not user.email_verified:
        raise HTTPException(403, {
            "code": "email_verification_required",
            "message": "Please verify your email before signing in. You can request a new link on the verification page.",
        })


def request_verification(db, email: str, tasks: BackgroundTasks):
    if not settings.SMTP_ENABLED:
        raise HTTPException(503, "Verification email is temporarily unavailable. Please try again later.")
    user = db.query(User).filter(User.email == email.lower()).with_for_update().populate_existing().first()
    timestamp = datetime.now(timezone.utc)
    if not user or not user.is_active or user.email_verified:
        return
    previous = db.query(AuthChallenge).filter_by(user_id=user.id, purpose="email_verification").first()
    if previous and utc(previous.created_at) > timestamp - timedelta(seconds=60):
        return
    db.execute(delete(AuthChallenge).where(AuthChallenge.purpose == "email_verification", AuthChallenge.user_id == user.id))
    token = secrets.token_urlsafe(32)
    db.add(AuthChallenge(token_hash=hashlib.sha256(token.encode()).hexdigest(), purpose="email_verification",
        user_id=user.id, token_version=user.token_version,
        expires_at=timestamp + timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS)))
    db.commit()
    # Fragments are never sent in HTTP access logs or referrer headers.
    link = f"{settings.FRONTEND_BASE_URL}/verify-email#token={token}"
    tasks.add_task(send_email_verification, user.email, link)


def confirm_email(db, token: str):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    challenge = db.query(AuthChallenge).filter_by(token_hash=token_hash, purpose="email_verification").first()
    if not challenge or not challenge.user_id:
        raise HTTPException(400, INVALID_MESSAGE)
    # Follow password-reset lock ordering: user first, then challenge.
    user = db.query(User).filter_by(id=challenge.user_id).with_for_update().populate_existing().first()
    challenge = db.query(AuthChallenge).filter_by(token_hash=token_hash, purpose="email_verification").with_for_update().populate_existing().first()
    timestamp = datetime.now(timezone.utc)
    if (not user or not user.is_active or not challenge or challenge.consumed_at is not None
            or utc(challenge.expires_at) <= timestamp or challenge.token_version != user.token_version):
        raise HTTPException(400, INVALID_MESSAGE)
    user.email_verified_at = user.email_verified_at or timestamp
    challenge.consumed_at = timestamp
    db.commit()
