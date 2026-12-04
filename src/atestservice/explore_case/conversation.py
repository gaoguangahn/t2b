"""每个目标块维护一段追加式对话；只在完整交互结束后压缩旧消息。"""
import json
import logging
import time

from atestservice.llm import LLMCallOptions
from atestservice.llm.diagnostics import response_summary
from .tools import TOOLS, ShowScreenshot

logger = logging.getLogger(__name__)
SYSTEM = """你在真机上为编写可回放脚本收集证据。每轮只调用一个工具，按当前目标的原意、顺序、次数推进一轮。
应用说明可用来识别按钮、入口和偶发界面；以当前快照确认线索是否符合现场。说明不增加用例步骤或验证，也不能代替现场证据。
每次设备观察会采集 Activity、控件和可用截图。优先按最新候选编号选择目标；难以区分或没有候选时，如果有 ShowScreenshot 工具，用它查看同一轮已采集的截图。
结合候选的文字、位置和状态选择目标。child_labels 是容器内的文字，只用于理解容器的用途。看图后仍优先选择语义和位置均吻合的候选；确无对应项才给截图坐标，横纵各自按图宽、高归一化到 0～1000。
设备动作和 Wait 结束后会自动返回新观察，旧控件编号和旧截图失效。页面仍在加载或同轮证据明显不一致时，用短暂 Wait 等待并取得新观察，在 reason 中说明等待的是业务流程还是为了复查现场。
启动用 StartApp；退出、返回桌面、返回上页或打开系统面板用对应 SystemAction。方向指手指移动方向。
未指定的可选参数使用工具默认值，尤其不要自行填入时间。明确次数的连续滑动合并 times；未指定每次之间的间隔时省略 interval。寻找内容时先滑一次，依现场调整。
时间按秒填写（300 毫秒是 0.3 秒）。用例明确指定间隔时，按原要求换算，不自行缩短或延长。
普通动作的 reason 用一句话说明本次目的。遇到遮挡、重试或恢复路径时，补充刚看到的现象，以及为什么要这样处理。
处理遮挡时，写明现场能识别该界面的特征（如标题或提示文案）和实际关闭方式（如点按钮、按系统返回、按截图点叉号）。
例如“出现‘一键登录’，按系统返回退出”，或“全屏广告右上有叉号，控件列表没有对应项，按截图点击”。若此时看不清底层页面，等遮挡消失后再根据实际落点说明。
只有现场能确认走错时才说明具体偏差，例如“当前帖子的标题与目标不符，返回列表重选”。脚本保留哪些动作留给生成阶段判断。
工具成功只表明命令已执行。点击后根据自动返回的新观察判断是否达到目的；未达到时，结合当前页面决定是等待、看图、返回，还是重新选择目标。多个候选看起来相似时，避免只按列表顺序挨个点。
只在用户明确要求写入脚本的验证位置调用 Verify，同一处验证记录一次。用 expected 写用户要求的预期，info 写现场事实，可附当前候选编号。
动作是否生效由最新观察判断。比如用户要求“打开蓝牙，验证已开启，再关闭”，只在打开后调用 Verify，关闭后看最新状态再结束。
验证证据不足也如实记录。达到整个目标并记录所需验证后调用 CompleteStep，在 reason 中简述完成依据。若刚处理了遮挡或偏离，写明处理后实际看到的页面或状态。无法继续用 Blocked。"""
SUMMARY = "请依据记录用一句中文概括本目标至今实际做了什么，保留影响后续动作的最近失败、已完成次数或验证位置。若刚处理过遮挡或偏离，保留处理后的观察；落点仍不清楚时如实说明。"


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class Conversation:
    def __init__(self, model, description, previous, scene, *, app_notes: str | None = None):
        self.model = model
        self.tools = {name: tool for name, tool in TOOLS.items()
                      if tool is not ShowScreenshot or model.config.capabilities.supports_vision}
        context = {"应用说明": app_notes} if app_notes else {}
        context.update({"已完成目标": previous, "本轮目标": description})
        self.prefix = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": encode(context)}]
        self.messages = [*self.prefix, {"role": "user", "content": encode(scene)}]
        self.turns = 0

    async def decide(self):
        """只重试尚未下发设备操作的错误响应。"""
        for attempt in range(2):
            started = time.monotonic()
            reply = await self.model.invoke_tool_message(self.messages, list(self.tools.values()),
                                                         options=LLMCallOptions(max_completion_tokens=8192))
            usage = reply.usage_metadata or {}
            logger.debug("探索模型用时 %.2fs，输入 %s token，缓存命中 %s token", time.monotonic() - started,
                         usage.get("input_tokens"), usage.get("input_token_details", {}).get("cache_read"))
            calls = reply.tool_calls
            try:
                if (len(calls) != 1 or reply.invalid_tool_calls or not calls[0].get("id")
                        or reply.response_metadata.get("finish_reason") == "length"):
                    raise ValueError("请返回一个完整的工具调用")
                call = calls[0]
                schema = self.tools.get(call["name"])
                if schema is None:
                    raise ValueError("请使用已提供的工具")
                tool = schema.model_validate(call["args"])
            except ValueError as exc:
                logger.warning("探索决策响应无效，第 %s 次请求：%s", attempt + 1, response_summary(reply))
                if attempt:
                    raise
                self.messages.append({"role": "user", "content": f"上轮未执行。请重新决定：{exc}"})
                continue
            self.messages.append(reply)
            return tool, call["id"]

    def append(self, call_id, result, image=None):
        self.messages.append({"role": "tool", "tool_call_id": call_id, "content": encode(result)})
        if image is not None:
            self.messages.append({"role": "user", "content": [
                {"type": "text", "text": "当前观察的补充截图，与前面的候选一起使用。"}, image]})
        self.turns += 1

    async def compact(self, scene, feedback):
        try:
            summary = await self.model.invoke_text([*self.messages, {"role": "user", "content": SUMMARY}])
        except Exception as exc:
            logger.warning("探索摘要生成失败，继续使用原对话：%s", exc)
            summary = ""
        if summary.strip():
            self.messages = [*self.prefix, {"role": "user", "content": encode({
                "已确认进展": summary, "上次操作": feedback, "当前观察": scene})}]
        self.turns = 0
