"""The virtual room's capture (tools/virtual_room): what it shows is exactly what the real drivers send, read the way
each light reads it, and nothing ever leaves this computer.

Each driver is run twice on the same outputs: once into a plain recording socket (what would go on the network) and
once into the virtual room's fake. The bytes must match one for one, and the fake's reading of them must be the
light's real state. Then the whole desk is run on the fake world for a moment: every light is reached, and only
through the fake.
"""
import asyncio
import collections
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import desk as desk_mod, drivers, housefiles, tv as tv_mod
from lightdesk.colour import from_kelvin, xyz_many
from lightdesk.drivers import Output, WispDriver, WledE131SunBulb, WledStrip, stepped
from tools.virtual_room import capture, server, wallfit, worker
from tools.virtual_room.capture import Bulb, Hub, Lamps, Refused, Strip

ROOT = Path(__file__).resolve().parent.parent


class Wire:
    """A socket that keeps what it's given, as the network would carry it."""
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((bytes(data), tuple(addr)))
        return len(data)


def run(coro):
    return asyncio.run(coro)


OUTPUTS = [
    Output(True, 80, rgb=(255, 40, 10)),
    Output(True, 80, rgb=(255, 40, 10)),                      # unchanged: nothing new to send
    Output(True, 35, rgb=(90, 0, 200)),
    Output(True, 7, rgb=(90, 0, 200), exact=6.6),             # below the bulbs' fine-dimming point
    Output(True, 60, kelvin=2700),
    Output(True, 30, kelvin=4000),
    Output(True, 22, rgb=(255, 120, 20), exact=21.7, flame=True),   # a flame: RGB only, white at 0
    Output(False, 1, rgb=(0, 0, 0)),
    Output(True, 100, rgb=(255, 255, 255)),
]


class BulbsGetWhatTheDriversSend(unittest.TestCase):
    """A WLED bulb in the virtual room gets the same E1.31 frames (mode 5) and JSON states as the real one sends."""
    def test_wled_bulb(self):
        cfg = {"ip": "192.0.2.10", "name": "test", "protocol": "e131", "dmx_mode": 5}
        wire, posted = Wire(), []
        real = WledE131SunBulb(cfg, wire)
        real._post_state = lambda st: posted.append(real.state_body(st)) or True
        hub = Hub({"192.0.2.10": "x"}, {"x": "bulb"}, {})
        hub.log = []
        fake = WledE131SunBulb(cfg, hub.udp)
        fake._post_state = lambda st: hub.http(fake.ip, "json/state", fake.state_body(st)) is not None

        async def play():
            for out in OUTPUTS:
                for drv in (real, fake):
                    drv.apply(out)
                    if drv._tasks.get("state") is not None:
                        await drv._tasks["state"]
                model = hub.models["x"]
                s = capture._e131_slots(wire.sent[-1][0])[1]             # the frame the real one sent last
                self.assertEqual((model.bri, model.pixel), (s[0], (s[1], s[2], s[3], s[4] + s[7])))
                self.assertEqual(model.on, out.on)
                if not out.on:
                    self.assertEqual(model.rgbw, (0, 0, 0, 0))
        run(play())
        self.assertEqual([d for d, _ in wire.sent], [d for _, _, _, d in hub.log if isinstance(d, bytes)])
        self.assertTrue(all(a == ("192.0.2.10", drivers.E131_PORT) for _, a in wire.sent))
        self.assertEqual(posted, [b for _, _, path, b in hub.log if isinstance(path, str)])
        self.assertEqual(hub.unknown, 0)

    def test_white_and_colour(self):
        b = Bulb()
        b.e131(drivers.e131_packet(bytes([255, 0, 0, 0, 255, 0, 0, 0, 0, 0]), 0))      # warm white alone
        self.assertEqual((b.kelvin, b.drive(), b.percent()), (3000, (0.0, 0.0, 0.0), 100.0))
        self.assertEqual(b.white_drive(lambda k: from_kelvin(k).to_rgb(rounded=True)), tuple(round(c / 255, 5) for c in from_kelvin(3000).to_rgb(rounded=True)))
        b.e131(drivers.e131_packet(bytes([255, 255, 0, 128, 0, 0, 0, 0, 0, 0]), 1))    # colour alone
        self.assertEqual((b.kelvin, b.drive()), (0, (1.0, 0.0, round(128 / 255, 5))))


class BarAndLampsGetWhatTheDriversSend(unittest.TestCase):
    def test_bar_frames(self):
        cfg = {"ip": "192.0.2.11", "pixels": 108, "colour": {"whites": [[1900, 255, 96, 0], [3500, 255, 240, 27], [6600, 165, 255, 93]],
                                                          "white_near": [0.02, 0.15], "white_fire": [1900, 2600]}}
        wire = Wire()
        real = WledStrip(cfg, wire)
        hub = Hub({"192.0.2.11": "bar"}, {"bar": "wled"}, {"bar": 108})
        hub.log = []
        frames = []
        hub.on_change = lambda lid, m, t: frames.append(m.frame)
        fake = WledStrip(cfg, hub.udp)
        rng = np.random.default_rng(4)
        for _ in range(20):
            px = xyz_many(rng.uniform(0, 255, (108, 3)))     # (desk colour)
            real.send_pixels(px)
            fake.send_pixels(px)
            self.assertEqual(frames[-1], np.clip(np.rint(real.last_frame), 0, 255).astype(np.uint8).tobytes())
        self.assertEqual(len(frames), 20)
        self.assertEqual([d for d, _ in wire.sent], [d for *_, d in hub.log])     # the same packets, byte for byte

    def test_frames_split_over_packets(self):
        s = Strip(600)
        data = bytes(range(256)) * 7 + bytes(8)              # 1800 bytes: two DDP packets
        packets = drivers.ddp_packets(data, 3)
        self.assertEqual(len(packets), 2)
        self.assertFalse(s.ddp(packets[0]))
        self.assertTrue(s.ddp(packets[1]))
        self.assertEqual(s.frame, data)

    def test_lamp_palettes(self):
        hub = Hub({}, {"lamps": "wisp"}, {})
        got = []
        hub.on_change = lambda lid, m, t: got.append(list(m.stops))
        drv = WispDriver({"port": "virtual-room"})
        drv.ser = hub.serial_for("lamps")
        for pal in ([(200, 30, 10), (20, 0, 90)], [(255, 180, 90)], [(0, 0, 0)], [(i * 5, 255 - i * 5, 40) for i in range(50)]):
            drv.send_palette(pal)
            frame = drv._take_pending()
            drv.ser.write(frame[:7])                        # (arriving in pieces, as a serial port may)
            drv.ser.write(frame[7:])
            self.assertEqual(got[-1], [tuple(c) for c in stepped(drv.last_palette)])

    def test_gamma_table_is_the_lamps(self):
        self.assertEqual(capture.LAMP_GAMMA_TABLE, drivers.LAMP_GAMMA_TABLE)

    def test_slip_and_osc_round_trip(self):
        lamps = Lamps()
        packet = drivers.slip(drivers.osc_message("/straylight/palette/primary/colours", [0.0, 0.5, 1.0, 1.0, 0.0, 0.25]))
        self.assertTrue(lamps.serial(packet))
        self.assertEqual(lamps.stops, [(0, 128, 255), (255, 0, 64)])


class NothingLeavesThisComputer(unittest.TestCase):
    def test_refuses_real_addresses(self):
        hub = Hub({}, {}, {})
        for host in ("192.168.1.100", "10.0.0.5", "8.8.8.8", "255.255.255.255", "192.0.20.1"):
            with self.assertRaises(Refused):
                hub.udp.sendto(b"x", (host, 4003))

    def test_whole_desk_on_the_fakes(self):
        """The real desk in the virtual room's world for a second of Music: every light is sent to, only through
        the fake, and every packet is read."""
        tmp = Path(tempfile.mkdtemp(prefix="vr-test-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        state = tmp / "state"                # the test house's files (housefiles), as server.fetch_state gathers them
        state.mkdir()
        lights = worker.prepare(housefiles.copy_to(state), tmp)
        hub = Hub({ip: lid for lid, (_, ip, _) in lights.items() if ip}, {lid: k for lid, (k, _, _) in lights.items()},
                  {lid: px for lid, (_, _, px) in lights.items()})
        seen = collections.Counter()
        hub.on_change = lambda lid, m, t: seen.update([lid])
        with ExitStack() as stack:
            def patch(obj, name, value):
                stack.enter_context(mock.patch.object(obj, name, value))
            worker.fake_world(hub, desk_mod, tv_mod, patch)
            for name in ("start", "stop"):
                stack.enter_context(mock.patch.object(desk_mod.listener, name))
            with mock.patch("socket.socket", side_effect=AssertionError("a real socket was opened")):
                desk = desk_mod.Desk(tmp / "lights.json")
            worker.settle_on_fakes(desk, hub)
            for light in desk.lights.values():
                if hasattr(light.driver, "sock"):
                    self.assertIs(light.driver.sock, hub.udp)

            async def go():
                await desk.start()
                desk.house_auto(False)
                desk.all_on()
                desk.set_mode("music")
                await asyncio.sleep(1.2)
                await desk.stop()
            asyncio.run(go())
        self.assertEqual(set(seen), set(lights))           # every light, the bar and the lamps too
        self.assertEqual(hub.unknown, 0)
        self.assertGreater(hub.udp.sent, 50)


class Timeline(unittest.TestCase):
    def test_timeline_in_words(self):
        tmp = Path(tempfile.mkdtemp(prefix="vr-rec-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        rec = server.Recording(tmp, {"name": "t", "from": 0.0, "seconds": 1.0, "panes": {"A": {"label": "this copy"}}})
        for t in (0.0, 0.5, 1.0):
            rec.add({"k": "pos", "p": "A", "t": t, "f": {"bpm": 120, "energy": 0.5}, "show": "Groove"})
        rec.add({"k": "b", "p": "A", "id": "sconceL", "t": 0.2, "pc": 64.0, "n": "Red", "d": [0.6, 0, 0], "w": 0})
        rec.add({"k": "b", "p": "A", "id": "sconceL", "t": 0.7, "pc": 20.0, "n": "Warm white", "d": [0.2, 0.15, 0.1], "w": 2700})
        rec.close()
        text = (tmp / "timeline.md").read_text(encoding="utf-8")
        self.assertIn("64% Red", text)
        self.assertIn("20% Warm white", text)
        self.assertIn("120 bpm", text)


class EachLightInItsPlace(unittest.TestCase):
    """Every bulb, lamp and the bar is drawn where Peter's plan has it (room.json), each on its own."""

    def setUp(self):
        self.plan = json.loads((housefiles.path("room.json")).read_text(encoding="utf-8"))
        self.model = wallfit.load_model()
        self.lights = json.loads((housefiles.path("lights.json")).read_text(encoding="utf-8"))

    def test_lamps_stand_where_the_plan_has_them(self):
        placed = server.place_lamps(self.plan, json.loads(json.dumps(self.model)))["lamps"]["list"]
        on_plan = {it["name"]: it for it in self.plan["items"] if it["kind"] == "lamp"}
        self.assertTrue(on_plan, "the plan names the lamps")
        own = {lp["name"]: lp for lp in self.model["lamps"]["list"]}
        for lp in placed:
            if lp["name"] in on_plan:
                self.assertTrue(lp["from_plan"])
                self.assertEqual((lp["x"], lp["y"]), (on_plan[lp["name"]]["x"], on_plan[lp["name"]]["y"]))
            else:                                    # off the plan (Striated, in the hallway): the model's own spot
                self.assertFalse(lp["from_plan"], lp["name"])
                self.assertEqual((lp["x"], lp["y"]), (own[lp["name"]]["x"], own[lp["name"]]["y"]))
        self.assertTrue({"Bounty", "Geenie"} <= {lp["name"] for lp in placed if lp["from_plan"]})

    def test_a_plan_without_the_lamps_keeps_the_models_spots(self):
        old_plan = {**self.plan, "items": [it for it in self.plan["items"] if it["kind"] != "lamp"]}
        placed = server.place_lamps(old_plan, json.loads(json.dumps(self.model)))["lamps"]["list"]
        for lp, own in zip(placed, self.model["lamps"]["list"]):
            self.assertFalse(lp["from_plan"])
            self.assertEqual((lp["x"], lp["y"]), (own["x"], own["y"]))

    def test_grouped_bulbs_fit_inside_their_fitting(self):
        """The 3D room draws each bulb at its plan spot inside its fitting: the sofa light's dome is 23 cm round its
        bulbs' middle, the island lantern 13 cm each way."""
        reach = {"sofa": 0.23 - 0.03, "islandlight": 0.13 - 0.02}
        for f in self.lights["fixtures"]:
            pts = [self.plan["lights"][b] for b in f["bulbs"]]
            self.assertGreater(len(pts), 1)
            cx, cy = sum(p["x"] for p in pts) / len(pts), sum(p["y"] for p in pts) / len(pts)
            spots = {(p["x"], p["y"]) for p in pts}
            self.assertEqual(len(spots), len(pts), f"{f['id']}: each bulb its own spot")
            for p in pts:
                self.assertLess(max(abs(p["x"] - cx), abs(p["y"] - cy)) if f["shape"] == "line"
                                else ((p["x"] - cx) ** 2 + (p["y"] - cy) ** 2) ** 0.5, reach[f["id"]])

    def test_each_lamp_in_words_is_its_own_spot_on_the_palette(self):
        stops = [(255, 0, 0)] * 5 + [(0, 0, 255)] * 5
        self.assertEqual(worker.lamp_pick(stops, 0.08), (255, 0, 0))
        self.assertEqual(worker.lamp_pick(stops, 0.58), (0, 0, 255))
        self.assertEqual(worker.lamp_pick(stops, 1.0), (255, 0, 0))     # round the palette, as the page picks
        self.assertEqual(worker.lamp_pick([], 0.3), (0, 0, 0))
        self.assertEqual(worker.LAMP_SPOTS, [lp["at"] for lp in self.model["lamps"]["list"]])
        from lightdesk import colour
        w = object.__new__(worker.Worker)
        w.colour, w.rgb_to_hs = colour, colour.rgb_to_hs
        stops = [(255, 0, 0)] * 5 + [(0, 0, 128)] * 5
        want = [["Red", 100.0] if worker.lamp_pick(stops, at)[0] else ["Blue", 50.2] for at in worker.LAMP_SPOTS]
        self.assertEqual(w._each_lamp(stops), want)
        self.assertEqual(want, [["Red", 100.0], ["Blue", 50.2], ["Red", 100.0]])   # Bounty, Geenie, Striated (0.33)
        self.assertEqual(w._each_lamp([(0, 0, 0)] * 4)[0][0], "Off (own colours)")


class WorkerPlaysASong(unittest.TestCase):
    """The worker process itself: a synthetic song in, every light's messages out, stamped with the song's time."""

    def test_worker(self):
        tmp = Path(tempfile.mkdtemp(prefix="vr-worker-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        t = np.arange(int(6 * 48000)) / 48000
        beat = (t % 0.5) / 0.5
        x = (0.4 * np.sin(2 * np.pi * 55 * t) * np.exp(-9 * beat) + 0.05 * np.sin(2 * np.pi * 330 * t))
        np.save(tmp / "song.npy", (np.stack([x, x], 1) * 32767).astype("<i2"))
        state = tmp / "state"                # the test house's files (housefiles), as server.fetch_state gathers them
        state.mkdir()
        housefiles.copy_to(state)
        proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "tools/virtual_room/worker.py"), "--src", str(ROOT),
                                 "--state", str(state), "--work", str(tmp / "work")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

        def end():
            proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
        self.addCleanup(end)
        msgs = []

        def send(c):
            proc.stdin.write(json.dumps(c) + "\n")
            proc.stdin.flush()
        deadline = time.monotonic() + 60
        played = False
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            m = json.loads(line)
            msgs.append(m)
            if m["k"] == "ready" and not played:
                played = True
                send({"cmd": "song", "path": str(tmp / "song.npy")})
                send({"cmd": "app", "msg": {"type": "mode_set", "mode": "music"}})
                send({"cmd": "play", "pos": 0})
            if m["k"] == "pos" and m.get("playing") and m["t"] > 3.0:
                break
        acks = [m for m in msgs if m["k"] == "ack" and m["cmd"] == "play"]
        self.assertTrue(acks, "the worker never started the song")
        epoch = acks[-1]["e"]
        lights = {m["id"] for m in msgs if m["k"] in ("b", "s", "l") and m["e"] == epoch}
        self.assertEqual(lights, set(msgs[0]["lights"]))
        stamps = [m["t"] for m in msgs if m["k"] == "b" and m["e"] == epoch]
        self.assertTrue(all(0 <= s <= 3.6 for s in stamps), (min(stamps), max(stamps)))



class SongFilesDecodedHere(unittest.TestCase):
    """A chosen song file goes to the server as it is and is read the way the scorecard reads songs (decode.py);
    nothing is played and no window opens (the decoder is stood in for)."""

    def test_the_file_is_read_by_the_scorecard_reader(self):
        pcm = np.arange(8, dtype=np.int16).reshape(4, 2)
        seen = []

        def read(path):
            seen.append((path.suffix, path.read_bytes()))
            return pcm
        with mock.patch("tools.scorecard.cli.read_song", side_effect=read):
            self.assertEqual(server.song_file_pcm(b"abc", "My Song.MP3"), pcm.tobytes())
            server.song_file_pcm(b"x", "trick.npy")            # never read as a numpy file from the page
            server.song_file_pcm(b"x", "no suffix")
            server.song_file_pcm(b"x", "odd.m4a?x=1/..")
        self.assertEqual(seen[0], (".mp3", b"abc"))
        self.assertEqual([sfx for sfx, _ in seen[1:]], [".bin", ".bin", ".bin"])

    def test_the_routes(self):
        tmp = Path(tempfile.mkdtemp(prefix="vr-songs-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        room = server.Room(tmp, tmp / "state", None)
        app = server.make_app(room, {})
        route = {(r.path, m): r.endpoint for r in app.routes for m in getattr(r, "methods", ())}

        class Req:
            def __init__(self, data):
                self.data = data

            async def body(self):
                return self.data
        add = route[("/api/songs", "POST")]
        song = np.zeros((server.RATE * 5, 2), np.int16)
        with mock.patch.object(server, "song_file_pcm", return_value=song.tobytes()) as dec,                 mock.patch.object(room, "publish"):
            out = asyncio.run(add(Req(b"file"), name="a.mp3"))
            dec.assert_called_once_with(b"file", "a.mp3")
            self.assertIn("id", out)
            self.assertEqual(asyncio.run(add(Req(b""), name="a.mp3")).status_code, 400)
            dec.return_value = song[: server.RATE // 2].tobytes()   # half a second: too short
            self.assertEqual(asyncio.run(add(Req(b"file"), name="b.mp3")).status_code, 400)
            dec.side_effect = RuntimeError("not a song")
            with self.assertLogs(server.log, "WARNING"):
                self.assertEqual(asyncio.run(add(Req(b"file"), name="c.txt")).status_code, 400)
        bad = route[("/api/bad-bit", "POST")]
        with tempfile.TemporaryDirectory() as d, mock.patch("lightdesk.recording.stamp") as desk_stamp:
            room.cache, room.live, room.song = Path(d), False, {"name": "a.mp3"}
            out = asyncio.run(bad({"pos": 61.234}))
            self.assertEqual((out["song"], out["live"], out["pos"]), ("a.mp3", False, 61.23))
            room.live = True
            self.assertEqual(asyncio.run(bad({"pos": 5}))["song"], None)
            lines = (Path(d) / "bad_bits.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(x)["pos"] for x in lines], [61.23, 5.0])
            self.assertEqual(asyncio.run(bad({})).status_code, 400)
            desk_stamp.assert_not_called()          # the room never stamps the desk's line-input recording


if __name__ == "__main__":
    unittest.main()


class OfflineStartsFromAnEmptyStateFolder(unittest.TestCase):
    """--offline empties the settings folder before copying this repository's files in. A file another program holds
    open (on Windows, a virtual room still running) used to be skipped silently and then crash with FileExistsError."""

    def test_clears_files_and_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "state"
            (folder / "sub").mkdir(parents=True)
            (folder / "palettes.json").write_text("{}")
            (folder / "sub" / "x.txt").write_text("x")
            server.clear_folder(folder)
            self.assertTrue(folder.is_dir())
            self.assertEqual(list(folder.iterdir()), [])

    def test_makes_the_folder_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "a" / "state"
            server.clear_folder(folder)
            self.assertTrue(folder.is_dir())

    def test_a_file_that_cannot_be_deleted_stops_with_a_clear_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "state"
            folder.mkdir()
            (folder / "room.json").write_text("{}")
            with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "Access is denied")):
                with self.assertRaises(SystemExit) as caught:
                    server.clear_folder(folder)
            self.assertIn("another virtual room", str(caught.exception))
