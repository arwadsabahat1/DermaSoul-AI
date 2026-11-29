"""Serialize changes that can remove the application's remaining active admin."""
from fastapi import HTTPException
from sqlalchemy import text, update

from app.models.user import User


def lock_admin_changes(db):
    # Take this lock before any User row lock. Every admin deletion/status change
    # uses the same transaction lock, including operations from other API workers.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || '/admin-accounts', 0))"))
    elif db.get_bind().dialect.name == "sqlite":
        # A no-op write obtains SQLite's writer lock, also when a caller has
        # already started a transaction. SQLite is used by isolated tests.
        db.execute(update(User).where(User.role == "admin").values(token_version=User.token_version)
                   .execution_options(synchronize_session=False))


def require_another_active_admin(db, user):
    if user.role == "admin" and user.is_active:
        other = db.query(User.id).filter(User.role == "admin", User.is_active.is_(True), User.id != user.id).first()
        if not other:
            raise HTTPException(409, "Another active admin is required before this admin account can be deleted or disabled.")


def update_account_status(db, user_id, is_active, current_admin):
    lock_admin_changes(db)
    # Authentication may have happened before a competing admin change committed.
    actor = db.query(User).filter_by(id=current_admin.id).populate_existing().first()
    if not actor or actor.role != "admin" or not actor.is_active:
        raise HTTPException(403, "An active admin account is required.")
    user = db.query(User).filter_by(id=user_id).with_for_update().populate_existing().first()
    if not user:
        raise HTTPException(404, "User not found.")
    if not is_active:
        if user.id == actor.id:
            raise HTTPException(400, "You cannot disable your own admin account.")
        require_another_active_admin(db, user)
    user.is_active = is_active
    db.commit()
    db.refresh(user)
    return user
