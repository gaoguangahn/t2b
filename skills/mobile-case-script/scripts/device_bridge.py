"""在 Windows 本机锁定一个 serial，通过出站 WebSocket 转发设备命令。"""
import argparse
import asyncio
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit
from uuid import uuid4

from adbutils import adb
from websockets.asyncio.client import connect

from android_device import AndroidDevice


def select_device(serial):
    online = [d.serial for d in adb.device_list()]
    if serial in online:
        return serial
    if serial or len(online) != 1:
        raise ValueError(f"请选择一台已授权的在线手机（-Serial）。在线设备：{', '.join(online) or '无'}")
    return online[0]


def current_transport(serial):
    for info in adb.list(extended=True):
        if info.serial == serial and info.state == "device":
            return info.tags.get("transport_id")
    return None


def write_info(path, info):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(info), encoding="utf-8")
    temp.replace(path)


async def relay(ws, phone, serial, transport_id, started):
    async for frame in ws:
        message = json.loads(frame)
        if message.get("event", {}).get("type") == "run_started":
            started.set()
        if message.get("type") != "command":
            continue
        started.set()
        online = await asyncio.to_thread(current_transport, serial) == transport_id
        if not online:
            phone.stopped.set()
        try:
            if online:
                data = await asyncio.to_thread(phone.dispatch, message["command"], message["params"])
            else:
                data = {"success": False, "execution_status": "failed", "message": "Android 手机已断开"}
        except (ValueError, KeyError) as exc:
            data = {"success": False, "execution_status": "failed", "message": str(exc)}
        except Exception as exc:
            # 动作可能已送达设备，但返回途中出错，不能让模型重复下发。
            data = {"success": False, "execution_status": "unknown", "message": str(exc)}
        await ws.send(json.dumps({"type": "command_result", "command_id": message["command_id"],
                                  "success": True, "data": data}))
        if not online:
            await ws.close(code=1001, reason="Android device disconnected")
            return


async def monitor(serial, transport_id, ws, phone, started):
    deadline = time.monotonic() + 120
    while True:
        await asyncio.sleep(1)
        if not started.is_set() and time.monotonic() >= deadline:
            await ws.close(code=1000, reason="No exploration started")
            return
        if await asyncio.to_thread(current_transport, serial) != transport_id:
            phone.stopped.set()
            await ws.close(code=1001, reason="Android device disconnected")
            return


async def serve(args, state):
    transport_id = current_transport(args.serial)
    if not transport_id:
        raise RuntimeError("ADB 未返回在线设备的 transport_id，请检查手机和 Android Platform Tools")
    phone = AndroidDevice(adb.device(transport_id=int(transport_id)))
    token = os.environ.get("ATEST_BRIDGE_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with connect(args.server, additional_headers=headers, open_timeout=10) as ws:
        await ws.send(json.dumps({"type": "register", "device_id": f"android-{args.serial}",
                                  "metadata": {"serial": args.serial, "client": "device_bridge"},
                                  "capabilities": ["device.status", "device.action"]}))
        hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        if hello.get("type") != "hello":
            raise RuntimeError("服务端未确认设备会话")
        info = dict(serial=args.serial, session_id=hello["session_id"], server=args.server, pid=os.getpid())
        write_info(state, info)
        write_info(args.ready_file, info)
        started = asyncio.Event()
        tasks = [asyncio.create_task(relay(ws, phone, args.serial, transport_id, started)),
                 asyncio.create_task(monitor(args.serial, transport_id, ws, phone, started)),
                 asyncio.create_task(ws.wait_closed())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            phone.stopped.set()
            state.unlink(missing_ok=True)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def worker(args):
    prefix = hashlib.sha256(args.serial.encode()).hexdigest()
    state = args.state_dir / f"{prefix}.json"
    # 同一 Windows 会话只允许一个进程控制该 serial，状态目录可独立配置。
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, f"Local\\ATestDeviceBridge-{prefix}")
    last_error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(last_error)
    try:
        if last_error == 183:  # ERROR_ALREADY_EXISTS
            if not state.exists():
                raise RuntimeError("该设备已被另一个桥接占用，或正在启动。")
            info = json.loads(state.read_text(encoding="utf-8"))
            if info["server"] != args.server:
                raise RuntimeError("该设备已经连接其他服务端")
            write_info(args.ready_file, info)
            return
        state.unlink(missing_ok=True)
        try:
            asyncio.run(serve(args, state))
        finally:
            state.unlink(missing_ok=True)
    finally:
        kernel.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--serial")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--ready-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args)
        return
    url = urlsplit(args.server)
    if url.scheme not in {"ws", "wss"} or not url.hostname or url.username or url.password or url.query:
        raise ValueError("需要 WebSocket 地址，鉴权通过 ATEST_BRIDGE_TOKEN 环境变量传入")
    if url.scheme == "ws" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("远程设备连接请使用 wss://")
    serial = select_device(args.serial)
    args.state_dir.mkdir(parents=True, exist_ok=True)
    ready_file = args.state_dir.resolve() / f"ready-{uuid4().hex}.json"
    with (args.state_dir / "bridge.log").open("ab") as log:
        child = subprocess.Popen(
            [sys.executable, "-E", "-s", "-X", "utf8", __file__, "--worker", "--server", args.server,
             "--state-dir", str(args.state_dir.resolve()), "--serial", serial, "--ready-file", str(ready_file)],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    # 设备库可能写日志。仅用独立回执文件判断注册成功并输出机器可读 JSON。
    deadline = time.monotonic() + 45
    try:
        while not ready_file.exists():
            if child.poll() is not None:
                raise RuntimeError(f"连接失败，请查看 {args.state_dir / 'bridge.log'}")
            if time.monotonic() >= deadline:
                child.terminate()
                child.wait(timeout=5)
                raise RuntimeError("等待桥接注册超时")
            time.sleep(0.1)
        print(ready_file.read_text(encoding="utf-8"))
    finally:
        ready_file.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(str(error))
