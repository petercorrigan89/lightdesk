"""What each light is told: a fake network and USB port in place of the real ones, and each light's own reading of
the bytes it gets.

The desk's drivers run unchanged and send exactly what they send in the room; only the socket and the serial port
are swapped. FakeUdp and FakeSerial keep every packet and pass it to a Hub, which decodes it the way the light itself
would (a WLED bulb's E1.31 slots and JSON state, the bar's DDP frames, the wisp's SLIP-framed OSC palette) into what
that light has been told to show. Nothing here knows how the desk decides anything.

The network can be made worse per light (Hub.drop: a window when nothing gets through, Hub.jitter: packets late,
in order), and a WLED bulb keeps WLED's own rules for its stream: E1.31 in DMX mode 5 takes it over until its realtime
timeout (then it shows its segment, its JSON state), unless it was told {"live": true}, which never times out; its
white's warm/cool split is applied live.

Pure Python plus numpy, with no import of lightdesk.
"""
from __future__ import annotations

import heapq
import random
import struct
import threading
import time
from dataclasses import dataclass, field

SAFE_PREFIX = "192.0.2."        # TEST-NET-1: an address range reserved for examples, which goes nowhere
DDP_PORT = 4048
E131_PORT = 5568
E131_ID = b"ASC-E1.17\0\0\0"

# A WLED bulb's /json/cfg not yet set up for the stream (DMX mode 7, one LED): the desk warns about each setting
# mode 5 needs (tests/test_e131_mode5.py) ...
WLED_E131_CFG = {
    "if": {"live": {"en": True, "port": E131_PORT, "mc": False, "offset": 0,
                    "dmx": {"uni": 1, "addr": 1, "mode": 7, "e131prio": 0}}},
    "light": {"gc": {"bri": 1.0, "col": 1.0}, "scale-bri": 100},
    "hw": {"led": {"ins": [{"rgbwm": 0}]}},
}
# ... and one in DMX mode 5, Multi DRGB, on three LEDs (lightdesk.drivers.WledE131SunBulb.SETUP): RGB, warm white and
# cool white, dithering on, realtime timeout 2.5 s.
WLED_E131_5_CFG = {
    "if": {"live": {**WLED_E131_CFG["if"]["live"], "timeout": 25, "maxbri": False, "mso": False,
                    "dmx": {**WLED_E131_CFG["if"]["live"]["dmx"], "mode": 5}}},
    "light": WLED_E131_CFG["light"],
    "hw": {"led": {"ins": [{"type": 43, "rgbwm": 0, "ref": True}, {"type": 41, "rgbwm": 4, "ref": True},
                           {"type": 41, "rgbwm": 4, "ref": True}]}},
}

# Lamp OS puts every colour value through this table before its LEDs (Adafruit_NeoPixel::gamma8, gamma 2.6): the
# light a lamp gives for a value sent. The same table as lightdesk/drivers.py, copied so this file stands alone
# (tests/test_virtual_room.py checks the two agree).
LAMP_GAMMA_TABLE = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1,
    1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 5, 6,
    6, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9, 10, 10, 10, 11, 11, 11, 12, 12, 13, 13, 13, 14, 14, 15, 15, 16, 16, 17,
    17, 18, 18, 19, 19, 20, 20, 21, 21, 22, 22, 23, 24, 24, 25, 25, 26, 27, 27, 28, 29, 29, 30, 31, 31, 32, 33, 34, 34, 35,
    36, 37, 38, 38, 39, 40, 41, 42, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63,
    64, 65, 66, 68, 69, 70, 71, 72, 73, 75, 76, 77, 78, 80, 81, 82, 84, 85, 86, 88, 89, 90, 92, 93, 94, 96, 97, 99, 100, 102,
    103, 105, 106, 108, 109, 111, 112, 114, 115, 117, 119, 120, 122, 124, 125, 127, 129, 130, 132, 134, 136, 137, 139, 141, 143, 145, 146, 148, 150, 152,
    154, 156, 158, 160, 162, 164, 166, 168, 170, 172, 174, 176, 178, 180, 182, 184, 186, 188, 191, 193, 195, 197, 199, 202, 204, 206, 209, 211, 213, 215,
    218, 220, 223, 225, 227, 230, 232, 235, 237, 240, 242, 245, 247, 250, 252, 255)


class Refused(RuntimeError):
    """Something tried to send to an address outside the fake range: a real light would have got it."""


# --- the fakes the drivers talk to -------------------------------------------------------------------------------

class FakeUdp:
    """Stands in for the desk's UDP socket. Keeps nothing in the air: each packet goes to `deliver` and no further.
    Any address outside 192.0.2.x is refused, so a light whose address wasn't swapped can never be reached."""

    def __init__(self, deliver):
        self.deliver = deliver
        self.sent = 0

    def sendto(self, data, addr):
        host, port = addr[0], int(addr[1])
        if not str(host).startswith(SAFE_PREFIX):
            raise Refused(f"refusing to send to {host}:{port}")
        self.sent += 1
        self.deliver(host, port, bytes(data))
        return len(data)

    def setblocking(self, flag):
        pass

    def settimeout(self, value):
        pass

    def close(self):
        pass


class FakeSerial:
    """Stands in for the wisp's USB serial port: every write goes to `deliver`."""
    port = "virtual-room"

    def __init__(self, deliver):
        self.deliver = deliver
        self.writes = 0

    def write(self, data):
        self.writes += 1
        self.deliver(bytes(data))
        return len(data)

    def read(self, n=1):
        time.sleep(0.2)              # (the real port's read timeout: the desk's log reader waits like this)
        return b""

    def reset_input_buffer(self):
        pass

    def close(self):
        pass


class FakeSockets:
    """A stand-in for the `socket` module as the desk uses it (socket.socket(AF_INET, SOCK_DGRAM)), so the desk is
    built with the fake from its first line: no real socket is ever opened for the lights."""
    AF_INET, SOCK_DGRAM = 2, 2

    def __init__(self, udp: FakeUdp):
        self._udp = udp

    def socket(self, *args, **kwargs):
        return self._udp


# --- what a light is told -------------------------------------------------------------------------------------

def _ddp_data(packet: bytes):
    """A DDP packet's data and whether it ends a frame (the push flag), or None when it isn't DDP."""
    if len(packet) < 10 or packet[0] & 0xC0 != 0x40:
        return None
    offset = int.from_bytes(packet[4:8], "big")
    length = int.from_bytes(packet[8:10], "big")
    return offset, packet[10:10 + length], bool(packet[0] & 0x01)


def _e131_slots(packet: bytes):
    """An E1.31 data packet's universe and DMX slots (from slot 1), or None when it isn't one."""
    if len(packet) < 126 or packet[4:16] != E131_ID or packet[125] != 0:
        return None
    count = int.from_bytes(packet[123:125], "big")            # property values: the start code and the slots
    return int.from_bytes(packet[113:115], "big"), packet[126:126 + count - 1]


def _pwm_light(bri: int) -> float:
    """The share of full light at WLED brightness bri: WLED 0.15's PWM driver (BusPwm::show) shows its brightness
    through a fixed curve, straight and very low under 21, a cube above. (The desk's drivers.wled_pwm_light; written
    out again here because this file never imports lightdesk.)"""
    if bri <= 0:
        return 0.0
    return bri / 2300 if bri < 21 else min(1.0, ((bri + 41) / 296) ** 3)


def _scaled(rgbw, bri: int) -> tuple:
    """The light a colour gives at WLED brightness bri, to the PWM's 12 bits (1/16 of a step): a dim colour keeps
    its hue, as on the bulb."""
    k = _pwm_light(bri)
    return tuple(round(c * k * 16) / 16 for c in rgbw)


@dataclass
class Bulb:
    """A WLED bulb (Athom LB01) as it has been told, and what it shows, with no gamma (these bulbs have it off)
    but WLED's brightness through its PWM curve (_pwm_light). By E1.31 in DMX mode 5, Multi DRGB (10 slots), on
    three LEDs (RGB, warm white, cool white): the dimmer is WLED's brightness, then three pixels: red, green, blue;
    warm white; cool white (each white its pixel's first slot). It takes the bulb over (`realtime` "e131"), and when
    the stream stops for `timeout` seconds it shows its segment again, unless it was told {"live": true} (which never
    times out: it holds what it showed; {"live": false} ends the takeover at once). Its white shows as the warm and
    cool LEDs together, its CCT their split (`rt_cct`; the segment's own CCT is untouched).
    Its JSON API: on, brightness, the segment's colour, effect and CCT (0 = its warm white LEDs to 255 = its cool
    ones, which WLED mixes: the kelvin shown is its colour profile's, `leds`, else 3000 to 6500 K straight across),
    "live", and its transition: each change of the segment's colour fades over `transition` tenths of a second
    (WLED's default 7), unless that's 0; "tt" sets it for one post only. The transition is kept in RAM only, so a restart (`reboot`) puts it back to 7. Only the solid effect is
    drawn. `rgbw` is what it shows."""
    on: bool = False
    cct: int = 0
    rgbw: tuple = (0, 0, 0, 0)
    packets: int = 0
    bri: int = 128                                   # WLED's brightness (its JSON "bri"; E1.31's dimmer)
    pixel: tuple = (0, 0, 0, 0)                      # the last E1.31 frame's colour and white, before the dimmer
    seg_col: tuple = (0, 0, 0, 255)                  # its segment's colour (what it shows when not taken over) ...
    shown_col: tuple = (0, 0, 0, 255)                # ... and where its fade to that colour has got
    fade: tuple | None = None                        # (from, start, seconds): the segment's colour fading
    fx: int = 0                                      # the segment's effect (0 = Solid)
    transition: int = 7                              # tenths of a second each colour change fades over (RAM only)
    realtime: str | None = None                      # taken over: "e131", "held" (live, no frame yet); None: not
    last_frame: float = 0.0
    live: bool = False                               # told {"live": true}: the takeover never times out
    timeout: float = 2.5                             # WLED's realtime timeout (if.live.timeout 25)
    booted: float = field(default_factory=time.monotonic)    # when it last started (its info's uptime)
    rt_cct: int = 0                                  # mode 5: its white's warm/cool split (0 warm .. 255 cool)
    leds: object = None               # its white LEDs: its colour profile (ColourProfile.kelvin), if any
    WARM_K, COOL_K = 3000, 6500       # ... else WLED's CCT straight across these (lightdesk.colourprofile.WHITE_RANGE)
    DEFAULT_TRANSITION = 7

    def e131(self, packet: bytes, now: float = 0.0) -> bool:
        """An E1.31 packet for universe 1, DMX start address 1, in mode 5: [dimmer, red, green, blue, warm white,
        0, 0, cool white, 0, 0]. It takes the bulb over."""
        got = _e131_slots(packet)
        if got is None or got[0] != 1 or len(got[1]) < 10:
            return False
        s = got[1]
        warm, cool = s[4], s[7]
        self.bri, self.on = s[0], s[0] > 0
        self.pixel = (s[1], s[2], s[3], warm + cool)          # two white LEDs at full can give two whites' light
        if warm + cool:
            self.rt_cct = round(255 * cool / (warm + cool))
        self.realtime, self.last_frame = "e131", now
        self.packets += 1
        self._show()
        return True

    def state(self, body: dict, now: float = 0.0) -> bool:
        """A POST to /json/state."""
        if not {"on", "bri", "seg", "live", "transition", "tt"} & set(body):
            return False
        if isinstance(body.get("transition"), int):
            self.transition = max(0, body["transition"])
        fade = body["tt"] if isinstance(body.get("tt"), int) else self.transition
        if "on" in body:
            self.on = bool(body["on"])
        if "bri" in body:
            self.bri = int(body["bri"])
        for seg in body.get("seg", []):
            if "cct" in seg:
                self.cct = int(seg["cct"])
            if "fx" in seg:
                self.fx = int(seg["fx"])
            if seg.get("col"):
                self._set_col(tuple((list(seg["col"][0]) + [0, 0, 0, 0])[:4]), now, fade)
        if body.get("live") is True:
            self.live = True
            if self.realtime is None:
                self.realtime = "held"
        elif body.get("live") is False:
            self.live, self.realtime = False, None
        self.packets += 1
        self._show()
        return True

    def reboot(self, now: float) -> None:
        """It restarts: what WLED keeps in RAM only goes back to its default (the stream writes the rest again)."""
        self.transition, self.booted = self.DEFAULT_TRANSITION, now
        self.realtime, self.live, self.fade = None, False, None
        self.shown_col = self.seg_col
        self._show()

    def _set_col(self, col: tuple, now: float, tenths: int) -> None:
        if col == self.seg_col:
            return
        self.seg_col = col
        self.fade = (self.shown_col, now, tenths / 10) if tenths > 0 else None
        if self.fade is None:
            self.shown_col = col

    def tick(self, now: float) -> bool:
        """Time moving on: a fade going on, or the E1.31 stream's timeout. True when what it shows changed."""
        before = self.rgbw
        if self.fade is not None:
            start_col, t0, dur = self.fade
            k = min(1.0, max(0.0, (now - t0) / dur))
            self.shown_col = tuple(round(a + (b - a) * k) for a, b in zip(start_col, self.seg_col))
            if k >= 1.0:
                self.fade = None
        if self.realtime == "e131" and not self.live and now - self.last_frame > self.timeout:
            self.realtime = None
        self._show()
        return self.rgbw != before

    def _show(self) -> None:
        if self.realtime == "e131":
            self.rgbw = _scaled(self.pixel, self.bri) if self.on else (0, 0, 0, 0)
        elif self.realtime is None:
            self.rgbw = _scaled(self.shown_col, self.bri) if self.on else (0, 0, 0, 0)

    @property
    def white_kelvin(self) -> int:
        cct = self.rt_cct if self.realtime == "e131" else self.cct
        if self.leds is not None:
            return round(self.leds.kelvin(cct / 255))
        return round(self.WARM_K + cct / 255 * (self.COOL_K - self.WARM_K))

    @property
    def kelvin(self) -> int:
        """Above 0 when it shows white only: that white's colour temperature."""
        r, g, b, w = self.rgbw
        return self.white_kelvin if w and not (r or g or b) else 0

    @property
    def shown_rgb(self) -> tuple:
        """Its colour LEDs as they look, in the desk's colours: what it was sent through its colour profile undone
        (an Athom bulb's red is oranger than the bar's: its profile sends the bar's 255,36,0 as about 255,17,0)."""
        rgb = self.rgbw[:3]
        return tuple(float(c) for c in self.leds.shown(rgb)) if self.leds is not None else rgb

    def drive(self) -> tuple:
        """Its colour LEDs' drive, 0-1 per channel of their full, as they look (shown_rgb)."""
        return tuple(round(c / 255, 5) for c in self.shown_rgb)

    def white_drive(self, kelvin_to_rgb) -> tuple:
        """Its white LEDs' drive, as their tint (red, green, blue 0-1) at their level: the renderer knows white LEDs
        give more light than the colour ones."""
        k = self.rgbw[3] / 255
        return tuple(round(c / 255 * k, 5) for c in kelvin_to_rgb(self.white_kelvin))

    def looks(self, kelvin_to_rgb) -> tuple:
        """The colour it shows (0-255 a channel), colour and white LEDs together, for its name."""
        tint = kelvin_to_rgb(self.white_kelvin)
        return tuple(min(255.0, c + self.rgbw[3] / 255 * t) for c, t in zip(self.shown_rgb, tint))

    def percent(self) -> float:
        """How much light it gives as a share of full in this colour: its strongest channel."""
        return max(self.rgbw) / 255 * 100


@dataclass
class Strip:
    """The light bar as WLED has been sent it: one frame of red, green and blue per LED, by DDP."""
    pixels: int
    frame: bytes = b""
    partial: bytearray = field(default_factory=bytearray)
    frames: int = 0

    def ddp(self, packet: bytes) -> bool:
        """One DDP packet. True when it completed a frame (the push flag)."""
        got = _ddp_data(packet)
        if got is None:
            return False
        offset, data, push = got
        if len(self.partial) < offset + len(data):
            self.partial.extend(b"\0" * (offset + len(data) - len(self.partial)))
        self.partial[offset:offset + len(data)] = data
        if push:
            self.frame = bytes(self.partial)
            self.partial = bytearray()
            self.frames += 1
            return True
        return False


@dataclass
class Lamps:
    """The Lamp OS lamps as the wisp has been sent them: a palette of up to 50 stops (0-255 per channel)."""
    stops: list = field(default_factory=list)
    buf: bytearray = field(default_factory=bytearray)
    palettes: int = 0

    def serial(self, data: bytes) -> bool:
        """Bytes written to the wisp's port. True when they completed a palette (a whole SLIP frame of OSC)."""
        done = False
        for byte in data:
            if byte == 0xC0:
                if self.buf:
                    done |= self._packet(_unslip(bytes(self.buf)))
                self.buf = bytearray()
            else:
                self.buf.append(byte)
        return done

    def _packet(self, packet: bytes) -> bool:
        address, floats = osc_floats(packet)
        if not address.endswith("/colours") or len(floats) % 3:
            return False
        # The wisp turns each 0-1 value back into 8 bits.
        vals = [max(0, min(255, round(f * 255))) for f in floats]
        self.stops = [tuple(vals[i:i + 3]) for i in range(0, len(vals), 3)]
        self.palettes += 1
        return True


def _unslip(body: bytes) -> bytes:
    return body.replace(b"\xdb\xdc", b"\xc0").replace(b"\xdb\xdd", b"\xdb")


def osc_floats(packet: bytes) -> tuple[str, list[float]]:
    """An OSC 1.0 message of floats: its address and its values."""
    end = packet.index(b"\0")
    address = packet[:end].decode()
    pos = (end + 4) & ~3
    tend = packet.index(b"\0", pos)
    tags = packet[pos + 1:tend].decode()
    pos = (tend + 4) & ~3
    if set(tags) - {"f"}:
        raise ValueError(f"unexpected OSC types {tags!r}")
    return address, list(struct.unpack(f">{len(tags)}f", packet[pos:pos + 4 * len(tags)]))


# --- the hub: every light's model, fed by the fakes --------------------------------------------------------------

class Hub:
    """Routes each packet to the light it was addressed to and keeps that light's model. Thread-safe (the wisp's
    writer is its own thread). `on_change(light_id, model, now)` is called after each packet that changed what a
    light was told (and after a bulb's fade moved on, its E1.31 stream timed out or it restarted), with the time on
    `clock`. Loss windows, lateness, fades and timeouts go by `wire` (the clock the network runs on; `clock` unless
    given); `advance` delivers late packets, moves bulbs' fades on and times them out, so whoever runs the hub
    calls it often."""

    def __init__(self, addresses: dict, kinds: dict, bar_pixels: dict, on_change=None, clock=time.monotonic,
                 wire=None, colours: dict | None = None):
        self.addresses = dict(addresses)          # ip -> light id
        self.kinds = dict(kinds)                  # light id -> "bulb" (a WLED bulb) | "wled" (the bar) | "wisp"
        self.models: dict = {}
        for lid, kind in self.kinds.items():
            if kind == "bulb":
                self.models[lid] = Bulb(leds=(colours or {}).get(lid))             # (its colour profile)
            elif kind == "wled":
                self.models[lid] = Strip(bar_pixels.get(lid, 1))
            elif kind == "wisp":
                self.models[lid] = Lamps()
        self.on_change = on_change or (lambda *a: None)
        self.clock = clock
        self.lock = threading.Lock()
        self.log: list | None = None              # set to a list to keep every raw packet (tests)
        self.udp = FakeUdp(self._udp)
        self.udp_prefix = SAFE_PREFIX
        self.unknown = 0
        self.wire = wire or clock
        self.drops: dict = {}                     # light id -> [(start, end)] on the wire clock: nothing gets through
        self.dropped: dict = {}                   # light id -> UDP packets lost
        self.late: dict = {}                      # light id -> (most seconds late, its own random)
        self._queue: list = []                    # (due, order, light id, port, data): late packets, in order
        self._due: dict = {}
        self._order = 0

    def drop(self, light_id: str, start: float, end: float) -> None:
        """From start to end (wire clock) nothing reaches this light: its UDP is lost, its HTTP times out."""
        self.drops.setdefault(light_id, []).append((start, end))

    def jitter(self, light_id: str, most: float, seed: int = 0) -> None:
        """Each UDP packet to this light arrives up to `most` seconds late (never overtaking an earlier one)."""
        self.late[light_id] = (most, random.Random(seed))

    def _lost(self, light_id, t: float) -> bool:
        return any(a <= t < b for a, b in self.drops.get(light_id, ()))

    def advance(self) -> None:
        """Deliver the late packets now due, move the bulbs' fades on and time out any whose E1.31 stream stopped."""
        t = self.wire()
        with self.lock:
            while self._queue and self._queue[0][0] <= t:
                _, _, lid, port, data = heapq.heappop(self._queue)
                self._deliver(lid, port, data, t)
            for lid, model in self.models.items():
                if isinstance(model, Bulb) and model.tick(t):
                    self.on_change(lid, model, self.clock())

    def serial_for(self, light_id: str) -> FakeSerial:
        return FakeSerial(lambda data: self._serial(light_id, data))

    def _udp(self, host: str, port: int, data: bytes) -> None:
        now, t = self.clock(), self.wire()
        with self.lock:
            if self.log is not None:
                self.log.append((now, host, port, data))
            lid = self.addresses.get(host)
            if self._lost(lid, t):
                self.dropped[lid] = self.dropped.get(lid, 0) + 1
                return
            if lid in self.late:
                most, rng = self.late[lid]
                due = max(self._due.get(lid, t), t + rng.random() * most)
                self._due[lid], self._order = due, self._order + 1
                heapq.heappush(self._queue, (due, self._order, lid, port, data))
                return
            self._deliver(lid, port, data, t)

    def _deliver(self, lid, port: int, data: bytes, t: float) -> None:
        model = self.models.get(lid)
        changed = False
        if isinstance(model, Bulb) and port == E131_PORT:
            changed = model.e131(data, t)
        elif isinstance(model, Strip) and port == DDP_PORT:
            changed = model.ddp(data)
        else:
            self.unknown += 1
        if changed:
            self.on_change(lid, model, self.clock())

    def http(self, host: str, path: str, body: dict | None):
        """A request to a light's web API (a WLED bulb's JSON API). Answers what the bulb would: its info, its
        settings (as the E1.31 stream needs them) and its state for a GET; for a POST to json/state, {"success":
        true}, or its whole state when the body asks for it ("v": true). Times out while the light is cut off."""
        now = self.clock()
        if self._lost(self.addresses.get(host), self.wire()):
            raise TimeoutError(f"{host} didn't answer")
        with self.lock:
            if self.log is not None:
                self.log.append((now, host, path, body))
            lid = self.addresses.get(host)
            model = self.models.get(lid)
            if not isinstance(model, Bulb):
                self.unknown += 1
                return None
            if body is None:
                if path == "json/info":
                    leds = {"count": 3, "rgbw": True}
                    return {"ver": "0.15.0", "leds": leds, "mac": "",
                            "uptime": int(time.monotonic() - model.booted)}
                if path == "json/cfg":
                    return WLED_E131_5_CFG
                return self._state(model) if path == "json/state" else None
            if path == "json/state" and model.state(body, self.wire()):
                self.on_change(lid, model, now)
            return self._state(model) if body.get("v") else {"success": True}

    @staticmethod
    def _state(model: Bulb) -> dict:
        return {"on": model.on, "bri": model.bri, "transition": model.transition, "live": model.realtime is not None,
                "seg": [{"id": 0, "fx": model.fx, "cct": model.cct, "col": [list(model.seg_col)]}]}

    def reboot(self, light_id: str) -> None:
        """A bulb restarts: its info's uptime starts again and what it keeps in RAM only is lost."""
        with self.lock:
            model = self.models.get(light_id)
            if isinstance(model, Bulb):
                model.reboot(time.monotonic())
                self.on_change(light_id, model, self.clock())

    def _serial(self, light_id: str, data: bytes) -> None:
        now = self.clock()
        with self.lock:
            if self.log is not None:
                self.log.append((now, light_id, "serial", data))
            model = self.models.get(light_id)
            if isinstance(model, Lamps) and model.serial(data):
                self.on_change(light_id, model, now)
