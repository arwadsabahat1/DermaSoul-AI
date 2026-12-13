"""Shared, atomic request budgets stored in the application's database."""

import hashlib
import hmac
import math
import time

from fastapi import HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal
from app.models.request_rate_limit import RequestRateLimit


class DatabaseRateLimiter:
    def __init__(self, session_factory=SessionLocal, clock=time.time):
        self.session_factory = session_factory
        self.clock = clock

    def check(self, scope: str, key: str, limit: int, window: int) -> None:
        with self.session_factory() as db:
            self.check_in_session(db, scope, key, limit, window)

    def check_in_session(self, db, scope: str, key: str, limit: int, window: int) -> None:
        """Consume a budget and commit; only use with an otherwise read-only session.

        Authenticated reads already hold a connection. Reusing it avoids waiting
        for a second pooled connection merely to enforce their request budget.
        """
        now = int(self.clock())
        window_start = now - now % window
        key_hash = hmac.new(settings.JWT_SECRET_KEY.encode(), key.encode(), hashlib.sha256).hexdigest()
        try:
            if db.bind.dialect.name == "sqlite":
                from sqlalchemy.dialects.sqlite import insert
            else:
                from sqlalchemy.dialects.postgresql import insert
            statement = insert(RequestRateLimit).values(
                scope=scope, key_hash=key_hash, window_start=window_start,
                request_count=1, expires_at=window_start + window,
            ).on_conflict_do_update(
                index_elements=["scope", "key_hash", "window_start"],
                set_={"request_count": RequestRateLimit.request_count + 1},
                where=RequestRateLimit.request_count < limit,
            ).returning(RequestRateLimit.request_count)
            accepted = db.execute(statement).scalar_one_or_none()
            db.execute(delete(RequestRateLimit).where(RequestRateLimit.expires_at <= now))
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            raise HTTPException(503, "Request protection is temporarily unavailable. Please try again.") from exc
        if accepted is None:
            retry_after = max(1, math.ceil(window_start + window - self.clock()))
            raise HTTPException(429, "Too many requests. Please try again later.", headers={"Retry-After": str(retry_after)})


default_rate_limiter = DatabaseRateLimiter()


def get_rate_limiter(request: Request) -> DatabaseRateLimiter:
    return getattr(request.app.state, "rate_limiter", default_rate_limiter)
