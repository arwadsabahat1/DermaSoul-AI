from fastapi import APIRouter, Depends, status, Query, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.routers.auth_router import get_admin_user, get_current_user
from app.schemas.product_schema import (
    ProductCreateRequest,
    ProductResponse,
    ProductUpdateRequest,
)
from app.services.product_service import (
    create_product,
    delete_product,
    get_product_by_id,
    list_products,
    update_product,
    product_page,
    label_catalog_warnings,
)
from app.schemas.catalog_schema import CatalogPage, LabelCheckRequest, LabelCheckResponse
from app.services.request_limit_service import get_rate_limiter


router = APIRouter(
    prefix="/api/products",
    tags=["Products"]
)


@router.get("", response_model=list[ProductResponse] | CatalogPage[ProductResponse])
def get_products(
    paged: bool = False,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000000),
    search: str | None = Query(None, max_length=200),
    category: str | None = Query(None, max_length=100),
    skin_type: str | None = Query(None, max_length=100),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return product_page(db, limit, offset, search, category, skin_type) if paged else list_products(db, limit, offset)


@router.post("/check-label", response_model=LabelCheckResponse)
def check_label(data: LabelCheckRequest, request: Request,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_rate_limiter(request).check("catalog-label-user", user.id, 30, 3600)
    return label_catalog_warnings(db, data.label, data.known_allergies)


@router.get("/{product_id}", response_model=ProductResponse)
def get_product(
    product_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_product_by_id(db, product_id)


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED
)
def add_product(
    data: ProductCreateRequest,
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db)
):
    return create_product(db, data)


@router.put("/{product_id}", response_model=ProductResponse)
def edit_product(
    product_id: str,
    data: ProductUpdateRequest,
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db)
):
    return update_product(db, product_id, data)


@router.delete("/{product_id}")
def remove_product(
    product_id: str,
    _: User = Depends(get_admin_user),
    db: Session = Depends(get_db)
):
    delete_product(db, product_id)
    return {"message": "Product deleted successfully."}
