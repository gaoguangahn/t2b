"""基于 LangChain ChatOpenAI 的 LLM 客户端适配器。"""

from __future__ import annotations

from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, SecretStr

from atestservice.llm.models import get_llm_model_config
from atestservice.llm.schema import strict_tool
from atestservice.llm.types import LLMCallOptions, LLMModelConfig

class LangChainStructuredLLM:
    """提供探索模型的工具调用和文本摘要。"""

    def __init__(
        self,
        chat_model: ChatOpenAI,
        *,
        model_name: str,
        config: LLMModelConfig,
    ):
        self.chat_model: ChatOpenAI = chat_model
        self.model_name = model_name
        self.config = config


    async def invoke_tool_message(
        self,
        prompt: Any,
        tools: list[type[BaseModel]],
        *,
        options: LLMCallOptions | None = None,
    ) -> Any:
        """调用一次探索工具；保留原始消息以便上层检查工具数量和参数。"""

        if not self.config.capabilities.supports_tool_calling:
            raise ValueError(
                f"LLM model {self.model_name!r} does not support tool calling."
            )

        wire_tools = [strict_tool(tool) for tool in tools]
        model = self.chat_model.bind_tools(wire_tools, tool_choice="any", strict=True, **self._call_kwargs(options))
        return await model.ainvoke(self._normalize_prompt(prompt))

    async def invoke_text(self, messages: list[Any]) -> str:
        """普通文本调用，用于探索长对话的一句话摘要。"""
        reply = await self.chat_model.ainvoke(self._normalize_prompt(messages))
        return reply.text


    @staticmethod
    def _call_kwargs(options: LLMCallOptions | None = None) -> dict[str, Any]:
        """Bind parameters together with tools/schema; a prior Runnable bind is lost."""

        if options is None:
            return {}

        kwargs: dict[str, Any] = {}
        if options.temperature is not None:
            kwargs["temperature"] = options.temperature
        if options.top_p is not None:
            kwargs["top_p"] = options.top_p
        if options.max_completion_tokens is not None:
            kwargs["max_completion_tokens"] = options.max_completion_tokens
        if options.timeout is not None:
            kwargs["timeout"] = options.timeout

        return kwargs

    def _normalize_prompt(self, prompt: Any) -> Any:
        if isinstance(prompt, list):
            return self._normalize_messages(prompt)
        return str(prompt)

    def _normalize_messages(self, messages: list[Any]) -> list[Any]:
        """根据模型能力处理多模态消息。"""

        if self.config.capabilities.supports_vision:
            return messages
        if self.config.image_input_policy == "drop":
            return [_drop_image_content(message) for message in messages]
        if _contains_image_content(messages):
            raise ValueError(
                f"LLM model {self.model_name!r} / {self.config.model!r} "
                "does not support image input. Use a vision-capable model "
                "or set image_input_policy='drop'."
            )
        return messages


def create_llm(
    model_name: str | None = None,
    *,
    model_override: str | None = None,
    supports_vision: bool | None = None,
    image_input_policy: str | None = None,
) -> LangChainStructuredLLM:
    """按模型配置名称创建 OpenAI-compatible LLM 实例。"""

    import httpx

    config = get_llm_model_config(model_name)
    if model_override is not None:
        config.model = model_override
    if supports_vision is not None:
        config.capabilities.supports_vision = supports_vision
    if image_input_policy is not None:
        config.image_input_policy = image_input_policy  # type: ignore[assignment]

    # 显式关闭环境代理，保持和原本自部署模型调用行为一致。
    http_client = httpx.Client(proxy=None, trust_env=False)
    http_async_client = httpx.AsyncClient(proxy=None, trust_env=False)


    chat_model = ChatOpenAI(
        base_url=normalize_openai_base_url(config.base_url),
        api_key=SecretStr(config.api_key),
        model=config.model,
        default_headers=config.default_headers or None,
        extra_body=config.extra_body or None,
        http_client=http_client,
        http_async_client=http_async_client,
    )

    return LangChainStructuredLLM(
        chat_model,
        model_name=model_name or config.model,
        config=config,
    )


def normalize_openai_base_url(base_url: str) -> str:
    """把 /chat/completions 端点转换为 OpenAI client 需要的 base_url。"""

    value = base_url.rstrip("/")
    suffix = "/chat/completions"
    if value.endswith(suffix):
        return value[: -len(suffix)]
    return value


def _contains_image_content(value: Any) -> bool:
    """递归判断 messages 中是否包含 image_url 内容块。"""

    if isinstance(value, dict):
        if value.get("type") == "image_url":
            return True
        return any(_contains_image_content(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_image_content(item) for item in value)
    return False


def _drop_image_content(message: Any) -> Any:
    """从单条 message 中移除 image_url 内容块。"""

    if not isinstance(message, dict):
        return message

    content = message.get("content")
    if not isinstance(content, list):
        return message

    return {
        **message,
        "content": [
            item
            for item in content
            if not (isinstance(item, dict) and item.get("type") == "image_url")
        ],
    }
