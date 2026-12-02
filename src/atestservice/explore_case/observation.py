"""读取页面快照，按目标筛选可回放的控件，按需读取同一份截图。"""
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass

from atestservice.contracts.action import ClickPoint
from atestservice.contracts.observation import ScreenSize
from atestservice.device.client import DeviceClient
from atestservice.ui.elements import normalize_elements

FIELDS = {"resource_id": "resourceId", "description": "description", "text": "text"}
STATE = ("checked", "checkable", "selected", "enabled", "clickable")
MAX_CANDIDATES = 40
MAX_CHILD_LABELS = 4
logger = logging.getLogger(__name__)


@dataclass
class Candidate:
    element: dict
    selector: dict[str, str]
    child_labels: tuple[str, ...] = ()

    def center(self):
        left, top, right, bottom = self.element["bounds"]
        return ClickPoint(x=round((left + right) / 2), y=round((top + bottom) / 2))


def _interactive(item):
    return bool(item["clickable"] or item["checkable"])


def _labels(item):
    for key in ("text", "description"):
        if (value := item[key]) and (label := value.strip()):
            yield label


def _child_labels(elements):
    """只用页面树补充父控件语义，不把子标签当成父控件的定位值。"""
    by_id = {item["id"]: item for item in elements}
    labels = defaultdict(dict)
    for item in elements:
        if _interactive(item) or not item["bounds"]:
            continue
        parent = by_id.get(item["parent_id"])
        while parent is not None:
            if _interactive(parent):
                for label in _labels(item):
                    labels[parent["id"]][label] = None
                break
            parent = by_id.get(parent["parent_id"])
    return labels


def candidates(elements, revision, target, *, snapshot_id=None):
    # 先在全页计数，再筛可见候选。不可点击的同名文本也会影响回放时的唯一性。
    counts = Counter((key, item[key]) for item in elements for key in FIELDS if item[key])
    labels = _child_labels(elements)
    target = target.strip().casefold()

    def matches(label):
        label = label.casefold()
        return label == target or (len(label) >= 2 and label in target)

    eligible = {}
    relevant = {}
    for item in sorted(elements, key=_interactive, reverse=True):
        bounds = item["bounds"]
        if not bounds or min(bounds) < 0 or max(bounds) > 1000:
            continue
        for key, name in FIELDS.items():
            value = item[key]
            if value and value.strip() and counts[key, value] == 1:
                item_id = item["id"]
                own_labels = tuple(_labels(item))
                child_labels = sorted((label for label in labels.get(item_id, ()) if label not in own_labels),
                                      key=matches, reverse=True)[:MAX_CHILD_LABELS]
                candidate_id = f"{revision}.{item_id}"
                candidate = Candidate(item, {name: value}, tuple(child_labels))
                eligible[candidate_id] = candidate
                if any(matches(label) for label in (*own_labels, *child_labels)):
                    relevant[candidate_id] = candidate
                break
    # 目标命中最多优先占一半名额，其余按原顺序补齐，为导航和遮挡处理留出空间。
    promoted = dict(list(relevant.items())[:MAX_CANDIDATES // 2])
    result = dict(list((promoted | eligible).items())[:MAX_CANDIDATES])
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("快照控件候选 snapshot=%s revision=%s total=%s eligible=%s matched=%s visible=%s",
                     snapshot_id, revision, len(elements), len(eligible), len(relevant),
                     [{"id": key, "selector": c.selector, "labels": list(_labels(c.element)),
                       "child_labels": c.child_labels, "bounds": c.element["bounds"], "promoted": key in promoted}
                      for key, c in result.items()])
    return result


class Observation:
    def __init__(self, device: DeviceClient, *, capture_image: bool):
        self.device = device
        self.capture_image = capture_image
        self.revision = 0
        self.has_image = False
        self.elements: list[dict] = []
        self.controls: dict[str, Candidate] = {}
        self.activity = None
        self.snapshot_id: str
        self.size: ScreenSize

    async def refresh(self, target: str):
        snapshot = await self.device.observe(capture_image=self.capture_image)
        if snapshot.get("success") is False:
            raise RuntimeError(snapshot.get("message") or "采集页面快照失败")
        self.snapshot_id = snapshot["snapshot_id"]
        self.size = ScreenSize(width=snapshot["width"], height=snapshot["height"])
        self.elements = normalize_elements(snapshot["elements"], self.size)
        self.revision += 1
        self.has_image = False
        self.activity = snapshot.get("activity_name")
        self.controls = candidates(self.elements, self.revision, target, snapshot_id=self.snapshot_id)
        scene = {"revision": self.revision, "package": snapshot.get("package_name"), "activity": self.activity}
        visible = []
        for key, candidate in self.controls.items():
            item = candidate.element
            fields = {k: item[k] for k in (*FIELDS, "class_name", "bounds", *STATE)
                      if item[k] is not None and item[k] != ""}
            if candidate.child_labels:
                fields["child_labels"] = candidate.child_labels
            visible.append({"id": key, **fields})
        return {**scene, "controls": visible}

    def get(self, key):
        if key not in self.controls:
            raise ValueError("控件编号不属于当前页的候选，请按最新观察重新选择。")
        return self.controls[key]

    def checked_for(self, candidate: Candidate):
        # 复查开关用新快照的完整控件；排序后它可能已经退出前 40 个候选。
        name, value = next(iter(candidate.selector.items()))
        field = next(key for key, key_name in FIELDS.items() if key_name == name)
        matches = [item for item in self.elements if item[field] == value]
        return matches[0]["checked"] if len(matches) == 1 else None

    async def show_screenshot(self):
        shot = await self.device.snapshot_image(self.snapshot_id)
        data = shot.get("image")
        if not data:
            raise RuntimeError(shot.get("message") or "桥接未返回截图")
        self.has_image = True
        return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}
