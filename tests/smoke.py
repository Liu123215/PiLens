"""Run against a local PiLens instance. Images stay in memory."""
import base64
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8766/"


def post(path, data, origin=URL[:-1]):
    req = Request(URL + path, json.dumps(data).encode(), {
        "Content-Type": "application/json", "X-Pi": "1", "Origin": origin})
    with urlopen(req, timeout=180) as response:
        return json.load(response)


class LiveTests(unittest.TestCase):
    def tearDown(self):
        post("stop", {})

    def check_frame(self, frame, detect):
        raw = base64.b64decode(frame["image"], validate=True)
        self.assertTrue(raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9"))
        self.assertIs(frame["detected"], detect)
        for box in frame["boxes"]:
            self.assertTrue(0 <= box["score"] <= 1)
            x1, y1, x2, y2 = box["xy"]
            self.assertTrue(0 <= x1 < x2 and 0 <= y1 < y2)
            self.assertTrue(box["name"])

    def test_camera(self):
        for threshold in (0.10, 0.45, 0.95):
            self.check_frame(post("frame", dict(detect=True, threshold=threshold)), True)
        post("stop", {})
        post("stop", {})
        photo = post("photo", {})
        self.assertTrue(photo["save"])
        self.check_frame(photo["frame"], False)

    def test_parallel(self):
        with ThreadPoolExecutor(3) as pool:
            for result in pool.map(lambda _: post("frame", {"detect": True}), range(15)):
                self.check_frame(result, True)

    def test_validation(self):
        with self.assertRaises(HTTPError) as err:
            post("status", {}, "https://example.invalid")
        self.assertEqual(err.exception.code, 403)
        for value in (0.09, 0.96):
            with self.assertRaises(HTTPError) as err:
                post("frame", {"threshold": value})
            self.assertEqual(err.exception.code, 400)
            self.assertIn("阈值", json.load(err.exception)["error"])
        self.assertIn("CPU", post("status", {})["text"])

    @unittest.skipUnless(os.getenv("TEST_AGENT") == "1", "local LLM optional")
    def test_agent(self):
        results = post("agent", {"query": "识别画面里的物品，再查温度"})["results"]
        self.assertEqual([r["tool"] for r in results], ["detect", "status"])
        self.check_frame(results[0]["frame"], True)
        self.assertIn("CPU", results[1]["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
