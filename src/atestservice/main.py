"""启动 MCP 探索和设备桥接服务。"""
import logging

import uvicorn

from atestservice.config import load_settings
from atestservice.explore_case.mcp_server import create_device_app


def main() -> None:
    settings = load_settings()
    if settings.exploration_debug:
        logging.getLogger("atestservice.explore_case").setLevel(logging.DEBUG)
    uvicorn.run(create_device_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
