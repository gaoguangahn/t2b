"""MCP 输入和输出。观察编号和模型消息只存在于探索内部。"""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Text
    repeat: int = Field(default=1, ge=1, description="写入脚本的总轮数，真机只探索一轮。")


class Action(BaseModel):
    type: Literal["action"] = "action"
    tool: str
    args: dict[str, Any]
    reason: str
    click_point: tuple[int, int] | None = Field(
        default=None, description="按控件点击时用于执行的归一化中心点 [x, y]，每轴范围为 0～1000。",
    )
    execution_status: Literal["succeeded", "failed", "unknown"] = Field(
        default="unknown", description="设备命令的执行回执。业务效果还需结合现场证据判断。",
    )
    outcome: str | None = Field(default=None, description="设备反馈或观察到的动作效果。")
    completed_count: int | None = Field(default=None, description="设备报告的实际完成次数，例如批量滑动次数。")
    activity_before: str | None = Field(default=None, description="动作下发前观察到的 Android Activity 名称。")
    activity_after: str | None = Field(default=None, description="动作下发后首次采集到的 Android Activity 名称。")


class Verification(BaseModel):
    type: Literal["verify"] = "verify"
    expected: str
    info: str
    reason: str
    selector: dict[str, str] | None = None
    observed: dict[str, str | bool] | None = None


class StepResult(Step):
    status: Literal["completed", "blocked"] = "blocked"
    reason: str | None = None
    trace: list[Action | Verification] = Field(default_factory=list)


class ExplorationResult(BaseModel):
    run_id: str
    status: Literal["completed", "blocked"]
    steps: list[StepResult]
