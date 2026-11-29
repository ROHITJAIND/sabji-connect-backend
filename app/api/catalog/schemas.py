"""Catalog schemas."""

from typing import Optional
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from app.models.enums import ItemCategory, ItemUnit


class CatalogItemCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    name: str
    category: ItemCategory = ItemCategory.VEGETABLES
    allowed_units: list[ItemUnit] = Field(
        default_factory=lambda: [ItemUnit.PIECES],
        validation_alias=AliasChoices("allowed_units", "allowedUnits"),
    )
    image_url: Optional[str] = Field(
        None,
        validation_alias=AliasChoices("image_url", "imageURL", "imageUrl"),
    )


class CatalogItemUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    name: Optional[str] = None
    category: Optional[ItemCategory] = None
    allowed_units: Optional[list[ItemUnit]] = Field(
        None,
        validation_alias=AliasChoices("allowed_units", "allowedUnits"),
    )
    image_url: Optional[str] = Field(
        None,
        validation_alias=AliasChoices("image_url", "imageURL", "imageUrl"),
    )


class CatalogItemResponse(BaseModel):
    id: str
    name: str
    category: ItemCategory
    allowedUnits: list[ItemUnit]
    imageUrl: Optional[str] = None
    imageURL: Optional[str] = None
    image_url: Optional[str] = None
