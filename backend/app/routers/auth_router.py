from datetime import timedelta
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.auth_schema import (
    DeleteAccountConfirmRequest,
    PasswordChangeRequest,
    SessionResponse,
    UserLoginRequest,
    UserRegisterRequest,
    RegistrationResponse,
    UserResponse,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    GoogleChallengeRequest,
    GoogleLoginRequest,
    EmailVerificationRequest,
    ConfirmEmailRequest,
)
from app.services.auth_service import (
    change_user_password,
    delete_user_account,
    login_user,
    register_user,
    REGISTRATION_MESSAGE,
)
from app.utils.security import decode_access_token_payload
from app.services import session_service as sessions
from app.models.auth_session import AuthSession
from sqlalchemy import update
from app.config import settings
from app.services.request_limit_service import get_rate_limiter
from app.services.account_access_service import (
    RESET_REQUEST_MESSAGE, create_google_challenge, login_with_google,
    request_password_reset, reset_password,
)
from app.services.email_verification_service import (
    REQUEST_MESSAGE, request_verification, confirm_email, require_verified_email,
)


router = APIRouter(
    prefix="/api/auth",
    tags=["Authentication"], dependencies=[Depends(sessions.require_csrf)]
)


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db)
) -> User:
    # Explicit API credentials must also reference a live server session. Stateless JWTs are rejected.
    if request.headers.get("authorization"):
        if not credentials:
            raise HTTPException(401, "Invalid or expired session. Please sign in again.")
        secret = credentials.credentials
    else:
        sessions.require_csrf(request)
        secret = request.cookies.get(settings.session_cookie_name)
    user, session = sessions.authenticate(db, secret)
    request.state.auth_session = session
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Cookie, Origin"
    return user


def start_session(token, request, response, db):
    # Password/Google services return an internal proof, never exposed as a browser bearer token.
    payload = decode_access_token_payload(token)
    user = db.query(User).filter(User.id == payload["sub"]).with_for_update().populate_existing().first() if payload else None
    if not user or not user.is_active or payload.get("ver", 0) != user.token_version:
        raise HTTPException(401, "Sign-in changed. Please try again.")
    require_verified_email(user)
    _, secret = sessions.issue_session(db, user, request)
    sessions.cookie(response, settings.session_cookie_name, secret, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    response.delete_cookie(settings.csrf_cookie_name, path="/", secure=settings.session_cookie_secure, httponly=True, samesite="lax")
    return {"message": "Signed in successfully.", "csrf_token": sessions.signature("csrf", secret)}


def get_admin_user(
    current_user: User = Depends(get_current_user)
) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required."
        )

    return current_user


@router.post("/register", response_model=RegistrationResponse)
def register(
    data: UserRegisterRequest,
    tasks: BackgroundTasks,
    request: Request,
    response: Response,
    db: Session = Depends(get_db)
):
    if not settings.SMTP_ENABLED:
        raise HTTPException(503, "Email verification is temporarily unavailable. Please try again later.")
    get_rate_limiter(request).check("registration-account", str(data.email).lower(),
        settings.EMAIL_VERIFICATION_REQUESTS_PER_HOUR, 3600)
    register_user(db, data)
    # Existing pending accounts may receive a cooldown-protected reminder. Existing
    # passwords, roles, verification requirements and sessions are never changed.
    request_verification(db, str(data.email), tasks)
    response.headers["Cache-Control"] = "no-store"
    return {"message": REGISTRATION_MESSAGE}


@router.post("/request-email-verification")
def resend_verification(data: EmailVerificationRequest, request: Request, response: Response,
                        tasks: BackgroundTasks, db: Session = Depends(get_db)):
    get_rate_limiter(request).check("email-verification-account", str(data.email).lower(),
        settings.EMAIL_VERIFICATION_REQUESTS_PER_HOUR, 3600)
    response.headers["Cache-Control"] = "no-store"
    request_verification(db, str(data.email), tasks)
    return {"message": REQUEST_MESSAGE}


@router.post("/verify-email")
def verify_email(data: ConfirmEmailRequest, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    confirm_email(db, data.token)
    return {"message": "Your email has been verified. You can now sign in."}


@router.post("/login", response_model=SessionResponse)
def login(
    data: UserLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db)
):
    get_rate_limiter(request).check(
        "login-account", data.email.lower(), settings.AUTH_ACCOUNT_REQUESTS_PER_WINDOW, settings.AUTH_WINDOW_SECONDS,
    )
    token = login_user(db, data)

    return start_session(token, request, response, db)


@router.get("/csrf")
def csrf(request: Request, response: Response):
    return {"csrf_token": sessions.csrf_token(request, response)}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    secret = request.cookies.get(settings.session_cookie_name)
    if not secret and request.headers.get("authorization", "").startswith("Bearer "):
        secret = request.headers["authorization"][7:]
    if secret:
        db.execute(update(AuthSession).where(AuthSession.secret_hash == sessions.digest(secret)).values(revoked_at=sessions.now()))
        db.commit()
    sessions.clear_cookies(response)
    return {"message": "Signed out."}


@router.get("/sessions")
def list_sessions(request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    timestamp = sessions.now()
    rows = db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None),
        AuthSession.token_version == user.token_version, AuthSession.expires_at > timestamp,
        AuthSession.last_seen_at > timestamp - timedelta(minutes=settings.SESSION_IDLE_MINUTES)).order_by(AuthSession.created_at.desc(), AuthSession.id).limit(50).all()
    response.headers["Cache-Control"] = "no-store"
    return [{"id": row.id, "device_name": row.device_name, "created_at": row.created_at,
             "last_seen_at": row.last_seen_at, "expires_at": row.expires_at,
             "current": row.id == request.state.auth_session.id} for row in rows]


@router.post("/sessions/revoke-others")
def revoke_other_sessions(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != request.state.auth_session.id,
        AuthSession.revoked_at.is_(None)).values(revoked_at=sessions.now()))
    db.commit()
    return {"message": "Other sessions have ended."}


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(AuthSession).filter_by(id=session_id, user_id=user.id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Session not found.")
    row.revoked_at = sessions.now(); db.commit()
    if row.id == request.state.auth_session.id:
        sessions.clear_cookies(response)
    return {"message": "Session ended."}


@router.get("/me", response_model=UserResponse)
def get_me(
    current_user: User = Depends(get_current_user)
):
    return current_user


@router.get("/options")
def authentication_options(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"google_client_id": settings.GOOGLE_CLIENT_ID or None, "password_reset_enabled": settings.SMTP_ENABLED}


def _check_google_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in settings.cors_origins:
        raise HTTPException(403, "This sign-in origin is not allowed.")


@router.post("/google/challenge")
def google_challenge(data: GoogleChallengeRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    _check_google_origin(request)
    response.headers["Cache-Control"] = "no-store"
    return {"nonce": create_google_challenge(db, data.binding_hash)}


@router.post("/google", response_model=SessionResponse)
def google_login(data: GoogleLoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    _check_google_origin(request)
    response.headers["Cache-Control"] = "no-store"
    token = login_with_google(db, credential=data.credential, nonce=data.nonce, verifier=data.verifier,
                             existing_password=data.existing_password, limiter=get_rate_limiter(request))
    return start_session(token, request, response, db)


@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordRequest, request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    get_rate_limiter(request).check(
        "password-reset-account", data.email.lower(), settings.PASSWORD_RESET_REQUESTS_PER_HOUR, 3600,
    )
    request_password_reset(db, str(data.email), tasks)
    return {"message": RESET_REQUEST_MESSAGE}


@router.post("/reset-password")
def complete_password_reset(data: ResetPasswordRequest, db: Session = Depends(get_db)):
    reset_password(db, data.token, data.new_password)
    return {"message": "Password reset. All sessions have ended; please sign in with your new password."}


@router.post("/change-password")
def change_password(
    data: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    change_user_password(
        db,
        current_user,
        current_password=data.current_password,
        new_password=data.new_password,
    )
    return {"message": "Password updated. All sessions have ended; please sign in again."}


@router.post("/delete-account")
def delete_account(
    data: DeleteAccountConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    delete_user_account(db, current_user, data.password)
    return {"message": "Account deleted successfully."}
