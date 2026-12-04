"""每个目标只探索一轮；对外按发生顺序记录动作和验证，失败时交付已有轨迹。"""
import asyncio
import logging
from collections.abc import Awaitable, Callable

from atestservice.contracts.action import ClickPoint
from atestservice.contracts.execution import ExecutionResult
from atestservice.device.client import DeviceClient
from atestservice.device.executor import ActionExecutor
from atestservice.llm import LangChainStructuredLLM
from .conversation import Conversation
from .models import ExplorationResult, Step, StepResult
from .observation import Observation
from .tools import Blocked, CompleteStep, ShowScreenshot, Tap, Verify, resolve_action, verification

Progress = Callable[[str, str], Awaitable[None]]
ModelCall = Callable[[Awaitable], Awaitable]
logger = logging.getLogger(__name__)


async def await_model(call):
    return await call


async def explore(
    steps: list[Step], *, run_id: str, device: DeviceClient,
    model: LangChainStructuredLLM, progress: Progress, model_call: ModelCall = await_model,
    app_notes: str | None = None,
) -> ExplorationResult:
    results = []
    for step in steps:
        result = StepResult(**step.model_dump())
        previous = [item.description for item in results]
        results.append(result)
        page = Observation(device, capture_image=model.config.capabilities.supports_vision)
        try:
            await progress("step_started", step.description)
            await explore_step(result, previous, page, model, progress, model_call, app_notes=app_notes)
        except Exception as exc:
            result.reason = str(exc) or type(exc).__name__
        if result.status == "blocked":
            break
        await progress("step_completed", step.description)
    return ExplorationResult(run_id=run_id, status=results[-1].status, steps=results)


async def explore_step(
    result: StepResult, previous: list[str], page: Observation,
    model: LangChainStructuredLLM, progress: Progress, model_call: ModelCall, *, app_notes: str | None,
) -> None:
    scene = await page.refresh(result.description)
    chat = Conversation(model, result.description, previous, scene, app_notes=app_notes)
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
        if isinstance(tool, ShowScreenshot):
            if page.has_image:
                chat.append(call_id, {"提示": "当前快照的截图已在对话中，请结合本轮候选使用。"})
                continue
            image = await page.show_screenshot()
            chat.append(call_id, {"截图": "当前观察的缓存截图", "revision": page.revision}, image)
            await progress("screenshot", "已读取当前快照的截图")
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
            logger.debug("探索点击 snapshot=%s revision=%s gesture=%s candidate=%s args=%s point_1000=(%s, %s)",
                         page.snapshot_id, page.revision, action.tool, tool.element, action.args, command.x, command.y)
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
        scene = await page.refresh(result.description)
        action.activity_after = page.activity or None
        # 开关能提供实际的前后状态，即使命令回执成功也可辨认点击未生效。
        if before_control and before_control.element["checkable"]:
            checked = page.checked_for(before_control)
            if checked is not None:
                state = f"checked: {before_control.element['checked']} → {checked}"
                action.outcome = f"{action.outcome}；{state}" if action.outcome else state
        feedback = action.model_dump(exclude_none=True)
        chat.append(call_id, {"动作结果": feedback, "当前观察": scene})
        # 此时上一轮的图片已用于决策，刚获得的新页面会原样带入下一段。
        if chat.turns >= 10:
            await model_call(chat.compact(scene, feedback))
    result.reason = "目标块达到 80 轮探索上限"
