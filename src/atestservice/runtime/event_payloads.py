"""Progress payload builders; no persistence or transport dependencies."""
from typing import Any

def text_event(title: str, text: str | None = None) -> dict[str, Any]:
    """构建插件可直接展示的文本事件。"""
    return {
        "title": title,
        "blocks": [
            {
                "type": "text",
                "text": text or title,
            }
        ],
    }
