"""Trip 1's test plates (vine/housing/trip1.py): every plate is one filament on extruder 1 with nothing that holds
the strip, each green gets its own tower, the flow blocks carry their own flow ratios, the tower's temperature changes
land on each block's first layer, and threemf writes and checks the per-object settings, per-layer G-code and the
project settings Bambu Studio needs to keep them (on every trip 1 plate), writing a set of plates all or nothing and
keeping last run's files when a failed swap can't be undone, and bambu_project finds the filament's id up its parent
chain."""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HOUSING = Path(__file__).resolve().parent.parent / "vine" / "housing"
if str(HOUSING) not in sys.path:
    sys.path.insert(0, str(HOUSING))

import bambu_project  # noqa: E402
import plates  # noqa: E402
import stem  # noqa: E402
import threemf  # noqa: E402
import trip1  # noqa: E402


def cube(s=10.0):
    """A closed s mm cube (verts, tris), facing out."""
    v = [(x * s, y * s, z * s) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    t = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v, t


def one(name="a", ext=1, **kw):
    return {"name": name, "xy": (20, 20), "parts": [(name, *cube(), ext)], **kw}


class Plates(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(threemf, "read_stl", return_value=cube()):
            self.sets = trip1.plate_sets()

    def test_six_plates_in_print_order_one_filament_no_strip_parts(self):
        self.assertEqual([s[0] for s in self.sets], [
            "trip1_1_tower_forest_green.3mf", "trip1_2_tower_matte_green.3mf", "trip1_3_forest_green.3mf",
            "trip1_4_matte_green.3mf", "trip1_5_flow.3mf", "trip1_6_mounting.3mf"])
        for fname, _, obs, _ in self.sets:
            for ob in obs:
                for name, _, _, e in ob["parts"]:
                    self.assertEqual(e, plates.GREEN, f"{fname}: {name}")
                    self.assertNotIn("carrier", name)
                    self.assertNotIn("wing", name)

    def test_every_render_job_has_its_exact_branch_and_no_strip_part_is_rendered(self):
        names = {n for n, _, _ in trip1.jobs()}
        self.assertFalse({n for n in names if n.endswith((".carrier", ".wing", ".white"))})
        scad = trip1.scad_text()
        parts = [part for _, f, part in trip1.jobs() if f == "trip1.scad"]
        self.assertEqual(sorted(parts), sorted(
            ["tower_forest", "tower_matte", "tab_forest", "tab_matte", "coupon_forest", "coupon_matte"] +
            [f"flow{p}" for p in trip1.FLOWS]))
        for part in parts:
            self.assertEqual(scad.count(f'if (part == "{part}") '), 1, part)
        for p in trip1.FLOWS:
            self.assertIn(f'if (part == "flow{p}") flow({p});', scad)

    def test_flow_blocks_carry_their_ratio(self):
        flow = self.sets[4][2]
        self.assertEqual([o["settings"]["print_flow_ratio"] for o in flow], ["0.9", "0.95", "1", "1.05", "1.1"])

    def test_each_green_has_its_own_tower_changing_on_each_blocks_first_layer(self):
        first, layer = bambu_project.layers()
        want = [round(trip1.BASE + k * trip1.BLOCK + layer, 3) for k in range(len(trip1.TEMPS))]
        self.assertEqual((first, layer), (0.2, 0.2))
        self.assertEqual(want, [1.2, 11.2, 21.2, 31.2, 41.2, 51.2, 61.2])
        for k, word in ((0, "forest green"), (1, "matte green")):
            gcode = self.sets[k][3]
            self.assertIn(word, self.sets[k][2][0]["name"])
            self.assertEqual([z for z, _ in gcode], want)
            self.assertEqual([g.split()[:2] for _, g in gcode], [["M109", f"S{t}"] for t in range(260, 229, -5)])
        for *_, gc in self.sets[2:]:
            self.assertEqual(gc, ())

    def test_tower_heights_follow_the_process_layers(self):
        with mock.patch.object(bambu_project, "layers", return_value=(0.3, 0.25)):
            zs = [z for z, _ in trip1.tower_gcode()]
        self.assertEqual(zs[:2], [1.05, 11.05])   # first layer top 0.3, then every 0.25: first above 1.0 and 11.0

    def test_colours_named_in_words(self):
        for k, word in ((2, "forest green"), (3, "matte green")):
            for ob in self.sets[k][2]:
                self.assertIn(word, ob["name"])
        scad = trip1.scad_text()
        self.assertIn('if (part == "tab_forest") tab("FOREST GREEN");', scad)
        self.assertIn('if (part == "coupon_matte") coupon("MATTE GREEN");', scad)
        self.assertIn('if (part == "tower_matte") tower("MATTE GREEN");', scad)

    def test_a_plug_per_post(self):
        posts = trip1.stubs()[1][2]
        self.assertEqual(len(posts), 2)
        self.assertIn(f"x{len(posts)}", self.sets[5][2][1]["name"])

    def test_tab_reaches_under_the_far_lip_on_the_bed(self):
        stub = ([(0, -10, 3), (70, 10, 3), (35, 0, 20)], [(0, 1, 2)])
        vs, _ = trip1.under_far_lip(cube(), stub)
        self.assertAlmostEqual(min(v[2] for v in vs), 3)
        self.assertAlmostEqual(min(v[1] for v in vs), 10 - trip1.TAB_IN)


class Straight(unittest.TestCase):
    def test_straight_lines(self):
        a = stem.straight(150, 2.0)
        self.assertEqual(a.p, [(x * 2.0, 0.0) for x in range(76)])
        self.assertEqual(a.n, [(0.0, 1.0)] * 76)
        self.assertEqual(stem.straight(40).p, [(float(x), 0.0) for x in range(41)])
        self.assertEqual(stem.straight(100).L, 100.0)
        with self.assertRaises(ValueError):
            stem.straight(10, 3.0)


class ThreeMF(unittest.TestCase):
    def test_settings_layer_gcode_and_project_settings_round_trip(self):
        obs = [{"name": "a", "settings": {"print_flow_ratio": "0.95"}, "parts": [("a", *cube(), 1)]},
               {"name": "b", "parts": [("b", *cube(), 1)]}]
        ps = plates.pack(obs)
        self.assertEqual(len(ps), 1)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "t.3mf")
            threemf.write(path, ps[0].obs, "t", [(1.2, "M109 S260"), (11.2, "M109 S255")])
            self.assertEqual(threemf.check(path, plates.BED, plates.KEEP_OUT), [])
            with zipfile.ZipFile(path) as z:
                conf = z.read("Metadata/model_settings.config").decode()
                codes = z.read(threemf.GCODE_FILE).decode()
                project = json.loads(z.read(threemf.PROJECT_FILE))
                model = z.read("3D/3dmodel.model").decode()
            self.assertEqual(conf.count('key="print_flow_ratio" value="0.95"'), 1)
            self.assertIn('<layer top_z="1.2" type="4" extruder="1" color="" extra="M109 S260"', codes)
            self.assertIn('<mode value="SingleExtruder"/>', codes)
            self.assertEqual(project["printer_settings_id"], bambu_project.PRINTER)
            self.assertEqual(project["filament_colour"], [threemf.SHOWN_GREEN])
            self.assertEqual(len(project["filament_self_index"]), len(project["filament_extruder_variant"]))
            self.assertIn(f"BambuStudio-{bambu_project.APP_VERSION}", model)

    def test_plain_plate_has_no_project_settings(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "t.3mf")
            threemf.write(path, [one("a", 1), {**one("b", 2), "xy": (60, 20)}], "t")
            self.assertEqual(threemf.check(path, plates.BED, plates.KEEP_OUT), [])
            with zipfile.ZipFile(path) as z:
                self.assertNotIn(threemf.PROJECT_FILE, z.namelist())

    def test_project_true_adds_and_checks_project_settings_on_a_plain_plate(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "t.3mf")
            threemf.write(path, [one()], "t")
            bad = threemf.check(path, plates.BED, plates.KEEP_OUT, project=True)
            self.assertTrue(any(f"missing {threemf.PROJECT_FILE}" in b for b in bad), bad)
            threemf.write(path, [one()], "t", project=True)
            self.assertEqual(threemf.check(path, plates.BED, plates.KEEP_OUT, project=True), [])
            with zipfile.ZipFile(path) as z:
                self.assertEqual(json.loads(z.read(threemf.PROJECT_FILE))["filament_settings_id"],
                                 [bambu_project.FILAMENT])
            with self.assertRaises(ValueError):
                threemf.write(path, [one("a", 2)], "t", project=True)

    def test_trip1_writes_every_plate_with_project_settings(self):
        with mock.patch.object(trip1, "render"), mock.patch.object(trip1, "build_data"), \
                mock.patch.object(trip1.stem, "check_section"), \
                mock.patch.object(threemf, "read_stl", return_value=cube()), \
                mock.patch.object(threemf, "write_plates", return_value=[]) as wp, mock.patch("builtins.print"):
            trip1.main()
        self.assertIs(wp.call_args.kwargs.get("project"), True)

    def test_no_objects_says_so(self):
        with tempfile.TemporaryDirectory() as td:
            for project in (False, True):
                with self.assertRaisesRegex(ValueError, "no objects"):
                    threemf.write(os.path.join(td, "t.3mf"), [], "t", project=project)

    def test_layer_gcode_or_settings_need_extruder_1(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "t.3mf")
            with self.assertRaises(ValueError):
                threemf.write(path, [one("a", 2)], "t", [(1.2, "M109 S260")])
            with self.assertRaises(ValueError):
                threemf.write(path, [one("a", 2, settings={"print_flow_ratio": "0.9"})], "t")

    def test_check_flags_bad_layer_gcode(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "t.3mf")
            threemf.write(path, [one()], "t", [(11.2, "M109 S255"), (1.2, "M109 S260")])
            self.assertTrue(any("out of order" in b for b in threemf.check(path, plates.BED, plates.KEEP_OUT)))

    def rewrite(self, path, name, data):
        """The 3MF at path with one file replaced (or dropped when data is None)."""
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        if data is None:
            files.pop(name)
        else:
            files[name] = data
        with zipfile.ZipFile(path, "w") as z:
            for n, d in files.items():
                z.writestr(n, d)

    def test_check_flags_missing_or_bad_project_settings_bad_top_z_and_bad_xml(self):
        cases = [(threemf.PROJECT_FILE, None, "missing Metadata/project_settings.config"),
                 (threemf.PROJECT_FILE, b"{not json", "do not parse"),
                 (threemf.PROJECT_FILE, b'{"filament_colour": []}', "no filament_colour"),
                 (threemf.GCODE_FILE, b'<custom_gcodes_per_layer><plate><plate_info id="1"/><layer top_z="x" '
                                      b'type="4" extra="M109 S260"/></plate></custom_gcodes_per_layer>', "top_z"),
                 (threemf.GCODE_FILE, b"<custom_gcodes_per_layer><plate>", "does not parse"),
                 ("3D/3dmodel.model", b"<model", "does not parse")]
        with tempfile.TemporaryDirectory() as td:
            for name, data, want in cases:
                path = os.path.join(td, "t.3mf")
                threemf.write(path, [one()], "t", [(1.2, "M109 S260")])
                self.rewrite(path, name, data)
                bad = threemf.check(path, plates.BED, plates.KEEP_OUT)
                self.assertTrue(any(want in b for b in bad), (want, bad))

    def test_write_plates_is_all_or_nothing(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            old = os.path.join(td, "p_old.3mf")
            Path(old).write_bytes(b"last run")
            keep = os.path.join(td, "other.3mf")
            Path(keep).write_bytes(b"not ours")
            off_bed = {**one("b"), "xy": (5000, 5000)}
            bad = threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ()), ("p_2.3mf", [off_bed], "2", ())],
                                       plates.BED, plates.KEEP_OUT)
            self.assertTrue(any(b.startswith("p_2.3mf: ") and "off the usable bed" in b for b in bad), bad)
            self.assertEqual(sorted(os.listdir(td)), ["other.3mf", "p_old.3mf"])
            bad = threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ())], plates.BED, plates.KEEP_OUT)
            self.assertEqual(bad, [])
            self.assertEqual(sorted(os.listdir(td)), ["other.3mf", "p_1.3mf"])
            self.assertEqual(threemf.check(os.path.join(td, "p_1.3mf"), plates.BED, plates.KEEP_OUT), [])

    def test_a_failed_move_puts_last_run_back(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            for n in ("p_1.3mf", "p_2.3mf", "p_9.3mf"):
                Path(td, n).write_bytes(n.encode())
            real, calls = os.replace, []

            def flaky(src, dst):
                if os.path.dirname(dst) == td:   # a new plate moving into the folder
                    calls.append(dst)
                    if len(calls) == 2:
                        raise PermissionError("open in Bambu Studio")
                real(src, dst)

            with mock.patch.object(threemf.os, "replace", flaky), self.assertRaises(PermissionError):
                threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ()), ("p_2.3mf", [one()], "2", ())],
                                     plates.BED, plates.KEEP_OUT)
            self.assertEqual(sorted(os.listdir(td)), ["p_1.3mf", "p_2.3mf", "p_9.3mf"])
            for n in ("p_1.3mf", "p_2.3mf", "p_9.3mf"):
                self.assertEqual(Path(td, n).read_bytes(), n.encode())

    def test_ctrl_c_during_a_failed_swap_stays_ctrl_c_and_still_keeps_the_files(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            Path(td, "p_1.3mf").write_bytes(b"old")
            real = os.replace

            def flaky(src, dst):
                back = os.path.basename(os.path.dirname(src)) == "old"
                if dst == os.path.join(td, "p_1.3mf") and back:
                    raise PermissionError("p_1 locked")            # last run's can't go back
                if dst == os.path.join(td, "p_1.3mf"):
                    raise KeyboardInterrupt                        # Ctrl+C as the new file goes in
                real(src, dst)

            err = io.StringIO()
            with mock.patch.object(threemf.os, "replace", flaky), mock.patch("sys.stderr", err), \
                    self.assertRaises(KeyboardInterrupt):
                threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ())], plates.BED, plates.KEEP_OUT)
            kept = [f for f in os.listdir(td) if f.startswith("kept_")]
            self.assertEqual(len(kept), 1, os.listdir(td))
            self.assertIn(os.path.join(td, kept[0]), err.getvalue())
            self.assertEqual(Path(td, kept[0], "old", "p_1.3mf").read_bytes(), b"old")
            self.assertTrue(Path(td, kept[0], threemf.KEPT).is_file())

    def test_a_failed_undo_keeps_last_run_and_says_where(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            for n in ("p_1.3mf", "p_2.3mf", "p_9.3mf"):
                Path(td, n).write_bytes(n.encode())
            real = os.replace

            def flaky(src, dst):
                back = os.path.basename(os.path.dirname(src)) == "old"
                if dst == os.path.join(td, "p_2.3mf") and not back:
                    raise PermissionError("p_2 open in Bambu Studio")      # the swap fails
                if dst == os.path.join(td, "p_1.3mf") and back:
                    raise PermissionError("p_1 locked")                   # and so does putting p_1 back
                real(src, dst)

            with mock.patch.object(threemf.os, "replace", flaky), self.assertRaises(RuntimeError) as cm:
                threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ()), ("p_2.3mf", [one()], "2", ())],
                                     plates.BED, plates.KEEP_OUT)
            kept = [f for f in os.listdir(td) if f.startswith("kept_")]
            self.assertEqual(len(kept), 1, os.listdir(td))
            self.assertIn(os.path.join(td, kept[0]), str(cm.exception))
            self.assertIn("p_1.3mf", str(cm.exception))
            self.assertEqual(Path(td, kept[0], "old", "p_1.3mf").read_bytes(), b"p_1.3mf")
            self.assertTrue(Path(td, kept[0], threemf.KEPT).is_file())
            for n in ("p_2.3mf", "p_9.3mf"):
                self.assertEqual(Path(td, n).read_bytes(), n.encode())
            self.assertFalse(Path(td, "p_1.3mf").exists())
            self.assertFalse([f for f in os.listdir(td) if f.startswith(".writing_")])

    def test_a_kept_folder_that_could_not_be_renamed_is_never_cleared(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            real = os.replace

            def flaky(src, dst):
                if dst == os.path.join(td, "p_2.3mf"):
                    raise PermissionError("p_2 open in Bambu Studio")
                if os.path.dirname(dst) == td and os.path.basename(dst).startswith("kept_"):
                    raise PermissionError("can't rename the folder")
                if os.path.dirname(src) == td and os.path.basename(src) == "p_1.3mf":
                    raise PermissionError("can't move it back")
                real(src, dst)

            with mock.patch.object(threemf.os, "replace", flaky), self.assertRaises(RuntimeError) as cm:
                threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ()), ("p_2.3mf", [one()], "2", ())],
                                     plates.BED, plates.KEEP_OUT)
            left = [f for f in os.listdir(td) if f.startswith(".writing_")]
            self.assertEqual(len(left), 1)
            self.assertIn(left[0], str(cm.exception))
            self.assertTrue(Path(td, left[0], threemf.KEPT).is_file())
            old = time.time() - threemf.STALE_S - 60
            os.utime(os.path.join(td, left[0]), (old, old))
            os.remove(os.path.join(td, "p_1.3mf"))
            self.assertEqual(threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ())], plates.BED,
                                                  plates.KEEP_OUT), [])
            self.assertIn(left[0], os.listdir(td))

    def test_a_dead_runs_temp_folder_is_cleared(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, ".writing_dead", "old"))
            Path(td, ".writing_dead", "p_1.3mf").write_bytes(b"half")
            old = time.time() - threemf.NO_OWNER_S - 60
            os.utime(os.path.join(td, ".writing_dead"), (old, old))           # no owner file, and old
            os.makedirs(os.path.join(td, ".writing_gone"))
            Path(td, ".writing_gone", threemf.OWNER).write_text(str(gone.pid))  # its process has ended
            self.assertEqual(threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ())], plates.BED,
                                                  plates.KEEP_OUT), [])
            self.assertEqual(sorted(os.listdir(td)), ["p_1.3mf"])

    def test_a_running_runs_temp_folder_is_left_alone(self):
        owned = lambda f: f.startswith("p_") and f.endswith(".3mf")  # noqa: E731
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, ".writing_live"))
            Path(td, ".writing_live", threemf.OWNER).write_text(str(os.getppid()))  # a running process
            Path(td, ".writing_live", "p_1.3mf").write_bytes(b"being written")
            os.makedirs(os.path.join(td, ".writing_new"))                     # just made, owner not written yet
            self.assertTrue(threemf._running(os.getppid()))
            self.assertEqual(threemf.write_plates(td, owned, [("p_1.3mf", [one()], "1", ())], plates.BED,
                                                  plates.KEEP_OUT), [])
            self.assertEqual(sorted(os.listdir(td)), [".writing_live", ".writing_new", "p_1.3mf"])
            self.assertEqual(Path(td, ".writing_live", "p_1.3mf").read_bytes(), b"being written")


class Project(unittest.TestCase):
    def test_snapshot_is_whole_and_loadable(self):
        text = bambu_project.settings("#112233")
        self.assertEqual(bambu_project.problems(text), [])
        cfg = json.loads(text)
        self.assertEqual(cfg["print_settings_id"], bambu_project.PROCESS)
        self.assertEqual(cfg["filament_settings_id"], [bambu_project.FILAMENT])
        self.assertEqual(cfg["curr_bed_type"], "Textured PEI Plate")
        self.assertGreater(len(cfg), 400)

    def test_filament_id_found_past_empty_ones_up_the_parent_chain(self):
        files = {
            "process/p.json": {"name": bambu_project.PROCESS, "layer_height": "0.2"},
            "machine/m.json": {"name": bambu_project.PRINTER, "nozzle_diameter": ["0.4"]},
            "filament/f.json": {"name": bambu_project.FILAMENT, "inherits": "fil parent", "filament_id": ""},
            "filament/parent.json": {"name": "fil parent", "inherits": "fil base", "filament_id": ""},
            "filament/base.json": {"name": "fil base", "filament_id": "GFG99", "filament_type": ["PETG"]}}
        index = {"process_list": [{"name": bambu_project.PROCESS, "sub_path": "process/p.json"}],
                 "machine_list": [{"name": bambu_project.PRINTER, "sub_path": "machine/m.json"}],
                 "filament_list": [{"name": bambu_project.FILAMENT, "sub_path": "filament/f.json"},
                                   {"name": "fil parent", "sub_path": "filament/parent.json"},
                                   {"name": "fil base", "sub_path": "filament/base.json"}]}
        with tempfile.TemporaryDirectory() as td:
            Path(td, "BBL.json").write_text(json.dumps(index))
            for sub, j in files.items():
                Path(td, "BBL", sub).parent.mkdir(parents=True, exist_ok=True)
                Path(td, "BBL", sub).write_text(json.dumps(j))
            cfg, _ = bambu_project.flatten(td)
        self.assertEqual(cfg["filament_ids"], ["GFG99"])
        self.assertEqual(cfg["filament_type"], ["PETG"])


if __name__ == "__main__":
    unittest.main()
