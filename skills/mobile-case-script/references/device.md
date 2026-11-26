# Windows 设备连接

在接手机的 Windows 电脑上准备 Android Platform Tools，以及 Python 3.11+ 或 uv。只有 uv 也能启动，准备命令会复用 uv 管理的 Python，找不到时安装 Python 3.12。Python 安装位置优先使用已有的 `UV_PYTHON_INSTALL_DIR`，否则放在 Skill 的 `.device-bridge/python/`。USB 调试首次授权在手机上确认。服务开启鉴权时，通过终端环境变量 `ATEST_BRIDGE_TOKEN` 提供现有 token。

将确认的用例写成 UTF-8 JSON，使用 [用例整理](prepare.md) 中的 `steps` 结构。服务启动后，从 Skill 目录运行以下命令。用例文件可传绝对路径。

```powershell
& .\scripts\explore.ps1 -StepsFile 'D:\path\confirmed-case.json'
```

默认使用 `http://127.0.0.1:9091`。远程部署时用 `-Server` 或 `ATEST_SERVICE_URL` 提供 HTTPS 服务根地址。脚本会处理探索接口和桥接连接，Codex 无需注册 MCP。正常输出是包含 `status` 和 `steps` 的探索结果 JSON。

桥接默认在 Skill 根目录的 `.device-bridge/venv` 创建专用环境，会话文件和日志也在 `.device-bridge/`。`-StateDir` 可显式指定其他目录，`-Python` 可指定解释器。卸载时先让桥接退出，再删除整个 Skill 文件夹。

只有一台在线手机时直接使用。有多台时用 `adb devices -l` 查看并选定手机，再传 `-Serial`。

每次探索结束时服务端关闭会话，桥接进程自动退出。桥接若在注册后两分钟内没有收到探索任务，也会自动退出。如果手机断开或请求超时，先确认最后一次动作的实际结果，再发起新的探索。

虚拟环境供下次探索复用。更新 Skill 时，在同一路径更新源码并保留 `.device-bridge/`。启动脚本只在依赖清单变化时更新依赖。删除整个 Skill 后重装，下次探索会重新准备环境。
