# ATestService

使用 Skill 把 Android 用例描述转成可回放脚本。服务端通过设备桥接探索手机，并向 agent 返回有序的动作和验证证据。

## 运行服务

服务设置和模型都由本地 `src/atestservice/config.ini` 读取。这个文件由使用者保管并被 Git 忽略。例如

```ini
[server]
host = 127.0.0.1
port = 9091

[auth]
token =

[models]
default = exploration-model

[exploration-model]
base_url = https://example.com/v1
model = model-name
api_key_env = ATEST_MODEL_API_KEY
supports_tool_calling = true
supports_vision = true
extra_body = {}
```

凭据可以通过 `api_key` 直接填在本地配置，或使用 `api_key_env` 指向环境变量。公司模型可用 `employee_no` 或 `employee_no_env` 提供对应请求头。直接运行和 PM2 都使用 INI 中的端口。

```powershell
uv sync --locked
uv run atestservice
```

## 安装 Skill 并试用

使用 Codex 时，可在项目根目录将 Skill 安装到 `.agents/skills/`。

```powershell
$skillDir = '.agents/skills/mobile-case-script'
New-Item -ItemType Directory -Force -Path $skillDir | Out-Null
Copy-Item -LiteralPath 'skills/mobile-case-script/SKILL.md',
    'skills/mobile-case-script/references',
    'skills/mobile-case-script/scripts' -Destination $skillDir -Recurse -Force
```

服务启动后，连接已授权 USB 调试的手机，然后在 Codex 输入：

> `$mobile-case-script` 把“打开蓝牙，验证已开启，然后关闭蓝牙”实现成性能动态模型用例。

Skill 用自带的 `scripts/explore.ps1` 启动桥接并获取轨迹，无需在 Codex 注册 MCP。首次探索会在 Skill 内创建 `.device-bridge/venv`。更新时可以重复复制并保留这个目录。首次连接需要 ADB，以及 Python 3.11+ 或 uv。[Windows 设备连接](skills/mobile-case-script/references/device.md)

## 直接调用探索接口

其他 agent 可以通过 Streamable HTTP 接入 `/mcp/`，拿到桥接返回的 `session_id` 后调用 `explore_case`：

```json
{
  "session_id": "设备桥接返回的会话 ID",
  "steps": [
    {"description": "在蓝牙设置页开启蓝牙，验证已经开启，再关闭蓝牙。", "repeat": 3}
  ]
}
```

每个目标块在手机上探索一轮。`repeat` 由 agent 写入生成的脚本。返回的 `trace` 按顺序包含 `action` 和 `verify`，坐标单位是屏幕各轴的 0～1000。设备断开后，结果包含已记录的轨迹和阻塞原因。截图和控件树只在探索期间使用，由 Skill 根据返回的轨迹生成脚本。

动作结果、完成次数和 Activity 等字段见 [探索结果字段](skills/mobile-case-script/references/generate.md#探索结果字段)。

## 测试

```powershell
uv run python -m unittest discover -s tests
```

`docs/` 保留旧流程的设计记录。当前使用方式以本 README 和 Skill 文档为准。
