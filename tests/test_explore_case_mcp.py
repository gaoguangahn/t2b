"""从 MCP 和桥接 WebSocket 验证探索能力，模型与手机使用可控替身。"""
import asyncio
import base64
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from atestservice.config import ServerSettings
from atestservice.explore_case.mcp_server import create_device_app


HEADERS = {"Authorization": "Bearer test", "Accept": "application/json, text/event-stream"}


class ScriptedModel:
    def __init__(self, turns, *, supports_vision=True):
        self.config = SimpleNamespace(capabilities=SimpleNamespace(supports_vision=supports_vision))
        self.turns = iter(turns)
        self.summary_count = 0

    async def invoke_tool_message(self, messages, tools, *, options):
        tool_names = {tool.__name__ for tool in tools}
        assert "Observe" not in tool_names and "Picture" not in tool_names
        assert ("ShowScreenshot" in tool_names) == self.config.capabilities.supports_vision
        name, args = next(self.turns)
        if name == "Tap" and "point" in args:
            assert "image_url" in str(messages[-1])
            assert any('"id":"10.e0"' in str(message) for message in messages[:-1])
            assert self.summary_count == 0
        return AIMessage(content="", tool_calls=[
            {"name": name, "args": {"reason": name, **args}, "id": f"call_{len(messages)}"}])

    async def invoke_text(self, messages):
        self.summary_count += 1
        assert messages[-2]["role"] == "tool"
        return "已执行点击并重新观察。"


class ExploreCaseMcpTests(unittest.TestCase):
    def run_case(self, model, *, repeat=1, unknown=False, disconnect_on=None, checked_activity="Settings",
                 description="在蓝牙页打开、记录验证，然后关闭。", extra_elements=(), expected_swipe=None,
                 app_notes=None, next_steps=()):
        commands, events = [], []
        checked = False
        snapshot_number = 0
        cached_image = None
        with ThreadPoolExecutor(max_workers=1) as pool:
            app = create_device_app(ServerSettings(auth_token="test"),
                                    model_factory=lambda: model)
            with TestClient(app, base_url="http://127.0.0.1:9091") as client:
                with client.websocket_connect("/ws/device", headers=HEADERS) as plugin:
                    plugin.send_json({"type": "register", "device_id": "fake"})
                    self.assertEqual(plugin.receive_json()["type"], "hello")
                    arguments = {"steps": [{"description": description, "repeat": repeat}, *next_steps]}
                    if app_notes is not None:
                        arguments["app_notes"] = app_notes
                    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "explore_case", "arguments": arguments}}
                    running = pool.submit(client.post, "/mcp/", headers=HEADERS, json=request)
                    try:
                        while True:
                            message = plugin.receive_json()
                            if message["type"] == "run_event":
                                events.append(message["event"])
                                if events[-1]["type"] in {"run_finished", "run_failed"}:
                                    break
                                continue
                            params = message["params"]
                            action = params.get("action", message["command"])
                            commands.append(action)
                            if action == disconnect_on == "click":
                                plugin.close(code=1001, reason="Android device disconnected")
                                break
                            if action == "device.observe":
                                snapshot_number += 1
                                snapshot_id = f"snapshot_{snapshot_number}"
                                self.assertEqual(params["capture_image"], model.config.capabilities.supports_vision)
                                cached_image = (base64.b64encode(snapshot_id.encode()).decode()
                                                if params["capture_image"] else None)
                                data = {"width": 100, "height": 200,
                                        "activity_name": checked_activity if checked else "Settings",
                                        "snapshot_id": snapshot_id, "elements": [
                                    {"resourceId": "app:id/switch", "text": "蓝牙", "bounds": [50, 50, 100, 100],
                                     "clickable": True, "checkable": True, "checked": checked},
                                    {"text": "蓝牙", "bounds": [5, 5, 20, 20]},
                                    *extra_elements,
                                ]}
                            elif action == "device.snapshot_image":
                                self.assertEqual(params, {"snapshot_id": snapshot_id})
                                self.assertIsNotNone(cached_image)
                                data = {"image": cached_image}
                            elif action == "swipe" and expected_swipe is not None:
                                self.assertEqual({key: params["arguments"][key] for key in expected_swipe},
                                                 expected_swipe)
                                data = {"completed_count": expected_swipe["times"]}
                            else:
                                self.assertEqual(action, "click")
                                checked = not checked
                                data = {"execution_status": "unknown"} if unknown else {}
                            plugin.send_json({"type": "command_result", "command_id": message["command_id"],
                                              "success": True, "data": data})
                            if action == disconnect_on == "device.observe":
                                plugin.close(code=1001, reason="Android device disconnected")
                                break
                        response = running.result(timeout=10)
                        if not disconnect_on:
                            closed = plugin.receive()
                            self.assertEqual((closed["type"], closed["code"]), ("websocket.close", 1000))
                    finally:
                        running.cancel()
                self.assertEqual(response.status_code, 200)
                reply = response.json()["result"]
                self.assertFalse(reply.get("isError"), reply)
                result = reply["structuredContent"]
        return result, commands, events

    def test_ordered_trace_and_repeat(self):
        model = ScriptedModel([
            ("Tap", {"gesture": "click", "element": "1.e0"}),
            ("Verify", {"expected": "蓝牙已开启", "info": "读取开关状态", "element": "2.e0"}),
            ("Tap", {"gesture": "click", "element": "2.e0"}),
            ("CompleteStep", {"reason": "蓝牙开关已回到关闭状态"}),
        ])
        result, commands, events = self.run_case(model, repeat=3, checked_activity="BluetoothSettings")
        self.assertEqual(result["status"], "completed")
        step = result["steps"][0]
        self.assertEqual(step["repeat"], 3)
        self.assertEqual(step["reason"], "蓝牙开关已回到关闭状态")
        self.assertEqual(commands, ["device.observe", "click", "device.observe", "click", "device.observe"])
        self.assertEqual([item["type"] for item in step["trace"]], ["action", "verify", "action"])
        self.assertEqual(step["trace"][0]["args"], {"resourceId": "app:id/switch"})
        first, _, last = step["trace"]
        self.assertEqual(first["click_point"], [750, 375])
        self.assertEqual(last["click_point"], [750, 375])
        self.assertEqual((first["activity_before"], first["activity_after"]), ("Settings", "BluetoothSettings"))
        self.assertEqual((last["activity_before"], last["activity_after"]), ("BluetoothSettings", "Settings"))
        self.assertNotIn("activity_changed", first)
        self.assertTrue(step["trace"][1]["observed"]["checked"])
        self.assertEqual([e["type"] for e in events].count("run_finished"), 1)

    def test_swipe_uses_default_or_preserves_explicit_interval(self):
        swipe = {"direction": "up", "times": 3}
        for description, args, expected_interval in (
            ("连续上滑三次。", swipe, 1.0),
            ("连续上滑三次，每次间隔 15 秒。", {**swipe, "interval": 15.0}, 15.0),
        ):
            with self.subTest(description=description):
                model = ScriptedModel([("Swipe", args), ("CompleteStep", {"reason": "已上滑三次"})])
                result, commands, _ = self.run_case(model, description=description,
                                                    expected_swipe={**swipe, "interval": expected_interval})
                self.assertEqual(result["status"], "completed")
                self.assertEqual(commands, ["device.observe", "swipe", "device.observe"])
                self.assertEqual(result["steps"][0]["trace"][0]["args"], args)

    def test_target_label_surfaces_clickable_parent_without_using_duplicate_text(self):
        case = self

        class GalleryModel(ScriptedModel):
            async def invoke_tool_message(self, messages, tools, *, options):
                if messages[-1]["role"] == "user":
                    controls = json.loads(messages[-1]["content"])["controls"]
                    case.assertEqual(len(controls), 40)
                    case.assertEqual([item["id"] for item in controls[:2]], ["1.e47", "1.e50"])
                    case.assertEqual(controls[0]["child_labels"], ["所有照片"])
                    case.assertNotIn("text", controls[0])
                    case.assertTrue(any(item.get("description") == "返回" for item in controls))
                    case.assertFalse(any(item.get("text") == "所有照片" for item in controls))
                return await super().invoke_tool_message(messages, tools, options=options)

        model = GalleryModel([
            ("Tap", {"gesture": "click", "element": "1.e47"}),
            ("CompleteStep", {"reason": "已点击所有照片"}),
        ])
        bounds = [10, 20, 80, 40]
        extra_elements = [
            {"description": "返回", "clickable": True, "bounds": bounds},
            *[{"resourceId": f"app:id/row{n}", "clickable": True, "bounds": bounds} for n in range(44)],
            {"resourceId": "app:id/album", "clickable": True, "bounds": bounds, "node_path": [0, 0]},
            {"text": "所有照片", "bounds": bounds, "node_path": [0, 0, 0]},
            {"text": "所有照片", "bounds": bounds, "node_path": [0, 1]},
            {"text": "相机", "bounds": bounds, "node_path": [0, 2]},
        ]
        result, commands, _ = self.run_case(model, description="打开所有照片，再找相机。",
                                            extra_elements=extra_elements)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(commands, ["device.observe", "click", "device.observe"])
        self.assertEqual(result["steps"][0]["trace"][0]["args"], {"resourceId": "app:id/album"})

    def test_app_notes_reach_each_step_and_survive_compaction(self):
        app_notes = "消息入口在首页右上角，是一个铃铛图标。"
        goals = ["进入消息页。", "返回首页。"]
        contexts = []

        class ModelWithNotes(ScriptedModel):
            async def invoke_tool_message(self, messages, tools, *, options):
                contexts.append(json.loads(messages[1]["content"]))
                return await super().invoke_tool_message(messages, tools, options=options)

        model = ModelWithNotes([("Wait", {"duration": 0.001})] * 10 + [("CompleteStep", {})] * 2)
        result, _, _ = self.run_case(model, description=goals[0], app_notes=app_notes,
                                     next_steps=[{"description": goals[1]}])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(model.summary_count, 1)
        self.assertEqual([context["应用说明"] for context in contexts], [app_notes] * 12)
        self.assertEqual([context["本轮目标"] for context in contexts], [goals[0]] * 11 + [goals[1]])
        self.assertEqual([step["description"] for step in result["steps"]], goals)

    def test_screenshot_on_tenth_turn_is_used_before_compaction(self):
        model = ScriptedModel([
            *[("Wait", {"duration": 0.001})] * 9,
            ("ShowScreenshot", {}),
            ("Tap", {"gesture": "click", "point": {"x": 700, "y": 300}}),
            ("CompleteStep", {}),
        ])
        result, commands, _ = self.run_case(model)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(commands, ["device.observe"] * 10 + ["device.snapshot_image", "click", "device.observe"])
        action = result["steps"][0]["trace"][-1]
        self.assertEqual(action["args"], {"point": [700, 300]})
        self.assertIsNone(action.get("click_point"))
        self.assertEqual(model.summary_count, 1)

    def test_show_screenshot_only_once_per_snapshot(self):
        model = ScriptedModel([
            ("ShowScreenshot", {}),
            ("ShowScreenshot", {}),
            ("Tap", {"gesture": "click", "element": "1.e0"}),
            ("ShowScreenshot", {}),
            ("CompleteStep", {}),
        ])
        result, commands, _ = self.run_case(model)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(commands, ["device.observe", "device.snapshot_image", "click",
                                    "device.observe", "device.snapshot_image"])
        self.assertEqual(len(result["steps"][0]["trace"]), 1)

    def test_text_only_model_does_not_request_image_capture(self):
        model = ScriptedModel([("CompleteStep", {})], supports_vision=False)
        result, commands, _ = self.run_case(model)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(commands, ["device.observe"])

    def test_unknown_action_returns_partial_trace(self):
        model = ScriptedModel([("Tap", {"gesture": "click", "element": "1.e0"})])
        result, commands, events = self.run_case(model, unknown=True)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["steps"][0]["trace"][0]["execution_status"], "unknown")
        self.assertEqual(result["steps"][0]["trace"][0]["activity_before"], "Settings")
        self.assertIsNone(result["steps"][0]["trace"][0]["activity_after"])
        self.assertEqual(commands.count("click"), 1)
        self.assertEqual(events[-1]["type"], "run_failed")

    def test_disconnect_after_click_was_sent(self):
        model = ScriptedModel([("Tap", {"gesture": "click", "element": "1.e0"})])
        result, commands, _ = self.run_case(model, disconnect_on="click")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["steps"][0]["trace"][0]["execution_status"], "unknown")
        self.assertEqual(commands.count("click"), 1)

    def test_disconnect_while_waiting_for_model(self):
        class WaitingModel(ScriptedModel):
            async def invoke_tool_message(self, messages, tools, *, options):
                await asyncio.sleep(30)

        result, commands, _ = self.run_case(WaitingModel([]), disconnect_on="device.observe")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["steps"][0]["reason"], "Android 手机已断开")
        self.assertEqual(commands, ["device.observe"])
