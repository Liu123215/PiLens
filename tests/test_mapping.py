import base64
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from robot.assistant import Copilot
from robot.history import Journal
from robot.host import Host
from robot.lidar import from_ros, publish, read_latest
from robot.mapping import COLS, ROWS, OccupancyGrid, archive, cell, ray
from robot.navigation import Pose, Site
from robot.rover import Rover
from robot.station import Station
from robot.transport import Unavailable

FRAME = dict(
    angle_min=-1.5, angle_increment=0.5, range_min=0.1, range_max=10, ranges=[1, 2, 3, 4, None, 1]
)


class SensorBridge(unittest.TestCase):
    def test_atomic_publish_and_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "latest.json"
            publish(path, FRAME, stamp=1234)
            self.assertEqual(read_latest(path, 1235)["scan"], FRAME)
            with self.assertRaises(ValueError):
                read_latest(path, 1236)
            with self.assertRaises(ValueError):
                read_latest(path, 1233)
            with self.assertRaises(ValueError):
                publish(path, dict(FRAME, ranges=[]))
            self.assertEqual(read_latest(path, 1234)["scan"], FRAME)

    def test_bridge_ignores_request_paths_and_cannot_drive(self):
        with tempfile.TemporaryDirectory() as folder, Host(Journal()) as host:
            path = Path(folder) / "scan"
            station = Station(host, Copilot({}), lidar_file=path)
            request = dict(client="scanner-01", path="/ignored")
            before = station.call("/api/state", request)
            with self.assertRaises(Unavailable):
                station.call("/api/lidar", request)
            publish(path, FRAME)
            self.assertEqual(station.call("/api/lidar", request)["scan"], FRAME)
            publish(path, FRAME, stamp=1)
            with self.assertRaises(Unavailable):
                station.call("/api/lidar", request)
            self.assertEqual(station.call("/api/state", request), before)

    def test_stream_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.json"
            result = subprocess.run(
                [sys.executable, "-m", "robot.lidar", "--output", str(path)],
                input="not-json\n" + json.dumps(FRAME) + "\n",
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
                text=True,
                check=True,
                timeout=6,
            )
            self.assertIn("跳过", result.stderr)
            self.assertEqual(json.loads(path.read_text())["scan"], FRAME)

    def test_ros_conversion(self):
        msg = SimpleNamespace(**dict(FRAME, ranges=[0.4, math.inf, math.nan, 5]))
        self.assertEqual(from_ros(msg)["ranges"], [0.4, None, None, 5])


class Mapping(unittest.TestCase):
    def test_all_octants(self):
        for target in ((2, 2), (4, 2), (2, 8), (0, 1), (6, 0), (1, 4), (3, 1)):
            result = list(ray((2, 2), target))
            self.assertEqual(len(result), max(abs(a - 2) for a in target))
            self.assertNotIn(target[1] * COLS + target[0], result)

    def test_free_and_occluded(self):
        grid = OccupancyGrid()
        grid.integrate(Pose(1, 1, 0), [2])

        def read(x):
            i, j = cell(x, 1)
            return grid.export()["data"][i + j * COLS]

        self.assertEqual(read(1.5), 0)
        self.assertEqual(read(3), 100)
        self.assertEqual(read(4), -1)
        for _ in range(5):
            grid.integrate(Pose(1, 1, 0), [8])
        self.assertEqual(read(3), 0)
        self.assertEqual(read(9), 0)
        self.assertEqual(grid.observed, sum(x != -1 for x in grid.export()["data"]))

    def test_map_export_orientation_and_metadata(self):
        grid = OccupancyGrid()
        grid.scores[0] = 1
        grid.scores[-1] = -1
        data = io.BytesIO(base64.b64decode(archive(grid.export())))
        with zipfile.ZipFile(data) as z:
            self.assertEqual(set(z.namelist()), {"pilens.yaml", "pilens.pgm"})
            self.assertIn(b"resolution: 0.1", z.read("pilens.yaml"))
            pgm = z.read("pilens.pgm").split(b"\n", 3)
            self.assertEqual(pgm[:3], [b"P5", f"{COLS} {ROWS}".encode(), b"255"])
            self.assertEqual(len(pgm[3]), COLS * ROWS)
            self.assertEqual(pgm[3][COLS - 1], 254)
            self.assertEqual(pgm[3][-COLS], 0)
            self.assertEqual(pgm[3][0], 205)

    def test_invalid_returns_latch_sensor_and_stop(self):
        r = Rover()
        self.addCleanup(r.close)
        r.command(dict(action="manual", direction="forward", permit=r.permit), "pilot")
        r.tick(0.04)
        self.assertGreater(r.velocity, 0)
        with patch.object(Site, "scan", return_value=[float("nan")] * 180):
            r.tick(0.14)
        self.assertTrue(r.fault)
        self.assertEqual(r.velocity, 0)
        self.assertEqual(r.mode, "idle")
        self.assertEqual(r.ranges, [])


if __name__ == "__main__":
    unittest.main()
