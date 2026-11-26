"""采集当页控件、建立仅对当页有效的候选编号，按需补充截图。"""
import base64
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from atestservice.contracts.action import ClickPoint
from atestservice.contracts.observation import ScreenSize
from atestservice.device.client import DeviceClient
from atestservice.ui.elements import normalize_elements

FIELDS = {"resource_id": "resourceId", "description": "description", "text": "text"}
STATE = ("checked", "checkable", "selected", "enabled", "clickable")


@dataclass
class Candidate:
    element: dict
    selector: dict[str, str]

    def center(self):
        left, top, right, bottom = self.element["bounds"]
        return ClickPoint(x=round((left + right) / 2), y=round((top + bottom) / 2))


def candidates(elements, revision):
    # 先在全页计数，再筛可见候选。不可点击的同名文本也会影响回放时的唯一性。
    counts = Counter((key, item[key]) for item in elements for key in FIELDS if item[key])
    ranked = sorted(elements, key=lambda item: bool(item["clickable"] or item["checkable"]), reverse=True)
    result = {}
    for item in ranked:
        bounds = item["bounds"]
        if not bounds or min(bounds) < 0 or max(bounds) > 1000:
            continue
        for key, name in FIELDS.items():
            value = item[key]
            if value and value.strip() and counts[key, value] == 1:
                result[f"{revision}.{item['id']}"] = Candidate(item, {name: value})
                break
        if len(result) == 40:
            break
    return result


class Observation:
    def __init__(self, device: DeviceClient, directory: Path):
        self.device = device
        self.directory = directory
        self.revision = 0
        self.has_image = False
        self.controls: dict[str, Candidate] = {}
        self.activity = None
        self.size: ScreenSize

    async def refresh(self):
        status = await self.device.status()
        if status.get("success") is False:
            raise RuntimeError(status.get("message") or "读取设备状态失败")
        self.size = ScreenSize(width=status["width"], height=status["height"])
        page = await self.device.page_elements(light=True)
        if page.get("success") is False:
            raise RuntimeError(page.get("message") or "读取页面控件失败")
        raw = page.get("elements")
        elements = normalize_elements(raw if isinstance(raw, list) else [], self.size)
        self.revision += 1
        self.has_image = False
        self.activity = status.get("activity_name")
        self.controls = candidates(elements, self.revision)
        scene = {"package": status.get("package_name"), "activity": self.activity}
        evidence = {**scene, "size": self.size.model_dump(), "elements": elements}
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{self.revision}.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
        visible = []
        for key, candidate in self.controls.items():
            item = candidate.element
            fields = {k: item[k] for k in (*FIELDS, "class_name", "bounds", *STATE)
                      if item[k] is not None and item[k] != ""}
            visible.append({"id": key, **fields})
        return {**scene, "controls": visible}

    def get(self, key):
        if key not in self.controls:
            raise ValueError("控件编号不属于当前页的候选，请按最新观察重新选择。")
        return self.controls[key]

    async def picture(self):
        filename = f"{self.revision}.jpg"
        shot = await self.device.screenshot(filename, scale_factor=0.5)
        data = shot.get("image")
        if not data:
            raise RuntimeError(shot.get("message") or "插件未返回截图")
        (self.directory / filename).write_bytes(base64.b64decode(data))
        self.has_image = True
        return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}
