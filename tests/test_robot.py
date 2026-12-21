import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import Mock

from robot.__main__ import detect
from robot.core import Controller


class RobotTests(unittest.TestCase):
    def setUp(self):
        self.clock = Mock(return_value=0)
        self.motor = Mock()
        self.sensor = Mock()
        self.sensor.read.return_value = 1
        self.robot = Controller(self.motor, clock=self.clock)

    def test_limit_and_timeout(self):
        self.robot.step(self.sensor, 1)
        self.motor.write.assert_called_with(0.2, 0.2)
        self.clock.return_value = 0.5
        self.robot.check()
        self.motor.write.assert_called_with(0, 0)

    def test_margin(self):
        self.sensor.read.return_value = 0.35
        self.assertEqual(self.robot.step(self.sensor, 0.2), "stopped")
        self.motor.write.assert_called_with(0, 0)

    def test_bad_range_latches(self):
        self.sensor.read.return_value = float("nan")
        with self.assertRaises(ValueError):
            self.robot.step(self.sensor, 0.1)
        self.assertEqual(self.robot.step(self.sensor, 0.1), "locked")

    def test_rearm_discards_pending_read(self):
        def read():
            self.robot.emergency_stop()
            self.robot.arm()
            return 1

        self.sensor.read.side_effect = read
        self.assertEqual(self.robot.step(self.sensor, 0.1), "locked")
        self.motor.write.assert_called_with(0, 0)

    def test_stale(self):
        self.clock.side_effect = [0, 1]
        self.assertEqual(self.robot.step(self.sensor, 0.1), "stale")
        self.motor.write.assert_called_with(0, 0)

    def test_interrupt(self):
        self.sensor.read.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.robot.run(self.sensor, 0.1, 1)
        self.motor.write.assert_called_with(0, 0)
        self.assertTrue(self.robot.latched)

    def test_watchdog_during_blocking_read(self):
        stopped = threading.Event()
        robot = Controller(self.motor, timeout=0.1)
        self.motor.write.side_effect = (
            lambda left, right: stopped.set() if left == right == 0 else None
        )

        def slow():
            self.assertTrue(stopped.wait(2))
            return 1

        self.sensor.read.side_effect = [1, 1]

        def report(state):
            if state == "moving":
                self.sensor.read.side_effect = slow

        robot.run(self.sensor, 0.1, 2, period=0, report=report)
        self.assertTrue(stopped.is_set())

    def test_frame_protocol(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(
                    (
                        self.path,
                        self.headers["X-Pi"],
                        json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                    )
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"detected":true,"boxes":[{"name":"cup"}]}')

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 3
            thread = threading.Thread(target=server.handle_request)
            thread.start()
            self.assertEqual(detect(server.server_port), [{"name": "cup"}])
            thread.join()
        self.assertEqual(requests, [("/frame", "1", {"detect": True})])
