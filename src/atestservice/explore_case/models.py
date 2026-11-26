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
    execution_status: Literal["succeeded", "failed", "unknown"] = "unknown"
    outcome: str | None = None
    completed_count: int | None = None
    activity_changed: bool | None = None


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
