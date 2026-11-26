# exfw DynamicCase

- 用例继承 `exfw.models.dynamic.base_case.DynamicCase`。文件、类和方法名称简短，体现应用与核心场景。使用已注入的 `self.device` 和 `self.tracer`。
- 有意义的步骤使用 `self.step("简短中文描述")`，写在 Trace 之前。需要框架包名或常量时，从当前项目确认。
- `click`、`double_click`、`long_click` 接收 `text`、`description`、`resourceId` 或 `point`。将 MCP 点位和手势的 0～1000 坐标转换为 0～1 浮点比例。`input_text` 优先映射到已聚焦输入框的 `self.device.set_text(...)`。滑动方向使用框架 `Direction` 枚举，保留次数、间隔、顺序。
- 使用普通 `assert`。等待元素或 Activity 时可用 `self.page_waiter.wait_ui(...)` 或 `wait_activity(...)`。读取开关状态时可定位 `self.device.device(**selector)`，使用 `obj.exists` 和 `obj.info["checked"]`。出现间接证据时，先确认现场事实足以支持用户预期。
- `with self.tracer.collect(self.device.serial, name=..., description=...)` 包住对应动作。启动、退出应用或返回系统桌面、滑动对应 `AppLaunch`、`AppExit`、`AppSwipe`。点击类只有 `activity_changed=true` 才采集 `AppClick`。普通操作、条件弹窗和断言通常无需采集。
- 同一动作通常对应一个 Trace。相邻连续滑动可共用 Trace，保留每次方向、次数及间隔。验证、导航、条件、循环边界会结束滑动组。
- 每种 Trace 名称按方法内实际采集次数递增，例如 `AppSwipe1`、`AppSwipe2`。循环体内用共享计数器生成名称，避免每轮使用同名 Trace。框架会加 pytest 外层轮次前缀。
