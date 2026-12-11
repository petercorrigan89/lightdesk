"""The shared space model (27 Nov, Phase A): the vine's pixel map made from its design, every light's points in the
room, and the room plan carrying each light's height and a straight strip's length."""
import json
import math
import subprocess
import sys
import unittest

from lightdesk import space
from lightdesk.room import HEIGHTS, LENGTHS, clean
from tests.helpers import ROOT

VINE_MAP = json.loads((ROOT / "lightdesk" / "vinemap.json").read_text(encoding="utf-8"))
PITCH = 1 / VINE_MAP["per_metre"]


def dist(a, b) -> float:
    return math.dist(a, b)


class VineMapTest(unittest.TestCase):
    def test_the_map_is_up_to_date_with_the_design(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "virtual_room" / "vinemap.py"), "--check"],
                           capture_output=True, text=True, cwd=ROOT)
        if "no vine design" in (r.stdout + r.stderr).lower():
            self.skipTest("no vine design on this machine")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_counts_come_from_the_geometry(self):
        outs = VINE_MAP["outputs"]
        self.assertEqual([o["output"] for o in outs], [1, 2, 3, 4])
        self.assertEqual(sum(o["count"] for o in outs), len(VINE_MAP["pixels"]))
        start = 0
        for o in outs:                                   # the outputs one after another, in wiring order
            self.assertEqual(o["start"], start)
            start += o["count"]
        self.assertEqual(outs[0]["fed"], "end")          # Out 1 fed at the top, where it meets Out 2

    def test_a_dot_walking_each_output_never_jumps(self):
        px = VINE_MAP["pixels"]
        for o in VINE_MAP["outputs"]:
            for k in range(o["start"], o["start"] + o["count"] - 1):
                self.assertLess(dist(px[k], px[k + 1]), PITCH * 1.6, f"{o['path']}: pixel {k} to {k + 1}")

    def test_each_fork_starts_beside_the_pixel_it_grows_from(self):
        zones = {z["name"]: z for z in VINE_MAP["zones"]}
        px = VINE_MAP["pixels"]
        for z in VINE_MAP["zones"][1:]:
            parent, at = z["from"]
            lo, hi = sorted(zones[parent]["pixels"])
            self.assertTrue(lo <= at <= hi, z["name"])
            self.assertLess(dist(px[z["pixels"][0]], px[at]), 0.15, z["name"])

    def test_out_1_flows_from_its_free_end_to_the_join(self):
        z = VINE_MAP["zones"][0]
        out1 = VINE_MAP["outputs"][0]
        first, last = out1["start"], out1["start"] + out1["count"] - 1
        self.assertEqual(z["pixels"], [last, first])     # wired from the top: its free end is its last pixel
        out2 = VINE_MAP["outputs"][1]
        self.assertLess(dist(VINE_MAP["pixels"][first], VINE_MAP["pixels"][out2["start"]]), 0.15)

    def test_dark_pixels_are_counted_inside_the_strip(self):
        n = len(VINE_MAP["pixels"])
        for d in VINE_MAP["dark"]:
            lo, hi = (d, d) if isinstance(d, int) else d
            self.assertTrue(0 <= lo <= hi < n)


class SpaceTest(unittest.TestCase):
    def test_apply_maps_fills_a_mapped_light_and_is_idempotent(self):
        cfg = {"lights": [{"id": "vine", "map": "vinemap.json"}, {"id": "bar", "pixels": 108}]}
        space.apply_maps(cfg)
        vine = cfg["lights"][0]
        self.assertEqual(vine["pixels"], len(VINE_MAP["pixels"]))
        self.assertEqual(vine["zones"], VINE_MAP["zones"])
        self.assertEqual(vine["dark"], VINE_MAP["dark"])
        self.assertEqual(cfg["lights"][1], {"id": "bar", "pixels": 108})
        again = json.loads(json.dumps(cfg))
        self.assertEqual(space.apply_maps(again), cfg)

    def test_a_hand_value_that_disagrees_with_the_map_is_refused(self):
        with self.assertRaises(ValueError):
            space.apply_maps({"lights": [{"id": "vine", "map": "vinemap.json", "pixels": 201}]})

    def test_a_map_outside_the_desk_folder_is_refused(self):
        for bad in ("../lights.json", "nope.json", "vinemap"):
            with self.assertRaises(ValueError):
                space.load_map(bad)

    def test_points_for_a_bulb_a_straight_strip_and_a_mapped_light(self):
        plan = clean({"lights": {"bar": {"x": 2.0, "y": 0.3, "mount": "floor"}, "sconceL": {"x": 0.1, "y": 3}}},
                     ["bar", "sconceL"])
        lights = [{"id": "bar", "pixels": 4}, {"id": "sconceL"}, {"id": "vine", "map": "vinemap.json"},
                  {"id": "elsewhere"}]
        pts = space.points(plan, lights)
        self.assertEqual(pts["sconceL"], [[0.1, 3, HEIGHTS["sconceL"]]])
        L = LENGTHS["bar"]
        self.assertEqual([p[0] for p in pts["bar"]], [round(2.0 - L / 2 + (k + 0.5) * L / 4, 4) for k in range(4)])
        lights[0]["reverse"] = True
        self.assertEqual([p[0] for p in space.points(plan, lights)["bar"]][::-1], [p[0] for p in pts["bar"]])
        self.assertEqual(len(pts["vine"]), len(VINE_MAP["pixels"]))
        self.assertNotIn("elsewhere", pts)


class PlanHeightsTest(unittest.TestCase):
    def test_heights_and_lengths_come_from_the_plan_else_the_defaults(self):
        got = clean({"lights": {"island": {"x": 1, "y": 1}, "bar": {"x": 1, "y": 1, "z": 0.1, "length": 0.9},
                                "lamp": {"x": 1, "y": 1, "mount": "table"}}}, ["island", "bar", "lamp"])["lights"]
        self.assertEqual(got["island"]["z"], HEIGHTS["island"])
        self.assertEqual((got["bar"]["z"], got["bar"]["length"]), (0.1, 0.9))
        self.assertEqual(got["lamp"]["z"], 0.75)
        self.assertNotIn("length", got["island"])

    def test_a_plan_sent_without_heights_keeps_the_ones_it_had(self):
        before = clean({"lights": {"bar": {"x": 1, "y": 1, "z": 0.2, "length": 1.0}}}, ["bar"])
        after = clean({"lights": {"bar": {"x": 2, "y": 1}}}, ["bar"], before)["lights"]["bar"]
        self.assertEqual((after["x"], after["z"], after["length"]), (2, 0.2, 1.0))

    def test_a_light_moved_to_another_mount_takes_that_mounts_height(self):
        before = clean({"lights": {"lamp": {"x": 1, "y": 1, "mount": "ceiling", "z": 2.3}}}, ["lamp"])
        after = clean({"lights": {"lamp": {"x": 1, "y": 1, "mount": "table"}}}, ["lamp"], before)["lights"]["lamp"]
        self.assertEqual(after["z"], 0.75)

    def test_a_plan_without_heights_is_written_back_with_them_once(self):
        import tempfile
        from pathlib import Path
        from lightdesk.files import wait_saved
        from lightdesk.room import Room
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "room.json"
            p.write_text(json.dumps({"width": 5, "depth": 4, "lights": {
                "island": {"x": 1.1, "y": 2.4, "mount": "ceiling"}, "bar": {"x": 3.5, "y": 0.1, "mount": "floor"},
                "lamp": {"x": 0.4, "y": 0.4, "mount": "floor", "z": 0.3}}}))
            Room(p, ["island", "bar", "hall"])           # lamp off the plan for now, hall on it but never placed
            wait_saved(5)
            saved = json.loads(p.read_text())["lights"]
            self.assertEqual(saved.pop("lamp"), {"x": 0.4, "y": 0.4, "mount": "floor", "z": 0.3})   # kept as it was
            self.assertNotIn("hall", saved)              # only heights are added: no made-up places
            self.assertEqual(saved["island"], {"x": 1.1, "y": 2.4, "mount": "ceiling", "z": HEIGHTS["island"]})
            self.assertEqual(saved["island"]["z"], HEIGHTS["island"])
            self.assertEqual(saved["bar"]["length"], LENGTHS["bar"])
            saved["island"]["z"] = 1.62                  # a height set on the plan is the one used from then on
            p.write_text(json.dumps({"width": 5, "depth": 4, "lights": saved}))
            before = p.stat().st_mtime_ns
            self.assertEqual(Room(p, ["island", "bar"]).data["lights"]["island"]["z"], 1.62)
            wait_saved(5)
            self.assertEqual(p.stat().st_mtime_ns, before)   # a complete plan isn't rewritten


if __name__ == "__main__":
    unittest.main()
