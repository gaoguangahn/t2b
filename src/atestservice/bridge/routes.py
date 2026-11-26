"""桥接 WebSocket 路由。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from atestservice.auth import get_websocket_user
from atestservice.config import ServerSettings
from atestservice.bridge import protocol
from atestservice.bridge.sessions import BridgeSession, BridgeSessionManager

logger = logging.getLogger("atestservice.bridge")
router = APIRouter()


@router.websocket("/ws/device")
async def device_websocket(websocket: WebSocket) -> None:
    """接收设备桥接长连接。"""

    await websocket.accept()

    settings: ServerSettings = websocket.app.state.settings
    manager: BridgeSessionManager = websocket.app.state.bridge_sessions
    session: BridgeSession | None = None
    disconnect_reason = ""

    try:
        user = get_websocket_user(websocket, settings)
        register_message = await websocket.receive_json()
        session = await _register_device(manager, websocket, user.user_id, register_message)
        await websocket.send_json(protocol.make_hello(session.session_id))
        logger.info(
            "device registered: user=%s session=%s instance=%s capabilities=%s",
            session.user_id,
            session.session_id,
            session.device_id,
            session.capabilities,
        )

        while True:
            message = await websocket.receive_json()
            await _handle_message(manager, session, message)
    except WebSocketDisconnect as exc:
        if exc.reason == "Android device disconnected":
            disconnect_reason = "Android 手机已断开"
    except Exception as exc:
        logger.exception("device websocket error: %s", exc)
        await _close_safely(websocket, str(exc)[:120])
    finally:
        if session is not None:
            await manager.unregister(session.session_id, disconnect_reason)
            logger.info("device disconnected: session=%s", session.session_id)


async def _register_device(
    manager: BridgeSessionManager,
    websocket: WebSocket,
    user_id: str,
    message: dict[str, Any],
) -> BridgeSession:
    if message.get("type") != protocol.MSG_REGISTER:
        raise ValueError("first device message must be register")

    device_id = message.get("device_id")
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("register.device_id is required")

    metadata = message.get("metadata")
    capabilities = message.get("capabilities")

    return await manager.register(
        websocket=websocket,
        user_id=user_id,
        device_id=device_id,
        metadata=metadata if isinstance(metadata, dict) else {},
        capabilities=[item for item in capabilities if isinstance(item, str)]
        if isinstance(capabilities, list)
        else [],
    )


async def _handle_message(
    manager: BridgeSessionManager,
    session: BridgeSession,
    message: dict[str, Any],
) -> None:
    session.touch()
    message_type = message.get("type")

    if message_type == protocol.MSG_HEARTBEAT:
        await session.websocket.send_json(protocol.make_heartbeat_ack(message.get("timestamp")))
        return

    if message_type == protocol.MSG_COMMAND_RESULT:
        manager.resolve_command(session.session_id, message)
        return

    if message_type in {protocol.MSG_LOG, protocol.MSG_EVENT}:
        logger.info(
            "bridge %s %s: %s",
            session.session_id,
            message_type,
            message,
        )
        return

    logger.warning("unknown device message: session=%s message=%s", session.session_id, message)


async def _close_safely(websocket: WebSocket, reason: str) -> None:
    try:
        await websocket.close(code=1011, reason=reason)
    except RuntimeError:
        pass
