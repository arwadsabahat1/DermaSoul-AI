"""Conditional profile saves, without a schema migration or lost updates."""
import hashlib
import hmac
import json
import re

from fastapi import HTTPException
from sqlalchemy import update

from app.config import settings
from app.models.profile import Profile
from app.models.user import User

FIELDS = ("id", "user_id", "full_name", "age", "gender", "phone", "known_allergies",
          "medical_history", "skin_concerns", "current_products")


def snapshot(profile):
    data = {name: getattr(profile, name) for name in FIELDS}
    # The existing modification time also invalidates revisions after values
    # return to an earlier state. The HMAC is opaque to clients.
    content = json.dumps({**data, "updated_at": profile.updated_at.isoformat()}, sort_keys=True, ensure_ascii=True)
    data["revision"] = hmac.new(settings.JWT_SECRET_KEY.encode(), ("profile-revision:" + content).encode(), hashlib.sha256).hexdigest()
    return data


def lock_owner(db, user_id):
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(User).where(User.id == user_id).values(token_version=User.token_version)
                   .execution_options(synchronize_session=False))
    user = db.query(User).filter_by(id=user_id).with_for_update(key_share=True).populate_existing().first()
    if not user or not user.is_active:
        raise HTTPException(403, "This account is unavailable.")


def get_profile(db, user_id):
    profile = db.query(Profile).filter_by(user_id=user_id).first()
    if not profile:
        lock_owner(db, user_id)
        profile = db.query(Profile).filter_by(user_id=user_id).populate_existing().first()
        if not profile:
            profile = Profile(user_id=user_id)
            db.add(profile); db.flush()
        result = snapshot(profile)
        db.commit()
        return result
    return snapshot(profile)


def save_profile(db, user_id, data, if_match):
    if if_match is None:
        raise HTTPException(428, "Reload your profile before saving so newer changes can be protected.")
    lock_owner(db, user_id)
    profile = db.query(Profile).filter_by(user_id=user_id).with_for_update().populate_existing().first()
    if not profile:
        raise HTTPException(412, "Your profile changed. Load the latest profile before saving.")
    if not re.fullmatch(r'"[a-f0-9]{64}"', if_match) or not hmac.compare_digest(if_match, '"' + snapshot(profile)["revision"] + '"'):
        raise HTTPException(412, "Your profile changed in another tab or device. Your draft has not been saved. Load the latest profile before saving.")
    values = data.model_dump(exclude_unset=True)
    for name, value in values.items():
        if name == "gender" and value is not None:
            value = value.strip().lower()
            if value not in {"male", "female", "other", "prefer_not_to_say"}:
                raise HTTPException(400, "Gender must be one of: male, female, other, prefer_not_to_say.")
        elif isinstance(value, str):
            value = value.strip() or None
        setattr(profile, name, value)
    db.flush()
    result = snapshot(profile)
    db.commit()
    return result
