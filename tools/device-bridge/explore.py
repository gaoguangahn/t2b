"""Windows 发布版入口。提交用例并在本机响应服务端的设备操作。"""
import argparse
import asyncio
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

import httpx

DEFAULT_SERVER = "http://127.0.0.1:9091"
PROTOCOL_VERSION = "2025-03-26"


def service_endpoints(server):
    address = urlsplit(server)
    if (address.scheme not in {"http", "https"} or not address.hostname or address.username is not None
            or address.query or address.fragment):
        raise ValueError("请提供服务根地址，例如 https://example.com/casetool")
    if address.scheme == "http" and address.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("远程服务请使用 https:// 地址")
    base = server.rstrip("/")
    socket_scheme = "wss" if address.scheme == "https" else "ws"
    return f"{base}/mcp/", f"{socket_scheme}://{address.netloc}{address.path.rstrip('/')}/ws/device"


async def rpc(client, method, params, *, request_id=None, timeout=15):
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if request_id is not None:
        body["id"] = request_id
    response = await client.post(client.base_url, json=body, timeout=timeout)
    response.raise_for_status()
    if request_id is None:
        return None
    reply = response.json()
    if reply.get("error"):
        raise RuntimeError(reply["error"].get("message") or "服务端拒绝了请求")
    return reply["result"]


async def explore(args):
    request = json.loads(args.steps_file.read_text(encoding="utf-8-sig"))
    steps = request.get("steps") if isinstance(request, dict) else None
    if not isinstance(steps, list) or not steps:
        raise ValueError("用例文件须包含非空的 steps 数组")
    mcp_url, bridge_url = service_endpoints(args.server)
    token = os.environ.get("ATEST_BRIDGE_TOKEN")
    auth = {"Authorization": f"Bearer {token}"} if token else {}

    # 使用系统信任的证书，与设备 WebSocket 使用相同的信任来源。
    async with httpx.AsyncClient(base_url=mcp_url, verify=ssl.create_default_context(),
                                 headers={**auth, "Accept": "application/json, text/event-stream"}) as client:
        hello = await rpc(client, "initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "mobile-case-script", "version": "1.0"},
        }, request_id=1)
        version = hello.get("protocolVersion")
        if not version:
            raise RuntimeError("服务端未确认探索协议版本")
        client.headers["MCP-Protocol-Version"] = version
        await rpc(client, "notifications/initialized", {})

        async def submit(session_id):
            arguments = {"steps": steps, "session_id": session_id}
            if request.get("app_notes") is not None:
                arguments["app_notes"] = request["app_notes"]
            try:
                reply = await rpc(client, "tools/call", {
                    "name": "explore_case",
                    "arguments": arguments,
                }, request_id=2, timeout=args.timeout_sec)
            except httpx.TransportError as exc:
                raise RuntimeError("未收到完整探索结果，请先确认手机现场再重试") from exc
            if reply.get("isError"):
                error = "\n".join(item["text"] for item in reply.get("content", []) if item.get("type") == "text")
                raise RuntimeError(error or "探索工具调用失败")
            result = reply.get("structuredContent")
            if not isinstance(result, dict):
                raise RuntimeError("服务端未返回结构化探索轨迹")
            return result

        from device_bridge import explore_with_device

        return await explore_with_device(bridge_url, args.serial, auth, submit)


def default_server():
    config = Path(sys.executable if getattr(sys, "frozen", False) else __file__).with_name("server.txt")
    return os.environ.get("ATEST_SERVICE_URL") or (
        config.read_text(encoding="utf-8-sig").strip() if config.is_file() else ""
    ) or DEFAULT_SERVER


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("explore", help="运行真机探索并返回 JSON")
    command.add_argument("--steps-file", type=Path, required=True)
    command.add_argument("--server", help="覆盖服务根地址")
    command.add_argument("--serial", help="连接多台设备时指定序列号")
    command.add_argument("--timeout-sec", type=int, default=900)
    command.add_argument("--output", type=Path, help="将结果写入 UTF-8 JSON 文件")
    args = parser.parse_args()
    if not 1 <= args.timeout_sec <= 86400:
        command.error("--timeout-sec 必须在 1 到 86400 秒之间")
    args.server = args.server or default_server()

    # 设备库可能输出诊断信息，标准输出只保留探索结果。
    with redirect_stdout(sys.stderr):
        result = asyncio.run(explore(args))
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        sys.exit(str(exc) or type(exc).__name__)
