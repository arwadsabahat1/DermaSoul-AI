from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
import re

from app.models.product import Product
from app.schemas.product_schema import ProductCreateRequest, ProductUpdateRequest


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None

    cleaned = value.strip()
    if cleaned == "":
        return None

    return cleaned


def list_products(db: Session, limit=100, offset=0) -> list[Product]:
    return db.query(Product).order_by(Product.created_at.desc(), Product.id).offset(offset).limit(limit).all()


def product_page(db, limit, offset, search=None, category=None, skin_type=None):
    query = db.query(Product)
    if search and search.strip():
        needle = search.strip().lower()
        query = query.filter(or_(*(func.lower(column).contains(needle, autoescape=True) for column in (
            Product.name, Product.brand, Product.category, Product.ingredients, Product.suitable_skin_types,
            Product.supported_conditions, Product.avoid_if_allergic_to, Product.contraindications))))
    if category:
        query = query.filter(Product.category == category)
    if skin_type:
        query = query.filter(func.lower(Product.suitable_skin_types).contains(skin_type.lower(), autoescape=True))
    categories = db.query(Product.category).distinct().order_by(Product.category).limit(100).all()
    types = db.query(Product.suitable_skin_types).distinct().order_by(Product.suitable_skin_types).limit(100).all()
    return {"items": query.order_by(Product.created_at.desc(), Product.id).offset(offset).limit(limit).all(),
            "total": query.count(), "limit": limit, "offset": offset,
            "facets": {"categories": [row[0] for row in categories if row[0]],
                       "skin_types": sorted({part.strip() for row in types for part in re.split(r"[,;|]", row[0] or "") if part.strip()})[:100]}}


def label_catalog_warnings(db, label, known_allergies):
    """Preserve whole-catalog caution matching without downloading the whole catalog.

    Read a bounded batch at a time; cap the displayed warnings and return the full
    match count. General ingredient and direct profile checks stay in the frontend.
    """
    compact = re.sub(r"\s+", " ", label.strip().lower())
    tokens = [part.strip().lower() for part in re.split(r"[,;/\n]+", known_allergies or "") if len(part.strip()) >= 3]
    warnings = []; total = 0
    columns = (Product.id, Product.name, Product.brand, Product.ingredients, Product.avoid_if_allergic_to)
    for product in db.query(*columns).order_by(Product.id).yield_per(100):
        avoid = product.avoid_if_allergic_to
        if not avoid:
            continue
        overlap = len(product.name) > 2 and product.name.lower() in compact
        if not overlap and product.ingredients:
            overlap = any(part.strip() in compact for part in re.split(r"[,;]| and ", product.ingredients.lower()) if len(part.strip()) > 4)
        if len(label.strip()) > 2 and overlap:
            total += 1
            if len(warnings) < 50:
                warnings.append({"productName": product.name + (" · " + product.brand if product.brand else ""), "note": avoid})
        token = next((token for token in tokens if token in avoid.lower()), None)
        if token:
            total += 1
            if len(warnings) < 50:
                warnings.append({"productName": product.name,
                    "note": f"Catalog flags this product for people sensitive to cues matching “{token}”: {avoid}"})
    return {"warnings": warnings, "total": total}


def get_product_by_id(db: Session, product_id: str) -> Product:
    product = db.query(Product).filter(Product.id == product_id).first()

    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found."
        )

    return product


def create_product(db: Session, data: ProductCreateRequest) -> Product:
    product = Product(
        name=data.name.strip(),
        brand=_normalize_optional_text(data.brand),
        category=data.category.strip(),
        ingredients=_normalize_optional_text(data.ingredients),
        suitable_skin_types=_normalize_optional_text(data.suitable_skin_types),
        supported_conditions=_normalize_optional_text(data.supported_conditions),
        avoid_if_allergic_to=_normalize_optional_text(data.avoid_if_allergic_to),
        contraindications=_normalize_optional_text(data.contraindications),
        price_range=_normalize_optional_text(data.price_range),
        availability=_normalize_optional_text(data.availability),
        product_url=str(data.product_url) if data.product_url else None,
    )

    db.add(product)
    db.commit()
    db.refresh(product)

    return product


def update_product(
    db: Session,
    product_id: str,
    data: ProductUpdateRequest
) -> Product:
    product = get_product_by_id(db, product_id)
    update_data = data.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        if field == "product_url":
            setattr(product, field, str(value) if value else None)
            continue

        if isinstance(value, str):
            value = _normalize_optional_text(value)

        setattr(product, field, value)

    db.commit()
    db.refresh(product)

    return product


def delete_product(db: Session, product_id: str) -> None:
    product = get_product_by_id(db, product_id)
    db.delete(product)
    db.commit()
