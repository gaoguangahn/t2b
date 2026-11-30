"""每个目标只探索一轮；对外按发生顺序记录动作和验证，失败时交付已有轨迹。"""
import asyncio
from collections.abc import Awaitable, Callable

from atestservice.contracts.action import ClickPoint
from atestservice.contracts.execution import ExecutionResult
from atestservice.device.client import DeviceClient
from atestservice.device.executor import ActionExecutor
from atestservice.llm import LangChainStructuredLLM
from .conversation import Conversation
from .models import ExplorationResult, Step, StepResult
from .observation import Observation
from .tools import Blocked, CompleteStep, Observe, Picture, Tap, Verify, resolve_action, verification

Progress = Callable[[str, str], Awaitable[None]]
ModelCall = Callable[[Awaitable], Awaitable]


async def await_model(call):
    return await call


async def explore(
    steps: list[Step], *, run_id: str, device: DeviceClient,
    model: LangChainStructuredLLM, progress: Progress, model_call: ModelCall = await_model,
) -> ExplorationResult:
    results = []
    for step in steps:
        result = StepResult(**step.model_dump())
        previous = [item.description for item in results]
        results.append(result)
        page = Observation(device)
        try:
            await progress("step_started", step.description)
            await explore_step(result, previous, page, model, progress, model_call)
        except Exception as exc:
            result.reason = str(exc) or type(exc).__name__
        if result.status == "blocked":
            break
        await progress("step_completed", step.description)
    return ExplorationResult(run_id=run_id, status=results[-1].status, steps=results)


async def explore_step(
    result: StepResult, previous: list[str], page: Observation,
    model: LangChainStructuredLLM, progress: Progress, model_call: ModelCall,
) -> None:
    scene = await page.refresh()
    chat = Conversation(model, result.description, previous, scene)
    executor = ActionExecutor(page.device)
    for _ in range(80):
        tool, call_id = await model_call(chat.decide())
        if isinstance(tool, CompleteStep):
            result.status = "completed"
            result.reason = tool.reason
            return
        if isinstance(tool, Blocked):
            result.reason = tool.reason
            return
        if isinstance(tool, Picture):
            if not model.config.capabilities.supports_vision:
                chat.append(call_id, {"提示": "此模型不支持图片，请使用控件或报告阻塞。"})
                continue
            image = await page.picture()
            chat.append(call_id, {"截图": "已获取，控件编号沿用上一条观察。"}, image)
            await progress("screenshot", "已获取当前页面截图")
            continue
        if isinstance(tool, Observe):
            scene = await page.refresh()
            chat.append(call_id, scene)
            continue
        # 只在下发前纠正失效编号或不合规的定位。动作已经下发后不在此处重试。
        try:
            if isinstance(tool, Verify):
                check = verification(tool, page)
            else:
                action, command = resolve_action(tool, page)
        except ValueError as exc:
            chat.append(call_id, {"未执行": str(exc)})
            continue
        if isinstance(tool, Verify):
            result.trace.append(check)
            chat.append(call_id, {"已记录验证依据": check.expected})
            await progress("verify", check.expected)
            continue

        action.activity_before = page.activity or None
        before_control = page.get(tool.element) if isinstance(tool, Tap) and tool.element else None
        executor.set_screen_size(page.size)
        result.trace.append(action)
        if isinstance(command, ClickPoint):
            raw = await executor.click_at(action.tool, command)
        else:
            raw = await executor.execute(command)
        execution = ExecutionResult.model_validate(raw)
        action.completed_count = execution.completed_count
        if execution.status in {"pending", "unknown"}:
            result.reason = execution.message or "设备执行结果未知，已停止以避免重复下发"
            action.outcome = result.reason
            return
        action.execution_status = execution.status
        if execution.message:
            action.outcome = execution.message
        await progress("action", f"{action.tool} · {action.reason}")
        # 给整次操作的界面动效留出时间，再读取 Activity 和控件。显式等待已在执行器完成。
        if action.tool != "wait":
            await asyncio.sleep(1)
        scene = await page.refresh()
        action.activity_after = page.activity or None
        # 开关能提供实际的前后状态，即使命令回执成功也可辨认点击未生效。
        if before_control and before_control.element["checkable"]:
            current = next((c for c in page.controls.values() if c.selector == before_control.selector), None)
            if current and current.element["checked"] is not None:
                state = f"checked: {before_control.element['checked']} → {current.element['checked']}"
                action.outcome = f"{action.outcome}；{state}" if action.outcome else state
        feedback = action.model_dump(exclude_none=True)
        chat.append(call_id, {"动作结果": feedback, "当前观察": scene})
        # 此时上一轮的图片已用于决策，刚获得的新页面会原样带入下一段。
        if chat.turns >= 10:
            await model_call(chat.compact(scene, feedback))
    result.reason = "目标块达到 80 轮探索上限"
