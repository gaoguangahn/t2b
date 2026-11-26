"""服务端执行器使用的动作参数。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ClickPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=1000)


class ActionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    direction: Literal["up", "down", "left", "right"] | None = None
    times: int | None = Field(default=None, ge=1, le=10)
    interval: float | None = Field(default=None, ge=0)
    start: ClickPoint | None = None
    end: ClickPoint | None = None
    duration: float | None = Field(default=None, gt=0)
    app_name: str | None = None


ActionType = Literal[
        "input_text",
        "swipe",
        "drag",
        "back",
        "home",
        "open_multitask",
        "open_control",
        "open_notification",
        "start_app",
        "stop_app",
        "wait",
    ]


class ResolvedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: ActionType
    args: ActionArgs = Field(default_factory=ActionArgs)

    @model_validator(mode="after")
    def validate_action(self) -> "ResolvedAction":
        args = self.args

        if self.action == "input_text" and not args.text:
            raise ValueError("input_text requires args.text")
        if self.action == "swipe":
            has_direction = args.direction is not None
            has_points = args.start is not None or args.end is not None
            if has_direction == has_points:
                raise ValueError("swipe requires either direction or start/end")
            if has_points and (args.start is None or args.end is None):
                raise ValueError(
                    "coordinate swipe requires both args.start and args.end"
                )
        if self.action == "drag" and (args.start is None or args.end is None):
            raise ValueError("drag requires args.start and args.end")
        if self.action == "start_app" and not args.app_name:
            raise ValueError("start_app requires args.app_name")
        if self.action == "wait" and args.duration is None:
            raise ValueError("wait requires args.duration")

        return self
