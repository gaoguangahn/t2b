"""操作已选定的一台 Android 手机，按桥接协议返回像素、控件和执行回执。"""
import base64
import io
import re
import threading
from uuid import uuid4
import xml.etree.ElementTree as ET

import uiautomator2 as u2
from uiautomator2.exceptions import AdbShellError


def elements(xml):
    root = ET.fromstring(xml)
    pending = [(node, [n]) for n, node in reversed(list(enumerate(root.findall("node"))))]
    items = []
    while pending:
        node, path = pending.pop()
        pending.extend((child, [*path, n]) for n, child in reversed(list(enumerate(node.findall("node")))))
        attrs = node.attrib
        item = {key: attrs.get(field, "") for key, field in
                (("text", "text"), ("desc", "content-desc"), ("resourceId", "resource-id"))}
        if not any(value.strip() for value in item.values()):
            continue
        item.update(bounds=attrs.get("bounds"), className=attrs.get("class"), node_path=path)
        for key in ("clickable", "checkable", "checked", "selected", "enabled"):
            item[key] = {"true": True, "false": False}.get(attrs.get(key))
        items.append(item)
    return items


class AndroidDevice:
    def __init__(self, transport):
        self.device = u2.connect(transport)
        self.stopped = threading.Event()
        self._snapshot: tuple[str, bytes | None] | None = None

    def foreground_activity(self) -> tuple[str | None, str | None]:
        """从各显示屏的焦点窗口读取前台应用；无法确认时不使用历史任务。"""
        try:
            result = self.device.shell(["dumpsys", "window", "displays"], timeout=3)
        except AdbShellError:
            return None, None
        if result.exit_code != 0:
            return None, None

        # 跳过无焦点的屏；多个屏的焦点不一致时，不猜哪个应用在前台。
        windows = set(re.findall(r"^[ \t]*mCurrentFocus=Window\{[^}\r\n]*[ \t]([^\s}]+)\}[ \t]*\r?$",
                                 result.output, re.MULTILINE))
        if len(windows) != 1:
            return None, None
        match = re.fullmatch(r"([\w.]+)/([\w.$]+)", windows.pop())
        if not match:
            return None, None  # 通知栏等系统窗口可能没有 Activity 组件名。
        package, activity = match.groups()
        return package, package + activity if activity.startswith(".") else activity

    def observe(self, *, capture_image: bool):
        # 每轮在本地连续读取，图片只保留当前这一份，按需编码传输。
        self._snapshot = None
        d = self.device
        width, height = d.window_size()
        package, activity = self.foreground_activity()
        controls = elements(d.dump_hierarchy(compressed=True))
        image = None
        if capture_image:
            screenshot = d.screenshot().convert("RGB")
            screenshot.thumbnail((max(1, screenshot.width // 2), max(1, screenshot.height // 2)))
            output = io.BytesIO()
            screenshot.save(output, format="JPEG")
            image = output.getvalue()
        snapshot_id = uuid4().hex
        self._snapshot = snapshot_id, image
        return {"snapshot_id": snapshot_id, "width": width, "height": height,
                "package_name": package, "activity_name": activity, "elements": controls}

    def snapshot_image(self, snapshot_id: str):
        current = self._snapshot
        if current is None or snapshot_id != current[0]:
            raise ValueError("该截图快照已失效")
        if current[1] is None:
            raise ValueError("该快照未采集截图")
        return {"image": base64.b64encode(current[1]).decode("ascii")}

    def dispatch(self, command, params):
        if self.stopped.is_set():
            raise RuntimeError("设备连接已经结束")
        d = self.device
        if command == "device.observe":
            return self.observe(capture_image=params["capture_image"])
        if command == "device.snapshot_image":
            return self.snapshot_image(params["snapshot_id"])
        if command != "device.action":
            raise ValueError("不支持的设备命令")
        action = params["action"]
        args = params.get("arguments", {})
        self._snapshot = None
        if action in ("click", "double_click", "long_click"):
            target = args["target"]
            kwargs = {"duration": args["duration"]} if action != "click" else {}
            getattr(d, action)(int(target["x"]), int(target["y"]), **kwargs)
        elif action == "input_text":
            d(focused=True).set_text(args["text"], timeout=3)
        elif action == "drag":
            d.drag(*args["start"], *args["end"], duration=args["duration"])
        elif action == "swipe":
            return self.swipe(args)
        elif action == "start_app":
            self.start_app(args["app_name"])
        elif action == "stop_app":
            pkg, _ = self.foreground_activity()
            if not pkg:
                raise ValueError("当前没有可停止的前台应用")
            home = d.shell(["cmd", "package", "resolve-activity", "--brief", "-a",
                            "android.intent.action.MAIN", "-c", "android.intent.category.HOME"]).output
            if any(line.startswith(pkg + "/") for line in home.splitlines()):
                raise ValueError("当前没有可停止的前台应用")
            d.app_stop(pkg)
        elif action in ("back", "home", "open_multitask"):
            d.press("recent" if action == "open_multitask" else action)
        elif action == "open_control":
            d.open_quick_settings()
        elif action == "open_notification":
            d.open_notification()
        else:
            raise ValueError(f"不支持的设备动作 {action}")
        return {"success": True}

    def start_app(self, name):
        # 保留框架的应用名称语义，图标查找与桌面翻页属于这一个启动动作。
        self.device.press("home")
        if self.stopped.wait(0.5):
            raise RuntimeError("设备已断开")
        self.device.press("home")
        for page in range(6):
            if self.stopped.wait(0.5):
                raise RuntimeError("设备已断开")
            for selector in ({"text": name}, {"description": name}):
                icon = self.device(**selector)
                if icon.exists(timeout=0.5):
                    icon.click()
                    return
            if page < 5:
                self.device.swipe(0.85, 0.5, 0.15, 0.5, steps=8)
        raise ValueError(f"桌面没有找到应用 {name}")

    def swipe(self, args):
        points = {"up": (.5, .65, .5, .3), "down": (.5, .4, .5, .8),
                  "left": (.85, .5, .15, .5), "right": (.15, .5, .85, .5)}
        coords = points[args["direction"]] if "direction" in args else (*args["start"], *args["end"])
        completed = 0
        for index in range(args.get("times", 1)):
            if self.stopped.wait(args.get("interval", 1) if index else 0):
                return {"success": False, "completed_count": completed, "message": "设备已断开"}
            try:
                self.device.swipe(*coords, steps=args.get("steps", 30))
            except Exception as exc:
                return {"success": False, "execution_status": "unknown",
                        "completed_count": completed, "message": str(exc)}
            completed += 1
        return {"success": True, "completed_count": completed}
