"""桥接 WebSocket 会话与 command RPC 管理。"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

from atestservice.bridge import protocol


class BridgeSessionError(RuntimeError):
    """桥接会话异常。"""


class BridgeCommandError(BridgeSessionError):
    """桥接命令执行失败。"""


class BridgeCommandOutcomeUnknown(BridgeSessionError):
    """命令可能已经发出，但没有收到执行回执。"""


@dataclass(slots=True)
class PendingCommand:
    command_id: str
    future: asyncio.Future[dict[str, Any]]


@dataclass(slots=True)
class BridgeSession:
    """当前桥接 WebSocket 连接。"""

    session_id: str
    user_id: str
    device_id: str
    websocket: WebSocket
    metadata: dict[str, Any] = field(default_factory=dict)
    capabilities: list[str] = field(default_factory=list)
    connected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_seen_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    pending: dict[str, PendingCommand] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    device_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    disconnected: asyncio.Event = field(default_factory=asyncio.Event)
    disconnect_reason: str = "设备连接已断开"

    def touch(self) -> None:
        self.last_seen_at = datetime.now(UTC)


class BridgeSessionManager:
    """管理在线桥接连接，并提供服务端到桥接的 command RPC。"""

    def __init__(self) -> None:
        self._sessions: dict[str, BridgeSession] = {}
        self._by_user: dict[str, set[str]] = {}
        self._lock = asyncio.Lock()

    async def register(
        self,
        *,
        websocket: WebSocket,
        user_id: str,
        device_id: str,
        metadata: dict[str, Any] | None = None,
        capabilities: list[str] | None = None,
    ) -> BridgeSession:
        session_id = f"ps_{uuid.uuid4().hex}"
        session = BridgeSession(
            session_id=session_id,
            user_id=user_id,
            device_id=device_id,
            websocket=websocket,
            metadata=metadata or {},
            capabilities=capabilities or [],
        )

        async with self._lock:
            self._sessions[session_id] = session
            self._by_user.setdefault(user_id, set()).add(session_id)

        return session

    async def unregister(self, session_id: str, reason: str = "") -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
            if not session:
                return
            user_sessions = self._by_user.get(session.user_id)
            if user_sessions is not None:
                user_sessions.discard(session_id)
                if not user_sessions:
                    self._by_user.pop(session.user_id, None)

        if reason:
            session.disconnect_reason = reason
        session.disconnected.set()
        for pending in session.pending.values():
            if not pending.future.done():
                pending.future.set_result({"success": True, "data": {
                    "success": False, "execution_status": "unknown", "message": session.disconnect_reason,
                }})

    def get(self, session_id: str) -> BridgeSession | None:
        return self._sessions.get(session_id)

    async def finish(self, session: BridgeSession) -> None:
        """探索收尾时释放会话，让本地桥接进程退出。"""
        if session.disconnected.is_set():
            return
        await self.unregister(session.session_id, "探索任务已结束")
        async with session.send_lock:
            if session.websocket.application_state == WebSocketState.CONNECTED:
                try:
                    await session.websocket.close(code=1000, reason="Exploration ended")
                except (WebSocketDisconnect, RuntimeError, OSError):
                    pass

    def require(self, session_id: str) -> BridgeSession:
        session = self.get(session_id)
        if session is None:
            raise BridgeSessionError(f"device session not found: {session_id}")
        return session

    def list_user_sessions(self, user_id: str) -> list[BridgeSession]:
        return [
            self._sessions[session_id]
            for session_id in self._by_user.get(user_id, set())
            if session_id in self._sessions
        ]

    def belongs_to_user(self, session_id: str, user_id: str) -> bool:
        session = self.get(session_id)
        return bool(session and session.user_id == user_id)

    async def send_event(
        self,
        session_id: str,
        message: dict[str, Any],
    ) -> None:
        session = self.require(session_id)
        if session.websocket.client_state != WebSocketState.CONNECTED:
            raise BridgeSessionError(f"device session is not connected: {session_id}")
        async with session.send_lock:
            await session.websocket.send_json(message)

    async def send_command(
        self,
        session_id: str,
        command: str,
        params: dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        session = self.require(session_id)
        if session.websocket.client_state != WebSocketState.CONNECTED:
            raise BridgeSessionError(f"device session is not connected: {session_id}")

        command_id = protocol.new_command_id()
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        session.pending[command_id] = PendingCommand(command_id=command_id, future=future)

        message = protocol.make_command(
            command_id=command_id,
            command=command,
            params=params,
            run_id=run_id,
        )

        try:
            async with session.send_lock:
                if session.disconnected.is_set():
                    raise BridgeSessionError(session.disconnect_reason)
                try:
                    await session.websocket.send_json(message)
                except (RuntimeError, OSError) as exc:
                    raise BridgeCommandOutcomeUnknown(session.disconnect_reason) from exc
            result = await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError as exc:
            raise BridgeCommandOutcomeUnknown(f"device command timeout: {command}") from exc
        finally:
            session.pending.pop(command_id, None)

        if not result.get("success", False):
            error = result.get("error") or {}
            message = error.get("message") if isinstance(error, dict) else None
            raise BridgeCommandError(message or f"device command failed: {command}")

        data = result.get("data")
        return data if isinstance(data, dict) else {"value": data}

    def resolve_command(self, session_id: str, message: dict[str, Any]) -> None:
        session = self.require(session_id)
        session.touch()

        command_id = message.get("command_id")
        if not isinstance(command_id, str):
            return

        pending = session.pending.get(command_id)
        if pending and not pending.future.done():
            pending.future.set_result(message)
