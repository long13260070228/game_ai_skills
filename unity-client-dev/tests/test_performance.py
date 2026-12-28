"""No device measurements here. Use deterministic numbers to test comparison semantics."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from perf_compare import compare, template
from quality_review import quality, specialist_routes


class PerformanceTests(unittest.TestCase):
    """Do not confuse incompatible runs, missing data and measured zero."""

    def setUp(self):
        self.before = template()
        self.before.update(build="fixture-1", evidence="synthetic-left")
        self.before["conditions"] = {k: "fixture" for k in self.before["conditions"]}
        self.before["phases"]["first"] = [dict(open_ms=100, gc_bytes=0, frame_ms=list(range(1, 21))),
                                           dict(open_ms=120, gc_bytes=0, frame_ms=list(range(3, 23)))]
        self.after = deepcopy(self.before)
        self.after.update(build="fixture-2", evidence="synthetic-right")
        self.after["phases"]["first"] = [dict(open_ms=55, gc_bytes=24, frame_ms=[10, 10])]

    def test_medians_p95_and_zeros(self):
        result = compare(self.before, self.after)
        first = result["phases"]["first"]
        self.assertEqual(first["samples"], [2, 1])
        values = first["metrics"]
        self.assertEqual(values["open_ms"]["percent"], -50)
        self.assertEqual(values["p95_ms"]["before"], 20)
        self.assertIsNone(values["gc_bytes"]["percent"])
        self.assertIsNone(values["draw_calls"])
        self.assertIsNone(result["phases"]["repeat"]["metrics"]["open_ms"])

    def test_incomparable_or_blank(self):
        self.after["conditions"]["dataset"] = "different reward count"
        with self.assertRaisesRegex(ValueError, "dataset"):
            compare(self.before, self.after)
        with self.assertRaises(ValueError):
            compare(template(), template())

    def test_invalid_values(self):
        for bad in (-1, True, float("inf"), float("nan"), "10"):
            self.after["phases"]["first"][0]["open_ms"] = bad
            with self.assertRaises(ValueError):
                compare(self.before, self.after)
        self.before["phases"]["first"][0].pop("gc_bytes")
        with self.assertRaisesRegex(ValueError, "gc_bytes"):
            compare(self.before, self.after)

    def test_duplicate_occurrences_and_deferred_calls(self):
        cost = dict(owner="T", method="Update", site="a.cs:2", group="cost", detail="new Box",
                    label="", loop=False, deferred=False)
        old = dict(methods=[dict(name="Update", id="Update", digest="a")], types=[], calls=[], findings=[cost])
        now = deepcopy(old)
        now["findings"].extend([dict(cost, site="a.cs:3"), dict(cost, deferred=True, site="a.cs:4")])
        groups = quality(now, old)
        self.assertEqual(sum("新增" in r["context"] for r in groups["高频与循环候选"]), 1)
        self.assertEqual(len(groups["其他性能线索"]), 1)
        self.assertIn("回调", groups["其他性能线索"][0]["context"])

    def test_specialists_are_scoped_suggestions(self):
        index = {"findings": [dict(group="cost", detail="Image.sprite=", site="a.cs:5")]}
        routes = specialist_routes(index)
        self.assertEqual({r["skill"] for r in routes}, {"unity-resource-audit", "ugui-static-performance"})
        self.assertFalse(any(r["ran"] for r in routes))
        self.assertFalse(specialist_routes({"findings": []}))
