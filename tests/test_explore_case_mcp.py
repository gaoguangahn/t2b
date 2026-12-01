"""从 MCP 和桥接 WebSocket 验证探索能力，模型与手机使用可控替身。"""
import asyncio
import base64
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from atestservice.config import ServerSettings
from atestservice.explore_case.mcp_server import create_device_app


HEADERS = {"Authorization": "Bearer test", "Accept": "application/json, text/event-stream"}


class ScriptedModel:
    def __init__(self, turns):
        self.config = SimpleNamespace(capabilities=SimpleNamespace(supports_vision=True))
        self.turns = iter(turns)
        self.summary_count = 0

    async def invoke_tool_message(self, messages, tools, *, options):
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
    def run_case(self, model, *, repeat=1, unknown=False, disconnect_on=None, checked_activity="Settings"):
        commands, events = [], []
        checked = False
        with ThreadPoolExecutor(max_workers=1) as pool:
            app = create_device_app(ServerSettings(auth_token="test"),
                                    model_factory=lambda: model)
            with TestClient(app, base_url="http://127.0.0.1:9091") as client:
                with client.websocket_connect("/ws/device", headers=HEADERS) as plugin:
                    plugin.send_json({"type": "register", "device_id": "fake"})
                    self.assertEqual(plugin.receive_json()["type"], "hello")
                    arguments = {"steps": [{"description": "在蓝牙页打开、记录验证，然后关闭。", "repeat": repeat}]}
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
                            if action == "device.status":
                                data = {"width": 100, "height": 200,
                                        "activity_name": checked_activity if checked else "Settings"}
                            elif action == "page_elements":
                                data = {"elements": [
                                    {"resourceId": "app:id/switch", "text": "蓝牙", "bounds": [50, 50, 100, 100],
                                     "clickable": True, "checkable": True, "checked": checked},
                                    {"text": "蓝牙", "bounds": [5, 5, 20, 20]},
                                ]}
                            elif action == "screenshot":
                                data = {"image": base64.b64encode(b"fake jpeg").decode()}
                            else:
                                self.assertEqual(action, "click")
                                checked = not checked
                                data = {"execution_status": "unknown"} if unknown else {}
                            plugin.send_json({"type": "command_result", "command_id": message["command_id"],
                                              "success": True, "data": data})
                            if action == disconnect_on == "page_elements":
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
        self.assertEqual(commands.count("click"), 2)
        self.assertNotIn("screenshot", commands)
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

    def test_screenshot_on_tenth_turn_is_used_before_compaction(self):
        model = ScriptedModel([
            *[("Observe", {})] * 9,
            ("Picture", {}),
            ("Tap", {"gesture": "click", "point": {"x": 700, "y": 300}}),
            ("CompleteStep", {}),
        ])
        result, commands, _ = self.run_case(model)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(commands[commands.index("screenshot") + 1], "click")
        action = result["steps"][0]["trace"][0]
        self.assertEqual(action["args"], {"point": [700, 300]})
        self.assertIsNone(action.get("click_point"))
        self.assertEqual(model.summary_count, 1)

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

        result, commands, _ = self.run_case(WaitingModel([]), disconnect_on="page_elements")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["steps"][0]["reason"], "Android 手机已断开")
        self.assertEqual(commands, ["device.status", "page_elements"])
