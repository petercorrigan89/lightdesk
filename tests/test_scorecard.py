"""The silent scorecard (tools/scorecard) and "record tonight" (lightdesk/recording.py): the grid it marks against,
the five scores on made-up frames, the recorded night's format and its switch. Nothing here plays or renders."""
import asyncio
import datetime
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import recording, server
from tools.scorecard import cli, grid, guards, score

RATE = grid.RATE


def kick_track(bpm=124.0, seconds=40.0, drop_at=None):
    """A four-on-the-floor kick (a decaying 55 Hz thump each beat) with a hat on the off-beats; before drop_at the
    kick is missing (a breakdown), so the bass comes back hard there."""
    n = int(seconds * RATE)
    x = np.zeros(n, np.float32)
    period = 60 / bpm
    m = int(0.15 * RATE)
    thump = np.sin(2 * np.pi * 55 * np.arange(m) / RATE) * np.exp(-np.arange(m) / 2000)
    hat = np.random.default_rng(1).standard_normal(int(0.02 * RATE)) * 0.2
    for k in range(int(seconds / period)):
        a = int(k * period * RATE)
        if drop_at is None or k * period >= drop_at:
            seg = thump[:max(0, n - a)] * (1.0 if k % 4 == 0 else 0.8)
            x[a:a + len(seg)] += seg
        b = a + int(period / 2 * RATE)
        seg = hat[:max(0, n - b)]
        x[b:b + len(seg)] += seg
    return x


class Grid(unittest.TestCase):
    def test_four_on_the_floor_finds_the_tempo(self):
        g = grid.from_audio(kick_track(124.0))
        self.assertIsNotNone(g)
        self.assertAlmostEqual(g.bpm, 124.0, delta=1.0)
        self.assertEqual(g.source, "file")
        self.assertTrue(np.allclose(np.diff(g.bars), g.bar, atol=0.05))

    def test_a_pad_has_no_grid(self):
        t = np.arange(int(30 * RATE)) / RATE
        pad = (0.3 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.05 * t))).astype(np.float32)
        self.assertIsNone(grid.from_audio(pad))

    def test_listening_check_without_rekordbox_uses_the_files_grid(self):
        from tools.listening_check import analyse
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pcm = (np.repeat(kick_track(124.0)[:, None], 2, axis=1) * 12000).astype(np.int16)
            np.save(d / "line.npy", pcm)
            (d / "run.json").write_text(f'{{"song": "not analysed.mp3", "npy": {str(d / "line.npy")!r}}}'
                                        .replace("'", '"').replace("\\", "/"), encoding="utf-8")
            series = {"x": np.array([[0.0, 0.0], [40.0, 0.0]])}
            with mock.patch.object(analyse, "find_anlz", side_effect=SystemExit("no rekordbox analysis")), \
                    mock.patch.object(analyse, "load", return_value=({}, {"x": "?"}, series, [])), \
                    mock.patch.object(analyse, "feel", return_value={}):
                res = analyse.analyse(d)
        self.assertEqual(res["grid"], "file")
        self.assertAlmostEqual(res["file_bpm"], 124.0, delta=1.0)
        self.assertEqual(res["phrases"], [])

    def test_the_drop_is_where_the_kick_comes_back(self):
        g = grid.from_audio(kick_track(124.0, seconds=90.0, drop_at=45.0))
        self.assertIsNotNone(g)
        self.assertTrue(any(abs(d - 45.0) < g.bar for d in g.drops), g.drops)


def bulb(t, lid, pc, rgb=(1.0, 0.0, 0.0)):
    return {"t": t, "k": "b", "id": lid, "pc": pc, "d": list(rgb)}


def fixed_grid(bpm=120.0, seconds=64.0, drops=()):
    t = np.arange(0, seconds, 60 / bpm)
    return grid.SongGrid(t=t, place=(np.arange(len(t)) % 4) + 1, bpm=bpm, source="test", drops=list(drops))


TWO = ((1, 0, 0), (0, 0, 1))


class Scores(unittest.TestCase):
    def test_changes_on_the_bar_line_score_full(self):
        g = fixed_grid()
        msgs = [bulb(float(b), "a", 80, TWO[i % 2]) for i, b in enumerate(g.bars)]
        s = score.score(msgs, g, 64.0)
        self.assertGreaterEqual(s["line"]["on_bar"], 0.9)
        self.assertTrue(s["pass"]["on the line"])

    def test_glides_that_set_off_on_the_line_count_on_it(self):
        """A glide over half a bar that starts on each bar line, with a light flashing on every beat underneath: it
        is counted where it set off, not where the change was biggest."""
        g = fixed_grid()
        msgs = [bulb(float(b) + d, "p", v) for b in g.t for d, v in ((0.0, 90), (0.2, 40))]
        for i, b in enumerate(g.bars):
            a, c = np.array(TWO[i % 2], float), np.array(TWO[(i + 1) % 2], float)
            msgs += [bulb(float(b) + s, "a", 80, tuple(a + (c - a) * s / 1.0)) for s in np.arange(0, 1.01, 0.05)]
        s = score.score(sorted(msgs, key=lambda m: m["t"]), g, 64.0)
        self.assertGreaterEqual(s["line"]["on_bar"], 0.9)

    def test_changes_at_random_times_score_low(self):
        g = fixed_grid()
        rng = np.random.default_rng(7)
        times = np.sort(rng.uniform(0, 63, 32))
        msgs = [bulb(float(x), "a", 80, TWO[i % 2]) for i, x in enumerate(times)]
        s = score.score(msgs, g, 64.0)
        self.assertLessEqual(s["line"]["on_bar"], 0.4)
        self.assertFalse(s["pass"]["on the line"])

    def test_shimmer_under_a_big_change_is_not_judged(self):
        """Big changes on every bar line with a lot more small off-beat shimmer between them: only the big ones are
        judged, so the score stays full; the shimmer is still counted as changes."""
        g = fixed_grid()
        t = np.arange(0, 64.0, 0.01)
        ev = [(int(round(b * 100)), score.BIG_CHANGE) for b in g.bars]
        ev += [(int(round((b + 0.3) * 100)), score.BIG_CHANGE - 0.05) for b in g.t]
        line = score.on_the_line(sorted(ev), t, g)
        self.assertEqual(line["big"], len(g.bars))
        self.assertEqual(line["changes"], len(ev))
        self.assertEqual(line["on_bar"], 1.0)

    def test_changes_off_the_line_score_low(self):
        g = fixed_grid()
        msgs = [bulb(float(b) + g.bar / 2, "a", 80, TWO[i % 2]) for i, b in enumerate(g.bars)]
        s = score.score(msgs, g, 64.0)
        self.assertLess(s["line"]["on_bar"], 0.3)
        self.assertFalse(s["pass"]["on the line"])

    def test_a_long_dark_still_stretch_fails(self):
        g = fixed_grid()
        s = score.score([bulb(0.0, "a", 80), bulb(4.0, "a", 1)], g, 64.0)
        self.assertGreater(s["dark"]["longest_bars"], score.PASS["dark_bars"])
        self.assertFalse(s["pass"]["dark & still"])

    def test_short_blackouts_are_fine(self):
        g = fixed_grid()
        msgs = [bulb(float(b), "a", 0 if k % 4 == 3 else 70) for k, b in enumerate(g.bars)]
        self.assertTrue(score.score(msgs, g, 64.0)["pass"]["dark & still"])

    def test_drop_punch(self):
        """Against a room that changes colour every bar, a drop has to change more than a bar usually does: a light
        that stays put fails, one that brightens and recolours passes, and so does a recolour alone."""
        g = fixed_grid(drops=[32.0])
        background = [bulb(float(b), "a", 40, TWO[i % 2]) for i, b in enumerate(g.bars)]

        def drop(before, after):
            return score.score(sorted(background + [bulb(0.0, "b", *before), bulb(32.0, "b", *after)],
                                      key=lambda m: m["t"]), g, 64.0)
        flat = drop((60, (1, 0, 0)), (60, (1, 0, 0)))
        self.assertAlmostEqual(flat["punch"]["typical"], 0.4, delta=0.02)
        self.assertLess(flat["punch"]["punch"], 1.5)
        self.assertFalse(flat["pass"]["drop punch"])
        hit = drop((10, (1, 0, 0)), (100, (1, 1, 1)))
        self.assertGreater(hit["punch"]["punch"], 3.0)
        self.assertTrue(hit["pass"]["drop punch"])
        self.assertTrue(drop((60, (1, 0, 0)), (60, (0, 0, 1)))["pass"]["drop punch"])

    def test_variety(self):
        g = fixed_grid()
        same = [bulb(float(b), "a", 80, (1, 0, 0)) for b in g.bars]
        colours = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, .5, 0), (0, 1, .5), (.5, 0, 1), (1, 0, .5), (0, .5, 1),
                   (.5, 1, 0)]
        moving = [bulb(float(b), "a", 80, colours[i % 9]) for i, b in enumerate(g.bars)]
        self.assertFalse(score.score(same, g, 64.0)["pass"]["variety"])
        self.assertTrue(score.score(moving, g, 64.0)["pass"]["variety"])

    def test_flash_guard_holds_fail(self):
        g = fixed_grid()
        clean = [bulb(0.0, "a", 50), {"k": "guard", "calls": 100, "held": []}]
        held = [bulb(0.0, "a", 50), {"k": "guard", "calls": 100, "held": [[3.2, "a"], [3.4, "a"]]}]
        self.assertTrue(score.score(clean, g, 64.0)["pass"]["flash guard"])
        s = score.score(held, g, 64.0)
        self.assertEqual((s["guard"]["holds"], s["guard"]["frames"], s["guard"]["seconds"]), (1, 2, 1))
        self.assertAlmostEqual(s["guard"]["per_min"], 60 / 64, places=2)
        self.assertFalse(s["pass"]["flash guard"])

    def test_fighting_counts_a_beat_that_goes_and_comes_back(self):
        g = fixed_grid(seconds=32.0)               # beats every 0.5 s
        pulse = [bulb(round(k * 0.05, 2), "a", 80 if (k % 10) < 3 else 20) for k in range(640)]   # a pulse each beat
        self.assertEqual(score.score(pulse, g, 32.0)["fighting"]["fights"], 0)
        steady = [bulb(0.0, "a", 30)]
        fights = steady + [m for b in (4, 12, 20, 28) for m in (bulb(b * 0.5, "a", 90), bulb(b * 0.5 + 0.5, "a", 30))]
        s = score.score(fights, g, 32.0)
        self.assertEqual(s["fighting"]["fights"], 4)
        self.assertEqual(s["fighting"]["at"], [2.0, 6.0, 10.0, 14.0])
        self.assertFalse(s["pass"]["fighting"])
        held = steady + [bulb(4.0, "a", 90), bulb(8.0, "a", 30)]           # up for two bars then down: not a fight
        self.assertEqual(score.score(held, g, 32.0)["fighting"]["fights"], 0)
        self.assertTrue(score.score(held, g, 32.0)["pass"]["fighting"])
        json.dumps(s)                              # the scorecard's --out writes this; numpy types would break it

    def test_fighting_skips_the_room_patterns_turns_only(self):
        g = fixed_grid(seconds=32.0)
        steady = [bulb(0.0, "a", 30), bulb(0.0, "b", 30)]
        fights = steady + [m for lid, at in (("a", (4, 12, 20, 28)), ("b", (6, 22))) for b in at
                           for m in (bulb(b * 0.5, lid, 90), bulb(b * 0.5 + 0.5, lid, 30))]
        self.assertEqual(score.score(fights, g, 32.0)["fighting"]["at"], [2.0, 3.0, 6.0, 10.0, 11.0, 14.0])
        # ping-pong takes "a" in turns for the first 8 s, then stops: only a's turns in those 8 s are let off,
        # b's fight inside the span and a's after it still count
        room = [{"k": "room", "t": 0.0, "pattern": "ping-pong", "ids": ["a"]},
                {"k": "room", "t": 8.0, "pattern": None, "ids": []}]
        s = score.score(fights + room, g, 32.0)
        self.assertEqual(s["fighting"]["at"], [3.0, 10.0, 11.0, 14.0])
        self.assertEqual(s["fighting"]["fights"], 4)

    def test_peak_flashes_a_second(self):
        g = fixed_grid(seconds=10.0)
        flicker = [bulb(round(k * 0.1, 1), "a", 80 if k % 2 else 10) for k in range(100)]        # 5 a second: 6 in the rule's 1.15 s
        s = score.score(flicker, g, 10.0)
        self.assertEqual(s["flashes"]["peak_per_s"], 6)
        self.assertFalse(s["pass"]["peak flashes"])
        slow = [bulb(float(k), "a", 80 if k % 2 else 10) for k in range(10)]
        self.assertTrue(score.score(slow, g, 10.0)["pass"]["peak flashes"])
        red = [bulb(round(k * 0.25, 2), "a", 60, (0.6, 0, 0) if k % 2 else (0, 0, 0.6)) for k in range(40)]
        self.assertEqual(score.score(red, g, 10.0)["flashes"]["peak_per_s"], 5)    # into and out of red, lit

    def test_no_grid_leaves_the_bar_scores_out(self):
        s = score.score([bulb(0.0, "a", 50)], None, 30.0)
        self.assertIsNone(s["pass"]["on the line"])
        self.assertIsNone(s["pass"]["drop punch"])
        self.assertIn("longest_s", s["dark"])

    def test_runs(self):
        self.assertEqual(score.runs(np.array([1, 1, 0, 1, 0, 0, 1], bool)), [(0, 2), (3, 1), (6, 1)])

    def test_guard_frames_close_together_are_one_hold(self):
        frames = [[10 + i * 0.025, "bar"] for i in range(40)] + [[30.0, "bar"], [30.1, "a"]]
        s = score.guard([{"k": "guard", "calls": 500, "held": frames}], 120.0)
        self.assertEqual((s["holds"], s["frames"], s["per_min"]), (3, 42, 1.5))

    def test_jobs_score_music_mode(self):
        job = cli.job_for(Path("x/song.npy"), 60.0, 21.0)
        self.assertIn({"type": "mode_set", "mode": "music"}, job["setup"])

    def test_jobs_score_the_director_not_music_over_a_white(self):
        """Music over a white runs engine._over_look, never the director; the scorecard pins a colour palette, the
        one the demo reels play, so the director's level plan is what gets marked."""
        from lightdesk.scenes import is_white
        job = cli.job_for(Path("x/song.npy"), 60.0, 21.0)
        tunes = [s for s in job["setup"] if s["type"] == "mode_tune" and s["mode"] == "music"]
        self.assertEqual(len(tunes), 1)
        self.assertTrue(tunes[0].get("palette"))
        self.assertFalse(is_white(tunes[0]["palette"]))
        demo = json.loads((Path(__file__).resolve().parents[1] / "tools/virtual_room/demo.json").read_text("utf-8"))
        reel_tunes = {json.dumps(s, sort_keys=True) for s in _walk(demo) if s.get("type") == "mode_tune"}
        self.assertIn(json.dumps(tunes[0], sort_keys=True), reel_tunes)

    def test_guard_count_notes_only_changes(self):
        c = guards.GuardCount(lambda: 1.5)
        c.note("a", ((1, 0, 0), 0.5), ((1, 0, 0), 0.5))
        c.note("a", ((1, 0, 0), 0.9), ((1, 0, 0), 0.4))
        s = c.summary()
        self.assertEqual((s["k"], s["calls"], len(s["held"])), ("guard", 2, 1))


def _walk(node):
    """Every dict inside a json tree."""
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from _walk(v)


class Cli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_song_list_skips_comments_and_bom(self):
        p = self.tmp / "list.txt"
        p.write_text('\ufeff# my songs\nC:/a b.mp3\n\nD:/c.flac\n', encoding="utf-8")
        self.assertEqual(cli.read_list(p), [Path("C:/a b.mp3"), Path("D:/c.flac")])

    def test_to_pcm_makes_stereo_int16_at_48k(self):
        y = cli.to_pcm(np.full((24000, 1), 0.5, np.float32), 24000)
        self.assertEqual((y.dtype, y.shape), (np.dtype(np.int16), (48000, 2)))
        self.assertAlmostEqual(int(y[100, 1]), 16384, delta=1)

    def test_cached_song_decodes_once(self):
        src = self.tmp / "song.npy"
        np.save(src, np.zeros((480, 2), np.int16))
        a = cli.cached_song(src, self.tmp / "cache")
        mtime = a.stat().st_mtime_ns
        self.assertEqual(cli.cached_song(src, self.tmp / "cache"), a)
        self.assertEqual(a.stat().st_mtime_ns, mtime)
        self.assertEqual(np.load(a).shape, (480, 2))

    def test_pieces_cut_at_gaps_and_length(self):
        block = np.zeros((RATE, 2), np.int16)             # one second each
        blocks = [(float(t), block) for t in range(5)] + [(100.0 + t, block) for t in range(3)]
        got = [(s, len(x) // RATE) for s, x in cli.pieces(blocks, gap=10.0, longest=600.0)]
        self.assertEqual(got, [(0.0, 5), (100.0, 3)])
        self.assertEqual(sum(len(x) // RATE for _, x in cli.pieces(blocks, gap=10.0, longest=2.0)), 8)
        back = [(50.0 + t, block) for t in range(3)] + [(10.0 + t, block) for t in range(2)]   # the clock went back
        self.assertEqual([(s, len(x) // RATE) for s, x in cli.pieces(back, gap=10.0, longest=600.0)],
                         [(50.0, 3), (10.0, 2)])

    def test_night_pieces_are_named_by_their_sound(self):
        (self.tmp / "line_audio.bin").touch()
        one, two = np.zeros((60 * RATE, 2), np.int16), np.ones((60 * RATE, 2), np.int16)
        with mock.patch.object(cli, "pieces", return_value=[(0.0, one), (100.0, two)]):
            a, spans = cli.night_songs(self.tmp, self.tmp / "cache")
        with mock.patch.object(cli, "pieces", return_value=[(5.0, two)]):     # a different night, same sound
            b, _ = cli.night_songs(self.tmp, self.tmp / "cache")
        self.assertNotEqual(a[0][1], a[1][1])
        self.assertEqual(spans, [(0.0, 60.0), (100.0, 160.0)])
        self.assertEqual(b[0][1], a[1][1])

    def test_replay_finds_and_scores_around_a_stamp(self):
        import argparse
        (self.tmp / "line_audio.bin").touch()
        (self.tmp / "bad_bits.jsonl").write_text(
            '{"t": 130.0, "wall": 1, "from": "app"}\n{"t": 50.0, "wall": 2}\n{"t": 9', encoding="utf-8")  # half a line
        ps = [(0.0, np.zeros((20 * RATE, 2), np.int16)), (100.0, np.ones((120 * RATE, 2), np.int16))]
        said, scored = [], []
        a = argparse.Namespace(folder=str(self.tmp), stamps=True, around=None)
        with mock.patch.object(cli, "pieces", return_value=ps), \
                mock.patch("tools.reel_render.cache_root", return_value=self.tmp), \
                mock.patch.object(cli, "score_songs", side_effect=lambda songs, *_a, **_k: scored.append(songs)):
            got = cli.cmd_replay(a, say=said.append)
            self.assertEqual(got["places"], [[(1, 30.0)], []])
            self.assertIn("piece 2, 0:30 in", said[0])
            self.assertIn("outside the recorded sound", said[0])
            self.assertEqual(scored, [])                            # --stamps only lists
            a.stamps, a.around = False, 1
            cli.cmd_replay(a, say=said.append)
            (name, _, npy), = scored[0]
            self.assertIn("stamp 1 (piece 2, from 0:00, 45 s)", name)   # 45 s before is clipped to the piece's start
            self.assertEqual(len(np.load(npy)), 45 * RATE)
            for n in (2, 3):                                        # outside the sound / no such stamp
                a.around = n
                with self.assertRaises(SystemExit):
                    cli.cmd_replay(a, say=said.append)
        # After a restart the clock starts again: a stamp can fit two pieces, and both are given.
        self.assertEqual(cli.stamp_places([{"t": 30.0}], [(0.0, 100.0), (10.0, 50.0)]), [[(0, 30.0), (1, 20.0)]])

    def test_render_key_covers_the_flash_guard_counter(self):
        from tools import reel_render as rr
        with mock.patch.object(rr, "tree_hash", return_value="x") as th:
            rr.render_key(self.tmp, {}, self.tmp)
        self.assertIn(Path(guards.__file__).resolve(), [Path(q).resolve() for q in th.call_args_list[0][0][0]])

    def test_a_stuck_render_says_where_and_shows_every_stack(self):
        from tools import reel_render as rr
        exited = []
        with tempfile.TemporaryFile("w+") as out:
            dog = rr.Watchdog(lambda: "12.0 s of the song", stall=0.2, exit=exited.append, out=out)
            dog.thread.join(5)
            out.seek(0)
            said = out.read()
        self.assertEqual(exited, [rr.STUCK])
        self.assertIn("Render stuck: the song hasn't moved on", said)
        self.assertIn("at 12.0 s of the song", said)
        self.assertIn("most recent call first", said)           # faulthandler's stacks, every thread

    def test_a_render_that_moves_on_is_left_alone(self):
        from tools import reel_render as rr
        exited = []
        dog = rr.Watchdog(lambda: "", stall=0.3, exit=exited.append)
        for _ in range(8):
            dog.beat()
            time.sleep(0.1)
        dog.stop()
        dog.thread.join(5)
        self.assertFalse(dog.thread.is_alive())
        self.assertEqual(exited, [])

    def test_the_parent_reports_a_stuck_render_whole_and_stops_a_late_one(self):
        import subprocess
        from tools import reel_render as rr

        def child(code: str, limit: float) -> subprocess.Popen:
            log = open(self.tmp / f"c{len(os.listdir(self.tmp))}.err", "w+b")
            p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=log)
            p.errlog, p.limit, p.started = log, limit, time.perf_counter()
            return p

        stuck = ("import sys; sys.stderr.write('x' * 2_000_000 + '\\nRender stuck: at 5 s\\n'"
                 " + ''.join(f'  line {i}\\n' for i in range(40))); sys.exit(3)")
        with self.assertRaises(SystemExit) as e:
            rr.wait(child(stuck, 60), "song")                   # 2 MB of stderr: more than any pipe holds
        self.assertTrue(str(e.exception).startswith("Render of song failed, stuck:\nRender stuck: at 5 s"))
        self.assertIn("line 39", str(e.exception))
        self.assertIn("line 0", str(e.exception))               # the whole report, not the last 15 lines
        t0 = time.monotonic()
        with self.assertRaises(SystemExit) as e:
            rr.wait(child("import time; time.sleep(60)", 1), "song")
        self.assertLess(time.monotonic() - t0, 30)
        self.assertIn("still going after 1 s", str(e.exception))
        beside = child("import time; time.sleep(60)", 60)       # a render beside one that failed: stopped, not left on
        rr.stop(beside)
        self.assertIsNotNone(beside.poll())
        rr.wait(child("pass", 60), "song")                      # a good render: no fuss
        self.assertEqual([q.suffix for q in self.tmp.iterdir() if q.suffix == ".err"], [])   # logs cleared

    def test_the_backstop_grows_with_the_song(self):
        from tools import reel_render as rr
        self.assertEqual(rr.limit_for({"from": 0.0, "to": 100.0, "run_in": 0.0}), rr.SLOWEST * 100 + rr.STALL)
        self.assertEqual(rr.limit_for({"from": 100.0, "to": 160.0}), rr.SLOWEST * 150 + rr.STALL)   # + the run-in

    def test_totals_and_compare(self):
        g = fixed_grid()
        good = score.score([bulb(float(b), "a", 80, TWO[i % 2]) for i, b in enumerate(g.bars)], g, 64.0)
        bad = score.score([bulb(0.0, "a", 1)], g, 64.0)
        a = {"desk": "old", "songs": {"one": bad, "two": good}}
        b = {"desk": "new", "songs": {"one": good, "three": good}}
        t = cli.total(a["songs"])
        self.assertEqual(t["on the line"]["passed"], 1)
        self.assertTrue(cli.total_report(t))
        text = cli.compare_report(a, b)
        self.assertIn("three", text)
        self.assertIn("two", text)


class Recording(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        here = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, here)
        self.tmp = Path(tmp.name)
        self.real = (recording.LOGS, recording.LINE_OUT)
        logs = self.tmp / "logs"                     # the recordings' folder, here instead of the desk's
        names = {"LOGS": logs}
        for name in ("BULB_FLAG", "BULB_OUT", "BAR_FLAG", "BAR_OUT", "LINE_FLAG", "LINE_OUT", "STAMP_OUT"):
            names[name] = logs / getattr(recording, name).name
        names["FLAGS"] = (names["BULB_FLAG"], names["BAR_FLAG"], names["LINE_FLAG"])
        names["OUTS"] = (names["BULB_OUT"], names["BAR_OUT"], names["LINE_OUT"], names["STAMP_OUT"])
        names["PARTS"] = {"bulbs": names["BULB_FLAG"], "bar": names["BAR_FLAG"], "line": names["LINE_FLAG"]}
        for name, value in names.items():
            patch = mock.patch.object(recording, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def recorder(self, flag, out):
        """A line recorder handed to the writer, its flag already looked at; stopped when the test ends."""
        rec = recording.LineRecorder(flag, out)
        rec.cap.start()
        self.assertTrue(recording.flush())
        self.addCleanup(rec.cap.stop)
        return rec

    def test_logs_is_the_desks_own_folder(self):
        """Wherever the desk was started from, the recordings land in its own logs/ folder."""
        here = Path(recording.__file__).absolute().parent.parent / "logs"
        logs, line_out = self.real
        self.assertTrue(logs.is_absolute())
        self.assertEqual(logs, here)
        self.assertEqual(line_out.parent, here)

    def test_flag_with_a_passed_time_is_off_and_removed(self):
        f = self.tmp / "x.on"
        f.write_text("")
        self.assertTrue(recording.flag_on(f))                    # an empty flag (touch) is on
        f.write_text(f"{time.time() + 60:.0f}\n")
        self.assertTrue(recording.flag_on(f))
        f.write_text(f"{time.time() - 1:.0f}\n")
        self.assertFalse(recording.flag_on(f))
        self.assertFalse(f.exists())

    def test_each_capture_has_its_own_cap(self):
        flag, out = self.tmp / "c.on", self.tmp / "c.bin"
        flag.touch()
        cap = recording.Capture(flag, out, binary=True, limit=10)
        self.assertEqual(recording.Capture.LIMIT, 200 * 1024 * 1024)
        f = cap.open_file(1.0)
        f.write(b"x" * 20)
        self.assertIsNone(cap.open_file(2.5))
        self.assertTrue(cap.full)

    def test_line_round_trip_and_off_by_default(self):
        flag, out = self.tmp / "line.on", self.tmp / "line.bin"
        self.recorder(flag, out).write(1.0, np.full((256, 2), 0.25, np.float32))
        self.assertTrue(recording.flush())
        self.assertFalse(out.exists())                            # off: nothing written
        flag.touch()
        rec = self.recorder(flag, out)
        rec.write(1.0, np.full((256, 2), 0.25, np.float32))
        rec.write(1.1, np.full(128, -0.5, np.float32))
        self.assertTrue(recording.flush())
        rec.cap.stop()
        got = list(recording.read_line(out))
        self.assertEqual([(t, x.shape) for t, x in got], [(1.0, (256, 2)), (1.1, (128, 2))])
        self.assertEqual(int(got[0][1][0, 0]), 8192)
        self.assertEqual(int(got[1][1][0, 1]), -16384)

    def test_a_failed_write_stops_recording_quietly(self):
        flag, out = self.tmp / "line.on", self.tmp / "line.bin"
        flag.touch()
        rec = self.recorder(flag, out)
        rec.write(1.0, np.zeros((16, 2), np.float32))
        self.assertTrue(recording.flush())
        with rec.cap.lock:
            rec.cap.file.close()
            rec.cap.file = mock.Mock(write=mock.Mock(side_effect=OSError(28, "No space left on device")),
                                     tell=mock.Mock(return_value=0))
        with self.assertLogs("lightdesk", "WARNING"):
            rec.write(1.1, np.zeros((16, 2), np.float32))           # no exception reaches the listener
            self.assertTrue(recording.flush())
        self.assertTrue(rec.cap.full)
        self.assertIsNone(rec.cap.file)
        self.assertFalse(rec.cap.on)                                  # and it stops asking for more

    def test_a_stuck_disk_never_holds_up_a_write(self):
        """The writer stuck on the disk (the lock held as a slow write would): a record still only queues."""
        flag, out = self.tmp / "line.on", self.tmp / "line.bin"
        flag.touch()
        rec = self.recorder(flag, out)
        with rec.cap.lock:                                            # the writer can't touch the file meanwhile
            start = time.perf_counter()
            for i in range(200):
                rec.write(1.0 + i / 100, np.zeros((256, 2), np.float32))
            took = time.perf_counter() - start
        self.assertLess(took, 0.5)
        self.assertTrue(recording.flush())
        rec.cap.stop()
        self.assertEqual(len(list(recording.read_line(out))), 200)

    def test_a_new_night_keeps_only_the_last_one(self):
        recording.LOGS.mkdir()
        recording.LINE_OUT.write_text("night 1")
        recording.tonight(True)                                     # night 1 moves aside
        recording.LINE_OUT.write_text("night 2")
        recording.tonight(True)                                     # a second press is not a new night
        self.assertEqual(recording.LINE_OUT.read_text(), "night 2")
        self.assertEqual(recording.previous(recording.LINE_OUT).read_text(), "night 1")
        recording.tonight(False)
        recording.LINE_OUT.write_text("night 2")
        recording.tonight(True)
        self.assertEqual(recording.previous(recording.LINE_OUT).read_text(), "night 2")
        self.assertFalse(recording.LINE_OUT.exists())
        self.assertEqual(sorted(p.name for p in recording.LOGS.glob("line_audio*")), ["line_audio.prev.bin"])

    def test_not_enough_room_on_the_disk(self):
        tight = mock.Mock(free=recording.NIGHT_BYTES)
        with mock.patch.object(recording.shutil, "disk_usage", return_value=tight):
            st = recording.tonight(True)
            self.assertIn("not enough room", st["error"])
            self.assertFalse(st["on"])
            self.assertFalse(any(f.exists() for f in recording.FLAGS))
            self.assertEqual(asyncio.run(server.record_tonight_post({"on": True})).status_code, 507)

    def test_status_shows_each_part(self):
        recording.LOGS.mkdir()
        recording.BAR_FLAG.touch()
        st = recording.status()
        self.assertTrue(st["on"])
        self.assertEqual(st["parts"], {"bulbs": False, "bar": True, "line": False})

    def test_tonight_switches_all_three_until_morning(self):
        evening = datetime.datetime.now().replace(hour=21, minute=30)
        st = recording.tonight(True, evening)
        self.assertTrue(st["on"])
        until = datetime.datetime.fromtimestamp(st["until"])
        self.assertEqual((until.hour, until.date()), (6, (evening + datetime.timedelta(days=1)).date()))
        self.assertTrue(all(f.exists() for f in recording.FLAGS))
        self.assertEqual(recording.next_morning(datetime.datetime(2026, 11, 21, 2, 0)),
                         datetime.datetime(2026, 11, 21, 6, 0))
        st = recording.tonight(False)
        self.assertFalse(st["on"])
        self.assertFalse(any(f.exists() for f in recording.FLAGS))

    def test_api(self):
        self.assertFalse(asyncio.run(server.record_tonight_get())["on"])
        self.assertTrue(asyncio.run(server.record_tonight_post({"on": True}))["on"])
        self.assertTrue(asyncio.run(server.record_tonight_get())["on"])
        self.assertEqual(asyncio.run(server.record_tonight_post({"on": "yes"})).status_code, 400)
        self.assertFalse(asyncio.run(server.record_tonight_post({"on": False}))["on"])

    def test_bad_bit_stamp(self):
        st = asyncio.run(server.bad_bit({"from": "app"}))
        self.assertEqual(st["from"], "app")
        self.assertFalse(st["recording"])
        recording.tonight(True)                                     # a new night moves the stamps aside with the rest
        self.assertTrue(recording.previous(recording.STAMP_OUT).exists())
        self.assertTrue(recording.stamp("room")["recording"])
        lines = recording.STAMP_OUT.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(cli.read_stamps(recording.LOGS)[0]["from"], "room")

    def test_script_words(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        self.addCleanup(sys.path.remove, sys.path[0])
        import record_tonight
        self.assertIn("off", record_tonight.describe({"on": False, "until": None, "sizes_mb": {}}))
        on = record_tonight.describe({"on": True, "until": time.time() + 3600, "sizes_mb": {"line_audio.bin": 1.5}})
        self.assertIn("on", on)
        self.assertIn("1.5", on)
        refused = record_tonight.describe({"on": False, "until": None, "sizes_mb": {}, "error": "not enough room"})
        self.assertIn("didn't start: not enough room", refused)


@unittest.skipUnless(sys.platform == "win32", "decoding uses Windows' Media Foundation")
class Decode(unittest.TestCase):
    def test_wav_decodes_silently(self):
        import wave

        from tools.listening_check.decode import decode
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tone.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(44100)
                w.writeframes(np.full((4410, 2), 8192, np.int16).tobytes())
            x, rate = decode(p)
            self.assertEqual((rate, x.shape[1]), (44100, 2))
            self.assertAlmostEqual(float(x[100, 0]), 0.25, places=3)


class PhraseLines(unittest.TestCase):
    def test_the_drops_set_the_phrase_lines(self):
        """The change is as big on the cut bar before each drop (7) as on the drop (0): the drops decide."""
        nov = np.tile([1.0, 0.5, 0.3, 0.2, 0.2, 0.3, 0.5, 1.05], 6)
        self.assertEqual(grid.phrase_offset(nov, [8, 24, 40]), 0)
        self.assertEqual(grid.phrase_offset(nov, []), 7)

    def test_drops_split_evenly_go_to_the_bigger_change(self):
        nov = np.tile([0.4, 0.1, 0.1, 0.1, 0.1, 0.9, 0.1, 0.1], 4)
        self.assertEqual(grid.phrase_offset(nov, [8, 13]), 5)
