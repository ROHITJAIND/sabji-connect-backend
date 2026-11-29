"""Order service — business logic, DB queries, and WS broadcast."""

import asyncio
from datetime import datetime, timezone
from typing import Optional

from beanie import PydanticObjectId

from app.api.orders.schemas import (
    CreateOrderRequest,
    OrderResponse,
)
from app.api.websocket.services import ws_manager
from app.core.exceptions import BadRequestError, NotAuthorizedError, NotFoundError
from app.core.logger import logger
from app.models.enums import OrderStatus, UserRole
from app.models.order import Order, OrderItem
from app.models.user import User


class OrderService:
    @staticmethod
    def serialize_order(order: Order) -> OrderResponse:
        items = []
        for item in order.items:
            cid = str(item.catalog_item_id) if item.catalog_item_id else ""
            items.append({
                "catalog_item_id": cid,
                "catalogId": cid,
                "name": item.name,
                "qty": item.qty,
                "unit": item.unit or "pieces",
                "status": item.status or "pending",
            })
        return OrderResponse(
            id=str(order.id),
            status=order.status,
            items=items,
            createdBy=str(order.created_by) if order.created_by else "",
            createdByName=order.created_by_name or "",
            familyId=str(order.family_id) if order.family_id else None,
            orderDate=order.order_date or "",
            fulfilledBy=str(order.fulfilled_by) if order.fulfilled_by else None,
            publishTrigger=order.publish_trigger,
            totalExpense=order.total_expense or 0.0,
            batchId=order.batch_id,
            createdAt=order.created_at.isoformat() if order.created_at else None,
            updatedAt=order.updated_at.isoformat() if order.updated_at else None,
        )

    @staticmethod
    async def list_orders(user: User) -> list[OrderResponse]:
        if user.role == UserRole.ADMIN:
            orders = await Order.find_all().to_list()
        elif user.role == UserRole.SETHJI:
            filters = {"status": {"$in": [OrderStatus.PUBLISHED, OrderStatus.FULFILLING, OrderStatus.ARCHIVED]}}
            if user.family_ids:
                f_ids = []
                for fid in user.family_ids:
                    f_ids.append(str(fid))
                    try:
                        f_ids.append(PydanticObjectId(str(fid)))
                    except Exception:
                        pass
                filters["family_id"] = {"$in": f_ids}
            orders = await Order.find(filters).to_list()
        else:
            # Hukum role:
            # Can see own orders (including Drafts)
            # AND any family orders that are Published, Fulfilling, or Archived
            u_ids = [user.id, str(user.id)]
            try:
                u_ids.append(PydanticObjectId(str(user.id)))
            except Exception:
                pass

            or_conditions = [{"created_by": {"$in": u_ids}}]
            if user.family_ids:
                f_ids = []
                for fid in user.family_ids:
                    f_ids.append(str(fid))
                    try:
                        f_ids.append(PydanticObjectId(str(fid)))
                    except Exception:
                        pass
                or_conditions.append({
                    "family_id": {"$in": f_ids},
                    "status": {"$in": [OrderStatus.PUBLISHED, OrderStatus.FULFILLING, OrderStatus.ARCHIVED]},
                })
            orders = await Order.find({"$or": or_conditions}).to_list()

        return [OrderService.serialize_order(o) for o in orders]

    @staticmethod
    async def create_order(user: User, body: Optional[CreateOrderRequest] = None) -> OrderResponse:
        order_date = (
            body.order_date
            if body and body.order_date
            else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        )
        raw_family_id = (
            body.family_id
            if body and body.family_id
            else (user.family_ids[0] if user.family_ids else None)
        )
        order_family_id = None
        if raw_family_id:
            try:
                order_family_id = PydanticObjectId(str(raw_family_id))
            except Exception:
                order_family_id = None

        order_status = (
            body.status
            if body and body.status
            else OrderStatus.PUBLISHED
        )
        order_items = []
        if body and body.items:
            order_items = [
                OrderItem(**item) if isinstance(item, dict) else item
                for item in body.items
            ]
        publish_trigger = body.publish_trigger if body else None

        created_by_name = user.display_name or getattr(user, "username", "") or (user.email.split("@")[0] if user.email else "Family Member")
        order = Order(
            status=order_status,
            items=order_items,
            created_by=user.id,
            created_by_name=created_by_name,
            family_id=order_family_id,
            order_date=order_date,
            publish_trigger=publish_trigger,
        )
        await order.insert()

        if order.family_id:
            status_val = order.status.value if hasattr(order.status, "value") else str(order.status)
            await ws_manager.broadcast_to_family(
                str(order.family_id),
                "order_created",
                {
                    "orderId": str(order.id),
                    "status": status_val,
                    "createdBy": str(order.created_by) if order.created_by else None,
                    "createdByName": order.created_by_name or "Family Member",
                    "itemCount": len(order.items),
                    "orderDate": order.order_date,
                },
            )

            # Send Web Push notification to Sethji and Admin in background (wakes phone if app is closed / screen off)
            try:
                from app.core.push import notify_family_roles
                sender_name = order.created_by_name or "A family member"
                item_cnt_str = f" ({len(order.items)} items)" if order.items else ""
                asyncio.create_task(
                    notify_family_roles(
                        family_id=order.family_id,
                        roles=[UserRole.SETHJI, UserRole.ADMIN],
                        title="New Order Received! 🛒",
                        body=f"{sender_name} sent a new grocery list{item_cnt_str}.",
                        data={"orderId": str(order.id), "url": "/orders", "tag": f"order-created-{order.id}"},
                        exclude_user_id=user.id,
                    )
                )
            except Exception:
                logger.exception("Failed to schedule order-created push notification")

        return OrderService.serialize_order(order)

    @staticmethod
    async def get_order(order_id: str) -> OrderResponse:
        order = await Order.get(PydanticObjectId(order_id))
        if not order:
            raise NotFoundError("Order not found")
        return OrderService.serialize_order(order)

    @staticmethod
    async def update_order(order_id: str, body: dict, user: User) -> OrderResponse:
        order = await Order.get(PydanticObjectId(order_id))
        if not order:
            raise NotFoundError("Order not found")

        # Restrict Hukum from editing another Hukum's order
        if user.role == UserRole.HUKUM and str(order.created_by) != str(user.id):
            raise NotAuthorizedError("You can only edit your own orders")

        update_data: dict = {"updated_at": datetime.now(timezone.utc)}

        key_map = {
            "status": "status",
            "items": "items",
            "fulfilledBy": "fulfilled_by",
            "fulfilled_by": "fulfilled_by",
            "familyId": "family_id",
            "family_id": "family_id",
            "publishTrigger": "publish_trigger",
            "orderDate": "order_date",
            "totalExpense": "total_expense",
            "batchId": "batch_id",
        }

        for frontend_key, model_key in key_map.items():
            if frontend_key in body:
                value = body[frontend_key]
                if model_key == "items" and isinstance(value, list):
                    value = [
                        OrderItem(**item) if isinstance(item, dict) else item
                        for item in value
                    ]
                elif model_key in ("fulfilled_by", "family_id") and value:
                    try:
                        value = PydanticObjectId(str(value))
                    except Exception:
                        pass
                update_data[model_key] = value

        # If Sethji or Admin is updating/fulfilling/archiving, automatically record fulfilled_by if not provided
        if user.role in (UserRole.ADMIN, UserRole.SETHJI):
            new_status = update_data.get("status", order.status)
            if "fulfilled_by" not in update_data:
                if new_status in (OrderStatus.FULFILLING, OrderStatus.ARCHIVED):
                    update_data["fulfilled_by"] = user.id
                elif not order.fulfilled_by and user.role == UserRole.SETHJI:
                    update_data["fulfilled_by"] = user.id

        await order.set(update_data)

        if order.family_id:
            updated_status = update_data.get("status", order.status)
            status_val = updated_status.value if hasattr(updated_status, "value") else str(updated_status)
            batch_id_val = update_data.get("batch_id", order.batch_id)
            is_finalized = bool(status_val == "Archived" and batch_id_val)
            role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
            await ws_manager.broadcast_to_family(
                str(order.family_id),
                "order_updated",
                {
                    "orderId": order_id,
                    "status": status_val,
                    "createdBy": str(order.created_by) if order.created_by else None,
                    "createdByName": order.created_by_name or "Family Member",
                    "updatedBy": str(user.id),
                    "updatedByName": user.display_name or (user.email.split("@")[0] if user.email else "User"),
                    "updatedByRole": role_val,
                    "itemCount": len(order.items),
                    "totalExpense": update_data.get("total_expense", order.total_expense) or 0,
                    "batchId": batch_id_val,
                    "isFinalized": is_finalized,
                },
            )

            # Background Web Push notifications (wakes device if app is closed or screen is off)
            try:
                from app.core.push import notify_family_roles, notify_users
                # Case 1: Hukum updated the cart order -> notify Sethji and Admin
                if user.role == UserRole.HUKUM and not is_finalized:
                    sender = order.created_by_name or user.display_name or "Hukum"
                    asyncio.create_task(
                        notify_family_roles(
                            family_id=order.family_id,
                            roles=[UserRole.SETHJI, UserRole.ADMIN],
                            title=f"Cart Updated by {sender} 📝",
                            body=f"The grocery list has been updated ({len(order.items)} items).",
                            data={"orderId": order_id, "url": "/orders", "tag": f"order-updated-{order_id}"},
                            exclude_user_id=user.id,
                        )
                    )
                # Case 2: Sethji or Admin completed / archived order -> notify Hukum
                elif is_finalized or status_val == "Archived":
                    if order.created_by:
                        exp = update_data.get("total_expense", order.total_expense) or 0
                        exp_str = f" Total: ₹{exp}" if exp else ""
                        asyncio.create_task(
                            notify_users(
                                user_ids=[order.created_by],
                                title="Cart Items Ready! 🎉",
                                body=f"Sethji has completed your grocery order.{exp_str}",
                                data={"orderId": order_id, "url": "/orders", "tag": f"order-finalized-{order_id}"},
                            )
                        )
            except Exception:
                logger.exception("Failed to schedule order-updated push notification")

        return OrderService.serialize_order(order)

    @staticmethod
    async def delete_order(order_id: str, user: User) -> dict:
        order = await Order.get(PydanticObjectId(order_id))
        if not order:
            raise NotFoundError("Order not found")

        if user.role != UserRole.ADMIN and str(order.created_by) != str(user.id):
            raise NotAuthorizedError("You can only delete your own orders")

        await order.delete()

        if order.family_id:
            await ws_manager.broadcast_to_family(
                str(order.family_id),
                "order_deleted",
                {"orderId": order_id},
            )

        return {"id": order_id, "message": "Deleted"}
