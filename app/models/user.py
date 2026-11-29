"""User model — maps to the 'users' collection in MongoDB."""

from typing import Optional
from bson import ObjectId
from beanie import Document, PydanticObjectId
from pydantic import Field, field_validator
from app.models.base import BaseDocument
from app.models.enums import UserRole


class User(Document, BaseDocument):
    username: str
    hashed_password: str
    display_name: str = ""
    role: UserRole = UserRole.HUKUM
    family_ids: list[PydanticObjectId] = Field(default_factory=list)  # List of MongoDB ObjectIds of Families
    email: Optional[str] = None
    avatar_url: Optional[str] = None
    fcm_token: Optional[str] = None
    push_subscriptions: list[dict] = Field(default_factory=list)  # Web Push subscriptions for mobile/desktop
    is_active: bool = True

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, v):
        if v:
            return str(v).strip().lower()
        return v

    @field_validator("family_ids", mode="before")
    @classmethod
    def validate_family_ids(cls, v):
        if not v:
            return []
        res = []
        for item in v:
            if isinstance(item, (PydanticObjectId, ObjectId)):
                res.append(PydanticObjectId(str(item)))
            elif isinstance(item, str) and PydanticObjectId.is_valid(item):
                res.append(PydanticObjectId(item))
        return res

    class Settings:
        name = "users"
        use_state_management = True
