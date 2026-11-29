import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from sqlalchemy import delete, update
from app.config import settings
from app.models import User
from app.models.auth_session import AuthSession
from app.services.email_verification_service import require_verified_email


def now():
    return datetime.now(timezone.utc)


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def signature(purpose, value):
    return hmac.new(settings.JWT_SECRET_KEY.encode(), (purpose + ":" + value).encode(), hashlib.sha256).hexdigest()


def cookie(response, name, value, seconds):
    response.set_cookie(name, value, max_age=seconds, path="/", httponly=True,
                        secure=settings.session_cookie_secure, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Cookie, Origin"


def clear_cookies(response):
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(name, path="/", secure=settings.session_cookie_secure, httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "no-store"


def check_origin(request):
    origin = request.headers.get("origin")
    if origin and origin not in {*settings.cors_origins, settings.FRONTEND_BASE_URL}:
        raise HTTPException(403, {"code": "csrf_failed", "message": "This request origin is not allowed."})
    referer = request.headers.get("referer")
    if not origin and referer:
        parts = urlsplit(referer)
        if f"{parts.scheme}://{parts.netloc}" not in {*settings.cors_origins, settings.FRONTEND_BASE_URL}:
            raise HTTPException(403, {"code": "csrf_failed", "message": "This request origin is not allowed."})


def valid_preauth(value):
    if not value or len(value) > 160:
        return False
    parts = value.split(".")
    if len(parts) != 3 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", parts[0]) or not re.fullmatch(r"[a-f0-9]{64}", parts[2]):
        return False
    unsigned = ".".join(parts[:2])
    try:
        expires = int(parts[1])
    except ValueError:
        return False
    return time.time() < expires <= time.time() + 3605 and hmac.compare_digest(parts[2], signature("preauth", unsigned))


def csrf_credential(request):
    session = request.cookies.get(settings.session_cookie_name)
    if session and re.fullmatch(r"[A-Za-z0-9_-]{43}", session):
        return session
    preauth = request.cookies.get(settings.csrf_cookie_name)
    return preauth if valid_preauth(preauth) else None


def csrf_token(request, response):
    check_origin(request)
    credential = csrf_credential(request)
    if credential is None:
        unsigned = secrets.token_urlsafe(32) + "." + str(int(time.time()) + 3600)
        credential = unsigned + "." + signature("preauth", unsigned)
        cookie(response, settings.csrf_cookie_name, credential, 3600)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Cookie, Origin"
    return signature("csrf", credential)


def require_csrf(request: Request):
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    check_origin(request)
    credential = csrf_credential(request)
    supplied = request.headers.get("x-csrf-token", "")
    if not credential or not re.fullmatch(r"[a-f0-9]{64}", supplied) or not hmac.compare_digest(supplied, signature("csrf", credential)):
        raise HTTPException(403, {"code": "csrf_failed", "message": "Please refresh this page and try again."})


def device_name(request):
    agent = request.headers.get("user-agent", "") if request else ""
    browser = next((label for token, label in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if token in agent), "Browser")
    platform = next((label for token, label in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Macintosh", "macOS"), ("Linux", "Linux")) if token in agent), None)
    return browser + (" on " + platform if platform else " session")


def issue_session(db, user, request=None):
    # The user lock serialises sign-ins against password resets and the per-account session cap.
    user = db.query(User).filter(User.id == user.id).with_for_update().populate_existing().one()
    timestamp = now()
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at < timestamp - timedelta(days=7)))
    active = db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None),
        AuthSession.token_version == user.token_version, AuthSession.expires_at > timestamp,
        AuthSession.last_seen_at > timestamp - timedelta(minutes=settings.SESSION_IDLE_MINUTES)).order_by(AuthSession.created_at, AuthSession.id).all()
    for old in active[:max(0, len(active) - settings.SESSION_MAX_ACTIVE + 1)]:
        old.revoked_at = timestamp
    previous = request.cookies.get(settings.session_cookie_name) if request else None
    if previous:
        db.execute(update(AuthSession).where(AuthSession.secret_hash == digest(previous)).values(revoked_at=timestamp))
    secret = secrets.token_urlsafe(32)
    row = AuthSession(user_id=user.id, secret_hash=digest(secret), token_version=user.token_version,
                      device_name=device_name(request), created_at=timestamp, last_seen_at=timestamp,
                      expires_at=timestamp + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    db.add(row); db.commit(); db.refresh(row)
    return row, secret


def authenticate(db, secret):
    if not secret or not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
        raise HTTPException(401, "Invalid or expired session. Please sign in again.")
    row = db.query(AuthSession).filter(AuthSession.secret_hash == digest(secret)).first()
    timestamp = now()
    if (not row or row.revoked_at or utc(row.expires_at) <= timestamp
            or utc(row.last_seen_at) <= timestamp - timedelta(minutes=settings.SESSION_IDLE_MINUTES)):
        raise HTTPException(401, "Invalid or expired session. Please sign in again.")
    user = db.get(User, row.user_id)
    if not user or row.token_version != user.token_version:
        raise HTTPException(401, "Session ended. Please sign in again.")
    if not user.is_active:
        raise HTTPException(403, "This account is disabled.")
    require_verified_email(user)
    if utc(row.last_seen_at) < timestamp - timedelta(minutes=1):
        db.execute(update(AuthSession).where(AuthSession.id == row.id, AuthSession.revoked_at.is_(None))
                   .values(last_seen_at=timestamp))
        db.commit()
    return user, row


def revoke_user_sessions(db, user_id):
    db.execute(update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)).values(revoked_at=now()))
