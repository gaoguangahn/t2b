"""读取服务端统一配置。"""
from configparser import ConfigParser
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("config.ini")


@dataclass(slots=True)
class ServerSettings:
    host: str = "127.0.0.1"
    port: int = 9091
    auth_token: str = field(default="", repr=False)
    exploration_debug: bool = False


def read_config(config_path: str | Path | None = None) -> ConfigParser:
    config = ConfigParser(interpolation=None)
    config.read(config_path or CONFIG_PATH, encoding="utf-8-sig")
    return config


def load_settings(config_path: str | Path | None = None) -> ServerSettings:
    config = read_config(config_path)
    return ServerSettings(
        host=config.get("server", "host", fallback="127.0.0.1"),
        port=config.getint("server", "port", fallback=9091),
        auth_token=config.get("auth", "token", fallback=""),
        exploration_debug=config.getboolean("server", "exploration_debug", fallback=False),
    )
