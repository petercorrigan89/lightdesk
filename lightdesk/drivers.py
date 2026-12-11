"""One driver per kind of light. Each turns a desired Output into that light's commands.

WLED (the bulbs and the light bar) and the Lamp OS wisp. The Govee and WiZ bulbs these replaced were retired in
Nov 2026 (docs/history/phase1-report.md has what was learnt from them).
"""
import asyncio
import bisect
import concurrent.futures
import json
import math
import logging
import queue
import socket
import struct
import threading
import sys
import time
import uuid
from dataclasses import dataclass, replace
import numpy as np

from . import live
from .finder import norm_mac
from .flashlog import FLASH, scales
from .colour import DeskColour, from_kelvin, rgb_many
from .colourprofile import LED_NAMES, NONE, ColourProfile
from .translate import BULB_CAP, FALLBACK_WHITE, LAMP_GAMMA_TABLE, BulbLeds, StripTranslator, desk_seen, for_light
from .recording import BAR_FLAG, BAR_OUT, BULB_FLAG, BULB_OUT, Capture

log = logging.getLogger("lightdesk")


@dataclass(frozen=True)
class Output:
    """What a light should be showing right now, after the master fader is applied."""
    on: bool
    brightness: int                         # 1–100
    rgb: tuple[float, float, float] | None = None   # colour mode, 0-255 unrounded: the driver rounds once, at its wire
    kelvin: int | None = None                 # white mode
    exact: float | None = None   # unrounded brightness, for lights with finer steps than whole percent
    flame: float = 0.0           # firelight: a bulb's colour LEDs stay its own (no warm white made up on them);
    #                                      between 0 and 1 while fading to or from one (looks.blend)
    under: tuple[float, float] | None = None   # handing over to firelight (Engine.white_under): (kelvin, share),
    #                                      the share of a bulb's light still the white at that kelvin, the rest the
    #                                      colour (rgb), shown by translate.BulbTranslator.handover; others show the
    #                                      colour alone
    fade_white: tuple[float, float] | None = None   # a white fading into or out of a colour (looks.blend): (kelvin,
    #                                      share), that share of the light shown just as a white at that kelvin is
    #                                      (warmer than a bulb's white LEDs go, its colour look), the rest the colour
    raw: tuple[int, ...] | None = None   # calibration only (colourtest.py): the exact LED levels, past the colour
    #                                      profile - the bar's r, g, b; a bulb's r, g, b, warm white, cool white


@dataclass
class Reading:
    """What a light said it shows, read at startup (Driver.read): the light it gives as an Output, or None if it
    answered but what it shows can't be told (another source's stream, say); for the bar, its pixels too (frame,
    room order), when it's still showing the desk's last frame. A light that didn't answer has no Reading."""
    shown: Output | None
    frame: np.ndarray | None = None


# Recordings for checking smoothness (and a night's "record tonight"): lightdesk/recording.py.
_bulb_log = Capture(BULB_FLAG, BULB_OUT, binary=False)


def record_bulb(ip: str, payload: bytes) -> None:
    """Note a command sent to a bulb, with the time, while a capture is on."""
    if _bulb_log.on:                         # (queued for the writer thread: a send never waits on the disk)
        _bulb_log.write(f'{{"t": {time.monotonic():.4f}, "ip": "{ip}", "cmd": {payload.decode()}}}\n')


def record_room(pattern: str | None, ids: list) -> None:
    """Note the room pattern the desk switched to and the lights it dips on purpose (engine.ROOM_LOG), in the bulb log."""
    if _bulb_log.on:
        _bulb_log.write(json.dumps({"t": round(time.monotonic(), 4), "room": pattern, "ids": ids}) + "\n")


class Driver:
    """How often it's sent, how early and what it can show are its profile's (profiles.py); the output tick
    (outputs.py) is the one thing that sends. CHANNELS: the colour channels it sends, by name in wire order, when its
    colour profile doesn't say (profiles.py puts the light's own in cfg["channels"]); TAKES: every set of channels it
    can send (the registry refuses any other); RAW_CAP: the most a raw frame's levels may add up to, in channels' worth
    at full (None: no limit of its own)."""
    KIND: str | None = None             # its kind of light (profiles.KINDS is keyed by it)
    CHANNELS: tuple[str, ...] = ()
    TAKES: tuple[tuple[str, ...], ...] = ()
    RAW_CAP: float | None = None

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.on_online = lambda online: None   # told each time it starts or stops answering (the desk's health watch)
        self._online: bool | None = None      # unknown till something says (taken as answering meanwhile: online)
        self.lost_at: float | None = None
        # Its address answers as another light (by MAC): proof it moved, not only switched off, so the desk looks for
        # it at once (Desk._relocate). Cleared when it answers again.
        self.moved = False
        self.on_reconnect = lambda: None
        self.on_lost = lambda: None        # it stopped answering: the desk looks for it at a new address

    @property
    def online(self) -> bool:
        """Answering, as far as the desk can tell: until a check answers or fails, it's taken to be, so nothing waits
        on a first check."""
        return self._online is not False

    @property
    def answering(self) -> bool:
        """Known to answer: it has answered since the desk started and hasn't stopped (not only taken to)."""
        return self._online is True

    @online.setter
    def online(self, value: bool) -> None:
        value = bool(value)
        was = self._online
        self._online = value
        if was != value:
            self.lost_at = None if value else time.monotonic()   # when it stopped answering (None while it answers)
        if value:
            self.moved = False
        if (True if was is None else was) != value:              # (unknown was taken as answering)
            self.on_online(value)

    def lose(self, moved: bool = False) -> None:
        """It's gone (missed its checks, the start's read got nothing, or moved: its address answers as another light).
        The one way a network light is marked lost (the serial Wisp has no address to move from): offline, and the desk told to look for it (on_lost) when that's news."""
        news = self.online or (moved and not self.moved)
        self.moved = self.moved or moved
        self.online = False
        if news:
            self.on_lost()

    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def read(self, saved: Output | None = None, frame: np.ndarray | None = None) -> Reading | None:
        """What the light shows now, as it says (None: it can't say, or didn't answer). saved and frame: what the
        desk last sent it before it stopped (its saved state), so a light still showing exactly that is read as it."""
        return None
    def apply(self, out: Output, lap=lambda stage: None) -> None:
        """Puts this output on the light (the one-colour bulbs' way; the rest take send_frame). lap: the tick's stage
        timer (outputs.TickStats.lap), told \"wire\" once the output is translated, so the send is timed apart."""
        raise NotImplementedError

    def send_frame(self, frame, raw: bool = False, on: bool | None = None, out: Output | None = None) -> None:
        """A light of many colours (Boss.decide gives it a frame): show it. Lights of one colour take apply. on:
        whether the desk has the light on (its Output's on, as apply gets it), for a light that keeps a fallback by
        it; None (a frame from off the tick) leaves that as it was. out: the Output the frame came with (the flash
        log's record of what the desk asked: flashlog.py), None off the tick."""
        raise NotImplementedError

    def seen(self, out: Output, frame, raw: bool = False, capped: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """What the light really shows for what the desk would send it (out; frame: a light of many's rows, as
        send_frame takes them, raw included; None for a light of one colour): each LED's (or colour's) light as a
        share of the light's own white at full (n), and its colour (n x 3, desk colour at its brightest channel 255,
        zeros where dark). capped False leaves out a cap on the whole frame (the bar's power cap), so each row is as
        it shows on its own: the most its colour can show (FlashGuard._lit). A light without one ignores it. The flash guard's measure (output_stage.FlashGuard), one per driver: each real light's
        comes from its translator. This one, for a light with no translator, takes the desk colour as it is."""
        return desk_seen(out, frame)

    def reported(self) -> dict:
        """What the light itself has said it took, for the phone and /api/health (never what was only asked for)."""
        return {}


# WLED's JSON goes over HTTP on pools of their own, never the event loop's shared one. The health checks have one
# pool (CHECK_WORKERS): a light that's off at the wall times out there, 4 s a check. Everything else (a bulb's white
# and power-on setting, its kept look, the reading at startup) has the other, and goes only to lights that answer.
# Each light asks one thing at a time (WledDriver._ask), so a pool needs a worker per light at most: both have more
# than the room has lights, and one slow light can never hold up another's. HTTP_GAP spaces all the requests out, so
# a room of lights coming back at once doesn't flood the Wi-Fi. Their threads are daemons (_DaemonPool), so a request
# still running when the desk stops (one that trickles its answer past every timeout) never holds up its exit.
HTTP_WORKERS = 16
CHECK_WORKERS = 16
HTTP_GAP = 0.02           # seconds between two requests starting


class _DaemonPool(concurrent.futures.Executor):
    """Up to `workers` threads, started as they're needed (a new one only when none is idle), that run what's
    submitted in turn. Unlike ThreadPoolExecutor, whose threads the interpreter joins at exit, these are daemons: a
    request the desk has let go of (WledDriver._let_go) can't keep the process alive once it's done."""

    def __init__(self, workers: int, name: str):
        self._workers, self._name = workers, name
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._idle = threading.Semaphore(0)
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []

    def submit(self, fn, /, *args, **kwargs) -> concurrent.futures.Future:
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._jobs.put((future, fn, args, kwargs))
        if self._idle.acquire(timeout=0):
            return future                    # an idle thread takes it
        with self._lock:
            if len(self._threads) < self._workers:
                t = threading.Thread(target=self._work, name=f"{self._name}_{len(self._threads)}", daemon=True)
                self._threads.append(t)
                t.start()
        return future

    def _work(self) -> None:
        while True:
            future, fn, args, kwargs = self._jobs.get()
            if future.set_running_or_notify_cancel():
                try:
                    result = fn(*args, **kwargs)
                except BaseException as e:  # noqa: BLE001 — the caller's to see, as with ThreadPoolExecutor
                    future.set_exception(e)
                else:
                    future.set_result(result)
            del future, fn, args, kwargs
            self._idle.release()


_http_pool = _DaemonPool(HTTP_WORKERS, "wled-http")
_check_pool = _DaemonPool(CHECK_WORKERS, "wled-check")
_http_lock = threading.Lock()
_http_next = 0.0


def _spaced(fn, *args):
    """fn(*args), started no sooner than HTTP_GAP after the last request started."""
    global _http_next
    with _http_lock:
        now = time.monotonic()
        wait = max(0.0, _http_next - now)
        _http_next = max(now, _http_next) + HTTP_GAP
    if wait:
        time.sleep(wait)
    return fn(*args)


def http(fn, *args) -> asyncio.Future:
    """fn(*args) on the WLED HTTP pool, awaitable from the desk's loop."""
    return asyncio.get_running_loop().run_in_executor(_http_pool, _spaced, fn, *args)


def check_http(fn, *args) -> asyncio.Future:
    """fn(*args) on the health checks' own pool (see above), awaitable from the desk's loop."""
    return asyncio.get_running_loop().run_in_executor(_check_pool, _spaced, fn, *args)


# --- WLED (an ESP32 driving addressable LEDs; local UDP) ----------------------------------------

DDP_TYPES = {3: 0x0B, 4: 0x1B}      # DDP data type by channels a LED: 8-bit RGB, 8-bit RGBW


def ddp_packets(data: bytes, seq: int, dtype: int = DDP_TYPES[3]) -> list[bytes]:
    """Split one frame of LED bytes into DDP packets (Distributed Display Protocol, as WLED reads it):
    a 10-byte header (flags 0x40 = version 1, plus 0x01 "push" on the last packet so the frame shows
    at once; a sequence number 1-15; the data type, DDP_TYPES by the strip's channels; destination 1 = the
    LEDs; then the data offset and length) and at most 1440 bytes (480 RGB or 360 RGBW LEDs) per packet."""
    out = []
    for offset in range(0, max(len(data), 1), 1440):
        chunk = data[offset:offset + 1440]
        last = offset + 1440 >= len(data)
        header = bytes([0x40 | (0x01 if last else 0x00), seq & 0x0F, dtype, 0x01]) \
            + offset.to_bytes(4, "big") + len(chunk).to_bytes(2, "big")
        out.append(header + chunk)
    return out


# E1.31 (sACN, ANSI E1.31-2018): one DMX universe a packet, sent unicast to the light. Every WLED bulb (profiles.py)
# takes 10 slots from slot 1 in WLED's DMX mode 5, Multi DRGB (WledE131SunBulb.slots).
E131_PORT = 5568
E131_UNIVERSE = 1
E131_PRIORITY = 100
E131_CID = uuid.uuid5(uuid.NAMESPACE_DNS, "lightdesk.local").bytes    # the desk's fixed source id (16 bytes)
E131_SOURCE = b"LightDesk"


def e131_packet(slots: bytes, seq: int, universe: int = E131_UNIVERSE, priority: int = E131_PRIORITY) -> bytes:
    """One E1.31 data packet carrying these DMX slots (from slot 1): the root layer (preamble, "ASC-E1.17", the
    desk's CID), the framing layer (source name, priority, sequence 0-255, universe) and the DMP layer (start code
    0, then the slots). Each layer's flags-and-length counts from its own start to the packet's end."""
    n = len(slots)
    total = 126 + n
    return (struct.pack("!HH12s", 0x0010, 0, b"ASC-E1.17\0\0\0")
            + struct.pack("!HI16s", 0x7000 | (total - 16), 4, E131_CID)
            + struct.pack("!HI64sBHBBH", 0x7000 | (total - 38), 2, E131_SOURCE, priority, 0, seq & 0xFF, 0, universe)
            + struct.pack("!HBBHHH", 0x7000 | (total - 115), 2, 0xA1, 0, 1, n + 1)
            + b"\0" + bytes(slots))


class WledDriver(Driver):
    """An ESP32 running WLED. Frames are streamed (the strip by DDP, UDP 4048; a bulb by E1.31) and shown straight
    away, with no built-in fade. The output tick (outputs.py) works a frame out at the light's rate, but only a frame that changes what
    goes on the wire is sent, and an unchanged one again after keep_alive (_transmit): a light on Wi-Fi with ten
    others drops out under a constant stream (Peter's bulbs, Nov 2026, 7 to 19 times an hour each), and a fade still
    goes at the full rate because each of its frames is new. WLED leaves a stream for its own state after its
    realtime timeout (2.5 s on the bulbs), so keep_alive stays well under that. Each light has its own
    UDP socket: a light that's gone leaves its packets queued on its own socket (the network still asking where it
    is), never on one the others share. Two kinds, decided once from lights.json: a light with "pixels" is a strip of
    addressable LEDs (WledStrip, the bar); one without is a WLED bulb, its colour, warm white and cool white
    LEDs streamed over E1.31 (WledE131SunBulb). The light's own report of its LEDs is checked against that once, and only warned about. Its LEDs'
    colour profile (colourprofile.py: lights.json "colour_profile", resolved by the light registry, profiles.build) is self.colour; without one
    the desk's numbers go as they are."""
    PORT = 4048

    def __init__(self, cfg: dict, sock: socket.socket | None = None):
        super().__init__(cfg)
        self.ip = cfg["ip"]
        colour = cfg.get("colour")
        self.colour = colour if isinstance(colour, ColourProfile) else ColourProfile.parse(cfg.get("name"), colour)
        self.channels = tuple(cfg.get("channels") or self.CHANNELS)    # its LEDs' channels by name, wire order
        if sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
        self.sock = sock
        self.seq = 0
        self.last_frame: np.ndarray | None = None
        self.keep_alive = self.KEEP_ALIVE
        self._wire: bytes | None = None     # what was last sent (None: the next frame goes whatever it is) ...
        self._wire_time = -math.inf         # ... and when. Never a sign the light is there: UDP has no answer.
        self._check: asyncio.Task | None = None
        self._asking = asyncio.Lock()       # one HTTP request at a time to this light, its checks included (_ask)
        self._tasks: dict[str, asyncio.Task] = {}
        self._pauses: set[asyncio.Future] = set()   # back-off waits in progress, ended early by _wake ...
        self._woken = 0                     # ... and how many wakes so far, so one during a request isn't lost
        self._missed = False                # the last check got no answer (the next one that does wakes the jobs)
        self._info_checked = False
        self._started: tuple[float, float] | None = None  # when WLED started, earliest and latest, at the last check
        self._let_go_of = False             # stopped for good: nothing more is sent or waited for (_let_go)
        self._posting = False               # the stop's last post has gone (_post_last): no more frames
        self._state_want: bool | None = None    # on or off: the JSON state it should fall back to (_want_state) ...
        self._state_sent: bool | None = None    # ... and the last one it took
        self._state_gen = 0                 # counts resets of _state_sent, so a post in flight can't undo one

    # An unchanged frame goes again after this long: well under the bulbs' realtime timeout (2.5 s, their
    # "if.live.timeout" 25), so two lost in a row still don't drop the stream, and a lost packet, or a bulb just
    # switched on at the wall, has the desk's look within a second. A light whose timeout reads shorter gets
    # timeout / 2.5, so two lost in a row still fit (_note_timeout).
    KEEP_ALIVE = 1.0
    RETRY = 2.0             # seconds before a JSON request that failed goes again, doubling each time it fails ...
    RETRY_MAX = 60.0        # ... up to this (_keep_trying)
    CHECK_SECONDS = 10.0
    CHECK_TIMEOUT = 4.0     # the bar answers slowly at times while it's busy showing the stream
    CLOCK_SLACK = 0.5       # seconds the light's clock and ours may drift apart between two checks (_checked)
    MISSES_LOST = 3         # checks in a row it must miss before it counts as gone (one slow answer is no reason to
                            # ask every address on the network where it went: Peter's bar, 3 Nov, about 10 times an hour)

    async def start(self) -> None:
        self._check = asyncio.create_task(self._check_alive())

    # --- shutting down ---

    STOP_TIMEOUT = 2.0           # seconds a light's stop gives its jobs to end, so none holds up the desk's stop
    ASKS_AT_MOST = 2             # requests one _ask makes at most (a power-on save: its read, then its save)


    def post_timeout(self) -> float:
        """Seconds the stop waits for its off post: the longest a request already in flight normally holds the light
        (_ask's lock; each of its requests normally gives up after CHECK_TIMEOUT), then the post itself, and a second
        over. Not a hard bound on the requests themselves (urllib's timeout is per socket operation, so one that
        trickles can run longer): the hard bound is this wait, which lets the post go, and the desk's STOP_SECONDS
        over every bulb's stop (desk.py), which this and STOP_TIMEOUT fit inside. What's let go really goes
        (_let_go): a request still trickling then runs on unheard on its daemon thread, and nothing waits for it."""
        return (self.ASKS_AT_MOST + 1) * self.CHECK_TIMEOUT + 1.0

    async def stop(self) -> None:
        """A graceful stop (the service stopped, a deploy's restart, the desk shut down): its jobs end, then, if it
        has answered and is answering, one last post (through _ask, after any request still in flight, so a late
        power-on save can't undo it) that leaves realtime and keeps what it shows (_last_body): with the house off,
        it stays dark; with the house on, the last frame as its JSON state (the bulb's hold_body, the bar's), so the
        room doesn't change while the desk is away. Without it a WLED light held the frame only for its realtime
        timeout (2.5 s on the bulbs) and then showed its own state: the bulbs their warm white fallback, a restart
        that took 32 s (26 Nov, 11:14) warm white the whole time; the bar its own JSON state, dark. The desk's tick
        has stopped by now, so from the stop's start till it ends the last frame keeps going (_keep_streaming, at
        the stream's keep-alive): a post that's slow, or late behind a request in flight, still lands on the frame,
        never on the fallback; one that fails leaves the light on its frame for its realtime timeout, then its
        fallback (as after a crash or a watchdog kill: _want_state). When the desk returns it reads what the light
        shows (reading) and glides from it; its first state post puts the fallback back for a crash. Nothing to
        hold before the desk sent it a frame, or after a colour test's frame (it isn't a look). Its jobs get
        STOP_TIMEOUT to end; the post has its own time, post_timeout(), so it's always sent after a request still
        in flight, however long that one takes to give up. A post that fails or doesn't answer in that time is let
        go: it doesn't hold up the desk. However the stop ends (done, its post let go, or the stop itself let go by
        the desk at its deadline), it ends by letting go (_let_go): the post, the frames and any job still waiting
        on a request end then and there, so nothing is left to post or send later or to hold up the desk's exit. A
        light that posts logs one line: what it did, how many ms after its stop began the post was over, and ok or
        why it failed (info, a failure a warning)."""
        began = asyncio.get_running_loop().time()
        self._cancel_jobs()
        post = None
        streaming = (asyncio.ensure_future(self._keep_streaming())
                     if self._keeps_frame() and self.answering else None)
        try:
            jobs = [t for t in (self._check, *self._tasks.values()) if t is not None and not t.done()]
            if jobs:
                await asyncio.wait(jobs, timeout=self.STOP_TIMEOUT)   # cancelled: let them end before the last post
            if not self.answering:
                return
            body = self._last_body()
            if body is None:
                return
            what, did = (("leave it off", "left it off") if self._left_off()
                         else ("hold it as it was", "held it as it was"))
            name = self.cfg.get("name", "WLED")
            post = asyncio.ensure_future(self._ask(self._post_last, body))
            try:
                await asyncio.wait([post], timeout=self.post_timeout())
            except asyncio.CancelledError:   # the desk let the stop go at its deadline: the post still out
                log.warning("%s: couldn't %s on the way out, %d ms after the stop began (failed: the desk let it go)",
                            name, what, self._ms_since(began))
                raise
            try:
                if not post.done():
                    raise TimeoutError()  # let go, not waited for: a request that hangs doesn't hold up the stop
                post.result()
            except Exception as e:  # noqa: BLE001 — on the way out; nothing more to do
                log.warning("%s: couldn't %s on the way out, %d ms after the stop began (failed: %s)",
                            name, what, self._ms_since(began), str(e) or type(e).__name__)
            else:
                log.info("%s: %s on the way out, %d ms after the stop began (ok)", name, did, self._ms_since(began))
        finally:
            self._let_go()
            for task in (post, streaming):
                if task is not None:
                    task.cancel()

    @staticmethod
    def _ms_since(began: float) -> int:
        """Whole ms on the loop's clock since began (stop's log line)."""
        return round((asyncio.get_running_loop().time() - began) * 1000)

    def _post_last(self, body: dict) -> dict:
        """The stop's post (on the HTTP pool, through _ask): the frames stop as it goes (_keep_streaming), since one
        that landed after it would put the light back in realtime, and a restart would read it as unknown."""
        self._posting = True
        return self._json("json/state", body)

    STREAM_TICK = 0.25           # seconds between the stop's offers of its last frame (_keep_streaming)

    async def _keep_streaming(self) -> None:
        """The last frame, kept going while the stop's post goes (stop): offered every STREAM_TICK (_resend_last) and
        on the wire at the stream's own keep-alive (_transmit), till the stop lets go."""
        while not (self._let_go_of or self._posting):
            self._resend_last()
            await asyncio.sleep(self.STREAM_TICK)

    # What each kind keeps on the way out (stop): whether it has a frame to keep streaming while its post goes,
    # that frame offered again, and the post (None: nothing to post).

    def _keeps_frame(self) -> bool:
        return False

    def _resend_last(self) -> None:
        pass

    def _last_body(self) -> dict | None:
        return None

    def _left_off(self) -> bool:
        """The desk last wanted it off (so a graceful stop leaves it dark)."""
        return self._state_want is False

    # --- the JSON state: what it falls back to when the stream stops ---

    def state_body(self, on: bool) -> dict:
        """The JSON state it shows once the stream stops without a stop (a crash, a watchdog kill, the Pi down):
        each kind's own (the bulb's, the bar's)."""
        raise NotImplementedError

    def _resend(self) -> None:
        """It may be showing its own state (restarted, or a bulb's preset just saved): the desk's JSON state goes again, a
        post waiting out a back-off going now, and so does its frame, whole, at the next tick (_wire cleared)."""
        self._state_gen += 1
        self._state_sent = None
        self._wire = None
        self._wake()
        if self._state_want is not None:
            self._want_state(self._state_want)

    def _want_state(self, on: bool) -> None:
        want = bool(on)
        if want != self._state_want:
            self._state_want = want
            self._wake()                         # (a post waiting out a back-off, or failing now, goes again with it)
        if self._state_want != self._state_sent:
            self._run("state", lambda: self._keep_trying(self._post_newest_state,
                                                         lambda: self._state_want == self._state_sent))

    async def _post_newest_state(self) -> None:
        """One try of the state job (_keep_trying): the newest JSON state, one post at a time. A post that went
        through can change WLED's brightness ("on" after off restores its last), so the frame, dimmer and all, goes
        again now rather than at the next keep-alive."""
        want, gen = self._state_want, self._state_gen
        if await self._ask(self._post_state, want) and gen == self._state_gen:
            self._state_sent = want              # (reset meanwhile: the bulb may have lost it, so it goes again)
            self._wire = None
            self._wake()

    def _post_state(self, on: bool) -> bool:
        import urllib.request
        payload = json.dumps(self.state_body(on), separators=(",", ":")).encode()
        record_bulb(self.ip, payload)
        try:
            req = urllib.request.Request(f"http://{self.ip}/json/state", data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=self.CHECK_TIMEOUT) as r:
                r.read()
            return True
        except Exception:  # noqa: BLE001 — tried again shortly
            return False

    def _cancel_jobs(self) -> None:
        if self._check:
            self._check.cancel()
        for task in self._tasks.values():
            task.cancel()

    def _let_go(self) -> None:
        """Stopped for good: no job starts again, and every one still running ends at once, even one waiting in
        _ask for a request already on its way (that request runs on unheard on its daemon thread). The end of
        every stop, however it ends, the desk letting go of it at its deadline included."""
        self._let_go_of = True
        self._cancel_jobs()

    async def _check_alive(self) -> None:
        """Ask WLED for its info every few seconds; streaming is one-way, so this is how we know it's there. The
        check is that one request and nothing else (what an answer starts runs on its own: _on_info)."""
        def ask() -> tuple[dict | None, float, bool]:
            asked = time.monotonic()
            try:
                info = self._get_info()
                # Any WLED-based firmware: its own builds say "brand": "WLED", but makers' builds put their own name
                # there (Athom's bulbs say "www.athom.tech"), so tell it by the WLED info itself.
                ok = isinstance(info, dict) and "ver" in info and isinstance(info.get("leds"), dict)
                if ok and not self._is_me(info):
                    return None, asked, True        # another light has its address: it moved (_checked)
                return (info if ok else None), asked, False
            except Exception:  # noqa: BLE001 — any failure means not reachable right now
                return None, asked, False

        misses = 0
        while True:
            try:
                info, asked, moved = await self._ask(ask, via=check_http)
                misses = 0 if info is not None else misses + 1
                self._checked(info, misses, asked, time.monotonic(), moved)
            except Exception:  # noqa: BLE001 — one bad check must never end the checking (it'd never be found again)
                log.exception("%s: WLED check failed", self.cfg.get("name", "WLED"))
            await asyncio.sleep(self.CHECK_SECONDS)

    def _get_info(self):
        """WLED's /json/info, read (on a worker thread); raises when it doesn't answer."""
        import urllib.request
        with urllib.request.urlopen(f"http://{self.ip}/json/info", timeout=self.CHECK_TIMEOUT) as r:
            return json.loads(r.read().decode())

    def _is_me(self, info: dict) -> bool:
        """WLED's info (/json/info, or /json/si's "info") is this light's, by MAC. The router can hand this address to
        another WLED light while ours is off (6 Dec: the two islands), and that light answers just as WLED would:
        the one check, for the health check and the start's read alike. A light with no MAC in lights.json can't
        be told apart, so any answer is taken as its own."""
        want = norm_mac(str(self.cfg.get("mac") or ""))
        return not want or norm_mac(str(info.get("mac", ""))) == want

    def _checked(self, info: dict | None, misses: int, asked: float, answered: float, moved: bool = False) -> None:
        """One check's answer (on the desk's loop), asked and answered at those times: back after being lost,
        restarted since the last check (a wall switch off and on between two checks never counts as lost), gone
        after MISSES_LOST misses, or moved (its address answered as another light): gone at once, since that's no
        slow answer but proof, and the sooner the desk looks the sooner it's back. A restart is told by when WLED
        started: its uptime is whole seconds, answered some time between asking and the answer, so it started in a
        window that holds still while it runs; a window that has moved on is a new start, however soon after the
        last one."""
        name = self.cfg.get("name", "WLED")
        restarted = False
        back = info is not None and not self.online
        answered_again = info is not None and self._missed   # a blip: missed, but not long enough to count as lost
        self._missed = info is None
        if info is not None:
            up = info.get("uptime")
            if isinstance(up, (int, float)) and not isinstance(up, bool):
                started = (asked - up - 1, answered - up)
                restarted = self._started is not None and started[0] > self._started[1] + self.CLOCK_SLACK
                self._started = started
            else:
                restarted = back             # no start time to go by: back counts as restarted, to be safe
        if back:
            log.info("%s: WLED reachable", name)
            self.online = True
        elif info is not None:
            self.online = True               # known now, not only taken to (answering)
        if restarted:
            log.info("%s: WLED restarted (power cut?); sending the look again", name)
        if back or restarted:
            self._wire = None                # the next frame goes straight away, whole
            self._wake()                     # (a job waiting out a back-off tries again now)
            self._came_back(restarted)
            self.on_reconnect()
        elif answered_again:
            self._wake()                     # (what failed in the blip goes now, its back-off from the start)
        elif moved and not self.moved:
            log.warning("%s: another light answers at %s; it has moved", name, self.ip)
            self.lose(moved=True)
        elif misses >= self.MISSES_LOST and self.online:
            log.warning("%s: WLED not responding", name)
            self.lose()
        if info is not None:
            self._on_info(info)

    def _on_info(self, info: dict) -> None:
        """WLED's /json/info answered (on the desk's loop, after the check). The first time, its LEDs are checked
        against the kind lights.json made this light; a mismatch is only warned about, never acted on. A light with
        JSON to set up starts that from here as a job of its own (_run), never inside the check."""
        if not self._info_checked:
            self._info_checked = True
            try:                             # (only a warning: a bad answer must never stop the jobs that follow)
                problem = self._info_mismatch(info["leds"])
            except Exception:  # noqa: BLE001
                log.exception("%s: couldn't check its LEDs", self.cfg.get("name", "WLED"))
                problem = None
            if problem:
                log.warning("%s: %s", self.cfg.get("name", "WLED"), problem)

    def _info_mismatch(self, leds: dict) -> str | None:
        return None

    def _came_back(self, restarted: bool = True) -> None:
        """It answers again after being lost, or it restarted (restarted: WLED's start time moved, so whatever it
        held in RAM is gone). Its frame goes again either way (_checked)."""

    def _transmit(self, wire: bytes, packets) -> bool:
        """Send packets() (made only when they go) if wire, the bytes they carry, differs from what was last sent, or
        keep_alive has passed since. The one way a WLED frame goes out. True if it went."""
        now = time.monotonic()
        if wire == self._wire and now - self._wire_time < self.keep_alive:
            return False
        for p in packets():
            self.sock.sendto(p, (self.ip, self.PORT))
        self._wire, self._wire_time = wire, now
        return True

    def _push(self, data: bytes, dtype: int) -> bool:
        def packets():
            self.seq = self.seq % 15 + 1
            return ddp_packets(data, self.seq, dtype)
        return self._transmit(bytes((dtype,)) + data, packets)

    def _note_timeout(self, cfg) -> None:
        """Its realtime timeout, from its settings (/json/cfg "if.live.timeout", tenths of a second): keep_alive
        stays at most timeout / 2.5 (two in a row lost still fit), and one too short for the keep-alive is warned about.
        Always follows the latest read: one with no usable timeout goes back to KEEP_ALIVE. Read only."""
        t = _dig(cfg, "if.live.timeout")
        self.keep_alive = self.KEEP_ALIVE
        if not isinstance(t, (int, float)) or isinstance(t, bool):
            return
        name = self.cfg.get("name", "WLED")
        if t <= 0:
            log.warning("%s: realtime timeout is %r, so the stream would drop between frames", name, t)
            return
        self.keep_alive = min(self.KEEP_ALIVE, t / 10 / 2.5)
        if t / 10 < 2.5 * self.KEEP_ALIVE:
            log.warning("%s: realtime timeout is only %.1f s; unchanged frames go every %.2f s to keep it",
                        name, t / 10, self.keep_alive)

    # --- its JSON, one request at a time ---

    def _json(self, path: str, body: dict | None = None):
        import urllib.request
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
        if data is not None:
            record_bulb(self.ip, data)       # (every post to a WLED light, the bar's included)
        req = urllib.request.Request(f"http://{self.ip}/{path}", data=data, method="GET" if data is None else "POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.CHECK_TIMEOUT) as r:
            return json.loads(r.read().decode() or "null")

    async def _ask(self, fn, *args, via=None):
        """fn(*args) on the HTTP pool (or via, the checks' own pool), never while another request to this light is
        in flight: the one way anything asks it. Cancelling the caller doesn't stop a request already on its way
        (the pool's thread runs on), so the lock is held till that request is over, however often it's cancelled
        meanwhile: the next one, the stop's last post included, can't be overtaken by it. Once the driver has let
        go (_let_go: its stop is over, nothing more will be sent) a cancel ends it at once: the request runs on
        unheard on its daemon thread, and nothing waits for it, the desk's exit included."""
        async with self._asking:
            job = asyncio.ensure_future((via or http)(fn, *args))
            try:
                return await asyncio.shield(job)
            except asyncio.CancelledError as cancel:
                while not job.done() and not self._let_go_of:   # the request finishes, its answer dropped ...
                    try:
                        await asyncio.wait([job])
                    except asyncio.CancelledError:
                        pass                     # cancelled again: still waits for it, unless it's been let go
                job.cancel()                     # (let go: its answer, if it ever comes, goes nowhere)
                raise cancel

    async def read(self, saved: Output | None = None, frame: np.ndarray | None = None) -> Reading | None:
        """What it shows now, from its state and info (/json/si, one request through _ask), worked out by reading();
        None if it didn't answer, or another light answered at its address (_is_me: then it's moved, and never
        takes that light's state as its own)."""
        try:
            si = await self._ask(self._si)
        except Exception:  # noqa: BLE001 — not answering
            return None
        if isinstance(si, dict) and isinstance(si.get("info"), dict) and not self._is_me(si["info"]):
            log.warning("%s: another light answers at %s; it has moved", self.cfg.get("name", "WLED"), self.ip)
            if not self.answering:           # (a read that came back late, after a check found it answering at
                self.moved = True            # its new address, is stale news: a check proves a move by itself)
            return None
        try:
            return self.reading(si["state"], si["info"], saved, frame)
        except Exception:  # noqa: BLE001 — an answer it can't be read from: it answered, what it shows unknown
            log.warning("%s: couldn't tell what it shows from its answer", self.cfg.get("name", "WLED"))
            return Reading(None)

    def _si(self) -> dict:
        """Its /json/si (state and info in one), with the address this machine reaches it from (info "ours"), so
        reading() can tell a stream of the desk's own from another source's (info "lip")."""
        si = self._json("json/si")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((self.ip, self.PORT))          # (no packet goes: it only picks the route)
            if isinstance(si, dict) and isinstance(si.get("info"), dict):   # (else reading() says it can't tell)
                si["info"]["ours"] = s.getsockname()[0]
        return si

    def reading(self, state: dict, info: dict, saved: Output | None, frame: np.ndarray | None) -> Reading:
        return Reading(None)

    def _run(self, name: str, make) -> None:
        """Start one of its background jobs, unless that one is still running or the driver has let go."""
        if self._let_go_of:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:                 # a frame worked out off the desk's loop (a tool, a test): no job to run
            return
        task = self._tasks.get(name)
        if task is None or task.done():
            self._tasks[name] = loop.create_task(make())

    async def _pause(self, seconds: float) -> bool:
        """Wait out a back-off, or until _wake. True if woken early."""
        nap = asyncio.ensure_future(asyncio.sleep(seconds))
        self._pauses.add(nap)
        try:
            await asyncio.wait({nap})
        finally:
            self._pauses.discard(nap)
            nap.cancel()
        return nap.cancelled()

    def _wake(self) -> None:
        """Something changed (a new want, it's back, or it answers again after a missed check): every back-off wait
        ends now (_pause), and a request in flight that fails goes again straight away (_keep_trying)."""
        self._woken += 1
        for nap in list(self._pauses):
            nap.cancel()

    async def _keep_trying(self, step, done) -> None:
        """Try step until done(): the one back-off for every JSON job. step is a plain function, run on the HTTP pool
        (_ask), or a coroutine function that makes its own requests. After a try that leaves it not done it waits
        RETRY, twice that after the next, and so on up to RETRY_MAX, so a light that answers its checks but not this
        costs a request a minute, never one a check. The back-off only spares a light that doesn't answer; it never
        holds back something new: a wake (_wake: a new want, it's back, or it answers again after a miss), during the
        wait or during the try itself, starts it again from RETRY with no wait. While it's offline nothing is asked."""
        name = self.cfg.get("name", "WLED")
        delay = self.RETRY
        while not done():
            if not self.online:
                delay = self.RETRY
                await self._pause(self.RETRY)
                continue
            woken = self._woken
            try:
                await (step() if asyncio.iscoroutinefunction(step) else self._ask(step))
            except Exception as e:  # noqa: BLE001 — tried again after the wait
                log.warning("%s: %s failed (%s)", name, getattr(step, "__name__", "request"), e)
            if done():
                return
            if self._woken != woken:             # woken while it was asking: the newest goes now
                delay = self.RETRY
                continue
            delay = self.RETRY if await self._pause(delay) else min(2 * delay, self.RETRY_MAX)

    def _send(self, frame) -> None:
        raise NotImplementedError


class WledStrip(WledDriver):
    """A strip of addressable LEDs on WLED (the light bar): every LED is its own light. Its frame rate is its
    profile's (lights.json "fps").

    The desk decides every LED's level itself: WLED's "Force max brightness" (if.live.maxbri) is meant to be on, so
    WLED's master brightness doesn't touch the stream (it halved it at 128 until 27 Nov, so desk levels 1, 2 and 3
    went out as 0, 1 and 1), and the desk holds the bar's current under WLED's own limiter (translate.StripTranslator's
    whole-frame cap), so that never acts either. LEVEL keeps the bar as bright as it was under the halving, which every other light was
    matched against. Both settings are read from its /json/cfg (_note_power) and a wrong one is warned about."""

    # The bar's levels as they were at WLED master brightness 128 (its colour_fade, about c*(128+1)/256): the bar is
    # the reference every other light was matched to, so the desk's 100% stays that bright, now at twice the steps.
    LEVEL = 129 / 256
    KIND = "strip"
    CHANNELS = ("red", "green", "blue")
    TAKES = (("red", "green", "blue"), ("red", "green", "blue", "white"))     # WLED's RGB and RGBW strips
    HEX_ORDER = ("red", "green", "blue", "white")      # a JSON colour's hex digits (WLED: RRGGBB or RRGGBBWW)
    # WLED's current model (bus_manager, global limiter): mA = sum of red+green+blue * ledma / 765, plus 1 mA a LED;
    # it cuts the whole strip once that's over maxpwr less ESP_MA (the ESP32's own share). Read from its settings
    # (_note_power); these are the bar's until then.
    LED_MA = 55
    POWER_MA = 1300
    ESP_MA = 120
    SPARE_MA = 30           # the desk's cap stays this far under WLED's, so WLED's limiter never acts

    # Its JSON state (stop's hold, _want_state's fallback). WLED's colour gamma (light.gc.col) is put on every colour
    # posted in JSON but, with "Disable gamma correction for realtime" (if.live.no-gc) on, not on the stream; so
    # while that's so a held frame goes through the inverse of WLED's table first, or it would show darker and
    # shifted (_for_json). Read from its settings (_note_gamma); WLED's defaults (gamma 2.8, the stream left alone)
    # until then.
    GAMMA = 2.8
    HOLD_NAME = "Desk hold"   # its segment's name while it holds the desk's last frame (reading knows it by this)

    def __init__(self, cfg: dict, sock: socket.socket | None = None):
        super().__init__(cfg, sock)
        self.pixels = max(1, int(cfg.get("pixels", 1)))
        self.reverse = bool(cfg.get("reverse", False))     # LED 0 at the right-hand end
        self.last_raw: np.ndarray | None = None          # the last frame as asked for, before anything below
        self.shown_frame: np.ndarray | None = None       # ... and in the bar's order, as meant (for the app)
        self._timeout_read = False                       # its realtime timeout read since it (re)started
        self.keep_alive = 0.0                            # every frame goes until its timeout is read (_note_timeout)
        self.led_ma, self.power_ma = self.LED_MA, self.POWER_MA     # its current model (translator, _note_power)
        self._json_gamma: float | None = self.GAMMA      # gamma WLED puts on JSON colours but not the stream (_note_gamma)
        self._hold: np.ndarray | None = None             # the last frame's wire bytes (None after a colour test's)

    def _on_info(self, info: dict) -> None:
        super()._on_info(info)
        if not self._timeout_read:               # a job of its own until it has gone through once (_keep_trying)
            self._run("timeout", lambda: self._keep_trying(self._read_settings, lambda: self._timeout_read))

    def _read_settings(self) -> None:
        """Its settings' realtime timeout (_note_timeout), current limit (_note_power) and gamma (_note_gamma), on a
        worker thread. Read only."""
        cfg = self._json("json/cfg") or {}
        self._note_timeout(cfg)
        self._note_power(cfg)
        self._note_gamma(cfg)
        self._timeout_read = True

    def _note_power(self, cfg: dict) -> None:
        """Its current limit (hw.led.maxpwr; 0 is no limit, so no cap) and mA per LED (its first output's ledma; 0
        is no limiter) for its translator's power cap, and a warning if "Force max brightness" is off (its master brightness would
        scale the stream on top of the desk's levels). A value it doesn't give, or one out of range, keeps the last.
        Read only: the desk never writes them."""
        name = self.cfg.get("name", "WLED")
        power, led = _dig(cfg, "hw.led.maxpwr"), _dig(cfg, "hw.led.ins.0.ledma")
        if isinstance(power, int) and not isinstance(power, bool) and power >= 0:
            self.power_ma = power
        if isinstance(led, int) and not isinstance(led, bool) and 0 <= led < 255:
            self.led_ma = led
        if _dig(cfg, "if.live.maxbri") is not True:
            log.warning("%s: Force max brightness (if.live.maxbri) is %r, not on: WLED's master brightness scales "
                        "the stream, so the bar's levels aren't the desk's", name, _dig(cfg, "if.live.maxbri"))

    def _note_gamma(self, cfg: dict) -> None:
        """The gamma WLED puts on colours posted in JSON but not on the stream: its colour gamma (light.gc.col, its
        value when over 1; 1 is off) while "Disable gamma correction for realtime" (if.live.no-gc) is on; None when
        both get the same (gamma off, or on for the stream too). Values it doesn't give keep the last. Read only."""
        col, no_gc = _dig(cfg, "light.gc.col"), _dig(cfg, "if.live.no-gc")
        if isinstance(col, (int, float)) and not isinstance(col, bool) and isinstance(no_gc, bool):
            self._json_gamma = float(col) if col > 1 and no_gc else None

    def _for_json(self, levels) -> np.ndarray:
        """Wire bytes (n x 3) as the colours to post so WLED shows those same bytes: each through the inverse of its
        gamma table (WLED's gammaT: round((i / 255) ** gamma * 255)), the nearest it can show, when JSON colours get
        a gamma the stream doesn't (_json_gamma); otherwise as they are."""
        levels = np.asarray(levels, dtype=int)
        if self._json_gamma is None:
            return levels
        table = np.floor((np.arange(256) / 255) ** self._json_gamma * 255 + 0.5)
        return np.abs(table[None, :] - levels.reshape(-1)[:, None]).argmin(axis=1).reshape(levels.shape)

    def _segment(self) -> dict:
        """Its one segment, the whole bar, solid (effect 0), as every post sets it."""
        return {"id": 0, "start": 0, "stop": self.pixels, "fx": 0}

    def state_body(self, on: bool) -> dict:
        """Its JSON state, which WLED shows once the stream stops without a stop: on, low warm white (translate.FALLBACK_WHITE, as
        the bar's translator makes it); off, dark. WLED stays on either way (the bar's power is never the desk's to
        change; dark is black). The segment is unfrozen and its name cleared, so a hold left from a graceful stop
        doesn't outlive the next desk. Full brightness: the stream doesn't follow it (if.live.maxbri, _note_power)
        and the desk's levels are the colour's."""
        seg = {**self._segment(), "frz": False, "n": ""}
        level, kelvin = FALLBACK_WHITE
        white = np.array([from_kelvin(kelvin).xyz]) * (level / 100)
        rgb = (self._for_json(self._bytes(self.translator.drive(white)[0]))[0] if on else (0,) * len(self.channels))
        return {"on": True, "bri": 255, "seg": [{**seg, "col": [[int(c) for c in rgb]]}]}

    def hold_body(self, levels) -> dict:
        """The post that keeps a frame (its wire bytes, the bar's order) on the way out: realtime ends ("live":
        false) straight into a JSON state that shows the same bytes on every LED ("i", through _for_json), frozen so
        no effect paints over it, named HOLD_NAME so the next desk knows it (reading), with no transition. A dark
        frame (or none) is the dark state (state_body)."""
        if levels is None or not np.asarray(levels).any():
            return {"live": False, "tt": 0, **self.state_body(False)}
        order = [self.channels.index(c) for c in self.HEX_ORDER if c in self.channels]
        cols = self._for_json(levels).reshape(-1, len(self.channels))[:, order]
        return {"live": False, "on": True, "bri": 255, "tt": 0,
                "seg": [{**self._segment(), "frz": True, "n": self.HOLD_NAME,
                         "i": ["".join("%02X" % int(c) for c in led) for led in cols]}]}

    def _keeps_frame(self) -> bool:
        return self._hold is not None and not self._left_off()

    def _resend_last(self) -> None:
        self._send(self._hold)

    def _last_body(self) -> dict | None:
        if self._left_off():
            return self.hold_body(None)
        return None if self._hold is None else self.hold_body(self._hold)

    @property
    def translator(self) -> StripTranslator:
        """Its output stage: its profile at LEVEL, under its current model as last read (_note_power); made again
        only when the profile or the model changes."""
        key = (id(self.colour), self.led_ma, self.power_ma)
        kept = getattr(self, "_translator", None)
        if kept is None or kept[0] != key:     # (translate.for_light: the one place a translator is made)
            kept = self._translator = (key, for_light(type(self), self.colour, self.channels,
                                                      model=(self.led_ma, self.power_ma)))
        return kept[1]

    def _came_back(self, restarted: bool = True) -> None:
        """Restarted: its settings may have changed, so its timeout is read again, every frame going till then, and
        its JSON state (the fallback) goes again."""
        if restarted:
            self._timeout_read = False
            self.keep_alive = 0.0
            self._resend()

    def _info_mismatch(self, leds: dict) -> str | None:
        count = leds.get("count")
        if isinstance(count, int) and count != self.pixels:
            return f'lights.json gives it "pixels": {self.pixels} but WLED reports {count} LEDs'
        return None

    def reading(self, state: dict, info: dict, saved: Output | None, frame: np.ndarray | None) -> Reading:
        """What the bar shows, from its answer (read): still on the desk's own stream (its realtime timeout keeps
        the last frame; info "lip" is this machine), the desk's saved output and frame, if it saved them (nothing
        it reports can be matched to them: no dimmer on its stream, and /json/live answers error 4); holding the
        desk's last frame (a graceful stop's hold: its segment frozen and named HOLD_NAME), the same; another
        source's stream, unknown; off or dark, off; otherwise its first segment's colour at its brightness (about:
        WLED's own effects aren't read; the fallback, say)."""
        seg = (state.get("seg") or [{}])[0]
        held = not info.get("live") and state.get("on") and seg.get("frz") and seg.get("n") == self.HOLD_NAME
        if info.get("live") or held:
            ours = held or (info.get("lip") and info.get("lip") == info.get("ours"))
            return Reading(saved, frame) if ours and saved is not None and frame is not None else Reading(None)
        bri = int(state.get("bri", 0))
        if not state.get("on") or bri <= 0:
            return Reading(Output(False, 0))
        rgb = tuple(float(max(0, min(255, int(c)))) for c in ((seg.get("col") or [[0, 0, 0]])[0] + [0, 0, 0])[:3])
        if not any(rgb):
            return Reading(Output(False, 0))
        return Reading(Output(True, max(1, round(bri / 2.55)), rgb=rgb, exact=bri / 2.55))

    CAPTURE = BAR_FLAG   # while this flag is on, every frame sent is recorded (for checking smoothness)

    def _record(self, data: bytes) -> None:
        if getattr(self, "_recorder", None) is None:
            self._recorder = Capture(self.CAPTURE, BAR_OUT, binary=True)
        self._capture = self._recorder.on        # (queued for the writer thread: a send never waits on the disk)
        if self._capture:
            self._recorder.write(struct.pack("<dH", time.monotonic(), len(data)) + data)
            self._watch_stalls()

    def _watch_stalls(self) -> None:
        """While recording, note where the desk was busy whenever it went more than 80 ms without working out a
        frame (an unchanged one counts: _send)."""
        import threading
        import traceback
        self._beat = time.monotonic()
        if getattr(self, "_watcher", None):
            return

        def watch():
            seen = None
            while getattr(self, "_capture", None):
                time.sleep(0.02)
                if time.monotonic() - self._beat > 0.08:
                    names = {th.ident: th.name for th in threading.enumerate()}
                    stack = " | ".join(f"[{names.get(tid, tid)}] " + " < ".join(
                        f"{fr.name}:{fr.lineno}" for fr in reversed(traceback.extract_stack(f)[-4:]))
                        for tid, f in sys._current_frames().items() if tid != threading.get_ident())
                    if stack != seen:
                        log.info("Bar stall, desk busy in: %s", stack)
                        seen = stack
            self._watcher = None
        self._watcher = threading.Thread(target=watch, daemon=True)
        self._watcher.start()

    @staticmethod
    def _bytes(frame) -> np.ndarray:
        """The whole LED levels that actually go on the wire (rounded, 0..255)."""
        return np.clip(np.rint(np.nan_to_num(np.asarray(frame, dtype=float), nan=0.0)), 0, 255)

    def _send(self, frame, path: str = "hold", out: Output | None = None, asks=None) -> None:
        """These LED levels on the wire (_push: when they change, and otherwise every keep_alive), recorded. path,
        out and asks are the flash log's (flashlog.py: FlashLog.sent), shown what went while that's on: 'frame' or
        'colour test' from send_pixels, with the desk's Output and whether its frame asked any light; 'hold' when
        the last frame goes again (_resend_last)."""
        wire = self._bytes(frame)
        data = wire.astype(np.uint8).tobytes()
        fresh = self._wire is None                # the stream starting afresh (as a bulb's: WledE131SunBulb._stream)
        if self._push(data, DDP_TYPES[len(self.channels)]):
            self._record(data)
            if FLASH.on:
                FLASH.sent_levels(self, wire, self._flash_scales, out,   # (as it went: the same whole levels)
                                  path + (", stream started afresh" if fresh else ""), asks=asks)
        elif getattr(self, "_capture", None):
            self._beat = time.monotonic()        # unchanged, so not sent: still a frame on time (no stall)

    def corrected(self, frame, raw: bool = False) -> np.ndarray:
        """The LED levels that go on the wire for a whole frame in the bar's order, as send_pixels makes them (its
        translator: profile at LEVEL, white cap, power cap; raw: the levels themselves, power cap only), rounded."""
        return self._bytes(self.translator.drive(np.asarray(frame, dtype=float), raw)[0])

    def _flash_scales(self) -> tuple:
        """The bar's channels for the flash log's measure (flashlog.scales, many), on the bulbs' scale by each
        channel's mean across the bar at its brightest: one channel full on every LED, through its translator (the
        power cap). Worked out again when the translator changes."""
        if getattr(self, "_scales_for", None) is not self.translator:
            n = len(self.channels)
            full = np.eye(n).repeat(self.pixels, axis=0).reshape(n, self.pixels, n) * 255
            self._scales = scales(self.channels, [float(self._bytes(self.translator.drive(f, True)[0])[:, i].mean())
                                                  for i, f in enumerate(full)])
            self._scales_for = self.translator
        return self._scales

    def send_frame(self, frame, raw: bool = False, on: bool | None = None, out: Output | None = None) -> None:
        if on is not None:
            self._want_state(on)       # its fallback follows the desk's on, as a bulb's does (apply), not the frame:
            #                            a black beat in a lit show isn't the house going off
        self.send_pixels(frame, raw=raw, out=out)

    def seen(self, out: Output, frame, raw: bool = False, capped: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """Driver.seen: the bar's LEDs as send_pixels shows them (the frame padded or cut to the bar, through its
        translator), row for row with the frame (any past the bar dark). Its order on the bar doesn't matter: the
        power cap is the whole bar's."""
        width = len(self.channels) if raw else 3
        rows = np.asarray(frame, dtype=float).reshape(-1, width)
        n = len(rows)
        bar = rows[: self.pixels]
        if len(bar) < self.pixels:
            bar = np.concatenate((bar, np.zeros((self.pixels - len(bar), width))))
        if self.reverse:                       # (in the order send_pixels works it out, so the send reuses it)
            y, colour = self.translator.seen(bar[::-1], raw, capped)
            y, colour = y[::-1], colour[::-1]
        else:
            y, colour = self.translator.seen(bar, raw, capped)
        if n > self.pixels:
            y = np.concatenate((y, np.zeros(n - self.pixels)))
            colour = np.concatenate((colour, np.zeros((n - self.pixels, 3))))
        return y[:n], colour[:n]

    def send_pixels(self, frame, raw: bool = False, out: Output | None = None) -> None:
        """Show one colour per LED, left to right as you face the room (already at final brightness, through the
        flash limit: boss.py). The frame is n rows of desk colour (XYZ, as an array); the whole bar is worked on
        at once (numpy). Here it's put in the bar's own LED order, through its translator (only it makes channels). raw (the
        calibration hold, colourtest.py): the frame is the LED levels themselves, one per channel (self.channels),
        past the profile and LEVEL. Either way the power cap holds (translate.StripTranslator), and the app's frame
        (shown_frame: red, green, blue) shows each LED as it comes out of it. Rounded once, so each LED keeps its hue;
        rounding adds at most half a step a channel (under 7 mA on the whole bar), well inside SPARE_MA. out: the
        desk's Output for it (send_frame), for the flash log."""
        width = len(self.channels) if raw else 3
        frame = np.asarray(frame, dtype=float).reshape(-1, width)[: self.pixels]
        asked = frame                    # (the desk asked light, looked at only if the bar went dark: a black beat is
        asks = lambda: bool(np.any(asked > 0))  # noqa: E731 — dark asked, so no blip)
        if len(frame) < self.pixels:
            frame = np.concatenate((frame, np.zeros((self.pixels - len(frame), width))))
        self.last_raw = frame
        if self.reverse:
            frame = frame[::-1]
        levels, k = self.translator.drive(frame, raw)
        wire = self._bytes(levels)
        shown = frame[:, [self.channels.index(c) for c in ("red", "green", "blue")]] if raw else rgb_many(frame)
        self.shown_frame = shown * k[:, None]
        self.last_frame = wire
        self._hold = None if raw else wire               # (a colour test's frame is never held)
        self._send(wire, "colour test" if raw else "frame", out, asks)


# WLED 0.15's PWM bulbs (Athom's) show their brightness, 0-255 (JSON "bri", E1.31's dimmer), through a fixed curve
# in the LED driver itself (BusPwm::show), whatever the gamma settings say: a straight, very low line under 21, then a
# cube. So brightness 13 gives about half a percent of the light, not 5%. The colour's 0-255 values are not curved.
WLED_PWM_LINEAR_BELOW = 21


def wled_pwm_light(bri: int) -> float:
    """The share of full light (0-1) a WLED PWM bulb gives at brightness bri (0-255)."""
    if bri <= 0:
        return 0.0
    if bri < WLED_PWM_LINEAR_BELOW:
        return bri / 2300
    return min(1.0, ((bri + 41) / 296) ** 3)


_PWM_LIGHT = tuple(wled_pwm_light(b) for b in range(256))     # rising all the way (no dip where the two parts meet)


def wled_pwm_bri(light: float) -> int:
    """The brightness (0-255) whose light (wled_pwm_light) is nearest to light (0-1): the curve's inverse."""
    if light <= 0:
        return 0
    if light >= 1:
        return 255
    i = bisect.bisect_left(_PWM_LIGHT, light)
    return i if _PWM_LIGHT[i] - light < light - _PWM_LIGHT[i - 1] else i - 1


def _dig(d, path: str):
    """d's value at a dotted path ("if.live.dmx.uni"; a number picks from a list), or None if it isn't there."""
    for key in path.split("."):
        if isinstance(d, list) and key.isdigit() and int(key) < len(d):
            d = d[int(key)]
        elif isinstance(d, dict) and key in d:
            d = d[key]
        else:
            return None
    return d


class WledE131SunBulb(WledDriver):
    """A WLED bulb streamed over E1.31 in WLED's DMX mode 5, Multi DRGB (every WLED bulb is: profiles.py),
    with its five PWM pins split into three LEDs: red-green-blue (a 3-channel bus), warm white and cool
    white (a 1-channel bus each, white management "Max", so the pixel's brightest channel is its white). The desk
    decides everything it shows, every frame: a 10-slot packet of a dimmer and three pixels, [dimmer, r, g, b, warm,
    0, 0, cool, 0, 0], on its own socket on the E1.31 port, when it changes and every keep_alive. How a look is mixed
    onto its LEDs is leds(), with its colour profile (self.colour) applied there for every colour and white. A
    white's warmth is the desk's warm/cool split (mix), so there's no CCT for the bulb to keep and nothing is posted
    to it; the bulb's own dithering (its settings' "ref") smooths the dark end. The keep-alive follows the realtime
    timeout once its settings are read (_note_timeout), KEEP_ALIVE till then. Its settings are read on connect and
    after a restart, and any that don't suit the stream are warned about (SETUP); the desk never writes them
    (tools/bulb_to_3bus.py does, with Peter's yes).

    Mode 5 takes the bulb over in realtime, so it falls back to its own state when the stream stops for its timeout
    (desk restart, deploy, Pi down) or before the desk has it. Two parts, both kept by the desk, written only when
    they differ:
    - its JSON state (state_body), which WLED shows once the stream stops: on, it's warm white on the white LEDs
      alone (Peter, 21 Nov), with no brightness (the stream's dimmer sets it); off, it stays off. Posted when on/off
      changes, the newest one at a time, again after a restart.
    - a power-on preset (BOOT, saved as preset BOOT_PRESET and made the one it starts with), so the wall switch
      brings it up in soft warm white before the desk has it, never in WLED's own default.
    The power-on job reads its settings first and hands them to _on_settings (the realtime timeout, for the
    keep-alive, and the settings warned about) whatever happens to the preset after, then saves the preset (a save
    shows it, so the desk's state and frame go again straight away) and makes it the one it starts with. Each part
    is taken on the desk's loop and done once per start of the bulb, so a try that fails part way goes on from
    there, and a restart meanwhile can't be undone by an old read (_power_gen)."""
    PORT = E131_PORT
    KIND = "bulb"
    CHANNELS = LED_NAMES
    TAKES = (LED_NAMES,)
    RAW_CAP = BULB_CAP

    # What the bulb's settings (/json/cfg) must be for the stream: (path, test, what it should be). Read and warned about on connect, never written: Peter sets them on the bulb's own page.
    SETUP = (
        ("if.live.en", lambda v: v is True, "receive UDP realtime on"),
        ("if.live.port", lambda v: v == E131_PORT, f"E1.31 port {E131_PORT}"),
        ("if.live.mc", lambda v: v is False, "multicast off"),
        ("if.live.dmx.uni", lambda v: v == E131_UNIVERSE, f"start universe {E131_UNIVERSE}"),
        ("if.live.dmx.addr", lambda v: v == 1, "DMX start address 1"),
        ("if.live.dmx.e131prio", lambda v: isinstance(v, int) and v <= E131_PRIORITY,
         f"E1.31 priority {E131_PRIORITY} or less"),
        ("if.live.offset", lambda v: v == 0, "LED offset 0"),
        ("light.gc.bri", lambda v: isinstance(v, (int, float)) and v <= 1, "brightness gamma correction off"),
        ("light.gc.col", lambda v: isinstance(v, (int, float)) and v <= 1, "colour gamma correction off"),
        ("light.scale-bri", lambda v: v == 100, "brightness factor 100%"),
        ("if.live.dmx.mode", lambda v: v == 5, "DMX mode Multi DRGB (5)"),
        ("hw.led.ins.0.type", lambda v: v == 43, "LED 1 a 3-channel PWM (RGB)"),
        ("hw.led.ins.1.type", lambda v: v == 41, "LED 2 a 1-channel PWM (warm white)"),
        ("hw.led.ins.2.type", lambda v: v == 41, "LED 3 a 1-channel PWM (cool white)"),
        ("hw.led.ins.1.rgbwm", lambda v: v == 4, "LED 2 white management Max"),
        ("hw.led.ins.2.rgbwm", lambda v: v == 4, "LED 3 white management Max"),
        ("hw.led.ins.0.ref", lambda v: v is True, "LED 1 dithering on"),
        ("hw.led.ins.1.ref", lambda v: v is True, "LED 2 dithering on"),
        ("hw.led.ins.2.ref", lambda v: v is True, "LED 3 dithering on"),
        ("if.live.maxbri", lambda v: v is False, "force max brightness off (else the dimmer is ignored)"),
        ("if.live.mso", lambda v: v is False, "realtime on every segment, not the main one alone (else only the RGB "
                                              "LED takes the stream)"),
    )

    # The fallback: warm white alone, LED 2 lit and the others dark, as its power-on preset (at about half on
    # WLED's brightness scale) and as its JSON state.
    BOOT_PRESET = 1
    BOOT = {"n": "Desk warm on", "on": True, "bri": 128,
            "seg": [{"id": 0, "start": 0, "stop": 1, "fx": 0, "col": [[0, 0, 0]]},
                    {"id": 1, "start": 1, "stop": 2, "fx": 0, "col": [[255, 255, 255]]},
                    {"id": 2, "start": 2, "stop": 3, "fx": 0, "col": [[0, 0, 0]]}]}

    def __init__(self, cfg: dict, sock: socket.socket | None = None):
        super().__init__(cfg, sock)
        self.translator = for_light(type(self), self.colour)    # desk colour onto its LEDs (translate)
        self._last_frame: tuple | None = None     # (translator, output, frame) last worked out (frame)
        self._white_sent: tuple[float, float] | None = None  # the white last sent, (kelvin, level); None: a colour or off
        self._frame: tuple[int, tuple[int, ...]] | None = None   # the last show frame applied, (dimmer, leds): the
        #                                    stop holds it (None after a colour test's frame: never held)
        self._power_on_ok = False                # the power-on job has gone through since the bulb last started
        self._power_gen = 0                      # counts restarts, so a power-on try in flight can't undo one
        self._settings: dict | None = None       # its settings, read once per start (the power-on job's first part)
        self._settings_gen = -1                  # ... the _power_gen they were read in

    def _info_mismatch(self, leds: dict) -> str | None:
        """Its LED count: all /json/info can show of the three-bus layout. "rgbw" and "lc" can't: in WLED 0.15.4
        "rgbw" is true only if one bus has both colour and white (none does here), and a white bus on white
        management Max calls itself colour in "lc". The rest of the layout is checked from /json/cfg (SETUP), on
        connect and after every restart: each bus's type, the two white buses' white management, and each bus's
        dithering ("ref"); not its start or pins."""
        count = leds.get("count")
        if isinstance(count, int) and count != 3:
            return (f"driven as a DMX mode 5 bulb (every bulb is) but WLED reports {count} LEDs; "
                    f"it wants three (RGB, warm white, cool white: tools/bulb_to_3bus.py)")
        return None

    # --- how a look is mixed onto its LEDs ---

    def leds(self, out: Output) -> BulbLeds:
        """An output (on, not raw) on the bulb's LEDs at full strength, before its level (translate.BulbLeds, 0-255
        each), decided by its translator from its colour profile. Shown by WledE131SunBulb.mix."""
        t = self.translator
        return t.leds(t.desk(out.rgb, out.kelvin), self._level(out), out.under, out.fade_white)

    def as_desk(self, out: Output) -> Output:
        """A raw output (a colour test's LED levels, colourtest.py) as desk colour giving the same mix: its colour
        LEDs as the desk colour they show (the profile undone, ColourProfile.shown, at 100 as
        BulbTranslator.seen undoes it, so a deep colour isn't clipped) and its white LEDs as a white at
        their warm and cool share (ColourProfile.kelvin), faded in by their share of the drive (fade_white, as leds()
        mixes it). Its level is left to whoever asks (the flash guard fits it). Not raw: as it is."""
        if out.raw is None:
            return out
        r, g, b, warm, cool = (max(0.0, min(255.0, float(c))) for c in out.raw)
        base = replace(out, raw=None, kelvin=None, under=None, fade_white=None, flame=0.0)
        white = warm + cool
        k = max(self.colour.warm, self.colour.kelvin(cool / white)) if white > 0 else None
        top = max(r, g, b)
        if top <= 0:
            return replace(base, rgb=None, kelvin=k) if k is not None else replace(base, rgb=(0.0, 0.0, 0.0))
        rgb = np.asarray(self.colour.shown(np.array([r, g, b]) * 100 / top), dtype=float)

        def drive(c):                           # the colour LEDs' brightest for a desk colour at full
            return max(self.translator.leds(DeskColour.from_rgb(tuple(c)), 1.0).colour)
        d = drive(rgb)
        if d <= 0:
            return replace(base, rgb=None, kelvin=k) if k is not None else replace(base, rgb=(0.0, 0.0, 0.0))
        rgb = rgb * min(255 / d, 255 / rgb.max())   # lifted to its brightest, so its level can reach the raw's
        rgb = DeskColour.from_rgb(tuple(rgb)).to_rgb()
        if k is None:
            return replace(base, rgb=rgb)
        c, w = top / drive(rgb), white / 255
        return replace(base, rgb=rgb, fade_white=(k, w / (c + w)))

    # --- the frames ---

    def mix(self, out: Output) -> BulbLeds:
        """The light each LED gives for an output (translate.BulbLeds, 0-255 each, unrounded, two channels' worth at
        most): its translator's drive at its level."""
        if not out.on:
            return BulbLeds()
        return self.translator.output(out.rgb, out.kelvin, self._level(out), out.under, out.fade_white)

    def seen(self, out: Output, frame=None, raw: bool = False, capped: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """Driver.seen: the bulb's LEDs as the wire has them (frame: the bytes and the dimmer, through WLED's
        brightness curve, wled_pwm_light), by its translator: what it counts is what the bulb is sent."""
        dim, leds = self.frame(out)
        k = _PWM_LIGHT[dim]
        return self.translator.seen(BulbLeds(*(c * k for c in leds)))

    @staticmethod
    def _level(out: Output) -> float:
        """An output's level, 0-1 (its exact brightness if it has one)."""
        return max(0.0, min(100.0, out.exact if out.exact is not None else out.brightness)) / 100

    def frame(self, out: Output) -> tuple[int, tuple[int, int, int, int, int]]:
        """_frame_of, kept for the last output: the flash guard's seen and the apply of one tick ask for the same one
        (and a bulb holding still, every tick). Kept with its translator, so a new one works it out again."""
        last = self._last_frame
        if last is not None and last[0] is self.translator and last[1] == out:
            return last[2]
        made = self._frame_of(out)
        self._last_frame = (self.translator, out, made)
        return made

    def _frame_of(self, out: Output) -> tuple[int, tuple[int, int, int, int, int]]:
        """The dimmer (0-255) and the LEDs at full strength (r, g, b, warm, cool) for an output: the mix with its
        brightest channel lifted to 255 and the dimmer set to give back that channel's light, through the inverse
        of WLED's brightness curve (wled_pwm_bri), so a dim colour keeps all its 255 steps a channel. Off is dimmer
        0; on but dark is dimmer 1 and nothing lit, so the bulb stays on."""
        if not out.on:
            return 0, (0, 0, 0, 0, 0)
        if out.raw is not None:               # calibration (colourtest.py): the LEDs as asked at full dimmer
            r, g, b, warm, cool = (int(c) for c in out.raw)
            return 255, (r, g, b, warm, cool)
        mix = self.mix(out)
        top = max(mix)
        if top <= 0:
            return 1, (0, 0, 0, 0, 0)
        r, g, b, warm, cool = (255 * c / top for c in mix)
        if out.flame:                         # a flame's colour LEDs stay its own (no warm made up on them)
            warm = max(0, min(255, round(warm)))
        else:
            warm, (r, g, b) = self.translator.whole_warm(warm, (r, g, b), top, cool)
        r, g, b, cool = (max(0, min(255, round(c))) for c in (r, g, b, cool))
        return max(1, wled_pwm_bri(top / 255)), (r, g, b, warm, cool)

    @staticmethod
    def slots(dim: int, leds: tuple[int, int, int, int, int]) -> bytes:
        """Mode 5's 10 slots: the dimmer, then three RGB pixels: the colour LEDs, then the warm white and the cool
        white, each as its pixel's first channel (white management Max makes the brightest channel the white)."""
        r, g, b, warm, cool = leds
        return bytes((dim, r, g, b, warm, 0, 0, cool, 0, 0))

    def apply(self, out: Output, lap=lambda stage: None) -> None:
        """This output, as the tick works it out at the bulb's rate; it goes on the wire when its slots change, and
        otherwise every keep_alive. Recorded as a dimmer and r, g, b, w (w: both whites). lap: Driver.apply's."""
        dim, leds = self.frame(out)
        lap("wire")
        self._frame = None if out.raw is not None else (dim, leds)   # (a colour test's frame is never held)
        self._want_state(out.on)
        white = out.on and out.rgb is None
        self._white_sent = ((out.kelvin if out.kelvin is not None else self.colour.warm, self._level(out)) if white
                            else None)
        self._stream(dim, leds, out)

    def _stream(self, dim: int, leds: tuple[int, int, int, int, int], out: Output | None = None) -> None:
        """A frame offered to the wire (_send), recorded as a dimmer and r, g, b, w (w: both whites). out: the
        output it was worked out from (apply); None when the last frame goes again (_resend_last, the hold). A frame
        that went is shown to the flash log (flashlog.py), while that's on."""
        r, g, b, warm, cool = leds
        fresh = self._wire is None                # the stream starting afresh: the first frame, a power change's save,
        #                                           a bulb back or restarted (_resend)
        went = self._send(self.slots(dim, leds), b'{"e131": [%d, %d, %d, %d, %d]}' % (dim, r, g, b,
                                                                                     min(255, warm + cool)))
        if went and FLASH.on:
            path = "hold" if out is None else "colour test" if out.raw is not None else "frame"
            FLASH.sent(self, dim, leds, out, path + (", stream started afresh" if fresh else ""))

    def reported(self) -> dict:
        """The white's warmth last sent, as the bulb shows it (ColourProfile.shown_kelvin: a bright white warmer
        than about 2760 K holds there), worked out here, not in every frame; None for a colour."""
        return {"bulbKelvin": None if self._white_sent is None else round(self.colour.shown_kelvin(*self._white_sent))}

    def reading(self, state: dict, info: dict, saved: Output | None, frame: np.ndarray | None) -> Reading:
        """What the bulb shows, from its answer (read): still on the desk's own stream (a crash restarted before
        its realtime timeout; info "lip" is this machine), the desk's saved output (the record kept while it ran,
        Desk._keep_shown), if it has one and the bulb is as on or off as it (state "on" follows the stream's dimmer,
        0 only for off; its "bri" doesn't, and its live colour can't be asked: /json/live answers error 4 on
        0.15.4); another source's stream, or ours with nothing saved or not matching it, unknown; off, off;
        otherwise its JSON state's light: the desk's saved output if that is the frame it holds (stop, hold_body), or else worked out from its
        dimmer and its three segments' colours (_guess: the warm white fallback, say)."""
        if info.get("live"):
            ours = info.get("lip") and info.get("lip") == info.get("ours")
            held = ours and saved is not None and saved.raw is None and bool(state.get("on")) == saved.on
            return Reading(saved) if held else Reading(None)
        bri = int(state.get("bri", 0))
        if not state.get("on") or bri <= 0:
            return Reading(Output(False, 0))
        segs = {int(seg.get("id", i)): seg for i, seg in enumerate(state.get("seg") or [])}

        def col(i: int) -> list[int]:
            c = (segs.get(i, {}).get("col") or [[0, 0, 0]])[0]
            return [max(0, min(255, int(x))) for x in (list(c) + [0, 0, 0])[:3]]

        r, g, b = col(0)
        leds = (r, g, b, max(col(1)), max(col(2)))
        if saved is not None and saved.raw is None and self.frame(saved) == (bri, leds):
            return Reading(saved)
        return Reading(self._guess(bri, leds))

    def _guess(self, bri: int, leds: tuple[int, int, int, int, int]) -> Output:
        """An output that gives about the light of this dimmer and these LEDs (reading): no colour lit, a white at
        the warm and cool LEDs' share (ColourProfile.kelvin); colour lit, that colour as its LEDs show it (not
        undone through the colour profile); its level found so its brightest LED gives the same light."""
        r, g, b, warm, cool = leds
        light = wled_pwm_light(bri) * max(leds)
        if light <= 0:
            return Output(True, 0, exact=0.0)
        if not (r or g or b):
            make = {"kelvin": round(self.colour.kelvin(cool / (warm + cool)))}
        else:
            make = {"rgb": (float(r), float(g), float(b))}
        lo, hi = 0.0, 100.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if max(self.mix(Output(True, round(mid), exact=mid, **make))) < light:
                lo = mid
            else:
                hi = mid
        level = (lo + hi) / 2
        return Output(True, max(1, round(level)), exact=level, **make)

    # --- falling back ---

    @classmethod
    def state_body(cls, on: bool) -> dict:
        """The JSON state for on or off: on is warm white on its three segments as in its power-on preset (LED 2
        lit, the other two dark), which the stream overrides while it runs; off is off. No brightness goes with it:
        the stream's dimmer sets it, and a post that changed it would show the frame at the wrong level until the
        next packet; when the stream stops, the bulb keeps the last dimmer's level (and the frame goes again
        straight after a post: _post_newest_state)."""
        if not on:
            return {"on": False}
        return {"on": True, "seg": [{**seg, "col": [list(c) for c in seg["col"]]} for seg in cls.BOOT["seg"]]}

    def _keeps_frame(self) -> bool:
        return self._frame is not None and not self._left_off()

    def _resend_last(self) -> None:
        self._stream(*self._frame)

    def _last_body(self) -> dict | None:
        if self._left_off():
            return {"live": False, "on": False}
        return None if self._frame is None else self.hold_body(*self._frame)

    @classmethod
    def hold_body(cls, dim: int, leds: tuple[int, ...]) -> dict:
        """The post that keeps a frame on the way out: realtime ends ("live": false) straight into a JSON state that
        shows the same light, with no transition. The JSON state shows what the stream shows: gamma is off, and the
        white LEDs' segments (one-channel PWM) take the brightest of their colour's channels. A dark frame is left
        off (WLED's brightness 0 is off anyway). Each segment is as in BOOT (its LEDs, effect 0: solid), so a
        segment changed in WLED's own app still shows the frame."""
        r, g, b, warm, cool = leds
        if dim <= 0 or not any(leds):
            return {"live": False, "on": False}
        cols = ([r, g, b], [warm] * 3, [cool] * 3)
        return {"live": False, "on": True, "bri": int(dim), "tt": 0,
                "seg": [{**seg, "col": [c]} for seg, c in zip(cls.BOOT["seg"], cols)]}

    # --- the power-on preset ---

    def _on_info(self, info: dict) -> None:
        super()._on_info(info)
        if not self._power_on_ok:                # a job of its own until it has gone through once (_keep_trying)
            self._run("power-on", lambda: self._keep_trying(self._power_on_step, lambda: self._power_on_ok))

    @classmethod
    def _is_boot(cls, saved) -> bool:
        """The saved preset has what the desk sets (WLED keeps more fields in it, and more colours and channels,
        which don't matter as long as the extra channels are 0)."""
        if not isinstance(saved, dict) or any(saved.get(k) != cls.BOOT[k] for k in ("n", "on", "bri")):
            return False
        segs = saved.get("seg")
        segs = [segs] if isinstance(segs, dict) else segs
        if not isinstance(segs, list) or len(segs) < len(cls.BOOT["seg"]):
            return False
        for want, seg in zip(cls.BOOT["seg"], segs):
            if not isinstance(seg, dict):
                return False
            for key, value in want.items():
                if key == "id":
                    continue
                if key == "col":
                    col = seg.get("col")
                    first = col[0] if isinstance(col, list) and col else None
                    if (not isinstance(first, list) or first[:len(value[0])] != value[0]
                            or any(first[len(value[0]):])):
                        return False
                elif seg.get(key) != value:
                    return False
        return True

    def _read_settings(self) -> dict | None:
        """Its settings (/json/cfg), on the HTTP pool, or None if they couldn't be read (logged)."""
        try:
            settings = self._json("json/cfg")
            return settings if isinstance(settings, dict) else {}
        except Exception as e:  # noqa: BLE001 — tried again after a wait (_keep_trying)
            log.warning("%s: couldn't read its settings (%s)", self.cfg.get("name", "WLED"), e)
            return None

    def _save_power_on_preset(self) -> str | None:
        """BOOT saved as preset BOOT_PRESET if it isn't already, on the HTTP pool: "kept" (it was there), "saved",
        "maybe" (the save was sent but didn't answer: it may have gone through) or None (couldn't read its presets;
        nothing sent). Both failures are logged."""
        name = self.cfg.get("name", "WLED")
        try:
            presets = self._json("presets.json") or {}
        except Exception as e:  # noqa: BLE001 — tried again after a wait (_keep_trying)
            log.warning("%s: couldn't read its presets (%s)", name, e)
            return None
        if self._is_boot(presets.get(str(self.BOOT_PRESET)) if isinstance(presets, dict) else None):
            return "kept"
        try:
            self._json("json/state", {"psave": self.BOOT_PRESET, "o": True, **self.BOOT})
        except Exception as e:  # noqa: BLE001 — tried again after a wait (_keep_trying)
            log.warning("%s: couldn't save the power-on preset (%s)", name, e)
            return "maybe"
        log.info("%s: power-on preset saved", name)
        return "saved"

    def _start_with_power_on_preset(self, settings: dict) -> bool:
        """Its settings' boot preset made BOOT_PRESET if it isn't already, on the HTTP pool: whether it is now."""
        if (settings.get("def") or {}).get("ps") == self.BOOT_PRESET:
            return True
        name = self.cfg.get("name", "WLED")
        try:
            self._json("json/cfg", {"def": {"ps": self.BOOT_PRESET}})
        except Exception as e:  # noqa: BLE001 — tried again after a wait (_keep_trying)
            log.warning("%s: couldn't make it start with the power-on preset (%s)", name, e)
            return False
        log.info("%s: starts with the power-on preset", name)
        return True

    async def _power_on_step(self) -> None:
        """One try of the power-on job (_keep_trying), each part on the HTTP pool and taken on the desk's loop only
        if the bulb hasn't restarted meanwhile (then it all goes again):
        1. its settings read and taken (_on_settings), once per start, before and whatever the rest does;
        2. the preset saved if it isn't there, and if a save was sent (which shows it, even one that didn't
           answer) the desk's state and frame sent again (_resend) at once, not after the rest goes through;
        3. the preset made the one it starts with.
        A try that fails part way leaves what it did done, so the next one goes on from there."""
        gen = self._power_gen
        if self._settings_gen != gen:
            settings = await self._ask(self._read_settings)
            if settings is None or gen != self._power_gen:
                return
            self._settings, self._settings_gen = settings, gen
            self._on_settings(settings)
        saved = await self._ask(self._save_power_on_preset)
        if gen != self._power_gen:
            return
        if saved in ("saved", "maybe"):
            self._resend()
        if saved not in ("saved", "kept"):
            return
        if await self._ask(self._start_with_power_on_preset, self._settings) and gen == self._power_gen:
            self._power_on_ok = True

    def _on_settings(self, settings: dict) -> None:
        """Its realtime timeout, for the keep-alive, and any setting that doesn't suit the stream warned about
        (SETUP), from the one read the power-on setup makes."""
        self._note_timeout(settings)
        self._warn_setup(settings)

    def _came_back(self, restarted: bool = True) -> None:
        """Restarted: it may be a reset bulb, so its power-on preset is checked again (and its settings read), and
        it's showing its own state, so the desk's goes again. Only back after missed checks, it still has both (the
        frame goes again anyway: _checked), so nothing is asked of it."""
        if restarted:
            self._power_gen += 1
            self._power_on_ok = False
            self._resend()

    # --- the wire and its settings ---

    def _send(self, slots: bytes, record: bytes) -> bool:
        """These slots as one E1.31 packet, when they change and otherwise every keep_alive (_transmit); what went is
        recorded (record_bulb) as record. True if it went."""
        def packets():
            self.seq = (self.seq + 1) % 256
            return (e131_packet(slots, self.seq),)
        if self._transmit(slots, packets):
            record_bulb(self.ip, record)
            return True
        return False

    def _warn_setup(self, cfg: dict) -> None:
        """Warn about any setting in cfg that doesn't suit the stream (SETUP)."""
        wrong = [f"{path} is {_dig(cfg, path)!r} (want {want})" for path, ok, want in self.SETUP
                 if not ok(_dig(cfg, path))]
        if wrong:
            log.warning("%s: settings that don't suit the E1.31 stream: %s", self.cfg.get("name", "WLED"),
                        "; ".join(wrong))

# --- Lamp OS wisp (an ESP32 on USB that paints a palette across the lamps) ----------------------

# Where a wisp can show up: the ESP32-C6 board's own USB (Espressif), or a classic ESP32 board's USB-serial
# chip (Silicon Labs CP210x, WCH CH340, FTDI). Those chips are on lamps and other boards too, so a
# port is only used once the board on it answers like a wisp.
WISP_USB_VENDORS = {0x303A, 0x10C4, 0x1A86, 0x0403}


def osc_message(address: str, floats: list[float]) -> bytes:
    """One OSC 1.0 message: the address and the type tags, each padded to 4 bytes, then big-endian floats."""
    def padded(s: str) -> bytes:
        b = s.encode() + b"\0"
        return b + b"\0" * (-len(b) % 4)
    return padded(address) + padded("," + "f" * len(floats)) + struct.pack(f">{len(floats)}f", *floats)


def slip(packet: bytes) -> bytes:
    """SLIP framing (RFC 1055), double-ended: the wisp reads anything outside a frame as console text."""
    body = packet.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0" + body + b"\xc0"


def _twins(rgb: tuple) -> list:
    """Two stops for one colour that the wisp won't merge (8 apart in a channel) and that the lamps show
    alike. The 8 goes in the channel where it changes the light least after the lamps' gamma: usually the
    weakest one, where it's often no change at all (0 and 8 both show as 0). If even that is a tenth of the
    colour's light or more (a dim lamp near white), the two are the plain colour (the run merges into one
    stop: a lamp near the run's edge gets a blend, which beats lamps at different levels)."""
    rgb = tuple(int(round(c)) for c in rgb)
    g = LAMP_GAMMA_TABLE
    best = None
    for i, v in enumerate(rgb):
        lo = max(0, min(247, v - 4))
        cost = g[lo + 8] - g[lo]
        if best is None or cost < best[0]:
            best = (cost, i, lo)
    cost, i, lo = best
    if cost * 10 >= g[max(rgb)]:
        return [rgb, rgb]
    return [rgb[:i] + (lo + 8,) + rgb[i + 1:], rgb[:i] + (lo,) + rgb[i + 1:]]


def stepped(palette: list, stops: int = 50) -> list:
    """The palette laid out so the wisp hands every lamp one of its colours, not a mix of two.

    The wisp reads a palette as a gradient: it gives each lamp two points along it (its base and its
    shade, a quarter of the way apart at least, and re-rolled now and then), and a point between two
    colours is a blend of them. With five colours nearly every lamp got a blend, and with two colours
    every lamp got some shade of the mix, so the lamps never showed the room's palette. Here each
    colour fills an equal run of the 50 stops, and only the one gap between runs blends, so a point
    lands on a palette colour about 92% of the time (with five colours; more with fewer).

    The wisp merges neighbouring stops that are within 8 of each other in every channel, so a run is
    two twins by turns, 8 apart in one channel (_twins): at most 8/255 from the real colour in that one, and
    no lamp brighter or darker than another (once the twins were the whole colour 4 up and 4 down, which
    near black made some lamps dark and others twice as bright).
    """
    if len(palette) < 2 or stops // len(palette) < 2:
        return list(palette)
    out = []
    for rgb in palette:
        twins = _twins(rgb)
        out += [twins[i % 2] for i in range(stops // len(palette))]
    return out


class WispDriver(Driver):
    """A Lamp OS wisp on USB, posing as Straylight: the desk sends it a palette (1-50 colours) and it
    spreads those colours across every lamp in the mesh. Offered every tick (its profile's 2 a second); it goes
    out when the colours change, and the same palette again every 10 s, because the lamps go back to their own
    colours after 30 s of silence.
    An all-black palette lets the lamps go: the wisp stops painting and they ease back to their own colours, which is
    what Peter wants on All off (5 Nov 2026). The lamps ease between colours themselves, and they are
    meant to sit still, so the desk sends them the palette in play, not the beat. It goes out as runs
    of each colour (stepped), so the lamps land on the palette's colours, not blends between them."""
    ROLE = "primary"
    KIND = "lamps"
    CHANNELS = ("red", "green", "blue")       # a palette of colours (the lamps' own LEDs are theirs to drive)
    TAKES = (CHANNELS,)
    RESEND = 10.0             # seconds before an unchanged palette goes again
    FLASH_SCALES = scales(CHANNELS)   # its palette's colours, for the flash log's measure (flashlog.many)
    FLASH_GAP = RESEND + 0.5  # the flash log compares palettes this far apart (flashlog.GAP: its resend, and spare)
    RECONNECT = 5.0          # seconds between tries to find and open the wisp while it isn't connected
    ASK_FIRST = 5.0          # seconds before a board that didn't answer is asked again, the first time (_not_answered)
    MAX_COLOURS = 50          # the wisp's limit (kManualPaletteMaxColors in Lamp OS); its serial frame holds that many

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.port_name = cfg.get("port", "auto")
        self.address = f"/straylight/palette/{cfg.get('role', self.ROLE)}/colours"
        self.level = float(cfg.get("level", 1.0))   # the lamps' trim against the room (lights.json "level"), 1 = matched
        self.translator = for_light(type(self), NONE, gain=self.level)  # desk colour onto the lamps (translate)
        self.ser = None
        self.online = False
        self.last_palette: list | None = None
        self.last_time = 0.0
        self._not_wisp: dict[str, tuple[float, float]] = {}   # ports that didn't answer: when to ask again, the wait
        # Writes go out from their own thread: at 115200 baud a palette takes 50 ms or more to send, and a
        # write that waited on the port stalled the whole desk (the light bar froze for up to half a second).
        self._pending: bytes | None = None
        self._pending_lock = threading.Lock()   # the hand-over: a palette arriving as the writer takes one isn't lost
        self._wake = threading.Event()
        self._writer: threading.Thread | None = None
        # Finding and opening the port can take 20 s (an old board's backlog, _answer): on its own thread, never the
        # event loop's shared pool, where it held up the lights' checks.
        self._opener = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="wisp-open")
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._writer = threading.Thread(target=self._write_loop, name="wisp-writer", daemon=True)
        self._writer.start()
        self._task = asyncio.create_task(self._keep_connected())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self.ser is not None:
            try:
                self.ser.close()
            except OSError:
                pass

    # A board that didn't answer is asked again after ASK_FIRST, then twice as long each time it still doesn't, up to
    # ASK_AGAIN. 26 Nov: one missed answer kept the wisp's port shut for a flat 5 minutes (restart at 00:35, the lamps
    # back at 00:40); the 14 restarts before it all found the wisp in 4-9 s. Other boards on these USB chips (the
    # classic board, a lamp) are still only asked every 5 minutes once they've said no a few times.
    ASK_AGAIN = 300.0

    def _candidates(self) -> list[str]:
        if self.port_name != "auto":
            return [self.port_name]
        from serial.tools import list_ports
        now = time.monotonic()
        ports = [p for p in list_ports.comports() if p.vid in WISP_USB_VENDORS]
        # A port that's gone (unplugged, or the board reset and came back as a new port) starts afresh.
        self._not_wisp = {name: v for name, v in self._not_wisp.items() if name in {p.device for p in ports}}
        return [p.device for p in sorted(ports, key=lambda p: p.vid != 0x303A)
                if self._not_wisp.get(p.device, (0.0, 0.0))[0] <= now]

    def _not_answered(self, name: str, heard: bytes) -> None:
        """Ask this port again later: ASK_FIRST after its first miss, doubling to ASK_AGAIN."""
        _, wait = self._not_wisp.get(name, (0.0, 0.0))
        wait = min(2 * wait, self.ASK_AGAIN) if wait else self.ASK_FIRST
        self._not_wisp[name] = (time.monotonic() + wait, wait)
        # What it said, so a missed wisp shows its cause; at info the first time only (a lamp says no for good).
        log.log(logging.INFO if wait == self.ASK_FIRST else logging.DEBUG, "No wisp answered on %s (heard %r); asking"
                " again in %.0f s", name, heard[-120:], wait)

    @staticmethod
    def _answer(ser) -> bytes:
        """Ask the board something harmless and return what it said: a wisp answers eth:show with an [eth] line
        and changes nothing; a lamp just says it doesn't know the command."""
        # Some USB-serial chips (the CP210x on Peter's classic board) hand back megabytes of old output,
        # over and over, for several seconds after the port opens; read it all away before asking.
        ser.reset_input_buffer()
        end = time.monotonic() + 20
        while ser.read(65536) and time.monotonic() < end:
            pass
        ser.write(b"eth:show\n")
        end, buf = time.monotonic() + 1.5, b""
        while time.monotonic() < end and b"[eth]" not in buf:
            buf += ser.read(256)
        return buf

    def _open(self):
        import serial
        for name in self._candidates():
            ser = serial.serial_for_url(name, baudrate=115200, timeout=0.2, write_timeout=1, do_not_open=True)
            # Don't reset the board (its auto-reset, and the C6's USB, reset it when RTS is high and DTR low).
            # Windows opens with the lines as set here, so low. Linux raises both together on open; lowering
            # DTR first after that is a reset (each desk start rebooted the wisp on the Pi), so leave them high.
            if sys.platform == "win32":
                ser.dtr = ser.rts = False
            try:
                live.check_device(name)        # a serial port passes by live's audit hook
                ser.open()
            except Exception:  # noqa: BLE001 — busy or gone, or a muted desk
                continue
            heard = self._answer(ser)
            if b"[eth]" in heard:
                self._not_wisp.pop(name, None)
                ser.write(b"src:osc\n")      # follow Straylight (the wisp saves this)
                return ser
            ser.close()
            if self.port_name == "auto":
                self._not_answered(name, heard)
        return None

    def _read_log(self, ser) -> None:
        """The wisp writes its log on the same port; pass its [osc] and [wisp...] lines to ours."""
        import re
        lamp_line = re.compile(r"^([0-9A-F]{2}(?::[0-9A-F]{2}){5})\s+(.*?)\s+fw=(\S+)")
        buf, listing, lamps = b"", None, None

        def lamps_done():
            # The wisp lists the lamps it can see every 10 s; logged by name when the set changes.
            nonlocal listing, lamps
            if listing is not None and listing != lamps:
                log.info("Wisp sees %d lamp%s%s", len(listing), "" if len(listing) == 1 else "s",
                         "".join(f"\n    {name or '(no name)'}  firmware {fw}  {mac}" for mac, name, fw in listing))
                lamps = listing
            listing = None

        while self.ser is ser:
            try:
                buf += ser.read(256)
            except Exception:  # noqa: BLE001 — unplugged
                break
            *lines, buf = buf.split(b"\n")
            for line in lines:
                text = line.decode(errors="replace").strip()
                m = lamp_line.match(text)
                if m and listing is not None:
                    listing.append(m.groups())
                    continue
                lamps_done()
                if text.startswith("[wisp] roster"):
                    listing = []
                elif text.startswith("[wispheap]") or text.startswith("[osc] palette"):
                    log.debug("Wisp: %s", text)       # every second or two; too chatty for the log
                elif text.startswith("[osc]") or text.startswith("[wisp"):
                    log.info("Wisp: %s", text)
            if not lines and buf == b"":
                lamps_done()                          # the list ended with a quiet port

    async def _keep_connected(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            if self.ser is None:
                try:
                    ser = await loop.run_in_executor(self._opener, self._open)
                except Exception as e:  # noqa: BLE001 — busy or unplugged: try again shortly
                    ser = None
                    log.debug("Wisp not opened (%s)", e)
                if ser is not None:
                    self.ser = ser
                    self.online = True
                    self.last_palette = None    # send the palette again in full
                    log.info("Wisp connected on %s", ser.port)
                    # Reads for as long as the port is open: its own thread, never a pool's worker held forever.
                    threading.Thread(target=self._read_log, args=(ser,), name="wisp-log", daemon=True).start()
                    self.on_reconnect()
            await asyncio.sleep(self.RECONNECT)

    def _lost(self, e: Exception) -> None:
        if self.ser is not None:
            log.warning("Wisp disconnected (%s)", e.__class__.__name__)
            try:
                self.ser.close()
            except Exception:  # noqa: BLE001
                pass
        self.ser = None
        self.online = False

    def _write(self, palette: list) -> None:
        """Hand the palette to the writer thread; if one is still waiting to go, the newer one replaces it."""
        if self.ser is None:
            raise ConnectionError("wisp unplugged")
        floats = [max(0.0, min(1.0, c / 255)) for rgb in stepped(palette) for c in rgb]
        with self._pending_lock:
            self._pending = slip(osc_message(self.address, floats))
        self.last_time = time.monotonic()
        self._wake.set()

    def _take_pending(self) -> bytes | None:
        """The newest palette waiting to go out (and none waiting after it)."""
        with self._pending_lock:
            frame, self._pending = self._pending, None
        return frame

    def _write_loop(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            frame = self._take_pending()
            ser = self.ser
            if frame is None or ser is None:
                continue
            try:
                ser.write(frame)                # in one go: a gap mid-frame makes the wisp drop it
            except Exception as e:  # noqa: BLE001
                if ser is self.ser:
                    self._lost(e)

    def send_frame(self, frame, raw: bool = False, on: bool | None = None, out: Output | None = None) -> None:
        self.send_palette(frame, out)   # (no raw levels: the lamps aren't calibrated by hold)

    def seen(self, out: Output, frame, raw: bool = False, capped: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """Driver.seen: each colour of the palette as the lamps show it, by their translator. (Every colour is
        measured, a palette longer than the wisp takes included: what's thinned out is held to the limit too.)"""
        return self.translator.seen(frame)

    def send_palette(self, palette, out: Output | None = None) -> None:
        """Paint these colours (rows of desk colour, XYZ, at final brightness) across the lamps. Offered every tick: it
        goes out when it changes, and again once the last one is RESEND old. What went is shown to the flash log
        (flashlog.py), while that's on: 'frame' for a new palette, 'hold' for the same one again; out: the desk's
        Output for the lamps (send_frame)."""
        if len(palette) > self.MAX_COLOURS:      # the wisp takes 50: a longer palette is thinned evenly, end to end
            palette = [palette[i * len(palette) // self.MAX_COLOURS] for i in range(self.MAX_COLOURS)]
        asked = palette                  # (looked at only if the lamps went dark: all black asked is them letting go)
        asks = lambda: bool(np.any(np.asarray(asked, dtype=float) > 0))  # noqa: E731
        # As light the lamps will show (their translator), in whole values: the wisp takes them in 8 bits.
        palette = [self.translator.sent(DeskColour(row)) for row in palette] or [(0, 0, 0)]
        new = palette != self.last_palette
        if not new and time.monotonic() - self.last_time < self.RESEND:
            return
        if self.ser is None:
            raise ConnectionError("wisp not connected")
        fresh = self.last_palette is None
        self.last_palette = palette
        self._write(palette)
        if FLASH.on:
            FLASH.sent_levels(self, palette, self.FLASH_SCALES, out,
                              ("frame" if new else "hold") + (", stream started afresh" if fresh else ""), asks=asks)
