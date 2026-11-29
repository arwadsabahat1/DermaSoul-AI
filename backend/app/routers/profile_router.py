from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.routers.auth_router import get_current_user
from app.schemas.profile_schema import ProfileResponse, ProfileUpdateRequest
from app.services.profile_service import get_profile, save_profile


router = APIRouter(
    prefix="/api/profile",
    tags=["Profile"]
)


@router.get("/me", response_model=ProfileResponse)
def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_profile(db, current_user.id)


@router.put("/me", response_model=ProfileResponse)
def update_my_profile(
    data: ProfileUpdateRequest,
    if_match: str | None = Header(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return save_profile(db, current_user.id, data, if_match)
