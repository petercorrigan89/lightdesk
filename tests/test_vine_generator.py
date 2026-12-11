"""The vine housing generator (vine/housing/stem.py): the fixed section passes its own checks, a straight test piece
builds with matching ends and enough green, posts are spaced and alternate, and a failed check stops the run even
under python -O."""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

HOUSING = Path(__file__).resolve().parent.parent / "vine" / "housing"
# A snapshot of Peter's vine design (vine.json from the virtual room's design folder, without its derived LED list), so
# no test reads the real one: it lives outside the repository and isn't on CI.
DESIGN = Path(__file__).resolve().parent / "fixtures" / "vine_design.json"
if str(HOUSING) not in sys.path:
    sys.path.insert(0, str(HOUSING))

import stem  # noqa: E402


def setUpModule():
    """Point the real design folder (design_root()) at an empty one while these tests run, so a test that falls back
    to the real vine.json fails on Peter's PC as it would on CI, instead of passing there."""
    empty = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(empty.cleanup)
    env = mock.patch.dict(os.environ, {"LIGHTDESK_DESIGN": empty.name})
    env.start()
    unittest.addModuleCleanup(env.stop)


def straight(mm):
    """A straight line mm long, one point every 2 mm, as the generator's --test piece uses."""
    return stem.straight(mm, 2.0)


class Section(unittest.TestCase):
    def test_section_passes_its_checks(self):
        got = stem.check_section()
        self.assertGreaterEqual(got["cover"], stem.GREEN - 1e-3)
        self.assertGreaterEqual(got["pin_gap"], 0.4 - 1e-3)
        self.assertGreater(got["lining_min"], 0)
        # liner B's wings: clear of the green, the strip and the carrier, and thick enough
        self.assertGreaterEqual(got["wing_gap"], stem.WING_GAP - 0.01)
        self.assertGreaterEqual(got["wing_strip"], 0.15)
        self.assertGreaterEqual(got["wing_carrier"], 0.15)
        self.assertGreaterEqual(got["wing_min"], stem.WING_MIN - 1e-3)
        self.assertTrue(got["wing_seat"])
        # mount clips: the reference clip stands CLIP_GAP clear of the shared end shape
        self.assertGreaterEqual(got["clip_gap"], stem.CLIP_GAP - 1e-3)
        self.assertLess(got["clip_height"], stem.TOP)

    def test_wings_stand_on_green(self):
        """Liner B prints with no supports: stem.wing_seated (the one test of it) passes the real wings, and fails
        wings that stand on a point or on two points with no flat edge between them, or whose feet hang over the open
        slit or sit sideways off their ledge."""
        self.assertTrue(stem.wing_seated())
        # each wing swapped for a small diamond standing on one point: the middle of its real foot, on the ledge
        for k, w in enumerate(stem.WINGS):
            z0 = min(z for _, z in w)
            foot = [y for y, z in stem.edge_pts(w, step=0.1) if z <= z0 + 1e-6]
            y = (max(foot) + min(foot)) / 2
            point = [(y, z0), (y + 0.3, z0 + 0.3), (y, z0 + 0.6), (y - 0.3, z0 + 0.3)]
            self.assertFalse(stem.wing_seated([point]), k)
            # a notch: two low corners 1 mm apart (wider than FOOT_MIN) with no flat edge along the bottom
            notch = [(y - 0.5, z0), (y, z0 + 0.3), (y + 0.5, z0), (y + 0.5, z0 + 1.0), (y - 0.5, z0 + 1.0)]
            self.assertFalse(stem.wing_seated([notch]), k)
        # the first B: wings standing at the lip tips (z = WALL_GAP) over the open slit, with no ledge under them
        low = [[(y, z - (min(z for _, z in w) - stem.WALL_GAP)) for y, z in w] for w in stem.WINGS]
        self.assertFalse(stem.wing_seated(low))
        # each wing on its own, slid 2 mm towards the slit (y = 0), so part of its foot hangs over it
        for k, w in enumerate(stem.WINGS):
            side = 1 if sum(y for y, _ in w) > 0 else -1
            self.assertFalse(stem.wing_seated([[(y - 2.0 * side, z) for y, z in w]]), k)

    def test_clip_gap_checks_stem_up_to_clip_top(self):
        """The clip's gap check sees the stem's outline right up to the clip's top line: where the outline's crown
        rises over it, the segment that crosses the line is cut there and kept, not dropped with the point above."""
        straight = stem.Line([(0.0, 0.0), (100.0, 0.0)], [(0.0, 1.0), (0.0, 1.0)])
        outline = stem.END_SHAPE
        seen = []
        real = stem.curve_gap
        with mock.patch.object(stem, "curve_gap", lambda ring, near: seen.append((ring, near)) or real(ring, near)):
            stem.clip_ring(straight, 50.0, lambda s: outline)
        ring, near = seen[0]
        top = max(z for _, z in ring) + 0.5
        self.assertGreater(max(z for _, z in outline), top)      # the crown does rise over the clip's top

        def under(q):          # the outline's length below top, worked out on its own
            n = 0.0
            for a, b in zip(q, q[1:]):
                lo, hi = sorted((a[1], b[1]))
                f = 1.0 if hi < top else 0.0 if lo >= top else (top - lo) / (hi - lo)
                n += math.dist(a, b) * f
            return n
        got = sum(math.dist(a, b) for run in near for a, b in zip(run, run[1:]))
        self.assertAlmostEqual(got, under(outline) * len(near) / 2, places=6)   # 2 runs (one per side) per station
        for run in near:
            self.assertTrue(all(z <= top + 1e-9 for _, z in run))

    def test_need_raises(self):
        stem.need(True, "fine")
        with self.assertRaisesRegex(ValueError, "too thin"):
            stem.need(False, "too thin")


class Posts(unittest.TestCase):
    def test_posts_spaced_and_alternating(self):
        for L in (60.0, 150.0, 333.3, 900.0):
            for first in (-1, 1):
                posts, nxt = stem.post_plan(L, first)
                ss = [s for s, _ in posts]
                self.assertAlmostEqual(ss[0], stem.POST_IN)
                self.assertAlmostEqual(ss[-1], L - stem.POST_IN)
                self.assertTrue(all(b - a <= stem.POST_EVERY + 1e-6 for a, b in zip(ss, ss[1:])))
                sides = [sd for _, sd in posts]
                self.assertEqual(sides[0], first)
                self.assertTrue(all(a == -b for a, b in zip(sides, sides[1:])))
                self.assertEqual(nxt, -sides[-1])


class Gap(unittest.TestCase):
    def test_curve_gap_sees_a_crossing(self):
        """A segment across the outline's edge whose ends are both near it (0.2 mm) is a crossing, gap 0."""
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertEqual(stem.curve_gap(square, [[(-0.2, 5.0), (0.2, 5.0)]]), 0.0)
        self.assertAlmostEqual(stem.curve_gap(square, [[(-0.2, 5.0), (-0.2, 6.0)]]), 0.2)
        self.assertTrue(stem.segs_cross((0, 0), (1, 1), (0, 1), (1, 0)))
        self.assertFalse(stem.segs_cross((0, 0), (1, 0), (0, 1), (1, 1)))

    def test_curve_gap_sees_touching_and_overlap(self):
        """Touching counts as meeting (gap 0): a segment ending on an edge, one lying along an edge, one ending on a
        corner. Collinear segments that don't meet don't cross."""
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertEqual(stem.curve_gap(square, [[(-0.5, 5.0), (0.0, 5.0)]]), 0.0)     # ends on the left edge
        self.assertEqual(stem.curve_gap(square, [[(2.0, 0.0), (5.0, 0.0)]]), 0.0)      # along the bottom edge
        self.assertEqual(stem.curve_gap(square, [[(-0.5, -0.5), (0.0, 0.0)]]), 0.0)    # ends on a corner
        self.assertTrue(stem.segs_cross((0, 0), (2, 0), (1, 0), (3, 0)))             # collinear, overlapping
        self.assertTrue(stem.segs_cross((-1, 5), (0, 5), (0, 0), (0, 10)))           # ends on the other
        self.assertFalse(stem.segs_cross((0, 0), (1, 0), (2, 0), (3, 0)))            # collinear, apart


class Clip(unittest.TestCase):
    def test_square_clipped_to_triangle(self):
        square = [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)]
        tri = [(0.0, 0.0), (2.0, 0.0), (0.0, 2.0)]
        got = stem.clip(square, tri)
        area = abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(got, got[1:] + got[:1]))) / 2
        self.assertAlmostEqual(area, 2.0)


class TestPiece(unittest.TestCase):
    def test_straight_piece_builds(self):
        line = straight(150.0)
        self.assertTrue(math.isclose(line.L, 150.0, abs_tol=1e-6))
        posts = stem.post_plan(line.L, -1)[0]
        b = stem.build("test", line, posts, caps=("open", "open"), liner="lining", mount="pins")
        self.assertGreaterEqual(b["cover"], stem.GREEN - 0.01)
        self.assertEqual(len(b["posts"]), len(posts))
        self.assertEqual(len(b["pins"]), len(posts))
        self.assertEqual(len(b["slots"]), 2)   # both ends open
        for part in ("skin", "aout", "white", "air"):
            verts, faces, vol = b[part]
            self.assertTrue(verts and faces and vol > 0, part)
            self.assertTrue(all(0 <= i < len(verts) for f in faces for i in f), part)

    def test_carrier_and_clips_on_a_bend(self):
        """Liner B, mount clips round a 150 mm radius bend: wings and no white, a clip per station and no posts or
        pins, each clip clear of the stem's real outside there."""
        R = 150.0
        line = stem.Line([(R * math.sin(a / 100), R - R * math.cos(a / 100)) for a in range(101)],
                         [(-math.sin(a / 100), math.cos(a / 100)) for a in range(101)])
        posts = stem.post_plan(line.L, -1)[0]
        b = stem.build("c", line, posts, caps=("open", None), liner="carrier", mount="clips")
        self.assertIsNone(b["white"])
        self.assertEqual(len(b["wings"]), 2)
        self.assertEqual((b["posts"], b["pins"]), ([], []))
        self.assertEqual(len(b["clips"]), len(posts))
        shape = stem.Shape("c", line.L, [(s, "all") for s, _ in posts])
        for s, _ in posts:
            self.assertGreaterEqual(stem.clip_ring(line, s, shape.outline)[1], stem.CLIP_GAP - 1e-3)
        polys, nails = stem.clip_print(b["clips"])
        self.assertEqual(len(polys), len(nails))
        self.assertTrue(all(v > 0 for _, _, v in polys))
        for verts, faces, vol in b["wings"]:
            self.assertTrue(verts and faces and vol > 0)

    def test_ends_match(self):
        shape = stem.Shape("x", 200.0, ())
        self.assertEqual(shape.outline(0.0), stem.END_SHAPE)
        self.assertEqual(shape.outline(200.0), stem.END_SHAPE)


class Options(unittest.TestCase):
    """One switch (stem.OPTION) decides the liner and the mount; everything else asks stem.options()/parts()."""

    def test_defaults_come_from_the_switch(self):
        self.assertEqual(stem.options(), (stem.OPTION["liner"], stem.OPTION["mount"]))
        self.assertEqual(stem.options("carrier", "clips"), ("carrier", "clips"))
        self.assertEqual(stem.parts(), stem.parts(*stem.options()))

    def test_parts_per_option(self):
        self.assertEqual(stem.parts("lining", "pins"), ("green", "white", "carrier"))
        self.assertEqual(stem.parts("carrier", "pins"), ("green", "carrier", "wing"))
        self.assertEqual(stem.parts("lining", "clips"), ("green", "white", "carrier", "clips"))

    def test_unknown_option_stops(self):
        with self.assertRaises(ValueError):
            stem.options("foil")
        with self.assertRaises(ValueError):
            stem.options(mount="glue")

    def test_plates_take_only_the_parts_made(self):
        """Each plate kind takes only the parts the piece's options make (STLs stubbed): the shell fused, loose
        parts one object each."""
        from unittest import mock
        import make_pieces
        from plates import GREEN, WHITE
        tri = ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 1.0)], [(0, 1, 2)])

        def plate(m, kind):
            with mock.patch.object(make_pieces.threemf, "read_stl", lambda path: tri):
                return [(o["name"], [e for *_, e in o["parts"]]) for o in make_pieces.plate_objects(m, kind, True)]
        m = {"id": "1", "posts": 0, "parts": stem.parts("carrier", "clips")}
        self.assertEqual(plate(m, "shell"), [("1 shell", [GREEN])])   # one colour: no purge
        self.assertEqual(plate(m, "carrier"), [("1 carrier", [WHITE]), ("1 wing", [WHITE])])
        self.assertEqual(plate(m, "clips"), [("1 clips", [GREEN])])
        m["parts"] = stem.parts("lining", "pins")
        self.assertEqual(plate(m, "shell"), [("1 shell", [GREEN, WHITE])])
        self.assertEqual(plate(m, "carrier"), [("1 carrier", [WHITE])])
        self.assertEqual(plate(m, "clips"), [])


class TestPlate(unittest.TestCase):
    def test_plate_shows_both_options_of_each(self):
        """The test plate has liner A with pins (T1, T2) and liner B with clips (C1, C2), whatever the switch says:
        the right parts rendered, and the right objects and colours on the plate (STLs stubbed, no OpenSCAD)."""
        import tempfile
        from unittest import mock
        import test_plate
        from plates import GREEN, WHITE
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(test_plate, "DATA", tmp), \
                mock.patch.dict(stem.OPTION, {"liner": "carrier", "mount": "clips"}), \
                mock.patch.object(test_plate.make_pieces.route_data.wallfit, "stale", return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            # the snapshot's photo placings are checked against the live room model in a real run; not this test's job
            jobs = {name for name, _, _ in test_plate.build_data(json.loads(DESIGN.read_text(encoding="utf-8")))}
        for pid in ("T1", "T2"):
            self.assertLessEqual({f"{pid}.green", f"{pid}.white", f"{pid}.carrier"}, jobs)
            self.assertFalse({f"{pid}.wing", f"{pid}.clips"} & jobs)
        for pid in ("C1", "C2"):
            self.assertLessEqual({f"{pid}.green", f"{pid}.carrier", f"{pid}.wing", f"{pid}.clips"}, jobs)
            self.assertNotIn(f"{pid}.white", jobs)
        self.assertLessEqual({"B.green", "B.white", "coupon.green", "coupon.white"}, jobs)
        tri = ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 1.0)], [(0, 1, 2)])
        with mock.patch.object(test_plate.threemf, "read_stl", lambda path: tri):
            obs = {o["name"]: [e for *_, e in o["parts"]] for o in test_plate.objects()}
        self.assertEqual(obs["T1 stem"], [GREEN, WHITE])
        self.assertEqual(obs["C1 stem one colour"], [GREEN])
        self.assertEqual(obs["C2 wings"], [WHITE])
        self.assertEqual(obs["C2 clips"], [GREEN])
        self.assertEqual(obs["C1 carrier (wire tube)"], [WHITE])
        self.assertIn("plugs x12", obs)


class Forks(unittest.TestCase):
    def test_one_path_has_no_forks(self):
        """A design with a single path (points in m) has nothing to fork from (it used to crash on an empty min())."""
        import make_pieces
        self.assertEqual(make_pieces.forks([[(x * 0.01, 0.0) for x in range(30)]]), {})

    def test_branch_from_middle_is_a_fork(self):
        import make_pieces
        trunk = [(x * 0.01, 0.0) for x in range(30)]
        branch = [(0.15, y * 0.01) for y in range(20)]
        self.assertEqual(make_pieces.forks([trunk, branch]), {1: (0, 15)})


class ClearStale(unittest.TestCase):
    def test_only_old_piece_files_and_named_retired_ones_go(self):
        import tempfile
        import make_pieces
        with tempfile.TemporaryDirectory() as d:
            build, stl = Path(d) / "build", Path(d) / "stl"
            (build / "plate").mkdir(parents=True)
            (stl / "plates").mkdir(parents=True)
            gone = {build / "2.2.2.scad", build / "hole_test.scad", stl / "2.2.2.carrier.stl", stl / "1.1.1.stl",
                    stl / "hole_test.stl", stl / "1.1.1.carrier.stl", stl / "1.1.1.wing.stl",
                    stl / "test.clips.stl", stl / "2.2.2.wing.stl"}
            kept = {build / "1.1.1.scad", build / "test.scad", build / "notes.scad", stl / "1.1.1.green.stl",
                    stl / "1.1.1.white.stl", stl / "test.carrier.stl", stl / "plug.stl", stl / "mine.stl",
                    stl / "1.1.1.clips.stl", stl / "test.wing.stl", stl / "1.1.1.lid.stl",
                    stl / "test_plate_1.3mf", stl / "trip1_5_flow.3mf", build / "plate" / "B.scad",
                    stl / "plates" / "2.2.2.green.stl"}
            for f in gone | kept:
                f.write_text("x")
            make_pieces.clear_stale({"1.1.1": ("green", "white", "clips"), "test": ("green", "carrier", "wing")},
                                    str(build), str(stl))
            self.assertEqual({f for f in gone | kept if f.exists()}, kept)
            self.assertEqual(set(make_pieces.ALL_PARTS), {"green", "white", "carrier", "wing", "clips"})

    def test_test_plate_clears_only_the_files_it_writes(self):
        import test_plate
        for f in ("test_plate.3mf", "test_plate_1.3mf", "test_plate_12.3mf"):
            self.assertTrue(test_plate.PLATE_FILE.fullmatch(f), f)
        for f in ("test_plate_mine.3mf", "test_plate_1.3mf.bak", "test_plates.3mf", "trip1_1.3mf"):
            self.assertFalse(test_plate.PLATE_FILE.fullmatch(f), f)
        for f in ("test_plate_top.png", "test_plate_top_3.png"):
            self.assertTrue(test_plate.PICTURE_FILE.fullmatch(f), f)
        for f in ("test_plate_top_old.png", "test_plate_topview.png", "test_plate_section.png"):
            self.assertFalse(test_plate.PICTURE_FILE.fullmatch(f), f)


if __name__ == "__main__":
    unittest.main()
