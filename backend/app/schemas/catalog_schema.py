from typing import Generic, TypeVar
from pydantic import BaseModel, Field

Item = TypeVar("Item")


class CatalogPage(BaseModel, Generic[Item]):
    items: list[Item]
    total: int
    limit: int
    offset: int
    facets: dict[str, list[str]] = Field(default_factory=dict)


class LabelCheckRequest(BaseModel):
    label: str = Field(min_length=1, max_length=10000)
    known_allergies: str | None = Field(default=None, max_length=1000)


class CatalogWarning(BaseModel):
    productName: str
    note: str


class LabelCheckResponse(BaseModel):
    warnings: list[CatalogWarning]
    total: int
