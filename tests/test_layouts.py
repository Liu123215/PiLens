import math
import threading
import unittest
from itertools import pairwise
from unittest.mock import patch

from robot import mission
from robot.history import Journal
from robot.host import Host
from robot.navigation import LANDMARKS, LAYOUTS, Pose, Site
from robot.rover import Rover


class Layouts(unittest.TestCase):
    def setUp(self):
        self.r = Rover()
        self.addCleanup(self.r.close)

    def do(self, action, **kw):
        self.r.command(dict(action=action, permit=self.r.permit, **kw), "operator")

    def test_layout_reset_and_record(self):
        for layout in ([], "unknown", None):
            with self.assertRaises(ValueError):
                self.do("reset", layout=layout)
        steps = [dict(op="goto", x=4, y=2)]
        with self.assertRaises(ValueError):
            self.do("start", steps=steps)
        self.do("reset", layout="yard")
        self.do("start", steps=steps)
        key = self.r.key
        self.r.tick(0.3)
        for mode in ("running", "paused", "manual"):
            self.assertEqual(self.r.mode, mode)
            with self.assertRaises(ValueError):
                self.do("reset", layout="warehouse")
            if mode == "running":
                self.do("pause")
            elif mode == "paused":
                self.do("cancel")
                self.do("manual", direction="left")
        self.do("release")
        self.do("reset")
        self.assertEqual(self.r.odometer, 0)
        self.assertEqual(self.r.site.layout, "yard")
        self.assertEqual(self.r.grid.frames, 1)
        self.do("reset", layout="slalom")
        saved = self.r.recorded_run(key)
        self.assertEqual(saved["layout"], "yard")
        self.assertEqual(saved["format"], "pilens.rover.v1")
        self.assertTrue(all(len(row) == 7 for row in saved["trace"]))

    def test_all_forecast_routes_from_home(self):
        for name in LAYOUTS:
            with self.subTest(layout=name):
                self.check_forecast(name)

    def check_forecast(self, name):
        site = Site(layout=name)
        pose = Pose()
        patrol = mission.survey(site, pose.xy)

        def forecast(speed):
            return mission.plan(site, pose.xy, patrol["steps"], yaw=pose.yaw, speed=speed)

        a, b = forecast(0.1), forecast(0.9)
        self.assertEqual(a["route"][-1], LANDMARKS["H"])
        self.assertEqual(a["distance"], b["distance"])
        self.assertGreater(a["eta"], b["eta"])
        self.assertAlmostEqual(a["eta"], sum(a["durations"]))
        self.assertGreater(b["eta"], b["distance"] / 0.9)
        self.assertTrue(all(site.clear(u, v) for u, v in pairwise(a["route"])))
        with self.assertRaises(ValueError):
            forecast(0)

    def test_forecast_turn_wait_and_zero_distance(self):
        steps = [
            mission.named("H"),
            mission.named("turn"),
            mission.named("scan"),
            mission.named("wait"),
        ]
        out = mission.plan(Site(), LANDMARKS["H"], steps, yaw=math.pi / 2)
        self.assertEqual(out["durations"][-2:], [1.0, 2.0])
        self.assertEqual(out["distance"], 0)
        self.assertGreater(out["eta"], 4)


class PlanningIsolation(unittest.TestCase):
    def test_preview_does_not_hold_motion_lock(self):
        for name in ("survey", "plan"):
            with self.subTest(endpoint=name):
                self.check_slow_request(name)

    def check_slow_request(self, name):
        ready = threading.Event()
        finish = threading.Event()

        def slow(*args, **kwargs):
            ready.set()
            finish.wait(3)
            return {}

        with Host(Journal()) as host, patch.object(mission, name, side_effect=slow):
            client = dict(client="observe-01")
            worker = threading.Thread(
                target=host.call,
                args=("/api/" + name, dict(client, steps=[mission.named("A")])),
            )
            worker.start()
            try:
                self.assertTrue(ready.wait(1))
                result = host.call("/api/command", dict(client, action="estop"))
                self.assertTrue(result["locked"])
                self.assertTrue(worker.is_alive())
            finally:
                finish.set()
                worker.join()
