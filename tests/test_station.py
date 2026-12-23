import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from robot.assistant import Copilot, ModelFailure, parse_route
from robot.history import Journal
from robot.host import Host, open_host
from robot.station import Station, assets
from robot.transport import HEADER, Remote, Server, Unavailable


@contextmanager
def running(service, files=None):
    with Server(0, service, files) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


class CopilotTest(unittest.TestCase):
    def setUp(self):
        self.host = Host(Journal())
        self.addCleanup(self.host.rover.close)
        self.transport = Mock()
        self.ai = Copilot({"OPENAI_API_KEY": "test-value"}, self.transport)
        self.station = Station(self.host, self.ai)
        self.message = dict(
            client="pilot-01",
            query="去 A 点扫描，等 2 秒，再回基站",
            provider="offline",
            role="dispatcher",
        )

    def chat(self, **kw):
        return self.station.call("/api/chat", dict(self.message, **kw))

    def test_chain_does_not_move(self):
        result = self.chat()
        self.assertEqual([s["op"] for s in result["steps"]], ["goto", "scan", "wait", "goto"])
        self.assertEqual(result["steps"][-1]["target"], "H")
        self.assertEqual(
            [s["role"] for s in result["review"]], ["dispatcher", "navigator", "safety", "analyst"]
        )
        self.assertTrue(all(s["ok"] for s in result["review"]))
        self.transport.assert_not_called()
        self.assertEqual(self.host.rover.mode, "idle")
        self.assertFalse(self.host.rover.journal.list())

    def test_locked_and_blocked(self):
        rover = self.host.rover
        rover.command(dict(action="obstacle", x=2, y=7, permit=rover.permit), "pilot-01")
        rover.command(dict(action="estop"), "pilot-01")
        result = self.chat()
        self.assertFalse(result["review"][1]["ok"])
        self.assertFalse(result["review"][2]["ok"])
        self.assertTrue(rover.locked)
        self.assertIn("急停", self.chat(role="safety")["answer"])

    def test_parser_roles_and_negation(self):
        for query in ("不要去 A，取消任务", "停止巡检", "这辆车怎么样"):
            self.assertEqual(parse_route(query), [])
        self.assertEqual(parse_route("左转 60 度，右转90度")[1]["degrees"], -90)
        self.assertEqual(self.chat(role="analyst")["steps"], [])
        self.assertEqual(self.chat(role="safety")["steps"], [])
        self.assertEqual(self.chat(role="navigator")["steps"][0]["target"], "A")

    def test_openai_contract_and_secret(self):
        assistant_text = json.dumps(dict(answer="草稿", steps=[{"op": "scan"}]))
        self.transport.return_value = dict(
            status="completed",
            output=[dict(type="message", content=[dict(type="output_text", text=assistant_text)])],
        )
        result = self.chat(provider="openai", history=[dict(role="user", content="你好")])
        endpoint, body, headers = self.transport.call_args.args
        self.assertEqual(endpoint, "https://api.openai.com/v1/responses")
        self.assertEqual(headers["Authorization"], "Bearer test-value")
        self.assertFalse(body["store"])
        self.assertEqual(len(body["input"]), 2)
        self.assertNotIn("ranges", str(body))
        self.assertNotIn("test-value", str(result) + str(body) + str(self.ai.config()))
        self.assertEqual(result["steps"], [{"op": "scan"}])
        self.assertEqual(self.chat(provider="openai", role="safety")["steps"], [])
        self.assertEqual(self.host.rover.mode, "idle")

    def test_local_protocols(self):
        message = {"content": json.dumps({"answer": "ok", "steps": []})}
        for name, prefix in [
            ("ollama", "11434/api/chat"),
            ("llamacpp", "8080/v1/chat"),
            ("compatible", "1234/v1/chat"),
        ]:
            self.transport.return_value = dict(message=message, choices=[dict(message=message)])
            self.assertEqual(self.chat(provider=name)["answer"], "ok")
            endpoint, body, headers = self.transport.call_args.args
            self.assertTrue(endpoint.startswith("http://127.0.0.1:" + prefix))
            self.assertFalse(headers)
            self.assertFalse(body["stream"])
            self.assertEqual(body["messages"][0]["role"], "system")

    def test_survey_and_followup(self):
        first = self.chat(role="navigator", query="帮我优化全场巡检")
        self.assertEqual(len(first["steps"]), 9)
        self.assertEqual(first["steps"][-1]["target"], "H")
        self.assertEqual({s.get("target") for s in first["steps"][0:8:2]}, set("ABCD"))
        self.assertIn("24", first["answer"])
        second = self.chat(previous=first["steps"], query="最后加等待 2 秒")
        self.assertEqual(second["steps"][-1], dict(op="wait", seconds=2))
        self.assertEqual(
            self.chat(previous=second["steps"], query="去掉最后一步")["steps"], first["steps"]
        )
        self.assertEqual(self.chat(query="不要优化全场巡检")["steps"], [])
        self.assertEqual(self.host.rover.mode, "idle")

    def test_time_and_distance_are_distinct_objectives(self):
        by_distance = self.chat(role="navigator", query="优化全场巡检")
        by_time = self.chat(role="navigator", query="最快全场巡检", speed=0.65)
        self.assertIn("按用时最短", by_time["answer"])
        self.assertEqual(by_time["speed"], 0.65)
        self.assertNotEqual(by_time["steps"], by_distance["steps"])
        self.assertEqual(len(by_time["steps"]), 9)
        for bad in [0, -1, 1, False, {}]:
            with self.assertRaises(ValueError):
                self.chat(role="navigator", query="最快全场巡检", speed=bad)
        self.assertEqual(self.host.rover.mode, "idle")

    def test_real_loopback_transport(self):
        seen = []

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                seen.append(
                    (
                        self.path,
                        self.headers.get("Authorization"),
                        json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                    )
                )
                msg = json.dumps({"answer": "测试建议", "steps": [dict(op="scan")]})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(dict(choices=[dict(message=dict(content=msg))])).encode()
                )

        with HTTPServer(("127.0.0.1", 0), Model) as server:
            self.station.copilot = Copilot(
                dict(ROBOT_LOCAL_PORT=str(server.server_port), ROBOT_LOCAL_MODEL="study")
            )
            server.timeout = 3
            worker = threading.Thread(target=server.handle_request)
            worker.start()
            try:
                with patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""}):
                    out = self.chat(provider="compatible")
            finally:
                worker.join()
        self.assertEqual(out["steps"], [dict(op="scan")])
        self.assertEqual(seen[0][:2], ("/v1/chat/completions", None))
        self.assertEqual(seen[0][2]["model"], "study")
        self.assertNotIn("ranges", str(seen[0][2]))
        self.assertEqual(self.host.rover.mode, "idle")

    def test_local_adapter_diagnostic(self):
        with patch("robot.diagnostics.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"models":[{"name":"qwen3:0.6b"}]}'
            result = self.station.call("/api/check", self.message | {"provider": "ollama"})
            self.assertTrue(result["ok"])
            connection.return_value.request.assert_called_once_with("GET", "/api/tags")
            with self.assertRaises(ValueError):
                self.station.call("/api/check", self.message | {"provider": "openai"})
            self.transport.assert_not_called()

    def test_untrusted_reply_and_history(self):
        for raw in (
            '{"answer":"x","steps":[{"op":"shell"}]}',
            "<script>bad</script>",
            '{"answer":"x","steps":[{"op":"goto","target":"X"}]}',
        ):
            self.transport.return_value = dict(message=dict(content=raw))
            self.assertEqual(self.chat(provider="ollama")["steps"], [])
        with self.assertRaises(ValueError):
            self.chat(provider="ollama", history=[dict(role="system", content="inject")])
        with self.assertRaises(ValueError):
            self.chat(provider="unknown")
        with self.assertRaises(ValueError):
            self.chat(query="")
        self.assertEqual(self.host.rover.mode, "idle")

    def test_role_and_stop_instructions_override_model_steps(self):
        reply = dict(answer="提案", steps=[dict(op="goto", target="B")])
        self.transport.return_value = dict(message=dict(content=json.dumps(reply)))
        for query in ("请别动，去 B 的路有多长？", "不要去B", "停止巡检"):
            result = self.chat(provider="ollama", query=query)
            self.assertEqual(result["steps"], [])
        reply["steps"] = [dict(op="goto", x=2, y=7)]
        self.transport.return_value = dict(message=dict(content=json.dumps(reply)))
        self.assertEqual(self.chat(provider="ollama")["steps"], [])
        self.assertEqual(self.host.rover.mode, "idle")

    def test_malformed_provider_responses(self):
        for result in (None, [], {"status": "completed", "output": [{"type": "message"}]}):
            self.transport.return_value = result
            with self.assertRaises(Unavailable):
                self.chat(provider="openai")
        self.transport.return_value = dict(message=dict(content='{"answer":"\\ud800"}'))
        with self.assertRaises(Unavailable):
            self.chat(provider="ollama")
        self.assertTrue(self.chat()["steps"])

    def test_missing_and_failed_model(self):
        self.station.copilot = Copilot({}, self.transport)
        with self.assertRaises(ValueError):
            self.chat(provider="openai")
        self.transport.assert_not_called()
        self.transport.side_effect = ModelFailure("no connection")
        with self.assertRaises(Unavailable):
            self.chat(provider="ollama")
        self.assertTrue(self.chat()["steps"])

    def test_model_does_not_block_stop(self):
        entered, finish = threading.Event(), threading.Event()

        def slow(*args):
            entered.set()
            finish.wait(3)
            return dict(message=dict(content="no commands"))

        self.transport.side_effect = slow
        worker = threading.Thread(target=lambda: self.chat(provider="ollama"))
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            result = self.station.call("/api/command", dict(action="estop", client="pilot-02"))
            self.assertTrue(result["locked"])
            self.assertTrue(worker.is_alive())
        finally:
            finish.set()
            worker.join()


class StationTest(unittest.TestCase):
    def setUp(self):
        self.host = self.enter(Host(Journal()))
        self.port = self.enter(running(self.host))
        self.service = Station(Remote(self.port), Copilot({}))
        self.ui = self.enter(running(self.service, assets()))
        self.client = "tab-123456"

    def enter(self, context):
        obj = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return obj

    def request(self, path, data=None, headers=None, port=None):
        connection = HTTPConnection("127.0.0.1", port or self.ui, timeout=4)
        try:
            connection.request(
                "POST" if data is not None else "GET",
                path,
                json.dumps(data) if isinstance(data, dict) else data,
                HEADER if headers is None else headers,
            )
            response = connection.getresponse()
            raw = response.read()
            payload = json.loads(raw) if "json" in response.getheader("Content-Type") else raw
            return response.status, payload
        finally:
            connection.close()

    def post(self, path, code=200, **kw):
        status, payload = self.request("/api/" + path, dict(client=self.client, **kw))
        self.assertEqual(status, code, payload.get("error", ""))
        return payload

    def test_assets_and_boundaries(self):
        status, html = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"/app.js", html)
        for path in (
            "/style.css",
            "/icons.js",
            "/app.js",
            "/map.js",
            "/chat.js",
            "/inspect.js",
            "/common.js",
            "/front.js",
            "/replay.js",
            "/materials.js",
            "/bom.json",
        ):
            self.assertEqual(self.request(path)[0], 200)
        self.assertEqual(self.request("/bom.json", port=self.port)[0], 404)
        self.assertEqual(self.request("/../app.py")[0], 404)
        self.assertEqual(self.request("/", port=self.port)[0], 404)
        self.assertEqual(self.request("/health")[1]["service"], "station")
        self.assertEqual(self.request("/health", port=self.port)[1]["service"], "rover")
        self.assertTrue(self.post("config")["split"])
        self.assertEqual(self.post("config")["providers"]["openai"]["enabled"], False)
        self.post("vision", 400)
        self.post("nonexistent", 404)

    def test_local_requests_only(self):
        req = dict(client=self.client, action="estop")
        for headers in (
            {},
            dict(HEADER, Origin="https://example.invalid"),
            dict(HEADER, Host="not-local.invalid"),
            dict(HEADER, **{"Sec-Fetch-Site": "cross-site"}),
        ):
            self.assertEqual(self.request("/api/command", req, headers)[0], 403)
        self.assertFalse(self.post("state")["locked"])

    def test_bad_body(self):
        for data in (
            b"[]",
            b"{",
            b'{"x":NaN}',
            b'{"x":1e9999}',
            b'{"x":"\\ud800"}',
            b" " * 140000,
            b"{}",
            b'{"client":"?"}',
        ):
            self.assertEqual(self.request("/api/state", data)[0], 400)
        self.post("plan", 400, steps=[{"op": "scan", "foo": "bar"}])
        self.post("run", 400, id=10**100)
        self.post("run", 400, id=True)

    def test_remote_lifecycle(self):
        s = self.post("state")
        self.assertTrue(s["simulation"])
        steps = [dict(op="wait", seconds=0.5)]
        self.assertEqual(self.post("plan", steps=steps)["distance"], 0)
        self.post("command", 400, action="start", steps=steps, permit="bad")
        started = self.post("command", action="start", steps=steps, permit=s["permit"])
        self.assertTrue(started["owned"])
        self.post("command", action="heartbeat", permit=started["permit"])
        stop = time.monotonic() + 3
        while time.monotonic() < stop:
            if self.post("state")["mode"] == "completed":
                break
            time.sleep(0.05)
        late = self.post("command", action="heartbeat", permit=started["permit"])
        self.assertEqual(late, dict(ok=False, mode="completed"))
        hist = self.post("history")["runs"]
        self.assertEqual(hist[0]["status"], "completed")
        self.assertEqual(self.post("run", id=hist[0]["id"])["steps"], steps)
        self.assertTrue(self.post("command", action="estop")["locked"])

    def test_readonly_scan(self):
        scan = dict(
            angle_min=0, angle_increment=0.1, range_min=0.1, range_max=8, ranges=[1, 2, None]
        )
        before = self.post("state")
        self.assertEqual(self.post("scan", scan=scan), scan)
        self.assertEqual(self.post("state")["ranges"], before["ranges"])
        self.post("scan", 400, scan={"ranges": []})

    def test_malformed_camera_is_not_forwarded(self):
        self.service.camera_port = 8766
        with patch("robot.vision.HTTPConnection") as connection:
            resp = connection.return_value.getresponse.return_value
            resp.status = 200
            for bad in [
                dict(xy=[1, 2], name="box", score=0.6),
                dict(xy=[0, 0, 10, 20], name="box", score=float("nan")),
            ]:
                resp.read.return_value = json.dumps(
                    {"image": "img", "detected": True, "boxes": [bad]}
                ).encode()
                self.post("vision", 503)
        self.assertEqual(self.post("state")["mode"], "idle")

    def test_exclusive_db(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rover.db"
            with open_host(path), self.assertRaises(SystemExit), open_host(path):
                self.fail("unexpected second owner")
            with open_host(path) as reopened:
                self.assertEqual(reopened.rover.mode, "idle")


if __name__ == "__main__":
    unittest.main()
