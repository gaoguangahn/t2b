"""装配桥接连接与 Streamable HTTP MCP，同一进程内调用已连接的手机。"""
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

from anyio import CancelScope
from fastapi import FastAPI, HTTPException, Request
from mcp.server.fastmcp import Context, FastMCP
from pydantic import Field
from starlette.responses import JSONResponse

from atestservice.auth import get_current_user
from atestservice.config import ServerSettings, load_settings
from atestservice.llm import create_llm
from atestservice.bridge.action_client import BridgeActionClient
from atestservice.bridge.routes import router as bridge_router
from atestservice.bridge.sessions import BridgeSessionError, BridgeSessionManager
from atestservice.runtime.event_payloads import text_event
from .models import ExplorationResult, Step, Text
from .service import explore

logger = logging.getLogger(__name__)


class BridgeAuth:
    """MCP 与桥接 HTTP/WS 使用同一份鉴权配置。"""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            request = Request(scope)
            try:
                request.state.user = get_current_user(request, request.headers.get("authorization"),
                                                      request.headers.get("x-atest-token"))
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_device_app(settings: ServerSettings | None = None, *, model_factory=create_llm) -> FastAPI:
    settings = settings or load_settings()
    sessions = BridgeSessionManager()
    mcp = FastMCP("atestservice", host=settings.host, streamable_http_path="/",
                  stateless_http=True, json_response=True)

    @mcp.tool()
    async def explore_case(
        steps: Annotated[list[Step], Field(min_length=1)], ctx: Context,
        session_id: str | None = None,
        app_notes: Annotated[Text | None, Field(description="应用操作线索，如某页面上的入口位置、按钮别名或偶发弹窗。仅供本次探索参考。")] = None,
    ) -> ExplorationResult:
        """在已连接的手机上逐目标探索一轮，返回可供编写脚本的有序动作与验证证据。多桥接时指定会话。"""
        user = ctx.request_context.request.state.user
        available = sessions.list_user_sessions(user.user_id)
        if session_id:
            available = [s for s in available if s.session_id == session_id]
        if not available:
            raise ValueError("设备会话未上线，请启动桥接获取新的 session_id。")
        if len(available) > 1:
            choices = ", ".join(f"{s.device_id} ({s.session_id})" for s in available)
            raise ValueError(f"有多个在线桥接，请指定 session_id：{choices}")
        session = available[0]
        if session.device_lock.locked():
            raise ValueError("该桥接正在执行其他任务。")
        run_id = f"ex_{uuid4().hex}"
        seq = 0

        async def progress(node, detail):
            nonlocal seq
            seq += 1
            kind = node if node in {"run_started", "run_finished", "run_failed"} else "node_finished"
            event = {"run_id": run_id, "seq": seq, "event_id": f"{run_id}:evt_{seq}", "type": kind,
                     "stage": "exploration", "node": node, "payload": text_event(detail, detail)}
            try:
                await sessions.send_event(session.session_id, {"type": "run_event", "run_id": run_id, "event": event})
            except (RuntimeError, OSError) as exc:
                logger.info("桥接进度消息未送达：%s", exc)

        async def model_call(call):
            # 等模型时没有设备 RPC，仍需要让已断开的会话立即结束探索。
            decision = asyncio.create_task(call)
            disconnected = asyncio.create_task(session.disconnected.wait())
            try:
                await asyncio.wait((decision, disconnected), return_when=asyncio.FIRST_COMPLETED)
                if session.disconnected.is_set():
                    raise BridgeSessionError(session.disconnect_reason)
                return decision.result()
            finally:
                decision.cancel()
                disconnected.cancel()
                await asyncio.gather(decision, disconnected, return_exceptions=True)

        async with session.device_lock:
            try:
                await progress("run_started", "开始探索用例")
                device = BridgeActionClient(sessions, session.session_id, run_id=run_id)
                result = await explore(steps, run_id=run_id, device=device, model=model_factory(),
                                       progress=progress, model_call=model_call, app_notes=app_notes)
                if result.status == "completed":
                    await progress("run_finished", "探索完成")
                else:
                    await progress("run_failed", result.steps[-1].reason or "探索受阻")
                return result
            except Exception as exc:
                await progress("run_failed", str(exc))
                raise
            finally:
                with CancelScope(shield=True):
                    await sessions.finish(session)

    transport = mcp.streamable_http_app()
    transport.state.settings = settings
    transport.add_middleware(BridgeAuth)

    @asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="ATestService", lifespan=lifespan)
    app.state.settings = settings
    app.state.bridge_sessions = sessions
    app.include_router(bridge_router)
    app.mount("/mcp", transport)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
