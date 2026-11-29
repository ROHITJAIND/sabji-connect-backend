"""Family service — business logic and DB operations."""

from datetime import datetime, timezone
from typing import Optional

from beanie import PydanticObjectId

from app.api.families.schemas import (
    AddMemberToFamilyRequest,
    CreateFamilyRequest,
    FamilyMemberResponse,
    FamilyResponse,
    UpdateFamilyRequest,
)
from app.core.exceptions import BadRequestError, NotFoundError
from app.models.enums import UserRole
from app.models.family import Family
from app.models.user import User


class FamilyService:
    @staticmethod
    async def list_families(user: User) -> list[FamilyResponse]:
        if user.role == UserRole.ADMIN:
            families = await Family.find_all().to_list()
        else:
            fids = list(user.family_ids or [])
            if not fids:
                return []
            obj_ids = [PydanticObjectId(str(fid)) for fid in fids if PydanticObjectId.is_valid(str(fid))]
            families = await Family.find({"_id": {"$in": obj_ids}}).to_list()

        return [FamilyResponse(id=str(f.id), name=f.name, members=[str(m) for m in (f.members or [])]) for f in families]

    @staticmethod
    async def create_family(body: CreateFamilyRequest, admin: User) -> FamilyResponse:
        family = Family(
            name=body.name,
            created_by=admin.id,
            updated_by=admin.id,
            members=[],
        )
        await family.insert()
        return FamilyResponse(id=str(family.id), name=family.name, members=[])

    @staticmethod
    async def get_family(family_id: str) -> FamilyResponse:
        family = await Family.get(PydanticObjectId(family_id))
        if not family:
            raise NotFoundError("Family not found")
        return FamilyResponse(
            id=str(family.id),
            name=family.name,
            members=[str(m) for m in (family.members or [])],
        )

    @staticmethod
    async def update_family(family_id: str, body: UpdateFamilyRequest) -> FamilyResponse:
        family = await Family.get(PydanticObjectId(family_id))
        if not family:
            raise NotFoundError("Family not found")
        family.name = body.name.strip()
        family.updated_at = datetime.now(timezone.utc)
        await family.save()
        return FamilyResponse(
            id=str(family.id),
            name=family.name,
            members=[str(m) for m in (family.members or [])],
        )

    @staticmethod
    async def get_family_members(family_id: str) -> list[FamilyMemberResponse]:
        family = await Family.get(PydanticObjectId(family_id))
        if not family:
            raise NotFoundError("Family not found")

        member_oids = family.members or []
        fid_oids = [family_id, PydanticObjectId(family_id)] if PydanticObjectId.is_valid(family_id) else [family_id]
        members = await User.find(
            {
                "$or": [
                    {"_id": {"$in": member_oids}},
                    {"family_ids": {"$in": fid_oids}},
                ],
                "is_active": True,
            }
        ).to_list()
        return [
            FamilyMemberResponse(
                id=str(m.id),
                username=getattr(m, "username", None) or (m.email.split("@")[0] if getattr(m, "email", None) else "user"),
                email=getattr(m, "email", None),
                displayName=m.display_name or getattr(m, "username", None) or "User",
                role=m.role,
                avatarUrl=m.avatar_url,
                isActive=m.is_active,
            )
            for m in members
            if m.role != UserRole.ADMIN
        ]

    @staticmethod
    async def add_member(family_id: str, body: AddMemberToFamilyRequest) -> FamilyMemberResponse:
        family = await Family.get(PydanticObjectId(family_id))
        if not family:
            raise NotFoundError("Family not found")

        user = await User.get(PydanticObjectId(body.user_id))
        if not user or not user.is_active:
            raise NotFoundError("User not found or deactivated")

        if user.role == UserRole.ADMIN:
            raise BadRequestError("Admins cannot be assigned to a specific family; they have global access to all families.")

        # Update Family members list with user's ObjectId
        user_oid = user.id if isinstance(user.id, PydanticObjectId) else PydanticObjectId(str(user.id))
        fam_members = list(family.members or [])
        if user_oid not in fam_members:
            fam_members.append(user_oid)
            family.members = fam_members
            family.updated_at = datetime.now(timezone.utc)
            await family.save()

        # Update User's family_ids list
        fam_oid = PydanticObjectId(str(family_id))
        fids = [PydanticObjectId(str(f)) for f in (user.family_ids or []) if PydanticObjectId.is_valid(str(f))]
        if fam_oid not in fids:
            fids.append(fam_oid)

        await user.set(
            {
                "family_ids": fids,
                "updated_at": datetime.now(timezone.utc),
            }
        )

        uname = getattr(user, "username", None) or (user.email.split("@")[0] if getattr(user, "email", None) else "user")
        return FamilyMemberResponse(
            id=str(user.id),
            username=uname,
            email=getattr(user, "email", None),
            displayName=user.display_name or uname,
            role=user.role,
            avatarUrl=user.avatar_url,
            isActive=user.is_active,
        )

    @staticmethod
    async def remove_member(family_id: str, user_id: str) -> dict:
        member = await User.get(PydanticObjectId(user_id))
        if not member:
            raise NotFoundError("User not found")

        # Update Family members list
        family = await Family.get(PydanticObjectId(family_id))
        if family:
            user_oid = member.id if isinstance(member.id, PydanticObjectId) else PydanticObjectId(str(member.id))
            fam_members = [m for m in (family.members or []) if m != user_oid]
            family.members = fam_members
            family.updated_at = datetime.now(timezone.utc)
            await family.save()

        # Update User's family_ids list
        fids = [PydanticObjectId(str(f)) for f in (member.family_ids or []) if str(f) != str(family_id) and PydanticObjectId.is_valid(str(f))]

        await member.set(
            {
                "family_ids": fids,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        return {"id": user_id, "message": "User removed from family"}

    @staticmethod
    async def delete_family(family_id: str) -> dict:
        family = await Family.get(PydanticObjectId(family_id))
        if not family:
            raise NotFoundError("Family not found")

        fid_oids = [family_id, PydanticObjectId(family_id)] if PydanticObjectId.is_valid(family_id) else [family_id]
        affected_users = await User.find({"family_ids": {"$in": fid_oids}}).to_list()
        for m in affected_users:
            fids = [PydanticObjectId(str(f)) for f in (m.family_ids or []) if str(f) != str(family_id) and PydanticObjectId.is_valid(str(f))]
            await m.set({
                "family_ids": fids,
                "updated_at": datetime.now(timezone.utc),
            })

        await family.delete()
        return {"id": family_id, "message": "Family deleted and members unassigned"}
