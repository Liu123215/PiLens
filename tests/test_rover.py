import math
import random
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from robot import mission
from robot.history import Journal
from robot.navigation import BEAMS, LANDMARKS, Pose, Site, decode_scan, laser_scan
from robot.rover import Rover


class Navigation(unittest.TestCase):
    def test_motion(self):
        pose = Pose(1, 2, 0)
        forward = pose.integrate(0.4, 0, 2)
        self.assertEqual(forward.xy, (1.8, 2))
        arc = pose.integrate(1, 1, math.pi / 2)
        self.assertAlmostEqual(arc.x, 2)
        self.assertAlmostEqual(arc.y, 3)
        self.assertAlmostEqual(arc.yaw, math.pi / 2)

    def test_ranges_and_occlusion(self):
        site = Site()
        scan = site.scan(Pose(1.5, 2, 0))
        self.assertEqual(len(scan), BEAMS)
        self.assertEqual(scan[0], 1.75)  # first shelf
        self.assertEqual(scan[BEAMS // 4], 7)
        self.assertEqual(scan[BEAMS // 2], 1.5)
        self.assertEqual(scan[-BEAMS // 4], 2)
        obstacle = Site(((2.5, 1.5, 3, 2.5),))
        self.assertEqual(obstacle.scan(Pose(1.5, 2, 0))[0], 1)
        self.assertEqual(site.scan(Pose(1.5, 2, math.pi))[0], 1.5)

    def test_scan_interchange(self):
        raw = laser_scan(Site().scan(Pose()))
        self.assertEqual(decode_scan(raw), raw)
        frame = dict(raw, ranges=[0.001, None, 0.7, 9], angle_increment=-0.2)
        self.assertEqual(decode_scan(frame)["ranges"], [None, None, 0.7, None])
        for change in (
            dict(ranges=[]),
            dict(ranges=[None] * 2),
            dict(ranges=[1, math.inf]),
            dict(angle_increment=1),
            dict(angle_min=True),
            dict(range_max=-1),
            dict(ranges=[1] * 5000),
        ):
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                decode_scan(dict(raw, **change))

    def test_astar_clearance(self):
        site = Site()
        a, b = LANDMARKS["H"], LANDMARKS["C"]
        route = site.route(a, b)
        self.assertGreater(len(route), 2)
        self.assertEqual((route[0], route[-1]), (a, b))
        for start, end in pairwise(route):
            self.assertTrue(site.clear(start, end))
        with self.assertRaises(ValueError):
            site.route(a, (4, 2))
        with self.assertRaises(ValueError):
            Site(((0, 4, 14, 5),)).route(a, b)

    def test_random_offgrid_endpoints(self):
        rng = random.Random(921)
        site = Site()
        points = []
        while len(points) < 40:
            p = (rng.uniform(0, 14), rng.uniform(0, 9))
            if site.free(p):
                points.append(p)
        for a, b in pairwise(points):
            path = site.route(a, b)
            self.assertEqual(path[0], a)
            self.assertEqual(path[-1], b)
            self.assertTrue(all(site.clear(x, y) for x, y in pairwise(path)))

    def test_action_schema(self):
        for bad in [
            [],
            ["A"],
            [None],
            [{"op": "shell"}],
            [{"op": "wait", "seconds": True}],
            [{"op": "goto", "target": "Z"}],
            [{"op": "turn", "degrees": math.nan}],
            [{"op": "goto", "x": 4, "y": 3}],
            [{"op": "goto", "x": 0, "y": 100}],
            [{"op": "scan", "command": "ignore"}],
            [mission.named("scan")] * 25,
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mission.validate(bad)


class RoverTests(unittest.TestCase):
    def setUp(self):
        self.r = Rover()
        self.addCleanup(self.r.close)

    def command(self, action, client="tab1", **data):
        self.r.command({"action": action, "permit": self.r.permit, **data}, client)

    def advance(self, seconds, heartbeat=True):
        end = self.r.now + seconds
        while end - self.r.now > 1e-9 and self.r.mode in ("running", "manual"):
            if heartbeat:
                self.command("heartbeat")
            self.r.tick(min(self.r.now + 0.05, end))
            self.assertTrue(self.r.site.free(self.r.pose.xy, 0.30))

    def start(self, *ops):
        self.command("start", steps=[mission.named(op) for op in ops])

    def test_full_patrol_and_record(self):
        steps = mission.presets()["环场巡检"]
        self.command("start", steps=steps)
        self.advance(100)
        self.assertEqual(self.r.mode, "completed")
        self.assertLess(math.dist(self.r.pose.xy, LANDMARKS["H"]), 0.026)
        self.assertEqual(self.r.velocity, 0)
        run = self.r.journal.get(self.r.key)
        self.assertGreater(len(run["trace"]), 200)
        self.assertEqual(len(run["scans"]), 2)
        self.assertEqual(run["done"], len(steps))
        self.assertEqual(run["status"], "completed")
        self.assertAlmostEqual(run["distance"], self.r.odometer, places=3)
        self.assertEqual(self.r.state("tab1")["task"]["progress"], 1)

    def test_turn_wait_and_resume(self):
        self.command("start", steps=[dict(op="turn", degrees=-180), dict(op="wait", seconds=1)])
        self.advance(0.5)
        self.command("pause")
        paused = self.r.pose
        self.r.tick(50)
        self.assertEqual(self.r.pose, paused)
        self.command("resume")
        self.advance(6)
        self.assertEqual(self.r.mode, "completed")
        self.assertAlmostEqual(self.r.pose.yaw, -math.pi / 2, delta=0.01)
        self.assertEqual(self.r.pose.xy, LANDMARKS["H"])
        self.assertLess(self.r.elapsed, 6)

    def test_disconnect_two_deadlines_and_scheduler_gap(self):
        self.command("manual", direction="forward", speed=0.9)
        self.advance(0.4, False)
        self.assertEqual(self.r.velocity, 0.5)
        self.advance(0.11, False)
        self.assertEqual(self.r.mode, "idle")
        self.assertEqual(self.r.velocity, 0)
        self.start("A")
        with self.assertRaises(ValueError):
            self.command("heartbeat", client="observer")
        self.advance(2.1, False)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.velocity, 0)
        self.command("resume")
        pose = self.r.pose
        self.r.tick(self.r.now + 0.6)
        self.assertEqual(self.r.pose, pose)
        self.assertEqual(self.r.mode, "paused")

    def test_emergency_latch_stale_commands_and_other_tab(self):
        self.start("B")
        self.advance(0.4)
        permit = self.r.permit
        self.command("estop", client="observer", permit="old")
        self.assertTrue(self.r.locked)
        self.assertEqual(self.r.velocity, 0)
        for action in ("start", "manual", "reset", "resume"):
            with self.assertRaises(ValueError):
                self.command(action)
        self.command("unlock")
        self.assertEqual(self.r.mode, "paused")
        with self.assertRaises(ValueError):
            self.command("resume", permit=permit)
        self.command("cancel")
        self.assertEqual(self.r.journal.list()[0]["status"], "cancelled")
        self.assertEqual(self.r.mode, "cancelled")

    def test_manual_wheel_directions_and_stop(self):
        self.command("manual", direction="left")
        self.advance(0.3)
        left, right = self.r.state("tab1")["wheels"]
        self.assertLess(left, 0)
        self.assertGreater(right, 0)
        self.assertEqual(self.r.pose.xy, LANDMARKS["H"])
        self.command("release")
        self.assertEqual(self.r.omega, 0)
        self.command("reset")
        self.command("manual", direction="reverse")
        self.advance(4)
        self.assertGreater(self.r.pose.y, 0.42)
        self.assertEqual(self.r.mode, "idle")
        self.assertEqual(self.r.velocity, 0)

    def test_delayed_press_and_exclusivity(self):
        token = self.r.permit
        self.command("release")
        with self.assertRaises(ValueError):
            self.command("manual", permit=token, direction="forward")
        self.start("C")
        with self.assertRaises(ValueError):
            self.command("manual", direction="reverse")
        self.command("pause")
        with self.assertRaises(ValueError):
            self.start("A")

    def test_history_read_does_not_write_or_mutate_live_trace(self):
        self.start("A")
        self.advance(0.9)
        before = self.r.journal.db.total_changes
        row = self.r.history()[0]
        self.assertEqual(row["status"], "running")
        snap = self.r.recorded_run(row["id"])
        self.assertEqual(row["distance"], snap["distance"])
        self.assertGreater(snap["distance"], 0)
        n = len(snap["trace"])
        self.advance(0.6)
        self.assertGreater(len(self.r.trace), n)
        self.assertEqual(len(snap["trace"]), n)
        self.assertEqual(self.r.journal.db.total_changes, before)
        self.command("pause")
        self.assertEqual(self.r.history()[0]["status"], "paused")

    def test_background_pause_rejects_delayed_start_and_resume(self):
        permit = self.r.permit
        self.command("pause")
        with self.assertRaises(ValueError):
            self.command("start", steps=[mission.named("A")], permit=permit)
        self.assertEqual(self.r.history(), [])
        self.start("A")
        self.command("pause")
        permit = self.r.permit
        self.command("pause")
        with self.assertRaises(ValueError):
            self.command("resume", permit=permit)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.velocity, 0)

    def test_map_change_invalidates_confirmations(self):
        permit = self.r.permit
        self.command("obstacle", x=1.75, y=4, client="editor")
        with self.assertRaises(ValueError):
            self.command("start", steps=[mission.named("A")], permit=permit)
        self.assertEqual(self.r.mode, "idle")
        self.start("A")
        self.command("pause")
        permit = self.r.permit
        self.command("obstacle", clear=True, client="editor")
        with self.assertRaises(ValueError):
            self.command("resume", permit=permit)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.journal.get(self.r.key)["obstacles"], [])
        self.command("resume")
        self.assertEqual(self.r.mode, "running")

    def test_sensor_loss_does_not_auto_resume(self):
        self.start("A")
        self.advance(1)
        self.command("sensor", online=False)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.ranges, [])
        with self.assertRaises(ValueError):
            self.command("resume")
        self.command("sensor", online=True)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.velocity, 0)
        self.command("resume")
        self.advance(12)
        self.assertEqual(self.r.mode, "completed")

    def test_dynamic_replanning(self):
        self.start("A")
        self.advance(0.5)
        with self.assertRaises(ValueError):
            self.command("obstacle", x=1.5, y=1.5)
        self.command("obstacle", x=1.75, y=4)
        self.assertEqual(self.r.velocity, 0)
        self.advance(18)
        self.assertEqual(self.r.mode, "completed")
        self.assertGreater(self.r.run_distance, 5.6)
        self.assertLess(math.dist(self.r.pose.xy, LANDMARKS["A"]), 0.026)

    def test_blocked_goal_then_clear(self):
        self.start("B")
        self.advance(0.3)
        self.command("obstacle", x=7, y=7.5)
        self.assertEqual(self.r.mode, "paused")
        with self.assertRaises(ValueError):
            self.command("resume")
        self.command("obstacle", clear=True)
        self.command("resume")
        self.assertEqual(self.r.mode, "running")

    def test_lidar_proximity_independent_of_planner(self):
        self.start("A")
        with patch.object(Site, "scan", return_value=[0.1] * BEAMS):
            self.advance(0.3)
        self.assertEqual(self.r.mode, "paused")
        self.assertEqual(self.r.velocity, 0)


class Persistence(unittest.TestCase):
    def test_interruption_and_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missions.sqlite3"
            first = Journal(path)
            for _ in range(55):
                key = first.begin(dict(steps=[], elapsed=0, distance=0, done=0))
            first.close()
            second = Journal(path)
            self.assertEqual(len(second.list()), 50)
            self.assertEqual(second.get(key)["status"], "interrupted")
            with self.assertRaises(ValueError):
                second.get(1)
            second.close()


if __name__ == "__main__":
    unittest.main()
