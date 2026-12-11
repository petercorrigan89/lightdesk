"""One desk for the virtual room, in its own process: the real lightdesk code, on fake lights.
A desk from before 25 Nov (one lights.json loader, E1.31 mode-5 bulbs only) is refused: compare new against new.

    python tools/virtual_room/worker.py --src <folder with lightdesk/> --state <folder with lights.json...> --work <dir>

Started by the virtual room's server, one per pane (A and B). It talks over its standard input and output, one JSON
message a line: commands in (the app's own messages for the desk, and play/pause/seek for the music), and out what
every light was told, stamped with the song position it was told at.

What runs is the desk as the Pi runs it: Desk, its output tick (each light at its own rate), the show engine,
the house, the drivers. Only these are swapped:
  - the network: the desk is built with a fake socket module (capture.FakeSockets), so no UDP socket exists;
    every light's address is also changed to 192.0.2.x (reserved for examples, goes nowhere) and the fake refuses any
    other, so a missed patch still can't reach a light;
  - the wisp's USB port: a fake serial port;
  - finding lights on the network, asking them their state, WLED's alive check and the TV: answered as if all found;
  - the music: the listener's capture (its _run) is fed from a song at real-time pace, a block every 21.3 ms as a
    sound card hands them over, on its stereo "line in" as the Pi hears the receiver; or, live, the listener's own
    capture runs unchanged (it hears whatever plays on this laptop).
The listener runs in the desk's process (LIGHTDESK_LISTENER=thread, a mode the desk supports) rather than its own: the
analysis is the same code; only where it runs differs.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.util
import json
import os
import queue
import shutil
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).absolute().parent
VR_ROOT = HERE.parent.parent

STATUS_EVERY = 0.1          # seconds between position reports
SNAPSHOT_EVERY = 0.3        # at most this often, the desk's state for the page's controls
FEATURES_EVERY = 0.25       # what the desk hears, for the page's strip
BAR_NAME_EVERY = 0.2        # the bar's colours in words (40 frames a second would be noise)
# Where on the wisp's palette each lamp is drawn (room_model.json), in the page's order.
LAMP_SPOTS = [lp.get("at", 0) for lp in json.loads((HERE / "room_model.json").read_text(encoding="utf-8"))["lamps"]["list"]]


def lamp_pick(stops, at: float):
    """The palette stop a lamp drawn at `at` (0-1 along it) shows: the page's pick (app.js advance), one for one."""
    if not stops:
        return (0, 0, 0)
    n = len(stops)
    return tuple(stops[min(n - 1, int(((at % 1) + 1) % 1 * n))])


class Out:
    """Messages to the server, from any thread, written by one thread in order."""

    def __init__(self, stream):
        self.stream = stream
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._write, name="vr-out", daemon=True).start()

    def __call__(self, msg: dict) -> None:
        self.q.put(msg)

    def _write(self) -> None:
        while True:
            msg = self.q.get()
            try:
                self.stream.write(json.dumps(msg, separators=(",", ":")) + "\n")
                if self.q.empty():
                    self.stream.flush()
            except (OSError, ValueError):
                os._exit(0)                      # the server has gone


TOO_OLD = ("this desk version is older than the virtual room runs (from 25 Nov: one lights.json loader, E1.31 "
           "mode-5 bulbs only); compare new against new")


def desk_reader():
    """The --src desk's own lights.json reader, and how it gives each light's colour profile (id -> profile), so the
    fake lights see what that desk version sends: the registry's (lightdesk.profiles: read, build; PR 3 on), else
    colourprofile.load and resolve (25 Nov to PR 3). Older desks can't run here (TOO_OLD)."""
    try:
        from lightdesk import profiles            # (the --src desk's: sys.path has it first)
    except ImportError:
        profiles = None
    if hasattr(profiles, "read") and hasattr(profiles, "build"):
        return profiles.read, lambda cfg: {lc["id"]: profiles.build(lc).colour for lc in cfg["lights"]}
    try:
        from lightdesk import colourprofile
    except ImportError:
        colourprofile = None
    if not hasattr(colourprofile, "load"):
        raise SystemExit(TOO_OLD)
    return colourprofile.load, lambda cfg: {lc["id"]: lc["colour"] for lc in
                                            colourprofile.resolve(cfg["lights"], cfg.get("colour_profiles"))}


def prepare(state_dir: Path, work: Path) -> dict:
    """lights.json (read as the desk reads it, desk_reader, so an older file's shape is brought up to date)
    and the desk's saved files copied to the work folder, every address changed to 192.0.2.x.
    Returns the light list: id -> (kind, fake address or None, pixels); a WLED light without pixels is a bulb
    (kind "bulb"), with them the bar ("wled")."""
    work.mkdir(parents=True, exist_ok=True)
    for name in ("room.json", "looks.json", "palettes.json", "state.json", "habits.json", "votes.json"):
        if (state_dir / name).exists():
            shutil.copy(state_dir / name, work / name)
    read, _ = desk_reader()
    # A light with a pixel map (the vine) gets its pixels, zones and dark pixels from THIS tree's map, the one the
    # page draws, whatever desk version runs (one from before maps, or a branch with another map, alike).
    spec = importlib.util.spec_from_file_location("vr_space", VR_ROOT / "lightdesk" / "space.py")
    vr_space = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vr_space)
    raw = vr_space.apply_maps(json.loads((state_dir / "lights.json").read_text(encoding="utf-8")))
    for lc in raw["lights"]:
        lc.pop("map", None)
    (work / "lights.json").write_text(json.dumps(raw, indent=1), encoding="utf-8")
    cfg = read(work / "lights.json")
    lights = {}
    for n, lc in enumerate(cfg["lights"], start=10):
        ip = None
        if "ip" in lc:
            ip = lc["ip"] = f"192.0.2.{n}"
        if lc["driver"] == "wisp":
            lc["port"] = "virtual-room"
        lc.pop("planned", None)                  # a light not installed yet (the vine) is, in the fake world
        kind = "bulb" if lc["driver"] == "wled" and "pixels" not in lc else lc["driver"]
        lights[lc["id"]] = (kind, ip, int(lc.get("pixels", 1)))
    cfg.pop("tv", None)                          # no TV to ask
    cfg.pop("colour_profiles", None)             # load()'s shipped ones: a lights.json's own would be "ignored" in the log
    (work / "lights.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    (work / "addresses.json").unlink(missing_ok=True)
    return lights


def virtual_state(work: Path, house: bool) -> None:
    """The saved state as the virtual room starts it: the house off unless asked (demos are chosen by hand), and the
    look shown on every light, as All on gives."""
    path = work / "state.json"
    try:
        s = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    s["house_on"] = house
    s["master"] = s.get("master") or 100
    path.write_text(json.dumps(s), encoding="utf-8")


class Feeder:
    """The listener's sound input. In file mode it hands the listener the song a block at a time, each when that
    block would have finished arriving from a sound card, so the desk hears the song in real time; paused, it hands
    over silence, as the line input gives when nothing plays. Live, the listener's own capture runs."""

    def __init__(self, audio, out):
        self.audio = audio
        self.out = out
        self.lock = threading.Lock()
        self.song = None                 # int16 samples, (n, 2), at the listener's rate
        self.live = False
        self.playing = False
        self.p0 = 0.0                    # song position (s) at wall time w0, while playing
        self.w0 = time.monotonic()
        self.held = 0.0                  # song position while paused
        self.epoch = 0                   # bumped by every play, pause and seek
        self.late = 0                    # blocks handed over more than a block late

    # -- the clock every capture is stamped with --
    def stamp(self, now: float | None = None) -> float:
        """Where the song is (file mode), or the wall clock in seconds (live: the page shows it as it happens)."""
        now = time.monotonic() if now is None else now
        if self.live:
            return time.time() - (time.monotonic() - now)
        with self.lock:
            return self.p0 + (now - self.w0) if self.playing else self.held

    def load(self, path: str) -> None:
        import numpy as np
        song = np.load(path, mmap_mode="r")
        with self.lock:
            self.song, self.playing, self.held = song, False, 0.0
            self.epoch += 1

    def play(self, pos: float) -> None:
        with self.lock:
            self.p0, self.w0, self.playing = max(0.0, float(pos)), time.monotonic(), self.song is not None
            self.epoch += 1

    def pause(self, pos: float | None = None) -> None:
        with self.lock:
            now = time.monotonic()
            self.held = float(pos) if pos is not None else (self.p0 + (now - self.w0) if self.playing else self.held)
            self.playing = False
            self.epoch += 1

    # -- the listener's capture thread --
    def run(self, lst) -> None:
        import numpy as np
        a = self.audio
        if self.live:
            a.Listener._run(lst)                    # the real capture: line in, else the laptop's own audio
            return
        rate, block = a.RATE, a.BLOCK
        dt = block / rate
        silence = np.zeros((block, 2), dtype=np.float32)
        epoch, k, base_w, base_p = None, 0, 0.0, 0.0
        ended = False
        while not lst._stop.is_set():
            with self.lock:
                if self.epoch != epoch:
                    epoch, k = self.epoch, 0
                    base_w = self.w0 if self.playing else time.monotonic()
                    base_p, playing, song = self.p0, self.playing, self.song
                    ended = False
            due = base_w + (k + 1) * dt                 # a block is handed over once all of it has arrived
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif -wait > 0.5:                            # far behind (the laptop was busy): carry on from now
                self.late += 1
                base_w, k = time.monotonic() - (k + 1) * dt, k
            x = silence
            if playing and song is not None:
                start = int(round(base_p * rate)) + k * block
                chunk = song[start:start + block]
                if len(chunk):
                    x = np.asarray(chunk, dtype=np.float32) / 32768.0
                    if len(x) < block:
                        x = np.concatenate((x, silence[:block - len(x)]))
                elif not ended:
                    ended = True
                    self.out({"k": "ended", "t": len(song) / rate})
            k += 1
            lst._analyse(x.mean(axis=1), "line in", x)


def fake_world(hub, desk_mod, tv_mod, patch=setattr) -> None:
    """Everything the desk would reach outside this computer, answered here: every UDP socket is the hub's fake from
    the desk's first line, every light is found where lights.json says, WLED is alive, a WLED bulb's JSON requests go to
    the hub (never the network) and it answers that it's on, an E1.31 bulb's checks ask the hub (so it's told it's
    live, and is lost and comes back as the hub's network allows), the wisp
    is plugged in (its port is the hub's fake serial port) and there's no TV. `patch` sets each one (a test passes one
    that undoes them afterwards)."""
    from tools.virtual_room import capture
    drivers = sys.modules[desk_mod.__name__.rsplit(".", 1)[0] + ".drivers"]
    Reading = drivers.Reading

    async def bulb_read(drv, *a, **k):
        return Reading(drivers.Output(True, 80, kelvin=2700))

    async def strip_read(drv, *a, **k):
        return Reading(None)            # (answers, showing nothing known: the show starts from its first frame)

    def bulb_post_state(drv, on):
        hub.http(drv.ip, "json/state", drv.state_body(on))
        return True

    def bulb_json(drv, path, body=None):
        return hub.http(drv.ip, path, body)

    def bulb_info(drv):
        info = hub.http(drv.ip, "json/info", None)
        return {**info, "mac": str(drv.cfg.get("mac") or "")} if isinstance(info, dict) else info

    async def wled_alive(drv):
        drv.online = True
        while True:
            await asyncio.sleep(60)

    async def wisp_connect(drv):
        drv.ser, drv.online = hub.serial_for("lamps"), True
        drv.on_reconnect()
        while True:
            await asyncio.sleep(60)

    async def no_tv(tv):
        while True:
            await asyncio.sleep(60)

    fake = capture.FakeSockets(hub.udp)
    for mod in (desk_mod, drivers):      # (each WLED light opens its own since the output tick; the desk one before)
        if hasattr(mod, "socket"):
            patch(mod, "socket", fake)
    patch(desk_mod, "find_wled", lambda *a, **k: {})
    patch(drivers.WledE131SunBulb, "read", bulb_read)
    patch(drivers.WledStrip, "read", strip_read)
    patch(drivers.WledE131SunBulb, "_json", bulb_json)
    patch(drivers.WledE131SunBulb, "_post_state", bulb_post_state)
    patch(drivers.WledE131SunBulb, "_check_alive", drivers.WledDriver._check_alive)   # its real checks, answered by the hub
    patch(drivers.WledE131SunBulb, "_get_info", bulb_info)
    patch(drivers.WledDriver, "_check_alive", wled_alive)
    patch(drivers.WispDriver, "_keep_connected", wisp_connect)
    patch(tv_mod.Tv, "run", no_tv)


def settle_on_fakes(desk, hub) -> None:
    """A desk built in the fake world: nothing to look for on the network (lights.json's addresses are all there is),
    and a check that every light's socket really is the fake."""
    async def no_relocate():
        return None
    desk._relocate = no_relocate
    for light in desk.lights.values():
        sock = getattr(light.driver, "sock", None)
        if sock is not None and sock is not hub.udp:
            raise SystemExit(f"{light.id} has a real socket")
        ip = getattr(light.driver, "ip", None)
        if ip is not None and not str(ip).startswith(hub.udp_prefix):
            raise SystemExit(f"{light.id} has a real address {ip}")


class Worker:
    def __init__(self, args, out):
        self.args = args
        self.out = out
        self.hour = None                 # a chosen time of day (hours), or None for the real clock
        self.loop: asyncio.AbstractEventLoop | None = None
        self.snap_due = False
        self.last_bar_name = {}
        self.palettes_sent = -1

    # -- startup --
    def boot(self) -> None:
        os.environ["LIGHTDESK_LISTENER"] = "thread"      # (read when lightdesk.audio is imported)
        src = str(Path(self.args.src).absolute())
        sys.path[:0] = [src, str(VR_ROOT)]
        work = Path(self.args.work).absolute()
        self.lights = prepare(Path(self.args.state), work)
        virtual_state(work, self.args.house)
        os.chdir(work)                                    # the desk's logs and saves land here, never in the repo
        from tools.virtual_room import capture
        from lightdesk import audio, desk as desk_mod, tv as tv_mod
        from lightdesk import colour
        if hasattr(colour, "from_kelvin"):               # desk colour (PR 3 on); older desks had these elsewhere
            rgb_to_hs, k2rgb = colour.rgb_to_hs, (lambda k: colour.from_kelvin(k).to_rgb(rounded=True))
        else:
            from lightdesk.drivers import rgb_to_hs
            k2rgb = colour.kelvin_to_rgb
        self.capture, self.audio, self.colour, self.rgb_to_hs, self.k2rgb = capture, audio, colour, rgb_to_hs, k2rgb
        loaded = Path(desk_mod.__file__).absolute()
        if not str(loaded).startswith(src):
            raise SystemExit(f"lightdesk came from {loaded}, not {src}")

        self.feeder = Feeder(audio, self.out)
        addresses = {ip: lid for lid, (_, ip, _) in self.lights.items() if ip}
        kinds = {lid: kind for lid, (kind, _, _) in self.lights.items()}
        pixels = {lid: px for lid, (_, _, px) in self.lights.items()}
        read, colours_of = desk_reader()
        colours = colours_of(read(work / "lights.json"))
        self.hub = capture.Hub(addresses, kinds, pixels, on_change=self.changed, clock=self.feeder.stamp,
                               wire=time.monotonic, colours=colours)

        fake_world(self.hub, desk_mod, tv_mod)
        clock_mod = getattr(desk_mod, "clock", None)
        if clock_mod is not None and hasattr(clock_mod, "CLOCK"):     # the desk's one clock (lightdesk/clock.py)
            wall = clock_mod.CLOCK.wall
            clock_mod.CLOCK.wall = lambda: wall() if self.hour is None else self.hour
        else:                                                           # (an older desk: its hour is Desk._hour)
            real_hour = desk_mod.Desk._hour
            desk_mod.Desk._hour = staticmethod(lambda: real_hour() if self.hour is None else self.hour)
        audio.listener._run = lambda: self.feeder.run(audio.listener)
        self.desk_mod = desk_mod
        self.desk = desk_mod.Desk(work / "lights.json")
        settle_on_fakes(self.desk, self.hub)

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        await self.desk.start()
        self.desk.listeners.append(self._snap_soon)
        self.desk.all_on()                                   # every light in the look, as All on gives
        names = {l.id: l.name for l in self.desk.lights.values()}
        self.out({"k": "ready", "lights": {lid: {"kind": k, "pixels": px, "name": names.get(lid, lid),
                                                  "room": self.desk.lights[lid].room}
                                           for lid, (k, _, px) in self.lights.items()},
                  "src": self.args.src, "pid": os.getpid()})
        self._snap_soon()
        asyncio.create_task(self._status())
        asyncio.create_task(self._network())
        threading.Thread(target=self._commands, name="vr-in", daemon=True).start()

    async def _network(self) -> None:
        """The hub's network and the bulbs' own timeouts, kept moving."""
        while True:
            self.hub.advance()
            await asyncio.sleep(0.1)

    # -- what each light was told, as it happens --
    def changed(self, lid: str, model, t: float) -> None:
        cap, e = self.capture, self.feeder.epoch
        if isinstance(model, cap.Bulb):
            k2rgb = self.k2rgb
            self.out({"k": "b", "id": lid, "t": round(t, 4), "d": model.drive(), "wd": model.white_drive(k2rgb),
                      "w": model.kelvin, "pc": round(model.percent(), 1), "n": self._bulb_name(model), "e": e})
        elif isinstance(model, cap.Strip):
            msg = {"k": "s", "id": lid, "t": round(t, 4), "px": base64.b64encode(model.frame).decode(), "e": e}
            if t - self.last_bar_name.get(lid, -1e9) >= BAR_NAME_EVERY or t < self.last_bar_name.get(lid, 0):
                self.last_bar_name[lid] = t
                msg["n"], msg["pc"] = self._strip_words(model.frame)
            self.out(msg)
        elif isinstance(model, cap.Lamps):
            flat = bytes(c for rgb in model.stops for c in rgb)
            self.out({"k": "l", "id": lid, "t": round(t, 4), "st": base64.b64encode(flat).decode(),
                      "n": self._lamp_words(model.stops), "each": self._each_lamp(model.stops), "e": e})

    def _rgb_name(self, rgb) -> str:
        if max(rgb) <= 0:
            return "Off"
        h, s = self.rgb_to_hs(*[int(round(c)) for c in rgb])
        return self.colour.hue_name(h, s)

    def _bulb_name(self, m) -> str:
        if not any(m.rgbw):
            return "Off"
        return self.colour.white_name(m.kelvin) if m.kelvin else self._rgb_name(m.looks(self.k2rgb))

    def _strip_words(self, frame: bytes):
        """The bar in words: its left, middle and right thirds as you face it, and how bright it is overall."""
        n = len(frame) // 3
        if not n:
            return "Off", 0.0
        px = [tuple(frame[i * 3:i * 3 + 3]) for i in range(n)]
        parts, total = [], 0.0
        for name, lo, hi in (("left", 0, n // 3), ("middle", n // 3, 2 * n // 3), ("right", 2 * n // 3, n)):
            seg = px[lo:hi] or px
            avg = [sum(p[c] for p in seg) / len(seg) for c in range(3)]
            total += max(avg) / 255 * 100 * len(seg) / n
            parts.append(f"{name} {self._rgb_name(avg) if max(avg) >= 1 else 'off'}")
        return ", ".join(parts), round(total, 1)

    def _each_lamp(self, stops) -> list:
        """Each lamp on its own, as the room draws it: its colour where it sits on the palette (room_model.json `at`,
        the page's own pick) and how bright that is, [name, percent] per lamp."""
        return [[self._rgb_name(rgb) if max(rgb) >= 1 else "Off (own colours)", round(max(rgb) / 255 * 100, 1)]
                for rgb in (lamp_pick(stops, at) for at in LAMP_SPOTS)]

    def _lamp_words(self, stops) -> str:
        names = []
        for rgb in stops:
            nm = self._rgb_name(rgb) if max(rgb) >= 1 else "Off (own colours)"
            if nm not in names:
                names.append(nm)
        return " / ".join(names[:4]) or "Off"

    # -- the desk's state, for the page's controls --
    def _snap_soon(self) -> None:
        if self.snap_due or self.loop is None:
            return
        self.snap_due = True
        self.loop.call_later(SNAPSHOT_EVERY, self._snap)

    def _snap(self) -> None:
        self.snap_due = False
        d = self.desk
        try:
            fresh = d.palettes_version != self.palettes_sent
            s = d.snapshot(include_palettes=fresh)
            self.palettes_sent = d.palettes_version
        except Exception as e:  # noqa: BLE001 — an older or newer desk may not describe itself the same way
            self.out({"k": "log", "msg": f"snapshot failed: {e!r}"})
            return
        keep = ("mode", "running", "master", "roomLevel", "music", "palettes", "vibes")
        msg = {"k": "snap", **{k: s[k] for k in keep if k in s}, "house": {"on": d.house.on},
               "hour": self.hour, "realHour": self.desk_mod.Desk._hour() if self.hour is None else None}
        if isinstance(msg.get("mode"), dict):
            for k in ("living", "theatreWhite", "sceneAbout", "sun", "day", "theatreLevels", "vibeHints"):
                msg["mode"].pop(k, None)
        self.out(msg)

    async def _status(self) -> None:
        last_feat = 0.0
        while True:
            await asyncio.sleep(STATUS_EVERY)
            msg = {"k": "pos", "t": round(self.feeder.stamp(), 4), "e": self.feeder.epoch, "live": self.feeder.live,
                   "playing": self.feeder.playing, "late": self.feeder.late}
            now = time.monotonic()
            if now - last_feat >= FEATURES_EVERY:
                last_feat = now
                try:
                    msg["f"] = self.desk.debug()["features"]
                    run = self.desk.run
                    if run is not None:
                        msg["show"] = run.engine.describe()
                        motion = getattr(run.engine, "motion", None)    # (an older desk has no movement modes)
                        if motion is not None:
                            msg["move"] = motion.why if run.engine.mode == "music" and not run.engine.whites else ""
                except Exception:  # noqa: BLE001
                    pass
            self.out(msg)

    # -- commands from the server --
    def _commands(self) -> None:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            self.loop.call_soon_threadsafe(self._do, cmd)
        self.loop.call_soon_threadsafe(self._quit)

    def _quit(self) -> None:
        os._exit(0)

    def _do(self, cmd: dict) -> None:
        try:
            self._do_one(cmd)
        except Exception as e:  # noqa: BLE001 — a bad command must never stop the desk
            self.out({"k": "log", "msg": f"command {cmd.get('cmd')} failed: {e!r}"})

    def _do_one(self, cmd: dict) -> None:
        c, f = cmd.get("cmd"), self.feeder
        if c == "app":
            self._app(cmd.get("msg") or {})
        elif c == "song":
            f.load(cmd["path"])
            self._restart_listener(live=False)
        elif c == "play":
            if f.live:
                self._restart_listener(live=False)
            f.play(cmd.get("pos", 0.0))
        elif c == "pause":
            f.pause(cmd.get("pos"))
        elif c == "live":
            self._restart_listener(live=bool(cmd.get("on")))
        elif c == "hour":
            v = cmd.get("value")
            self.hour = None if v is None else max(0.0, min(23.99, float(v)))
            self.desk._retune()
            self.desk._changed([])
        elif c == "quit":
            self._quit()
        if c in ("song", "play", "pause", "live"):
            self.out({"k": "ack", "cmd": c, "e": f.epoch, "t": round(f.stamp(), 4)})

    def _restart_listener(self, live: bool) -> None:
        lst = self.audio.listener
        if self.feeder.live == live and lst._thread is not None and lst._thread.is_alive():
            return
        lst.stop()
        th = lst._thread
        if th is not None:
            th.join(timeout=3.0)
        self.feeder.live = live
        if live:
            self.feeder.pause(0.0)
        lst.start()

    def _app(self, m: dict) -> None:
        """The app's own messages (lightdesk/server.py handle), for the controls the virtual room has."""
        d, kind = self.desk, m.get("type")
        if kind == "master":
            d.set_master(m.get("value", 100), by="test")
        elif kind == "room_level":
            d.set_room_level(m.get("value"), by="test")
        elif kind == "mode_set":
            d.set_mode(m.get("mode", ""), m.get("scene"))
        elif kind == "mode_tune":
            d.tune_mode(m.get("mode", ""), palette=m.get("palette"), excitement=m.get("excitement"),
                        background=m.get("background"), vibe=m.get("vibe"), lean=m.get("lean", ""),
                        freedom=m.get("freedom"), flow=m.get("flow"), scene=m.get("scene"),
                        night_deep=m.get("night_deep"))
        elif kind == "role_settings":
            d.tune_role_settings(nudge=m.get("nudge"), pin=m.get("pin"), lean=m.get("lean"), fluidity=m.get("fluidity", ""))
        elif kind == "show_stop":
            d.stop_show()
        elif kind == "house_auto":
            d.house_auto(bool(m.get("on", True)))
        elif kind == "all_on":
            d.all_on()
        elif kind == "firelight_burn":
            d.set_firelight_burn(m.get("on"))
        elif kind == "hall_dimmer":
            d.set_hall_dimmer(on=m.get("on"), full=m.get("full"), low=m.get("low"))
        elif kind == "day_set":
            d.set_day(**{k: m.get(k) for k in ("day", "evening", "night", "warmth", "overhead")})
        elif kind == "theatre_levels":
            d.set_theatre_levels(**{k: m.get(k) for k in ("bias", "casual", "bright", "music")})
        elif kind == "vibe_try":           # the vibe being shaped, as the phone app does it (desk.py)
            d.try_vibe(m.get("vibe"), m.get("settings"), m.get("from"))
        elif kind == "vibe_save":          # kept on this room's desk only (its copy of the settings)
            d.save_vibe(m.get("vibe"), m.get("settings") or {}, m.get("name"), m.get("from"))
        elif kind == "vibe_reset":
            d.reset_vibe(m.get("vibe", ""))
        elif kind == "demo_cue":           # the demo reel (demo.json): a mode or a drop, landing on the next bar line
            run = d.run
            if run is not None and hasattr(run.engine, "director"):
                run.engine.director.cue(m.get("mode"), m.get("why") or "", bool(m.get("drop")), int(m.get("hold_bars", 16) or 0))
        elif kind == "look_trials":        # the demo reel: look calls on trial (director.TRIALS), this pane only
            d.set_trials(m.get("on") or [])
        elif kind == "set":
            d.set(m.get("ids", []), on=m.get("on"), brightness=m.get("brightness"),
                  hue=m.get("hue"), sat=m.get("sat"), kelvin=m.get("kelvin"))
        else:
            self.out({"k": "log", "msg": f"not a control the virtual room passes on: {kind}"})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="folder holding the lightdesk package to run")
    ap.add_argument("--state", required=True, help="folder holding lights.json, room.json and the desk's saves")
    ap.add_argument("--work", required=True, help="scratch folder for this desk's own files")
    ap.add_argument("--house", action="store_true", help="start with the house deciding")
    args = ap.parse_args()
    # Our messages go out on the real standard output; anything else printed goes to the log (standard error).
    out = Out(os.fdopen(os.dup(1), "w", encoding="utf-8"))
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    import logging
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    w = Worker(args, out)
    w.boot()

    async def run():
        await w.start()
        while True:
            await asyncio.sleep(3600)
    asyncio.run(run())


if __name__ == "__main__":
    main()
