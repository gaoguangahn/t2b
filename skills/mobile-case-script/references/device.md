# Windows 设备连接

在接手机的 Windows x64 电脑上使用完整的 Skill 发布包。发布包的 `bin/atest-bridge/` 包含桥接 EXE、运行时和 ADB。首次连接时在手机上确认 USB 调试授权。如果 Windows 无法识别设备，按设备厂商说明准备 USB 驱动。

将确认的用例写成 UTF-8 JSON，按 [用例整理](prepare.md) 填写 `steps` 和可选的 `app_notes`。服务启动后，从 Skill 目录直接运行 EXE，用例文件可传绝对路径。

```text
.\bin\atest-bridge\atest-bridge.exe explore --steps-file "D:\path\confirmed-case.json"
```

按上面的命令直接发起探索。服务端的 `[auth] token` 留空时，客户端无需设置 `ATEST_BRIDGE_TOKEN`，该变量缺失也可以执行命令。若服务返回 HTTP 401，再核对实际访问的服务地址及其鉴权配置。只有目标服务启用鉴权时，才需要在运行 EXE 的环境里提供匹配的 token。模型凭据由服务端读取。

服务地址依次取自 `--server`、环境变量 `ATEST_SERVICE_URL`、EXE 同目录的 `server.txt`，最后默认使用 `http://127.0.0.1:9091`。远程地址用 HTTPS，保留对外的路径前缀，例如 `https://example.com/casetool`。程序会处理 MCP 初始化和手机桥接。标准输出是包含 `status` 和 `steps` 的 UTF-8 JSON。长结果可传 `--output "D:\path\exploration.json"`，再读取文件。

若找不到 EXE，请使用带桥接工具的 Windows 发布包。更新时替换整个 `bin/atest-bridge/` 目录，并保留需要的 `server.txt` 配置。

只有一台在线手机时直接使用。有多台时，程序会提示可用序列号，选定后传 `--serial`。

每次调用结束时，程序关闭本次桥接连接。同一台手机同时只接受一条探索任务。如果手机断开或请求超时，先确认最后一次动作的实际结果，再发起新的探索。
