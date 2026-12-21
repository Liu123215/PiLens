import math
import random
import unittest

from robot.assistant import Copilot
from robot.history import Journal
from robot.host import Host
from robot.navigation import BEAMS, LAYOUTS, Pose, Site, laser_scan
from robot.signal_quality import CLASSES, Analyzer, features, longest
from robot.station import Station
from scripts.train_lidar import altered


class Diagnostic(unittest.TestCase):
    def test_rotation_and_gap_across_zero(self):
        values = Site().scan(Pose())
        values[:5] = [None] * 5
        values[-12:] = [None] * 12
        self.assertEqual(longest([True] * BEAMS), BEAMS)
        vector = features(values)
        self.assertEqual(round(vector[1] * BEAMS), 17)
        for offset in [2, 17, 100]:
            for a, b in zip(vector, features(values[offset:] + values[:offset]), strict=True):
                self.assertAlmostEqual(a, b)
        self.assertEqual(Analyzer().analyze(laser_scan(values))["code"], "dropout")

    def test_known_perturbations_for_all_sites(self):
        analyzer = Analyzer()
        for name in LAYOUTS:
            scan = Site(layout=name).scan(Pose())
            for code in CLASSES:
                values = altered(scan, code, random.Random(99))
                with self.subTest(name=name, code=code):
                    response = analyzer.analyze(laser_scan(values))
                    self.assertEqual(response["code"], code)
                    self.assertEqual(response["engine"], "python")
                    self.assertGreaterEqual(response["score"], 0.25)
                    self.assertLessEqual(response["score"], 1)

    def test_incompatible_and_offline_frames(self):
        model = Analyzer()
        raw = laser_scan(Site().scan(Pose()))
        for kw in [
            dict(ranges=[None] * BEAMS),
            dict(ranges=[1, 2]),
            dict(range_max=10),
            dict(angle_increment=math.pi / BEAMS),
        ]:
            with self.assertRaises(ValueError):
                model.analyze(dict(raw, **kw))
        with self.assertRaises(ValueError):
            Analyzer("external")

    def test_station_diagnostic_never_overwrites_measurements(self):
        with Host(Journal()) as host:
            station = Station(host, Copilot({}))
            c = dict(client="test-001")
            previous = station.call("/api/state", c)
            data = laser_scan([1.0] * 180)
            result = station.call("/api/quality", dict(c, scan=data))
            self.assertEqual(result["code"], "stuck")
            self.assertEqual(station.call("/api/state", c), previous)
            with self.assertRaises(LookupError):
                host.call("/api/quality", dict(c, scan=data))
