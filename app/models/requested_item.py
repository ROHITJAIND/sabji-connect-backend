"""RequestedItem model — maps to the 'requested_items' collection in MongoDB."""

from typing import Any, Optional
from beanie import Document, PydanticObjectId
from pydantic import model_validator
from app.models.base import BaseDocument
from app.models.enums import RequestedItemStatus


class RequestedItem(Document, BaseDocument):
    name: str
    requested_by: str  # Display name of the requester
    requested_by_id: PydanticObjectId  # User ID
    family_id: Optional[PydanticObjectId] = None
    status: RequestedItemStatus = RequestedItemStatus.PENDING

    @model_validator(mode="before")
    @classmethod
    def clean_item_fields(cls, data: Any):
        if isinstance(data, dict):
            rbid = data.get("requested_by_id") or data.get("requestedById")
            if rbid:
                try:
                    data["requested_by_id"] = PydanticObjectId(str(rbid))
                except Exception:
                    pass
            fid = data.get("family_id") or data.get("familyId")
            if fid:
                try:
                    data["family_id"] = PydanticObjectId(str(fid))
                except Exception:
                    data["family_id"] = None
        return data

    class Settings:
        name = "requested_items"
