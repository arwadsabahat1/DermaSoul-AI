"""Google identity verification and single-use account recovery."""

import hashlib
import hmac
import math
import secrets
from datetime import datetime, timedelta, timezone
import re
import time
from threading import Lock

from fastapi import BackgroundTasks, HTTPException
import jwt
from jwt import PyJWTError
from pydantic import EmailStr, TypeAdapter, ValidationError
import requests
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.auth_challenge import AuthChallenge
from app.models.profile import Profile
from app.models.user import User
from app.services.notification_service import send_password_reset_email
from app.utils.security import create_access_token, hash_password, verify_and_upgrade_password
from app.services.request_limit_service import DatabaseRateLimiter

RESET_REQUEST_MESSAGE = "If an active account exists for that email, a password-reset link will be sent."
INVALID_RESET_MESSAGE = "This reset link is invalid or has expired. Please request a new one."
INVALID_GOOGLE_MESSAGE = "Google sign-in could not be verified. Please try again."
_google_key_lock = Lock()
_google_keys: list[dict] = []
_google_keys_expires_at = 0.0


def token_digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _utc(value: datetime) -> datetime:
    # SQLite test storage omits timezone information; PostgreSQL preserves it.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _purge_expired(db: Session, now: datetime, purpose: str) -> None:
    db.execute(delete(AuthChallenge).where(AuthChallenge.expires_at <= now, AuthChallenge.purpose == purpose))


def request_password_reset(db: Session, email: str, tasks: BackgroundTasks) -> None:
    if not settings.SMTP_ENABLED:
        raise HTTPException(503, "Password-reset email is temporarily unavailable. Please try again later.")
    now = datetime.now(timezone.utc)
    # Use the same user-first lock order as password changes and reset completion.
    user = db.query(User).filter(User.email == email.lower()).with_for_update().populate_existing().first()
    _purge_expired(db, now, "password_reset")
    if not user or not user.is_active:
        db.commit()
        return
    db.execute(delete(AuthChallenge).where(
        AuthChallenge.user_id == user.id, AuthChallenge.purpose == "password_reset",
    ))
    token = secrets.token_urlsafe(32)
    db.add(AuthChallenge(
        token_hash=token_digest(token), purpose="password_reset", user_id=user.id,
        token_version=user.token_version,
        expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES),
    ))
    db.commit()
    reset_url = f"{settings.FRONTEND_BASE_URL}/reset-password#token={token}"
    tasks.add_task(send_password_reset_email, user.email, reset_url)


def reset_password(db: Session, token: str, new_password: str) -> None:
    digest = token_digest(token)
    challenge = db.query(AuthChallenge).filter_by(token_hash=digest, purpose="password_reset").first()
    if not challenge or not challenge.user_id:
        raise HTTPException(400, INVALID_RESET_MESSAGE)
    user = db.query(User).filter(User.id == challenge.user_id).with_for_update().populate_existing().first()
    challenge = (db.query(AuthChallenge).filter_by(token_hash=digest, purpose="password_reset")
                 .with_for_update().populate_existing().first())
    now = datetime.now(timezone.utc)
    if (not user or not user.is_active or not challenge or challenge.consumed_at is not None
            or _utc(challenge.expires_at) <= now or challenge.token_version != user.token_version):
        raise HTTPException(400, INVALID_RESET_MESSAGE)
    user.hashed_password = hash_password(new_password)
    user.token_version += 1
    from app.services.session_service import revoke_user_sessions
    revoke_user_sessions(db, user.id)
    challenge.consumed_at = now
    db.commit()


def create_google_challenge(db: Session, binding_hash: str) -> str:
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google sign-in is not available yet. Please use email and password.")
    now = datetime.now(timezone.utc)
    _purge_expired(db, now, "google_sign_in")
    nonce = secrets.token_urlsafe(32)
    db.add(AuthChallenge(
        token_hash=token_digest(nonce), purpose="google_sign_in", binding_hash=binding_hash,
        expires_at=now + timedelta(minutes=10),
    ))
    db.commit()
    return nonce


def _get_google_signing_keys() -> list[dict]:
    """Cache only Google's fixed public-key endpoint, honoring its cache lifetime."""
    global _google_keys, _google_keys_expires_at
    with _google_key_lock:
        if _google_keys and time.monotonic() < _google_keys_expires_at:
            return _google_keys
        try:
            response = requests.get("https://www.googleapis.com/oauth2/v3/certs", timeout=10)
            response.raise_for_status()
            keys = response.json()["keys"]
            if not isinstance(keys, list) or not keys or not all(isinstance(key, dict) for key in keys):
                raise ValueError("Invalid public-key response")
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(503, "Google verification is temporarily unavailable. Please try again.") from exc
        lifetime = re.search(r"(?:^|,)\s*max-age=(\d+)", response.headers.get("Cache-Control", ""))
        max_age = min(86400, int(lifetime.group(1))) if lifetime else 300
        _google_keys = keys
        _google_keys_expires_at = time.monotonic() + max_age
        return _google_keys


def verify_google_credential(credential: str, nonce: str) -> dict:
    # Only Google's fixed public-key endpoint supplies keys; token headers cannot supply key URLs.
    try:
        header = jwt.get_unverified_header(credential)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise ValueError("Invalid signing algorithm or key")
        key = next((key for key in _get_google_signing_keys()
                    if key.get("kid") == header["kid"] and key.get("kty") == "RSA"
                    and key.get("alg", "RS256") == "RS256" and key.get("use", "sig") == "sig"), None)
        if not key:
            raise ValueError("Unknown signing key")
        claims = jwt.decode(
            credential, jwt.PyJWK.from_dict(key, algorithm="RS256").key,
            algorithms=["RS256"], audience=settings.GOOGLE_CLIENT_ID,
            issuer=["https://accounts.google.com", "accounts.google.com"],
            options={"require": ["exp", "iat", "sub", "aud", "iss"],
                     "verify_iat": False},  # The explicit check below allows 30 seconds of clock skew.
        )
    except (PyJWTError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(401, INVALID_GOOGLE_MESSAGE) from exc
    if (not isinstance(claims.get("sub"), str) or not 0 < len(claims["sub"]) <= 255
            or type(claims.get("iat")) not in {int, float}
            or not math.isfinite(claims["iat"]) or claims["iat"] > time.time() + 30
            or claims.get("aud") != settings.GOOGLE_CLIENT_ID
            or claims.get("azp", settings.GOOGLE_CLIENT_ID) != settings.GOOGLE_CLIENT_ID
            or claims.get("email_verified") is not True
            or not isinstance(claims.get("nonce"), str)
            or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode())):
        raise HTTPException(401, INVALID_GOOGLE_MESSAGE)
    try:
        claims["email"] = str(TypeAdapter(EmailStr).validate_python(claims.get("email"))).lower()
    except ValidationError as exc:
        raise HTTPException(401, INVALID_GOOGLE_MESSAGE) from exc
    # Google cannot establish continued ownership of arbitrary third-party email accounts.
    if not claims["email"].endswith("@gmail.com") and not claims.get("hd"):
        raise HTTPException(401, "Please use a Gmail or Google Workspace account for Google sign-in.")
    return claims


def login_with_google(db: Session, *, credential: str, nonce: str, verifier: str,
                      limiter: DatabaseRateLimiter, existing_password: str | None = None) -> str:
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google sign-in is not available yet. Please use email and password.")
    claims = verify_google_credential(credential, nonce)
    limiter.check("login-account", claims["email"], settings.AUTH_ACCOUNT_REQUESTS_PER_WINDOW, settings.AUTH_WINDOW_SECONDS)
    # The nonce is bound to a random secret held by the initiating browser, then consumed once.
    challenge = (db.query(AuthChallenge).filter_by(token_hash=token_digest(nonce), purpose="google_sign_in")
                 .with_for_update().populate_existing().first())
    now = datetime.now(timezone.utc)
    if (not challenge or challenge.consumed_at is not None or _utc(challenge.expires_at) <= now
            or not challenge.binding_hash or not hmac.compare_digest(challenge.binding_hash, token_digest(verifier))):
        raise HTTPException(401, INVALID_GOOGLE_MESSAGE)
    user = db.query(User).filter(User.google_subject == claims["sub"]).with_for_update().first()
    if not user:
        user = db.query(User).filter(User.email == claims["email"]).with_for_update().first()
        if user and user.google_subject and user.google_subject != claims["sub"]:
            raise HTTPException(401, INVALID_GOOGLE_MESSAGE)
        if user and not user.is_active:
            raise HTTPException(403, "This account is disabled.")
        if user:
            if existing_password is None:
                raise HTTPException(409, {
                    "code": "google_password_required",
                    "message": "This email already has a DermaSoul account. Confirm its password once to connect Google.",
                })
            verified, upgraded_hash = verify_and_upgrade_password(existing_password, user.hashed_password)
            if not verified:
                raise HTTPException(401, "Your DermaSoul password is incorrect.")
            if upgraded_hash:
                user.hashed_password = upgraded_hash
        if not user:
            user = User(
                email=claims["email"], google_subject=claims["sub"],
                hashed_password=hash_password(secrets.token_urlsafe(48)), role="user", is_active=True,
            )
            db.add(user)
            try:
                db.flush()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(409, "Sign-in was updated in another request. Please try Google sign-in again.") from exc
            name = claims.get("name")
            db.add(Profile(user_id=user.id, full_name=name[:100] if isinstance(name, str) else None))
        else:
            user.google_subject = claims["sub"]
    if not user.is_active:
        raise HTTPException(403, "This account is disabled.")
    # Ownership comes from the signed, verified Google claim, never a client flag.
    if user.email.lower() == claims["email"]:
        user.email_verified_at = user.email_verified_at or now
    challenge.consumed_at = now
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # A simultaneous first sign-in may have created or linked the account already.
        raise HTTPException(409, "Sign-in was updated in another request. Please try Google sign-in again.") from exc
    return create_access_token(subject=user.id, token_version=user.token_version)
