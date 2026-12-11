"""The virtual room's vine design (tools/virtual_room/design.py) and the room it is drawn in: a design is kept with
every LED's place, checked, and never lost to a slip (history); wall photos are only photos; the room fits under the
ceiling Peter measured."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import housefiles
from lightdesk.room import HEIGHTS
from tools.virtual_room import design, wallfit

ROOT = Path(__file__).resolve().parent.parent
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def a_path(name="Vine 1", n=3):
    return {"name": name, "wall_points": [[4.6, 1.3], [5.5, 1.6], [8.5, 1.2]],
            "settings": {"by": "spacing", "per_metre": 10, "size_mm": 8, "glow": 0.4, "reverse": False, "smooth": True},
            "length": 4.21, "leds": [[4.488, 0.1 + i * 0.1, 1.3] for i in range(n)]}


class DesignFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = design.Design(Path(self.tmp.name) / "design")

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_until_drawn(self):
        self.assertEqual(self.d.load()["paths"], [])

    def test_kept_with_every_led_place(self):
        self.d.save({"paths": [a_path(n=5)], "photos": {"dj": {"left": 0, "width": 3.57}}})
        got = self.d.load()
        self.assertEqual(got["version"], 1)
        self.assertEqual(got["units"], "metres")
        self.assertIn("x along the TV wall", got["axes"])
        self.assertEqual(len(got["paths"][0]["leds"]), 5)
        self.assertEqual(got["paths"][0]["leds"][0], [4.488, 0.1, 1.3])
        self.assertEqual(got["photos"]["dj"], {"left": 0, "width": 3.57})

    def test_history_at_the_first_save_then_every_five_minutes(self):
        kept = lambda: len(list(self.d.history.glob("vine-*.json")))
        self.d.save({"paths": [a_path("Vine 0")]})                      # nothing to keep yet
        self.assertEqual(kept(), 0)
        clock = [1000.0]
        with mock.patch.object(design.time, "monotonic", lambda: clock[0]):
            self.d.save({"paths": [a_path("Vine 1")]})                  # the first change this run: kept
            self.assertEqual(kept(), 1)
            for k in range(2, 40):                                      # autosaves half a second apart: not kept
                clock[0] += 0.5
                self.d.save({"paths": [a_path(f"Vine {k}")]})
            self.assertEqual(kept(), 1)
            clock[0] += design.HISTORY_EVERY
            self.d.save({"paths": [a_path("Vine 99")]})
            self.assertEqual(kept(), 2)
            self.d.save({"paths": [a_path("Vine 99")]})                 # the same again: nothing new
            self.assertEqual(kept(), 2)
        again = design.Design(self.d.root)                              # the room started again: the first save keeps one
        again.save({"paths": [a_path("Vine 100")]})
        self.assertEqual(kept(), 3)

    def test_malformed_or_too_big_is_refused_not_cut(self):
        for bad in ({"paths": ["not a path"]}, {"paths": [{**a_path(), "settings": ["x"]}]}, {"paths": "x"},
                    {"paths": [a_path()] * (design.MAX_PATHS + 1)},
                    {"paths": [{**a_path(), "wall_points": [[5, 1]] * (design.MAX_POINTS + 1)}]},
                    {"paths": [], "photos": ["dj"]}):
            with self.assertRaises(ValueError):
                design.check(bad)

    def test_photo_size_never_below_ten_cm(self):
        got = design.check({"paths": [], "photos": {"dj": {"left": 0, "width": -2, "height": 0}}})["photos"]["dj"]
        self.assertEqual((got["width"], got["height"]), (design.MIN_SIZE, design.MIN_SIZE))

    def test_the_walls_it_was_drawn_round_are_kept(self):
        """`run` (the walls `s` was measured round) is kept, so the page can carry a design over when the walls are
        redrawn; anything that isn't a list of walls is refused."""
        run = [["tv", 3.785], ["dj", 4.216], ["tiger", 1.5]]
        self.assertEqual(design.check({"paths": [], "run": run})["run"], run)
        self.assertNotIn("run", design.check({"paths": []}))
        for bad in ([["TV wall!", 1]], [["tv", 99]], "tv", [["tv"]]):
            with self.assertRaises((ValueError, TypeError)):
                design.check({"paths": [], "run": bad})

    def test_history_is_trimmed(self):
        for k in range(design.KEEP + 5):
            (self.d.history / f"vine-2026{k:06d}.json").write_text("{}")
        self.d.save({"paths": [a_path("a")]})
        self.d.save({"paths": [a_path("b")]})
        self.assertEqual(len(list(self.d.history.glob("vine-*.json"))), design.KEEP)

    def test_nonsense_is_refused_and_the_design_kept(self):
        self.d.save({"paths": [a_path()]})
        bad = a_path()
        bad["leds"] = [[999, 0, 0]]
        with self.assertRaises(ValueError):
            self.d.save({"paths": [bad]})
        with self.assertRaises(ValueError):
            self.d.save(["not", "a", "design"])
        self.assertEqual(self.d.load()["paths"][0]["leds"][0], [4.488, 0.1, 1.3])

    def test_only_known_settings_and_short_names(self):
        p = a_path("x" * 500)
        p["settings"]["Evil Key"] = 1
        p["settings"]["glow"] = 0.5
        p["settings"]["blob"] = "y" * 500
        got = design.check({"paths": [p]})["paths"][0]
        self.assertEqual(len(got["name"]), 60)
        self.assertNotIn("Evil Key", got["settings"])
        self.assertNotIn("blob", got["settings"])
        self.assertEqual(got["settings"]["glow"], 0.5)

    def test_photos_are_only_photos(self):
        self.assertEqual(self.d.save_photo("dj", JPEG).name, "dj.jpg")
        self.assertEqual(self.d.save_photo("dj", PNG).name, "dj.png")    # a new one replaces the old
        self.assertEqual([f.name for f in self.d.walls.iterdir()], ["dj.png"])
        self.assertEqual(set(self.d.photos()), {"dj"})
        with self.assertRaises(ValueError):
            self.d.save_photo("dj", b"<script>not a photo</script>")
        with self.assertRaises(ValueError):
            self.d.save_photo("../secrets", JPEG)
        self.assertIsNone(self.d.photo("../secrets"))
        self.d.remove_photo("dj")
        self.assertEqual(self.d.photos(), {})

    def test_photos_folder_is_made_before_it_is_opened(self):
        """Never opens a real window: the opener is a stand-in."""
        import shutil
        shutil.rmtree(self.d.walls)
        opened = []
        with mock.patch.object(design.os, "startfile", side_effect=AssertionError("opened a real window"), create=True):
            got = self.d.open_photos_folder(opener=lambda p: opened.append((p, p.is_dir())))
        self.assertEqual(opened, [(self.d.walls, True)])
        self.assertEqual(got, self.d.walls)

    def test_a_photo_dropped_in_the_folder_is_found(self):
        (self.d.walls / "dining.jpeg").write_bytes(JPEG)
        self.assertEqual(self.d.photo("dining").name, "dining.jpeg")


class RoomUnderTheMeasuredCeiling(unittest.TestCase):
    """Peter measured the ceiling: 83 in (2.108 m) everywhere (27 Nov 2026). Everything in the room fits under it."""

    def setUp(self):
        self.m = wallfit.load_model()   # the walls' photos and frames placed by the fit to the tape
        self.H = self.m["ceiling"]["height"]

    def test_measured(self):
        self.assertAlmostEqual(self.H, 83 * 0.0254, places=3)
        walls = self.m["walls"]

        def up(wall, row):   # a photo row's height above the floor: 980 rows from bottom to bottom + height
            w = walls[wall]
            return w.get("bottom", 0) + w["height"] * (1 - row / 980)
        # The DJ wall's photo: its ceiling line (row 10) at the ceiling, and the eye painting's frame top (row 88.5)
        # at Peter's tape, 77 in from the floor (27 Nov 2026), each within 2 cm; the painting's box tops out there.
        self.assertAlmostEqual(up("dj", 10), self.H, delta=0.02)
        self.assertAlmostEqual(up("dj", 88.5), 77 * 0.0254, delta=0.02)
        eye = next(b for b in self.m["extras"]["list"] if isinstance(b, dict) and b["what"].startswith("large painting"))
        self.assertAlmostEqual(eye["from"] + eye["h"], 77 * 0.0254, delta=0.02)
        # no tape on the kitchen back wall's upper half: its top row is assumed the ceiling line. The TV wall's is
        # taped (the TV's top and bottom, 27 Nov 2026), and its top row lands within 2 cm of the ceiling.
        self.assertAlmostEqual(up("kitchenback", 0), self.H, places=3)
        self.assertAlmostEqual(up("tv", 0), self.H, delta=0.02)
        # The dining wall's photo is placed by the tape (27 Nov 2026): the forest frame from 53 1/4 in to 70 in, the
        # eye and roses frame from 55 1/2 in to 70 1/4 in, each edge within 1 cm.
        for key, low, high in (("forest photo", 53.25, 70), ("eye and roses", 55.5, 70.25)):
            f = next(b for b in self.m["extras"]["list"] if key in b["what"])
            self.assertAlmostEqual(f["from"], low * 0.0254, delta=0.01, msg=key)
            self.assertAlmostEqual(f["from"] + f["h"], high * 0.0254, delta=0.01, msg=key)
        self.assertLessEqual(set(self.m["walls"]) - {"_note"}, set(design.WALLS))
        # The kitchen counter is the island's height (Peter, 27 Nov 2026), back wall and far wall alike (one L of
        # counter), with every base cabinet under it reaching the worktop; the kitchen photo's worktop row (522.5)
        # sits there too.
        top = self.m["furniture"]["island_height"]
        boxes = [b for b in self.m["extras"]["list"] if isinstance(b, dict)]
        worktops = [b for b in boxes if "worktop" in b["what"]]
        bases = [b for b in boxes if b["what"].startswith(("kitchen lower cabinets", "kitchen far wall: corner base",
                                                            "kitchen far wall: narrow base"))]
        self.assertEqual((len(worktops), len(bases)), (3, 3))
        for wt in worktops:
            self.assertAlmostEqual(wt["from"] + wt["h"], top, places=3, msg=wt["what"])
        for b in bases:
            self.assertAlmostEqual(b["from"] + b["h"], top - 0.04, places=3, msg=b["what"])
        self.assertAlmostEqual(up("kitchenback", 522.5), top, delta=0.002)

    def ring(self):
        return [p for _, p in self.m["outline"]["walls"]]

    def inside(self, x, y, slack=0.012):
        """Inside the outline (or within `slack` of a wall: art hangs on it)."""
        ring, n, hit = self.ring(), len(self.ring()), False
        for i in range(n):
            (ax, ay), (bx, by) = ring[i], ring[(i + 1) % n]
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                hit = not hit
            dx, dy = bx - ax, by - ay
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            if ((x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2) ** 0.5 <= slack:
                return True
        return hit

    def test_the_walls_are_drawn_as_measured(self):
        """Peter's tape (16 Nov 2026): TV wall 149 in, DJ wall 166, dining wall 116 to the peninsula, the kitchen's back
        wall 155 on, the hallway 157 long and 38 wide; the jog 14 (17 Nov); the tiger wall (taped 59) carries the 2.5 in
        misclosure (27 Nov, see test_tiger_wall_is_as_taped). The ring closes, faces in
        (the room on each wall's left) and the floor pieces tile it exactly."""
        IN = 0.0254
        walls = self.m["outline"]["walls"]
        ids = [w for w, _ in walls]
        self.assertEqual(ids[0], "tv", "the strip starts at the TV wall's left corner")
        self.assertLessEqual(set(ids), set(design.WALLS))
        pts = self.ring()
        length = {ids[i]: math.dist(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))}
        for wid, inches in (("tv", 149), ("dj", 166), ("dining", 116), ("kitchenback", 155), ("hallnear", 157),
                            ("jog", 14)):
            self.assertAlmostEqual(length[wid], inches * IN, delta=0.003, msg=wid)
        self.assertAlmostEqual(length["hallend"], 38 * IN, delta=0.003)
        self.assertEqual(pts[ids.index("dj")], [self.m["plan_fix"]["width"], 0])
        self.assertEqual(pts[ids.index("dining")], [self.m["plan_fix"]["width"], self.m["plan_fix"]["depth"]])
        shoelace = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                       for i in range(len(pts))) / 2
        self.assertGreater(shoelace, 0, "round the room with the room on each wall's left")

        def area(q):
            return abs(sum(q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1] for i in range(4))) / 2
        out = self.m["outline"]
        tiles = out["floor"] + out["hall_floor"]
        self.assertAlmostEqual(sum(area(q) for q in tiles), shoelace, places=6, msg="the floor pieces cover it all")
        for q in tiles:
            cx, cy = sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4
            self.assertTrue(self.inside(cx, cy, 0), q)
        mouth = out["hallway"]
        self.assertEqual([mouth["from"], mouth["y"]], pts[ids.index("hallfar")], "the mouth starts on the far wall's line")
        self.assertEqual([mouth["to"], mouth["y"]], pts[ids.index("tiger")], "and ends at the tiger wall's far end")
        for q in out["hall_floor"]:
            self.assertLessEqual(max(p[1] for p in q), mouth["y"] + 1e-9, "the hallway is beyond its mouth")
        for q in out["floor"]:
            self.assertGreaterEqual(min(p[1] for p in q), mouth["y"] - 1e-9, "the room is this side of it")

    def test_the_kitchen_far_wall_runs_straight_on_into_the_hallway(self):
        """Peter, 17 Nov: the far wall (stove, fridge) and the hallway's wall are one: no step where they meet. It runs from
        the kitchen's far corner (the back wall's 116 + 155 in) at the hallway's 38 in from its panel-box side, which
        stays parallel to it (the tape doesn't close square: room_model.json outline _note)."""
        IN = 0.0254
        walls = self.m["outline"]["walls"]
        ids, pts = [w for w, _ in walls], self.ring()
        self.assertNotIn("kitchenend", ids)
        self.assertEqual(ids[ids.index("kitchen") + 1], "hallfar")
        corner, mouth, end = pts[ids.index("kitchen")], pts[ids.index("hallfar")], pts[ids.index("hallend")]
        self.assertAlmostEqual(corner[0], 3.785 - 271 * IN, delta=0.001)
        self.assertEqual(corner[1], 4.216)
        ux, uy = mouth[0] - corner[0], mouth[1] - corner[1]
        vx, vy = end[0] - corner[0], end[1] - corner[1]
        self.assertLess(abs(ux * vy - uy * vx) / math.hypot(ux, uy) / math.hypot(vx, vy), math.sin(math.radians(0.02)),
                        "one straight line")
        near0, near1 = pts[ids.index("hallnear")], pts[ids.index("tiger")]
        wx, wy = near1[0] - near0[0], near1[1] - near0[1]
        self.assertLess(abs(wx * vy - wy * vx) / math.hypot(wx, wy) / math.hypot(vx, vy), math.sin(math.radians(0.05)),
                        "the hallway's two sides are parallel")
        for p in (near0, near1):     # 38 in apart all the way
            across = abs((p[0] - corner[0]) * vy - (p[1] - corner[1]) * vx) / math.hypot(vx, vy)
            self.assertAlmostEqual(across, 38 * IN, delta=0.003)
        lean = math.degrees(math.atan2(vx, -vy))
        self.assertTrue(0 < lean < 12, f"off square by {lean:.1f} degrees, towards the room as it nears the hallway")

    def test_the_hallway_lights_are_where_peters_tape_has_them(self):
        """Peter's tape (27 Nov 2026), along the hallway's panel-box wall from its mouth (the tiger wall's end): sconce 1
        at 30.5 in, sconce 2 at 131.5 in, the Striated lamp at 153 in and 6 in out from the wall. The sconces stand
        0.07 m out from the wall (their depth, a guess) and face straight out from it into the hallway. Every sconce is
        centred 67.5 in off the floor (the living room's on the plan, kept to the cm); the lamp's bulb is at 45 in."""
        IN = 0.0254
        ids, pts = [w for w, _ in self.m["outline"]["walls"]], self.ring()
        mouth, end = pts[ids.index("tiger")], pts[ids.index("hallnear")]
        length = math.dist(mouth, end)
        ux, uy = (end[0] - mouth[0]) / length, (end[1] - mouth[1]) / length
        out = (uy, -ux)                              # into the hallway, square to the wall

        def along_and_out(x, y):
            dx, dy = x - mouth[0], y - mouth[1]
            return dx * ux + dy * uy, dx * out[0] + dy * out[1]

        for lid, inches in (("hall1", 30.5), ("hall2", 131.5)):
            spec = self.m["lights"][lid]
            a, o = along_and_out(spec["x"], spec["y"])
            self.assertAlmostEqual(a, inches * IN, delta=0.002, msg=lid)
            self.assertAlmostEqual(o, 0.07, delta=0.002, msg=lid)
            self.assertAlmostEqual(spec["facing"][0], out[0], delta=0.001, msg=lid)
            self.assertAlmostEqual(spec["facing"][1], out[1], delta=0.001, msg=lid)
            self.assertAlmostEqual(spec["height"], 67.5 * IN, places=4, msg=lid)
        for lid in ("sconceL", "sconceR"):
            self.assertEqual(HEIGHTS[lid], round(67.5 * IN, 2), lid)
            self.assertEqual(json.loads((housefiles.path("room.json")).read_text())["lights"][lid]["z"], HEIGHTS[lid], lid)
        lamp = next(lp for lp in self.m["lamps"]["list"] if lp["name"] == "Striated")
        a, o = along_and_out(lamp["x"], lamp["y"])
        self.assertAlmostEqual(a, 153 * IN, delta=0.002)
        self.assertAlmostEqual(o, 6 * IN, delta=0.002)
        self.assertAlmostEqual(lamp["height"], 45 * IN, places=3)
        self.assertLess(lamp["y"], self.m["outline"]["hallway"]["y"], "in the hallway")

    def test_the_plan_before_the_tape_is_drawn_as_the_pi_has_it_now(self):
        """A copy of the plan from before (4.5 m wide; 3.57 m, then 4.24 m deep) is drawn with the Pi's corrected values
        (room-json-corrections, 17 Nov): DJ-wall things keep their distance from the DJ wall, TV-wall things where the
        photo has them. A plan already at 4.216 m is used as it is."""
        from tools.virtual_room import server
        # (the repository's room.json was this plan until it became the Pi's mirror, 30 Nov 2026; kept as test data)
        first = json.loads((ROOT / "tests" / "data" / "room-before-the-tape.json").read_text(encoding="utf-8"))
        self.assertEqual((first["width"], first["depth"]), (4.5, 3.57))
        after_first_fix = json.loads(json.dumps(first))
        after_first_fix["depth"] = 4.24
        for plan in (first, after_first_fix):
            fixed = server.fix_plan(plan, self.m)
            self.assertEqual((fixed["width"], fixed["depth"]), (3.785, 4.216))
            kinds = {it["kind"]: it for it in fixed["items"]}
            sofa, isl = kinds["sofa"], kinds["island"]
            self.assertAlmostEqual(3.785 - (sofa["x"] + sofa["w"] / 2), 0.91, places=2)
            self.assertAlmostEqual(3.785 - (sofa["x"] - sofa["w"] / 2), 2.30, places=2)
            self.assertAlmostEqual(sofa["y"] + sofa["h"] / 2, 4.216, places=3, msg="futon against the back wall")
            self.assertAlmostEqual(isl["y"] + isl["h"] / 2, 4.216, places=3, msg="the counter touches the back wall")
            self.assertAlmostEqual(3.785 - (isl["x"] + isl["w"] / 2), 116 * 0.0254, delta=0.01)   # the dining wall's length
            self.assertEqual([it["x"] for it in fixed["items"] if it["kind"] == "speaker"], [2.35, 3.30])
            lamps = {it["name"]: it["x"] for it in fixed["items"] if it["kind"] == "lamp"}
            self.assertEqual(lamps, {"Bounty": 1.98, "Geenie": 3.615})
            # the Pi's values, then the tape newer than the Pi's plan over them (27 Nov 2026)
            self.assertEqual((kinds["tv"]["x"], kinds["tv"]["w"]), (3.083, 1.2383))
            L = fixed["lights"]
            self.assertEqual((L["sconceL"]["x"], L["sconceR"]["x"], L["bar"]["x"]), (0.1905, 2.0447, 3.083))
            for lid in ("island", "island2"):
                self.assertEqual(L[lid]["x"], 0.356)
            self.assertIs(server.fix_plan(fixed, self.m), fixed, "a plan at the measured depth is used as it is")
        self.assertEqual((first["width"], first["depth"]), (4.5, 3.57), "the plan given is not changed")

    def test_nothing_stands_outside_the_walls(self):
        for e in self.m["extras"]["list"]:
            c, s = math.cos(math.radians(e.get("turn", 0))), math.sin(math.radians(e.get("turn", 0)))
            for sx in (-1, 1):
                for sy in (-1, 1):
                    u, v = sx * e["w"] / 2, sy * e["d"] / 2      # turned: its w side from along x towards along y
                    self.assertTrue(self.inside(e["x"] + u * c - v * s, e["y"] + u * s + v * c), e["what"])
        for lid, spec in self.m["lights"].items():
            if "x" in spec:
                self.assertTrue(self.inside(spec["x"], spec["y"], 0), lid)
                self.assertLess(spec["y"], self.m["outline"]["hallway"]["y"], f"{lid} is in the hallway")
        for lp in self.m["lamps"]["list"]:
            self.assertTrue(self.inside(lp["x"], lp["y"], 0), lp["name"])
        for name, v in self.m["views"].items():
            if isinstance(v, dict) and name != "above":
                self.assertTrue(self.inside(v["eye"][0], v["eye"][2], 0), name)

    def footprint(self, e):
        """The corners, edge middles and middle of an extras box on the floor, turned as it stands."""
        c, s = math.cos(math.radians(e.get("turn", 0))), math.sin(math.radians(e.get("turn", 0)))
        return [(e["x"] + a * e["w"] / 2 * c - b * e["d"] / 2 * s, e["y"] + a * e["w"] / 2 * s + b * e["d"] / 2 * c)
                for a in (-1, 0, 1) for b in (-1, 0, 1)]

    def test_nothing_stands_in_the_hallways_mouth(self):
        """17 Nov: the fridge had been left across the hallway's mouth. Nothing on the floor stands in the mouth or in
        the 0.6 m of room in front of it; the bedroom door in the far wall has the same 0.6 m clear in front."""
        mouth = self.m["outline"]["hallway"]
        for e in self.m["extras"]["list"]:
            if e.get("from", 0) > 0.05:
                continue
            for x, y in self.footprint(e):
                self.assertFalse(mouth["from"] + 0.01 < x < mouth["to"] - 0.01 and mouth["y"] - 0.01 < y < mouth["y"] + 0.6,
                                 e["what"])
        door = next(e for e in self.m["extras"]["list"] if e["what"].startswith("bedroom door"))
        c, s = math.cos(math.radians(door["turn"])), math.sin(math.radians(door["turn"]))
        for e in self.m["extras"]["list"]:
            if e is door or e.get("from", 0) > 0.05:
                continue
            for x, y in self.footprint(e):
                dx, dy = x - door["x"], y - door["y"]
                out, along = dx * c + dy * s, -dx * s + dy * c          # out from the wall, along it
                self.assertFalse(0.02 < out < 0.6 and abs(along) < door["d"] / 2, e["what"])

    def test_the_far_wall_reads_as_in_the_photos(self):
        """From the back wall's corner: corner base, stove, narrow base, fridge, wall, the bedroom door, prints. Each
        stands with its back on the far wall (the fridge too, not out in the room)."""
        ids, pts = [w for w, _ in self.m["outline"]["walls"]], self.ring()
        (ax, ay), (bx, by) = pts[ids.index("kitchen")], pts[ids.index("hallfar")]
        L = math.dist((ax, ay), (bx, by))
        ux, uy = (bx - ax) / L, (by - ay) / L
        order = []
        for e in self.m["extras"]["list"]:
            if abs(e.get("turn", 0) - self.far_wall_turn()) > 0.01:
                continue
            back = min(abs((x - ax) * uy - (y - ay) * ux) for x, y in self.footprint(e))
            self.assertLess(back, 0.005, f"{e['what']} stands off the far wall")
            order.append(((e["x"] - ax) * ux + (e["y"] - ay) * uy, e["what"].split(",")[0].split(":")[-1].strip()))
        seq = [w for _, w in sorted(order) if w.split()[0] in ("stove", "fridge", "bedroom", "large")]
        self.assertEqual([w.split()[0] for w in seq], ["stove", "fridge", "bedroom", "large"])

    def test_the_peninsula_is_as_taped(self):
        """Peter, 17 Nov: the peninsula is 84.5 in long, from the back wall into the room. Drawn so over the Pi's plan
        (1.67 m) until the Pi has it, and then the plan is used as it is."""
        from tools.virtual_room import server
        pi = {"width": 3.785, "depth": 4.216, "lights": {},
              "items": [{"kind": "island", "x": 0.38, "y": 3.381, "w": 0.91, "h": 1.67}]}
        fixed = server.fix_plan(pi, self.m)
        isl = fixed["items"][0]
        self.assertAlmostEqual(isl["h"], 84.5 * 0.0254, places=3)
        self.assertAlmostEqual(isl["y"] + isl["h"] / 2, 4.216, places=3)
        self.assertEqual(pi["items"][0]["h"], 1.67, "the plan given is not changed")
        self.assertIs(server.fix_plan(fixed, self.m), fixed, "once the plan has it, it is used as it is")
        later = json.loads(json.dumps(pi))
        later["items"][0].update(y=3.1, h=2.232)
        self.assertIs(server.fix_plan(later, self.m), later, "a later re-measure on the Pi wins")

    def test_tv_wall_lights_and_lantern_are_as_taped(self):
        """Peter, 27 Nov 2026: the TV, the bar under it (60.25 in long), the sconces, the lantern and the sofa's dome,
        drawn so over the Pi's plan until the Pi has them; a later re-measure on the Pi wins."""
        from tools.virtual_room import server
        pi = json.loads(json.dumps({"width": 3.785, "depth": 4.216,
                                    "items": [{"kind": "tv", "x": 2.81, "y": 0.06, "w": 1.15, "h": 0.1}],
                                    "lights": {"sconceL": {"x": 0.04, "y": 0.07}, "sconceR": {"x": 1.87, "y": 0.07},
                                               "bar": {"x": 2.81, "y": 0.09, "length": 1.12},
                                               "island": {"x": 0.38, "y": 3.091}, "island2": {"x": 0.38, "y": 2.971},
                                               "ceiling1": {"x": 2.83, "y": 1.25}, "ceiling2": {"x": 2.79, "y": 1.36},
                                               "ceiling3": {"x": 2.89, "y": 1.33}}}))
        fixed = server.fix_plan(pi, self.m)
        tv, L = fixed["items"][0], fixed["lights"]
        IN = 0.0254
        self.assertAlmostEqual(tv["x"] - tv["w"] / 2, 97 * IN, places=3)
        self.assertAlmostEqual(tv["x"] + tv["w"] / 2, 145.75 * IN, places=3)
        self.assertAlmostEqual(L["sconceL"]["x"], 7.5 * IN, places=4)
        self.assertAlmostEqual(L["sconceR"]["x"], 80.5 * IN, places=4)
        self.assertEqual(L["bar"]["x"], tv["x"])
        self.assertAlmostEqual(L["bar"]["length"], 60.25 * IN, delta=0.0001)
        lantern = ((L["island"]["x"] + L["island2"]["x"]) / 2, (L["island"]["y"] + L["island2"]["y"]) / 2)
        self.assertAlmostEqual(3.785 - lantern[0], 135 * IN, places=3)              # from the DJ wall
        self.assertAlmostEqual(4.216 - lantern[1], 62.5 * IN, places=3)             # from the kitchen's back wall
        dome = [sum(L[f"ceiling{i}"][k] for i in (1, 2, 3)) / 3 for k in ("x", "y")]
        self.assertAlmostEqual(3.785 - dome[0], 54 * IN, places=3)
        self.assertAlmostEqual(dome[1], 82.5 * IN, places=3)
        self.assertEqual(pi["lights"]["sconceL"]["x"], 0.04, "the plan given is not changed")
        self.assertIs(server.fix_plan(fixed, self.m), fixed, "once the plan has it, it is used as it is")
        later = json.loads(json.dumps(pi))
        later["lights"]["sconceL"]["x"] = 0.2
        self.assertEqual(server.fix_plan(later, self.m)["lights"]["sconceL"]["x"], 0.2, "a later re-measure wins")

    def test_tiger_wall_is_as_taped(self):
        """Peter, 27 Nov 2026: the tiger wall's far corner (by the panel box) is 66.5 in from the TV wall's left
        corner, and the kitchen's far wall (running on as the hallway's kitchen side) crosses the TV wall's line 90 7/8 in
        from that corner. With the hallway 38 in wide, the tiger wall (taped 59 in) comes out about 56.5: the 2.5 in
        misclosure stays on it, and no more than 3 in of it."""
        IN = 0.0254
        ring = dict((w, p) for w, p in self.m["outline"]["walls"])
        self.assertAlmostEqual(math.hypot(*ring["tiger"]), 66.5 * IN, delta=0.001)
        (kx, ky), (fx, fy) = ring["kitchen"], ring["hallfar"]
        self.assertAlmostEqual(kx + (fx - kx) * (0 - ky) / (fy - ky), -90.875 * IN, delta=0.001,
                               msg="the far line crosses the TV wall's line 90 7/8 in out")
        self.assertAlmostEqual(math.dist(ring["jog"], ring["tiger"]), 59 * IN, delta=3 * IN)

    def far_wall_turn(self):
        """The far wall's angle off square to the back wall, in degrees (what the pieces on it are turned by)."""
        ring = dict((w, p) for w, p in self.m["outline"]["walls"])
        (ax, ay), (bx, by) = ring["kitchen"], ring["hallfar"]
        return round(math.degrees(math.atan2(bx - ax, ay - by)), 2)

    def test_far_wall_art_does_not_overlap(self):
        """Pieces flat on the far wall (frames, the door) don't overlap along it where their heights overlap."""
        turn = self.far_wall_turn()
        flat = [e for e in self.m["extras"]["list"] if abs(e.get("turn", 0) - turn) < 0.01 and e["w"] <= 0.03]
        for i, a in enumerate(flat):
            for b in flat[i + 1:]:
                along = math.dist((a["x"], a["y"]), (b["x"], b["y"])) < (a["d"] + b["d"]) / 2
                up = a["from"] < b["from"] + b["h"] and b["from"] < a["from"] + a["h"]
                self.assertFalse(along and up, f"{a['what']} / {b['what']}")

    def test_wall_photos_sit_on_their_walls(self):
        """The TV wall's photo runs corner to corner (the tape, 27 Nov 2026, puts both its edges within 5 cm of the
        corners); the kitchen's back wall photo starts at the dining wall's end and stops short of the far corner."""
        walls, ids = self.m["walls"], [w for w, _ in self.m["outline"]["walls"]]
        self.assertIn("kitchenback", design.WALLS)
        tv = walls["tv"]
        self.assertAlmostEqual(tv["photo_left"], 0, delta=0.05)
        self.assertAlmostEqual(tv["photo_left"] + tv["width"], 3.785, delta=0.05)
        pts = self.ring()
        i = ids.index("kitchenback")
        self.assertLess(walls["kitchenback"]["width"], math.dist(pts[i], pts[i + 1]))
        self.assertLessEqual(set(walls) - {"_note"}, set(ids))

    def test_everything_fits_under_it(self):
        for e in self.m["extras"]["list"]:
            self.assertLessEqual(e.get("from", 0) + e["h"], self.H, e["what"])
        from lightdesk.room import HEIGHTS                # the lights' heights: the room plan's, else these defaults
        plan = json.loads((housefiles.path("room.json")).read_text(encoding="utf-8"))["lights"]
        for lid, z in list(HEIGHTS.items()) + [(lid, p["z"]) for lid, p in plan.items() if "z" in p]:
            self.assertLess(z, self.H - 0.02, lid)   # measured bulbs sit 3-4 cm under it (the sofa's flush dome)
        for lid, z in HEIGHTS.items():                     # the repo's plan holds the measured heights the seeds do
            self.assertAlmostEqual(plan[lid]["z"], z, places=2, msg=lid)
        for lid, spec in self.m["lights"].items():
            if "height" in spec:
                self.assertLess(spec["height"], self.H - 0.05, lid)
        for lp in self.m["lamps"]["list"]:
            self.assertLess(lp["height"], self.H, lp["name"])
        self.assertLess(self.m["outline"]["hallway"]["top"], self.H)
        for name, v in self.m["views"].items():
            if not isinstance(v, dict) or name == "above":
                continue
            self.assertLess(v["eye"][1], self.H, name)


if __name__ == "__main__":
    unittest.main()


class WallPhotosFittedToTheTape(unittest.TestCase):
    """Each wall photo's place is fitted to measured points (wall_anchors.json, wallfit.py): every taped point within
    1.5 cm of its fit, a bad tape point refused loudly, frames moving with their photo, and the vine's points knowing
    which placement they were drawn on (vine.json `placed`)."""

    def anchors(self, change=None):
        data = json.loads(wallfit.ANCHORS.read_text(encoding="utf-8"))
        if change:
            change(data)
        f = Path(tempfile.mkdtemp()) / "anchors.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        return f

    def test_every_taped_point_within_tolerance(self):
        fits, data = wallfit.fit_all()
        for wid, f in fits.items():
            for ax in ("across", "up"):
                for r in f[ax]["rows"]:
                    if r["source"] == "tape":
                        self.assertLessEqual(abs(r["off"]), data["tolerance_m"], f"{wid} {r['what']}")
        # the dining wall is fixed by the tape on both axes, with a spare point each way to check it
        self.assertEqual((fits["dining"]["across"]["status"], fits["dining"]["up"]["status"]), ("checked", "checked"))

    def test_a_bad_tape_point_is_refused(self):
        def misread(data):
            data["walls"]["dining"]["anchors"][5]["h"] += 0.05   # eye and roses top edge 5 cm off
        with self.assertRaises(wallfit.FitError):
            wallfit.load_model(anchors_path=self.anchors(misread))

    def test_frames_move_with_their_photo(self):
        before = {b["what"]: b for b in wallfit.load_model()["extras"]["list"] if b.get("wall") == "dining"}

        def lift(data):
            for a in data["walls"]["dining"]["anchors"]:
                if "h" in a:
                    a["h"] += 0.1
        after = {b["what"]: b for b in wallfit.load_model(anchors_path=self.anchors(lift))["extras"]["list"]
                 if b.get("wall") == "dining"}
        self.assertTrue(before)
        for what, b in before.items():
            self.assertAlmostEqual(after[what]["from"] - b["from"], 0.1, places=3, msg=what)
            self.assertAlmostEqual(after[what]["h"], b["h"], places=3, msg=what)

    def test_stale_design_is_named(self):
        model = wallfit.load_model()
        now = wallfit.placement(model, {})
        self.assertEqual(wallfit.stale({"placed": now}, model), [])
        self.assertEqual(sorted(wallfit.stale({}, model)), sorted(now))
        old = json.loads(json.dumps(now))
        old["dining"]["bottom"] += 0.03
        self.assertEqual(wallfit.stale({"placed": old}, model), ["dining"])

    def sides(self, saved):
        """GET /api/vine/sides for a design folder holding `saved` (None: nothing saved yet), with route.json's bytes
        before and after."""
        import asyncio
        import sys
        from tools.virtual_room import server
        housing = str(ROOT / "vine" / "housing")
        if housing not in sys.path:
            sys.path.insert(0, housing)
        import route_data
        with tempfile.TemporaryDirectory() as d:
            room = server.Room(Path(d), Path(d), "test")
            if saved is not None:
                (Path(d) / "design").mkdir(parents=True, exist_ok=True)
                (Path(d) / "design" / "vine.json").write_text(json.dumps(saved), encoding="utf-8")
            route = next(r for r in server.make_app(room, {}).routes if getattr(r, "path", "") == "/api/vine/sides")
            before = Path(route_data.ROUTE).read_bytes()
            with mock.patch.object(route_data, "write", side_effect=AssertionError("a GET wrote route.json")):
                got = asyncio.run(route.endpoint())
            return got, before, Path(route_data.ROUTE).read_bytes()

    def test_sides_of_an_empty_design_are_empty_with_no_error(self):
        for saved in (None, {"version": 1, "paths": [], "photos": {}}):
            got, before, after = self.sides(saved)
            self.assertEqual(got, {"sides": {}})
            self.assertEqual(before, after)

    def test_sides_of_a_stale_design_give_the_reason_and_write_nothing(self):
        got, before, after = self.sides({"version": 1, "photos": {}, "placed": {},
                                         "paths": [{"name": "Out 1", "wall_points": [[5.0, 1.0], [6.0, 1.0]]}]})
        self.assertEqual(got["sides"], {})
        self.assertIn("wall photo has moved", got["error"])
        self.assertEqual(before, after)

    def test_the_design_keeps_its_placement(self):
        d = {"version": 1, "paths": [], "placed": {"dj": {"left": -0.1, "width": 4.2, "bottom": 0, "height": 2.1}}}
        self.assertEqual(design.check(d)["placed"], d["placed"])
