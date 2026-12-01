"""从服务端 config.ini 读取探索模型。"""
import json
from pathlib import Path
from urllib.parse import urlsplit

from atestservice.config import CONFIG_PATH, read_config
from atestservice.llm.types import LLMCapabilities, LLMModelConfig


def get_llm_model_config(
    model_name: str | None = None, *, config_path: str | Path | None = None,
) -> LLMModelConfig:
    cfg = read_config(config_path)
    name = model_name or cfg.get("models", "default", fallback="").strip()
    if not name or name in {"models", "server", "auth"} or name not in cfg:
        raise ValueError(f"请在 {config_path or CONFIG_PATH} 的 [models] 配置有效的默认模型")
    section = cfg[name]
    model = section.get("model", "").strip()
    base_url = section.get("base_url", "").strip()
    url = urlsplit(base_url)
    if not model or url.scheme not in {"http", "https"} or not url.hostname:
        raise ValueError(f"模型 {name} 需要有效的 model 和 base_url")
    try:
        extra = json.loads(section.get("extra_body", "{}"))
    except json.JSONDecodeError:
        raise ValueError(f"模型 {name} 的 extra_body 必须是有效 JSON 对象") from None
    if not isinstance(extra, dict):
        raise ValueError(f"模型 {name} 的 extra_body 必须是 JSON 对象")
    employee_no = section.get("employee_no", "").strip()
    return LLMModelConfig(
        base_url=base_url,
        model=model,
        api_key=section.get("api_key", "").strip() or "EMPTY",
        default_headers={"x-cm-employee-no": employee_no} if employee_no else {},
        extra_body=extra,
        capabilities=LLMCapabilities(
            supports_vision=section.getboolean("supports_vision", fallback=False),
            supports_tool_calling=section.getboolean("supports_tool_calling", fallback=True),
        ),
    )
