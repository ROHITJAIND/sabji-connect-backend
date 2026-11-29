"""WebSocket route for real-time mobile updates."""

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.api.websocket.services import ws_manager
from app.core.auth.jwt import decode_token

router = APIRouter(tags=["WebSocket"])


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str = Query(...),
    family_id: str = Query(""),
):
    """Real-time WebSocket endpoint.

    Android clients connect with:
      ws://<host>/api/ws?token=<jwt>&family_id=<family_id>
    """
    try:
        payload = decode_token(token)
        user_id = payload.get("sub", "unknown")
    except Exception:
        await websocket.close(code=4001, reason="Invalid token")
        return

    # Accept the WebSocket connection exactly once
    await websocket.accept()

    subscribed_channels = [family_id] if family_id else []

    try:
        from beanie import PydanticObjectId
        from app.models.user import User
        from app.models.enums import UserRole
        if PydanticObjectId.is_valid(user_id):
            u = await User.get(PydanticObjectId(user_id))
            if u and u.role in (UserRole.ADMIN, UserRole.SETHJI):
                if "__global__" not in subscribed_channels:
                    subscribed_channels.append("__global__")
    except Exception:
        pass

    if not subscribed_channels:
        subscribed_channels = ["__global__"]

    for channel in subscribed_channels:
        await ws_manager.connect(websocket, channel, user_id)

    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text('{"event":"pong"}')
    except WebSocketDisconnect:
        for channel in subscribed_channels:
            await ws_manager.disconnect(websocket, channel)
    except Exception:
        for channel in subscribed_channels:
            await ws_manager.disconnect(websocket, channel)
