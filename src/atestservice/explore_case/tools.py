"""探索模型能做的决定。控件编号在执行前解析，输出轨迹只含实际定位和参数。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from atestservice.contracts.action import ClickPoint, ResolvedAction
from .models import Action, Text, Verification
from .observation import STATE, Observation


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Text


class Tap(Decision):
    """使用当前控件编号点击；按截图点击时改填 0～1000 的 point。二选一。"""
    gesture: Literal["click", "double_click", "long_click"]
    element: str | None = None
    point: ClickPoint | None = None


class Swipe(Decision):
    """按手指方向或起止点滑动；明确连续次数用 times 一次下发。"""
    direction: Literal["up", "down", "left", "right"] | None = None
    start: ClickPoint | None = None
    end: ClickPoint | None = None
    times: int = Field(ge=1, le=10)
    interval: float | None = Field(
        default=None, ge=0,
        description="连续滑动之间的间隔，单位为秒。仅在用例明确指定间隔时填写；否则省略或传 null，执行时默认 1 秒。",
    )


class Drag(Decision):
    """以 0～1000 起止点拖动。"""
    start: ClickPoint
    end: ClickPoint
    duration: float = Field(gt=0)


class InputText(Decision):
    """向已聚焦的输入框输入原文。"""
    text: str = Field(min_length=1)


class StartApp(Decision):
    """按应用名启动应用。"""
    app_name: Text


class SystemAction(Decision):
    """执行插件的系统导航或退出方法。"""
    action: Literal["back", "home", "stop_app", "open_multitask", "open_control", "open_notification"]


class Wait(Decision):
    """等待指定秒数，结束后自动采集新快照。适用于用例要求等待或当前页面仍在加载。"""
    duration: float = Field(gt=0)


class ShowScreenshot(Decision):
    """查看最近一次自动观察已经采集的截图，候选控件编号保持不变。"""


class Verify(Decision):
    """在当前位置记录预期与可用于写断言的事实；有对应候选可附编号。"""
    expected: Text
    info: Text
    element: str | None = None


class CompleteStep(Decision):
    """最新现场表明本目标已经完成。"""


class Blocked(Decision):
    """说明无法继续取得所需现场的实际原因。"""


TOOLS = {tool.__name__: tool for tool in
         (Tap, Swipe, Drag, InputText, StartApp, SystemAction, Wait, ShowScreenshot, Verify, CompleteStep, Blocked)}
DEVICE_NAMES = {Swipe: "swipe", Drag: "drag", InputText: "input_text", StartApp: "start_app", Wait: "wait"}


def resolve_action(tool, page: Observation):
    if isinstance(tool, Tap):
        if (tool.element is None) == (tool.point is None):
            raise ValueError("点击必须选择控件编号或截图坐标之一")
        if tool.element is not None:
            control = page.get(tool.element)
            args, point = control.selector, control.center()
        else:
            if not page.has_image:
                raise ValueError("坐标点击需先取得当前页面截图")
            point = tool.point
            args = {"point": [point.x, point.y]}
        click_point = (point.x, point.y) if tool.element is not None else None
        return Action(tool=tool.gesture, args=args, reason=tool.reason, click_point=click_point), point
    args = tool.model_dump(exclude={"reason"}, exclude_none=True)
    name = args.pop("action") if isinstance(tool, SystemAction) else DEVICE_NAMES[type(tool)]
    action = ResolvedAction(action=name, args=args)
    return Action(tool=name, args=args, reason=tool.reason), action


def verification(tool: Verify, page: Observation):
    record = Verification(expected=tool.expected, info=tool.info, reason=tool.reason)
    if tool.element is not None:
        control = page.get(tool.element)
        record.selector = control.selector
        record.observed = {k: control.element[k] for k in ("text", "description", *STATE)
                           if control.element[k] is not None and control.element[k] != ""}
    return record
