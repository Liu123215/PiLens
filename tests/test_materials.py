"""Check the single-car catalogue used by the console and the printed estimates."""

import json
import unittest
from pathlib import Path

from robot.station import assets


class MaterialsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = json.loads(assets()["/bom.json"][0])

    def test_catalog_and_spreadsheet_cells(self):
        guide = (Path(__file__).resolve().parents[1] / "robot" / "BOM.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(len(self.items), 59)
        self.assertEqual(len(self.items), len({r["编号"] for r in self.items}))
        for r in self.items:
            with self.subTest(part=r["编号"]):
                self.assertRegex(r["编号"], r"^[A-Z][0-9]{2}$")
                self.assertIn(r["阶段"][0], "0123X")
                self.assertTrue(r["物料"] and r["规格与接口"] and r["到货核对"])
                self.assertIn(f"| {r['编号']} | {r['物料']}", guide)
                self.assertIn(f"| {r['规格与接口']} | {r['到货核对']} |", guide)
                self.assertGreater(int(r["数量"]), 0)
                self.assertTrue(0 <= int(r["默认已有"]) <= int(r["数量"]))
                self.assertTrue(0 <= int(r["单价下限"]) <= int(r["单价上限"]))
                for value in r.values():
                    self.assertFalse(value.lstrip().startswith(("=", "+", "-", "@")))

    def test_no_double_charging(self):
        index = {r["编号"]: r for r in self.items}
        self.assertEqual(sum(bool(r["随套编号"]) for r in self.items), 15)
        for r in self.items:
            if parent := r["随套编号"]:
                self.assertEqual(index[parent]["阶段"], r["阶段"])
                self.assertFalse(index[parent]["随套编号"])
                self.assertGreater(int(index[parent]["单价下限"]), 0)
                self.assertEqual(int(r["单价上限"]), 0)
                self.assertEqual(int(r["默认已有"]), 0)

    def test_reference_budgets(self):
        estimates = [
            ("0", 0, 0),
            ("1", 845, 1580),
            ("2", 625, 1380),
            ("3", 2622, 7230),
            ("X", 650, 1930),
        ]
        for stage, low, high in estimates:
            selected = [r for r in self.items if r["阶段"][0] == stage and not r["随套编号"]]
            for field, total in [("单价下限", low), ("单价上限", high)]:
                self.assertEqual(
                    sum((int(r["数量"]) - int(r["默认已有"])) * int(r[field]) for r in selected),
                    total,
                )
        base = [r for r in self.items if r["阶段"][0] != "X" and not r["随套编号"]]
        self.assertEqual(len(base), 36)
        self.assertEqual(
            {r["编号"] for r in base if int(r["默认已有"])}, {"M01", "M02", "M04", "A01"}
        )
        for field, total in [("单价下限", 6992), ("单价上限", 15750)]:
            self.assertEqual(sum(int(r["数量"]) * int(r[field]) for r in base), total)
