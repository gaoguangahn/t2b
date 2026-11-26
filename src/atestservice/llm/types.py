"""LLM 层共享类型定义。

LLM 层只描述“有哪些模型、如何连接、模型具备什么能力”。
每个 node / agent loop 的 temperature、timeout、token 上限等调用参数，
由调用方通过 LLMCallOptions 自己决定。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias

ImageInputPolicy: TypeAlias = Literal["error", "drop"]


@dataclass(slots=True)
class LLMCapabilities:
    """模型能力标记，用于在发送请求前做能力校验。"""

    supports_vision: bool = False
    supports_tool_calling: bool = True


@dataclass(slots=True)
class LLMCallOptions:
    """单次 LLM 调用参数，由具体 node/agent loop 按任务自行决定。"""

    temperature: float | None = None
    top_p: float | None = None
    max_completion_tokens: int | None = None
    timeout: float | None = None


@dataclass(slots=True)
class LLMModelConfig:
    """单个模型服务配置。"""

    base_url: str
    model: str
    api_key: str = field(default="EMPTY", repr=False)
    default_headers: dict[str, str] = field(default_factory=dict, repr=False)
    extra_body: dict[str, Any] = field(default_factory=dict)
    capabilities: LLMCapabilities = field(default_factory=LLMCapabilities)
    image_input_policy: ImageInputPolicy = "error"
