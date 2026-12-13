"""Shared input bounds and authenticated budgets for read-only assistant APIs."""
from typing import Annotated

from fastapi import Depends, Path
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.routers.auth_router import get_current_user
from app.services.request_limit_service import DatabaseRateLimiter, get_rate_limiter


# Match the IDs accepted by the existing assistant pickers; app IDs are UUIDs.
AssistantRecordId = Annotated[str, Path(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9-]+$')]
MAX_ASSISTANT_OFFSET = 10_000


def get_assistant_reader(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limiter: DatabaseRateLimiter = Depends(get_rate_limiter),
) -> User:
    # One account budget across both pickers, both context routes and all sessions.
    # Authentication remains authoritative; neither a query ID nor an IP is used
    # as the account key. No business writes precede this dependency's commit.
    limiter.check_in_session(db, 'assistant-read-user', user.id,
                             settings.ASSISTANT_READ_REQUESTS_PER_WINDOW,
                             settings.ASSISTANT_READ_WINDOW_SECONDS)
    return user
