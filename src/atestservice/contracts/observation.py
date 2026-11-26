"""设备屏幕尺寸契约。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ScreenSize(BaseModel):
    """设备屏幕的像素尺寸，用于采集入口和按需坐标转换。"""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
