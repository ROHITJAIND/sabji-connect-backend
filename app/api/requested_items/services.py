"""Requested Items service — business logic and DB operations."""

from beanie import PydanticObjectId

from app.api.requested_items.schemas import (
    ApproveRequestedItemRequest,
    CreateRequestedItemRequest,
    RequestedItemResponse,
)
from app.core.exceptions import NotFoundError
from app.models.catalog import CatalogItem
from app.models.enums import RequestedItemStatus, UserRole
from app.models.requested_item import RequestedItem
from app.models.user import User


class RequestedItemService:
    @staticmethod
    def serialize_item(item: RequestedItem) -> RequestedItemResponse:
        return RequestedItemResponse(
            id=str(item.id),
            name=item.name,
            requestedBy=item.requested_by,
            requestedById=str(item.requested_by_id) if item.requested_by_id else "",
            familyId=str(item.family_id) if item.family_id else None,
            status=item.status,
            createdAt=item.created_at.isoformat() if item.created_at else None,
        )

    @staticmethod
    async def list_items(user: User) -> list[RequestedItemResponse]:
        if user.role == UserRole.ADMIN:
            items = await RequestedItem.find(
                RequestedItem.status == RequestedItemStatus.PENDING
            ).to_list()
        else:
            u_ids = [user.id, str(user.id)]
            try:
                u_ids.append(PydanticObjectId(str(user.id)))
            except Exception:
                pass
            items = await RequestedItem.find(
                {"requested_by_id": {"$in": u_ids}}
            ).to_list()

        return [RequestedItemService.serialize_item(item) for item in items]

    @staticmethod
    async def request_item(user: User, body: CreateRequestedItemRequest) -> dict:
        req_by = (
            user.display_name
            or (user.email.split("@")[0] if user.email else None)
            or getattr(user, "username", None)
            or "User"
        )
        fam_id = None
        if user.family_ids:
            try:
                fam_id = PydanticObjectId(str(user.family_ids[0]))
            except Exception:
                fam_id = None

        item = RequestedItem(
            name=body.name,
            requested_by=req_by,
            requested_by_id=user.id,
            family_id=fam_id,
            status=RequestedItemStatus.PENDING,
            created_by=user.id,
        )
        await item.insert()

        try:
            from app.api.websocket.services import ws_manager
            target_family = str(item.family_id) if item.family_id else "__global__"
            role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
            await ws_manager.broadcast_to_family(
                target_family,
                "custom_item_requested",
                {
                    "itemId": str(item.id),
                    "name": item.name,
                    "requestedBy": req_by,
                    "requestedById": str(user.id),
                    "requestedByRole": role_val,
                },
            )

            # Background Web Push to Admin and Sethji
            import asyncio
            from app.core.push import notify_family_roles
            asyncio.create_task(
                notify_family_roles(
                    family_id=item.family_id,
                    roles=[UserRole.ADMIN, UserRole.SETHJI],
                    title="New Custom Item Added! 🥕",
                    body=f'"{item.name}" was added by {req_by}.',
                    data={"itemId": str(item.id), "url": "/requests", "tag": f"custom-item-{item.id}"},
                    exclude_user_id=user.id,
                )
            )
        except Exception:
            pass

        return {"id": str(item.id), "name": item.name, "status": RequestedItemStatus.PENDING.value}

    @staticmethod
    async def approve_item(
        item_id: str, body: ApproveRequestedItemRequest
    ) -> dict:
        item = await RequestedItem.get(PydanticObjectId(item_id))
        if not item:
            raise NotFoundError("Requested item not found")

        catalog_item = CatalogItem(
            name=item.name,
            category=body.category,
            allowed_units=body.allowed_units,
        )
        await catalog_item.insert()

        await item.set({"status": RequestedItemStatus.APPROVED})

        return {
            "id": item_id,
            "catalogItemId": str(catalog_item.id),
            "message": "Approved and added to catalog",
        }

    @staticmethod
    async def reject_item(item_id: str) -> dict:
        item = await RequestedItem.get(PydanticObjectId(item_id))
        if not item:
            raise NotFoundError("Requested item not found")

        await item.set({"status": RequestedItemStatus.REJECTED})
        return {"id": item_id, "message": "Rejected"}
