import argparse
import json
import time
import unittest
from unittest.mock import patch

import benchmark as b


class Response:
    def __init__(self, frames=False, fail=False):
        self.frames = frames
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        if self.frames:
            time.sleep(.007)
        return b'{"detected":true,"image":"mock"}'

    def __iter__(self):
        if self.fail:
            yield b'data: {"error":"fail"}\n'
            return
        for _ in range(10):
            time.sleep(.005)
            yield b'data: {"choices":[{"delta":{"content":"mock"}}]}\n'
        yield b'data: [DONE]\n'


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.fail = False

    def open(self, request, timeout):
        body = json.loads(request.data)
        self.requests.append((request.full_url, body))
        if request.full_url.startswith(b.PI):
            return Response(frames=request.full_url.endswith("/frame"))
        return Response(fail=self.fail)

    def args(self, mode):
        return argparse.Namespace(mode=mode, seconds=.15, warmup=2,
                                  threshold=.45, model="pi-chat", tokens=128)

    def test_all_modes(self):
        for mode in ("alone", "idle", "active"):
            self.requests.clear()
            with patch.object(b, "urlopen", self.open):
                result = b.run(self.args(mode))
            self.assertGreater(result["completed_frames"], 1)
            self.assertEqual(self.requests[-1][0], b.PI + "/stop")
            llm = [body for url, body in self.requests if url.startswith(b.LLM)]
            if mode == "alone":
                self.assertEqual(llm, [])
            elif mode == "idle":
                self.assertEqual(len(llm), 1)
            else:
                self.assertGreater(len(llm), 1)
                self.assertGreater(result["frames_fully_inside_decode"]["completed_frames"], 0)
                self.assertGreater(result["decode_fraction"], 0)
                self.assertLessEqual(result["decode_fraction"], 1)
            for req in llm:
                self.assertNotIn("tools", req)
                self.assertTrue(req["stream"])
                self.assertEqual(req["messages"][0]["content"], b.PROMPT)
            for url, body in self.requests:
                if url.endswith("/frame"):
                    self.assertEqual(body, {"detect": True, "threshold": .45})

    def test_failure_releases_camera(self):
        self.fail = True
        with patch.object(b, "urlopen", self.open):
            with self.assertRaises(RuntimeError):
                b.run(self.args("active"))
        self.assertEqual(self.requests[-1][0], b.PI + "/stop")

    def test_no_overlap_fails(self):
        with self.assertRaisesRegex(RuntimeError, "No complete frame"):
            b.summarize_active([(1, 2)], [{"first": 3, "last": 4,
                "requested": 2, "finished": 5}], 0, 6)

    def test_percentile(self):
        self.assertEqual(b.percentile([20, 1, 10, 5], .5), 5)
        self.assertEqual(b.percentile([20, 1, 10, 5], .95), 20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
