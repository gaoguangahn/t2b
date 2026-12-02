"""锁定连接的 Android 设备，通过出站 WebSocket 转发探索服务的命令。"""
import asyncio
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json

from adbutils import adb
from websockets.asyncio.client import connect

from android_device import AndroidDevice


def select_device(serial):
    online = [d.serial for d in adb.device_list()]
    if serial in online:
        return serial
    if serial or len(online) != 1:
        raise ValueError(f"请选择一台已授权的在线手机（--serial）。在线设备：{', '.join(online) or '无'}")
    return online[0]


def current_transport(serial):
    for info in adb.list(extended=True):
        if info.serial == serial and info.state == "device":
            return info.tags.get("transport_id")
    return None


async def relay(ws, phone, serial, transport_id):
    async for frame in ws:
        message = json.loads(frame)
        if message.get("type") != "command":
            continue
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


async def monitor(serial, transport_id, ws, phone):
    while True:
        await asyncio.sleep(1)
        if await asyncio.to_thread(current_transport, serial) != transport_id:
            phone.stopped.set()
            await ws.close(code=1001, reason="Android device disconnected")
            return


@contextmanager
def lock_device(serial):
    # 同一 Windows 会话只允许一个进程控制该 serial。
    prefix = hashlib.sha256(serial.encode()).hexdigest()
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
            raise RuntimeError("该设备正在被另一条探索任务使用。")
        yield
    finally:
        kernel.CloseHandle(handle)


async def explore_with_device(url, requested_serial, headers, submit):
    serial = await asyncio.to_thread(select_device, requested_serial)
    with lock_device(serial):
        transport_id = await asyncio.to_thread(current_transport, serial)
        if not transport_id:
            raise RuntimeError("ADB 未返回在线设备的 transport_id，请检查手机和 USB 调试")
        phone = AndroidDevice(adb.device(transport_id=int(transport_id)))
        async with connect(url, additional_headers=headers, open_timeout=10) as ws:
            await ws.send(json.dumps({"type": "register", "device_id": f"android-{serial}",
                                      "metadata": {"serial": serial, "client": "device_bridge"},
                                      "capabilities": ["device.observe", "device.snapshot_image", "device.action"]}))
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            if hello.get("type") != "hello" or not hello.get("session_id"):
                raise RuntimeError("服务端未确认设备会话")
            result = asyncio.create_task(submit(hello["session_id"]))
            tasks = (result, asyncio.create_task(relay(ws, phone, serial, transport_id)),
                     asyncio.create_task(monitor(serial, transport_id, ws, phone)))
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                # 服务端正常关闭设备会话后，HTTP 仍可能返回完整结果或部分轨迹。
                for task in done - {result}:
                    task.result()
                return await result
            finally:
                phone.stopped.set()
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
