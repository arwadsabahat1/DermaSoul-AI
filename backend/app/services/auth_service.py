from datetime import timedelta
import secrets

from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.models.consultation import Consultation
from app.models.profile import Profile
from app.models.user import User
from app.schemas.auth_schema import UserLoginRequest, UserRegisterRequest
from app.services.image_storage_service import delete_uploaded_image
from app.utils.security import create_access_token, hash_password, verify_password, verify_and_upgrade_password
from app.services.email_verification_service import require_verified_email
from app.services.admin_account_service import lock_admin_changes, require_another_active_admin

REGISTRATION_MESSAGE = "Check your email for a verification link if this address needs verification. If you already have an account, sign in or reset your password."
# Match the normal password-verification work without a per-request hash generation.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def register_user(db: Session, data: UserRegisterRequest) -> User | None:
    # Hash for existing addresses as well; status, payload and expensive work stay neutral.
    hashed = hash_password(data.password)
    existing_user = db.query(User).filter(User.email == data.email.lower()).first()

    if existing_user:
        return None

    user = User(
        email=data.email.lower(),
        hashed_password=hashed,
        role="user",
        is_active=True,
        email_verification_required=True,
    )

    try:
        db.add(user)
        db.flush()
        db.add(Profile(user_id=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
        # A simultaneous request may have registered this email after the check.
        # Other database errors must still surface through the normal error handler.
        if db.query(User.id).filter(User.email == data.email.lower()).first():
            return None
        raise
    db.refresh(user)

    return user


def login_user(db: Session, data: UserLoginRequest) -> str:
    user = db.query(User).filter(User.email == data.email.lower()).first()

    if not user:
        verify_password(data.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    # Serialize password upgrades and changes so a concurrent login cannot overwrite a new password.
    user = db.query(User).filter(User.id == user.id).with_for_update().populate_existing().one()
    verified, upgraded_hash = verify_and_upgrade_password(data.password, user.hashed_password)
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is disabled."
        )

    require_verified_email(user)

    access_token_expires = timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )

    token = create_access_token(
        subject=user.id,
        expires_delta=access_token_expires,
        token_version=user.token_version,
    )

    if upgraded_hash:
        user.hashed_password = upgraded_hash
        db.commit()

    return token


def change_user_password(
    db: Session,
    user: User,
    *,
    current_password: str,
    new_password: str,
) -> None:
    user = db.query(User).filter(User.id == user.id).with_for_update().populate_existing().one()
    if not verify_password(current_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    user.hashed_password = hash_password(new_password)
    user.token_version += 1
    from app.services.session_service import revoke_user_sessions
    revoke_user_sessions(db, user.id)
    db.add(user)
    db.commit()


def delete_user_account(db: Session, user: User, password: str) -> None:
    if user.role == "admin":
        lock_admin_changes(db)
    # Serialize deletion with worker completion so its photo is included in account cleanup.
    user = db.query(User).filter_by(id=user.id).with_for_update().populate_existing().first()
    if not user:
        raise HTTPException(404, "Account not found.")
    if not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect.",
        )

    require_another_active_admin(db, user)

    image_rows = (
        db.query(Consultation.image_filename)
        .filter(Consultation.user_id == user.id)
        .all()
    )

    # A departing doctor must not leave patients with appointments that cannot be managed.
    from app.models.doctor_review import DoctorAccess, DoctorReview
    from app.services.review_workflow_service import cancel_case_appointments
    db.query(DoctorAccess).filter_by(user_id=user.id).with_for_update().all()
    for case in db.query(DoctorReview).filter_by(doctor_user_id=user.id).order_by(DoctorReview.id).with_for_update():
        cancel_case_appointments(db, case, user)

    db.delete(user)
    db.commit()

    # Remove the files only after the account is gone, so a failed commit never loses images.
    for (filename,) in image_rows:
        delete_uploaded_image(filename)
