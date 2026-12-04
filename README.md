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
api_key = YOUR_MODEL_API_KEY
employee_no =
supports_tool_calling = true
supports_vision = true
extra_body = {}
```

模型凭据在服务端 INI 的模型段填写。`api_key` 填实际密钥，公司模型需要工号时在 `employee_no` 填实际工号，对应请求头 `x-cm-employee-no`。MCP 调用由服务端读取这些字段。若启用了 `[auth] token`，客户端通过 `ATEST_BRIDGE_TOKEN` 提供探索服务的访问凭据。直接运行和 PM2 都使用 INI 中的端口。

```powershell
uv venv
uv pip install -e .
uv run --no-sync atestservice
```

排查控件选择时，可在 `config.ini` 的 `[server]` 段加 `exploration_debug = true` 并重启服务。日志会按快照记录候选名单、所选控件及点击的归一化坐标；排查结束后可关闭。

## 构建和分发 Skill

Git 仓库保存 Skill 和桥接源码。服务端、客户端源码和打包共用仓库根目录的 `.venv`，依赖由 `pyproject.toml` 声明。在有 uv 和可用依赖源的 Windows x64 构建机上，从仓库根目录执行以下命令。已有 `.venv` 时跳过 `uv venv`。把示例 HTTPS 地址换成公司环境可访问的服务根地址。

```powershell
uv venv
uv pip install -e . --group dev --group bridge-build
uv run --no-sync python tools/device-bridge/build_release.py --server 'https://example.com/casetool'
```

如果根目录环境已经装好服务端，只需用 `uv pip install --group bridge-build` 补齐打包依赖。

`--server` 将地址写入 EXE 同目录的 `server.txt`。Nginx 对外使用 `/casetool` 时保留该前缀，桥接工具会拼接接口路径。鉴权 token 由用户环境单独提供。

本地调试桥接时，用同一个环境运行 `uv run --no-sync python tools/device-bridge/explore.py explore --steps-file case.json`。这些命令直接使用已安装的环境，无需生成锁文件。构建中间文件和发布目录由 Git 忽略。

### 发给使用者

直接发送构建生成的整个 **`dist/mobile-case-script/`**。目录内有 `SKILL.md`、`references/` 和 `bin/atest-bridge/`，请保留完整的 `bin/atest-bridge/`，包括 `_internal/`。如果传输渠道只接受单文件，可以自行将这一目录压缩后发送。

使用者把完整的 `mobile-case-script` 目录放到项目的 `.agents/skills/`（Codex）或 `.claude/skills/`（Claude Code）。真机探索时接上已授权 USB 调试的手机，并确认本机能访问探索服务。用户端无需安装 Python、uv 或桥接依赖。[Windows 设备连接](skills/mobile-case-script/references/device.md)

在 Codex 可用 `$mobile-case-script` 调用，在 Claude Code 可用 `/mobile-case-script` 调用。纯写脚本也可以直接使用源码目录 `skills/mobile-case-script/` 中的说明和规范。

## 直接调用探索接口

其他 agent 可以通过 Streamable HTTP 接入 `/mcp/`，拿到桥接返回的 `session_id` 后调用 `explore_case`：

```json
{
  "session_id": "设备桥接返回的会话 ID",
  "app_notes": "在设置首页的「更多连接」里可以找到蓝牙入口。",
  "steps": [
    {"description": "进入蓝牙设置页，开启蓝牙，验证已经开启，再关闭蓝牙。", "repeat": 3}
  ]
}
```

`app_notes` 是可选的应用说明，可以填写按钮位置、界面别名、入口路径或偶发弹窗。服务端在每个目标块里把它作为识别页面的参考。通过 `--steps-file` 提交时同样把它与 `steps` 写在同一级。

每个目标块在手机上探索一轮。`repeat` 由 agent 写入生成的脚本。返回的 `trace` 按顺序包含 `action` 和 `verify`，坐标单位是屏幕各轴的 0～1000。设备断开后，结果包含已记录的轨迹和阻塞原因。截图和控件树只在探索期间使用，由 Skill 根据返回的轨迹生成脚本。

目标块开始时，以及设备动作和等待结束后，桥接会自动采集页面快照。支持视觉的模型需要看图时，才从桥接读取同一份快照中的缓存截图。部署新版探索服务时，请重新打包并替换客户端的桥接 EXE。

动作结果、完成次数和 Activity 等字段见 [探索结果字段](skills/mobile-case-script/references/generate.md#探索结果字段)。

## 测试

```powershell
uv pip install -e . --group dev
uv run --no-sync python -m unittest discover -s tests
```

`docs/` 保留旧流程的设计记录。当前使用方式以本 README 和 Skill 文档为准。
