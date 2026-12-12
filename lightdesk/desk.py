"""The desk: every light's desired state, the master fader, the looks and shows.

Controls can change many times a second (a finger dragging a slider). The desk only holds what each light should
show; the output tick (outputs.py) sends every light its latest frame on a steady clock, so nothing queues up or
lags behind the finger.
"""
import asyncio
import logging
import math
import os
import concurrent.futures
import hashlib
import tempfile
import threading
import time
import weakref
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .colour import (WHITE_DEFAULT_KELVIN, WHITE_KELVIN_RANGE, clamp_white, hs_to_rgb, hue_name, rgb_to_hs, white_swatch,
                     rgb_many, swatch, white_name, xyz_many)
from .files import load_json, save_json, save_json_to_memory, wait_saved
from .finder import find_wled, find_wled_nearby, norm_mac
from .room import Room
from .drivers import Driver, Output, record_room
from .flashlog import FLASH
from .output_stage import Hall
from .boss import Boss
from .outputs import Outputs
from .frames import Frame
from . import profiles
from .profiles import Profile
from .audio import listener
from . import engine as engine_mod
from .engine import VIBE_HINTS, VIBE_NAMES, VIBES, Engine, Show
from . import clock, colourtest, dimmer, fire, live, sun
from .house import MODE_GLIDE_BARS, MODE_NAMES, House
from .health import Health
from .usage import PaletteUse
from .tv import Tv
from .looks import EFFECT_FADE_OUT, Fade, Look, LookStore
from .colournames import NIGHT_SAFE
from .palettes import PaletteStore
from .pixels import DESCRIPTIONS as BAR_ABOUT
from .scenes import (DAY_DEFAULTS, THEATRE, THEATRE_ABOUT, THEATRE_DEFAULTS, THEATRE_NAMES, WHITES_NAME, clean_day,
                     clean_theatre, day_curve, describe_living, describe_theatre, describe_whites, fire_look, is_white,
                     home_targets, level_look, living_white, theatre_plan, white_name as look_name)
from .zones import fixture_zones
from .vibes import BAR_PATTERNS, BUILT_IN as BUILT_IN_VIBES, ROOM_PATTERNS, VibeBook, clean as clean_vibe

log = logging.getLogger("lightdesk")

# The search for lost WLED lights (finder.find_wled: a sweep of the network, seconds long) runs on a worker of its
# own, never the event loop's shared pool, so a long sweep can't hold up anything else.
_finder = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="wled-find")
engine_mod.ROOM_LOG.append(record_room)      # record tonight notes the room pattern's turns with the bulbs

# The brightness bar's label when the house switched by itself and kept the level he had (House.kept_level).
KEPT_LABEL = {"music": "Your level, kept for the music", "theatre": "Your level, kept for the TV",
              "living": "Your level, kept"}

TRIM_GLIDE = 0.3            # seconds a light takes to reach a brightness set by hand inside the look
# Above the look's own level (Peter, 8 Nov 2026: "That is another customisable thing that should never be restricted"):
# the room's brightness lifts every light in the look together, by a gain on top of the master's 100, and a light set
# by hand can go above its place in the look (its trim above 1). Each light stops at 100%: the look's shape holds
# until a light reaches full. LIFT_MAX and TRIM_MAX are high enough that any light the look has lit can reach 100%.
LIFT_MAX = 100.0           # the lift's most: a light at 1% in the look reaches 100%
TRIM_MAX = 100.0           # the same for one light's own trim
EFFECT_FADE_IN = 2.5   # seconds to glide from the current lighting into a show (back again: looks.EFFECT_FADE_OUT)
LOOK_CHANGE = 1.5      # seconds: Living and Theatre glide to a new palette, white, scene or level (as Music's colours do)
MODES = ("living", "theatre", "music")
# What each light was last sent is kept in memory while the desk runs (_keep_shown), so a restart after a crash
# reads a bulb still on the desk's own stream as showing it (WledE131SunBulb.reading) and glides on from there, as it
# does after a stop. SHOWN_EVERY: seconds between saves (the record is at most this far behind the last frame).
# The record has no age limit: each light's reading decides whether it still holds it (still on this machine's
# stream and, where the light says, as on or off as the record), however long the restart took (systemd waits 5 s,
# and the start takes about 7 more on the Pi; the bar holds a lost stream for 30 s).
SHOWN_EVERY = 0.25


def live_shown_path(state_path: Path) -> Path:
    """Where _keep_shown keeps its record: in memory (/dev/shm, tmpfs, on the Pi), never on the SD card, which a few
    writes a second would wear; a reboot clears it there. Elsewhere the temp folder, which outlives a reboot: harmless,
    as each light's reading decides whether it still holds the record (_load_shown); LIGHTDESK_LIVE_DIR sets the folder. Named after the desk's own folder, so two desks never share it."""
    folder = os.environ.get("LIGHTDESK_LIVE_DIR") or ("/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir())
    tag = hashlib.sha1(str(Path(state_path).resolve()).encode("utf-8")).hexdigest()[:12]
    return Path(folder) / f"lightdesk-shown-{tag}.json"


# Where each mode starts (all changeable on the phone).
MODE_DEFAULTS = {
    "living": {"palette": "whites", "excitement": 0.15, "background": 0.7},
    "theatre": {"palette": "whites", "excitement": 0.2, "background": 0.6},
    "music": {"palette": "velvet-bloom", "excitement": 0.5, "background": 0.0,
              "vibe": "auto", "lean": "groove", "freedom": 0.25, "flow": False, "night_deep": True},
}

# Shutting down has one deadline, and it fits inside the time systemd gives the service before it kills it
# (TimeoutStopSec in scripts/pi/lightdesk.service, which says how the sum is made; tests/test_graceful_stop.py checks
# it): uvicorn's own stop (__main__.SERVER_STOP_SECONDS), then Desk.stop (STOP_SECONDS, of which the bulbs' stops
# and the saves share all but LISTENER_STOP_SECONDS), then the wait for saves at exit (files.EXIT_SAVE_SECONDS).
STOP_SECONDS = 20.0
LISTENER_STOP_SECONDS = 4.0    # kept back at the end for the listener's close (it joins its process 3 s, then kills)


@dataclass
class LightState:
    on: bool = True
    brightness: int = 100     # 1–100, before the master fader
    mode: str = "white"       # "colour" or "white"
    hue: float = 30.0         # 0–360
    sat: float = 100.0        # 0–100
    kelvin: int = WHITE_DEFAULT_KELVIN


def _finite(v, lo: float, hi: float) -> float | None:
    """A number within lo..hi, or None if v isn't a usable number (None, a list, NaN, infinity...)."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        x = float(v)
    except ValueError:
        return None
    return max(lo, min(hi, x)) if math.isfinite(x) else None


def _within(v, lo: float, hi: float) -> bool:
    """v is a real number (not a bool, a string or NaN) from lo to hi."""
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi


def _sane_output(out: Output) -> bool:
    """A saved Output (state.json's "shown") is whole and makes sense: never a calibration level (raw)."""
    def white(w) -> bool:                        # under / fade_white: (kelvin, share)
        return w is None or (isinstance(w, tuple) and len(w) == 2 and _within(w[0], 1000, 20000)
                             and _within(w[1], 0, 1))
    return (isinstance(out.on, bool) and out.raw is None and _within(out.brightness, 0, 100)
            and (out.exact is None or _within(out.exact, 0, 100))
            and (out.kelvin is None or _within(out.kelvin, 1000, 20000)) and _within(out.flame, 0, 1)
            and (out.rgb is None or (isinstance(out.rgb, tuple) and len(out.rgb) == 3
                                     and all(_within(c, 0, 255) for c in out.rgb)))
            and white(out.under) and white(out.fade_white))


# The phone's level settings that are faders (0-1, on the dimmer curve; stored as light). Theatre's "music" is how far a
# musical scene moves the room, not a level.
DAY_LEVELS = ("day", "evening", "night")
THEATRE_FADERS = ("bias", "casual", "bright")


def _faders(values: dict, keys) -> dict:
    """These settings (0-1 light) as the phone's faders show them (0-1)."""
    return {k: dimmer.share_shown(values[k]) for k in keys if isinstance(values.get(k), (int, float))}


def from_faders(values: dict, keys) -> dict:
    """The phone's fader settings (0-1) as light (0-1), the rest as they are."""
    out = dict(values)
    for k in keys:
        v = _finite(out.get(k), 0, 1)
        if v is not None:
            out[k] = dimmer.share_light(v)
    return out


def shows(o: Output) -> str:
    """What an output shows, in words with its numbers (Peter is colour blind: colours are always named)."""
    if not o.on:
        return "off"
    if o.kelvin is not None:
        return f"{o.kelvin} K {fire.colour_name(o.kelvin)}, {o.brightness}%"
    if o.rgb is not None:
        r, g, b = (round(c) for c in o.rgb)
        return f"{hue_name(*rgb_to_hs(*o.rgb)).lower()} (RGB {r},{g},{b}), {o.brightness}%"
    return f"{o.brightness}%"


def shown_swatch(o: Output) -> str:
    """The swatch for the colour an output drives a light with (a white with no kelvin is the default white)."""
    return swatch(o.rgb) if o.rgb is not None else white_swatch(o.kelvin or WHITE_DEFAULT_KELVIN)


def light_state(d: dict) -> LightState:
    """A LightState from saved data (state.json, a look), ignoring fields this version doesn't know and
    replacing any value that isn't usable with the default, so one bad value can't break the phone's page."""
    s = LightState()
    if not isinstance(d, dict):
        return s
    if isinstance(d.get("on"), bool):
        s.on = d["on"]
    if d.get("mode") in ("colour", "white"):
        s.mode = d["mode"]
    for name, lo, hi, whole in (("brightness", 1, 100, True), ("hue", 0, 360, False), ("sat", 0, 100, False),
                                ("kelvin", *WHITE_KELVIN_RANGE, True)):
        v = _finite(d.get(name), lo, hi)
        if v is not None:
            setattr(s, name, round(v) if whole else v)
    return s


@dataclass
class Light:
    id: str
    name: str
    room: str
    driver: Driver
    profile: Profile
    state: LightState = field(default_factory=LightState)
    last_sent: Output | None = None
    fade: Fade | None = None
    # Lights with many colours at once (the bar's LEDs, the lamps' palette): what it showed last, as rows of red,
    # green and blue at final brightness, and what it showed when its fade began (with that fade), so a fade starts
    # from the pattern really on show, not from one flat colour.
    frame: np.ndarray | None = None
    fade_frame: tuple | None = None
    trim: float = 1.0             # set by hand inside the look: times what the look gives it (Desk.set; >1 brighter)

    @property
    def finding(self) -> bool:
        """Not answering, and one the desk can look for on the network by its hardware ID (a WLED light with a MAC):
        the desk is looking for it (Desk._relocate), and the app says so (snapshot, /api/health)."""
        return not self.driver.online and self.profile.findable and bool(self.driver.cfg.get("mac"))

    def describe(self) -> dict:
        s = self.state
        if s.mode == "colour":
            label = f"{hue_name(s.hue, s.sat)} · {round(s.hue)}°"
            if s.sat < 95:
                label += f" · {round(s.sat)}%"
        else:
            label = f"{white_name(s.kelvin)} · {s.kelvin}K"
        # Both swatches, from the colours the desk drives the light with (Boss.target), so the page's colour and
        # white readouts show exactly what the light is sent, whichever tab is open.
        colour, white = swatch(hs_to_rgb(s.hue, s.sat)), white_swatch(s.kelvin)
        return {
            "id": self.id, "name": self.name, "room": self.room,
            "on": s.on, "brightness": dimmer.shown(s.brightness), "mode": s.mode,
            "hue": round(s.hue, 1), "sat": round(s.sat, 1), "kelvin": s.kelvin,
            "label": label, "swatch": colour if s.mode == "colour" else white, "colourSwatch": colour, "whiteSwatch": white,
            "online": self.driver.online, "finding": self.finding,
        }


class Desk:
    _held = False       # holding live.py's interlock (start() .. stop())

    def __init__(self, config_path: Path):
        # The light registry (profiles.py): what each installed light is, its driver, channels and colour profile,
        # worked out once from lights.json (planned lights, the vine, left out). cfg: the file as read, for the rest.
        registry = profiles.load(config_path)
        cfg = registry.cfg
        self.master = 100
        self.lift = 1.0                        # above the look's own level: a gain on top of the master's 100 (gain)
        self._lit_master = 100                 # the brightness before it went to 0 (for All on)
        self.listeners: list = []          # callbacks run after any change
        self.lights: dict[str, Light] = {}
        # Where lights have moved to since lights.json was written (the router hands out addresses). Kept in its
        # own file, which isn't in git: the desk used to rewrite lights.json, which then blocked merges.
        self.addresses_path = config_path.parent / "addresses.json"
        self.addresses: dict[str, str] = {i: ip for i, ip in (load_json(self.addresses_path, "addresses.json")
                                                             or {}).items() if isinstance(ip, str)}
        for profile in registry:
            lc = dict(profile.cfg)                     # its driver's settings, with its colour profile and channels
            if profile.id in self.addresses and "ip" in lc:
                lc["ip"] = self.addresses[profile.id]
            drv = profile.driver(lc)
            light = Light(profile.id, profile.name, profile.room, drv, profile)
            drv.on_reconnect = self._resend_callback(light)
            drv.on_lost = self._look_soon
            self.lights[light.id] = light
        # Which lights keep dropping off the network or have gone (health.py): flagged on the phone, emailed to
        # Peter (scripts/pi/pi-alert.sh), a line a day in the log. Kept in its own file, written now and then.
        self.health_path = config_path.parent / "health.json"
        self.health = Health(load_json(self.health_path, "light health (health.json)"))
        self._health_task: asyncio.Task | None = None
        self._health_loop: asyncio.AbstractEventLoop | None = None    # (set at start: the desk's loop and thread)
        self._health_thread = threading.get_ident()
        for light in self.lights.values():
            light.driver.on_online = (lambda online, i=light.id: self._note_online(i, online))
        self._look_now = asyncio.Event()           # set when a light stops answering: look for it at once
        self._wled_search_at = 0.0                 # the next time a missing WLED light may be swept for again
        self._swept: set[str] = set()              # MACs the last sweep looked for and missed (_relocate)
        self.groups = cfg.get("groups", [])
        self.hall_ids = self._hall_ids()       # the hallway group: kept below the room's brightness
        self.hall_dimmer: dict = dict(Hall.DEFAULTS)
        self.fixtures: list[dict] = cfg.get("fixtures", [])   # bulbs that are pixels of one light
        self.fixture_zones = fixture_zones(self.fixtures, self.lights)  # {fixture: its Zones}, checked once (a bad
        #                                                                 fixture refuses the file, not a show)
        self.rooms: list[dict] = cfg.get("rooms") or [{"name": n, "in_all": True, "on_plan": True}
                                                      for n in dict.fromkeys(l.room for l in self.lights.values())]
        self.store = LookStore(config_path.parent / "looks.json")   # the contrast rule is checked as a look is saved
        self.active_look: str | None = None   # the look last recalled, until something changes
        self.palettes = PaletteStore(config_path.parent / "palettes.json")
        self.order: list[list[str]] = cfg.get("order", [[i] for i in self.lights])
        self.room = Room(config_path.parent / "room.json", self._plan_ids())
        self.run: Show | None = None           # the show running (Living, Theatre or Music), if any
        self.trials: set[str] = set()          # look calls on trial (director.TRIALS): the virtual room's demo only
        self.run_lights: set[str] = set()
        self.run_from: dict[str, Output] = {}  # where each light was when the show started
        self.run_from_frames: dict[str, np.ndarray] = {}   # ... and the bar's pattern (and the lamps' palette) then
        self.run_fade = EFFECT_FADE_IN         # how long the show glides in from there
        # The house changing the mode by itself glides over bars of the music, not seconds (house.MODE_GLIDE_BARS),
        # and the show it leaves keeps playing under the glide, fading out as the new one fades in (a still picture
        # of it for that long would look stuck). run_prev_t: how much of the start is that live show (below 1 when
        # the change came while another glide was still under way: the rest is where that one started).
        self.run_bars: float | None = None
        self.run_prev: Show | None = None
        self.frame: Frame | None = None             # this frame's reading of the world (begin_frame)
        self._house_at: float | None = None         # when the house last had its turn
        self._engine_failing = weakref.WeakSet()    # shows' engines whose update failed (said once)
        self.run_prev_lights: set[str] = set()
        self.run_prev_t = 1.0
        self._glide_done, self._glide_at = 1.0, 0.0
        self._just_left: set[str] = set()      # lights that left the show in the latest change
        self.state_path = config_path.parent / "state.json"   # remembered across restarts
        self.live_path = live_shown_path(self.state_path)       # what each light was last sent, while it runs
        self.config_path = config_path
        self.votes_path = config_path.parent / "votes.json"     # Peter's More/Less votes on patterns
        votes = load_json(self.votes_path, "votes.json") or {}
        self.votes = {k: v for k, v in votes.items() if isinstance(v, int) and not isinstance(v, bool)}   # the director's
        self._save_pending = False
        self._save_timer: asyncio.TimerHandle | None = None   # the pending save (_schedule_save)
        self._stopping = False                 # the stop has saved for the last time: nothing saves after it
        self._restored = False                 # the settings came from state.json at the start
        self._room_left: dict | None = None    # the room's colours as the last show left them, kept across a restart
        self._saved_shown: dict[str, Output] = {}         # what each light was last sent before the stop (or crash)
        self._saved_frames: dict[str, np.ndarray] = {}    # ... and the bar's pixels (_load_shown)
        self.mode: str | None = None           # "living", "theatre", "music", or None (set by hand)
        self.theatre_scene = "casual"
        # A Follows-the-sun test run (clock.py) has the room: (the mode, the Theatre scene) it found, to put back
        # when the run is over. While it's set the house waits (House.tick, House.decide). start_sun_test.
        self.sun_test: tuple[str | None, str | None] | None = None   # (None, None): his own mode since
        # The colour-match test (colourtest.py): lights held on fixed colours over the show, mixed in by the outputs.
        self.colour_test = colourtest.ColourTest()
        self.mode_settings: dict = {m: dict(v) for m, v in MODE_DEFAULTS.items()}
        # One palette for every mode: it stays when the mode changes (by hand or by the house) and changes only
        # when Peter picks another. Every palette works in every mode, the whites too (Peter, 7 Nov 2026): Music
        # over a white look runs that look as it is and adds the music on top (Engine._over_look). colour_palette
        # is the last colour palette he picked, the fallback if the one on show is deleted. Each mode's "palette"
        # setting mirrors this.
        self.palette = MODE_DEFAULTS["music"]["palette"]
        self.colour_palette = self.palette
        self._sync_palette()
        # The role settings, shared by every mode: what each kind of light leans towards (Peter's changes to
        # director.LEANS), nudges and pins for single lights, and how freely roles move (None: the vibe decides).
        self.role_settings: dict = {"leans": {}, "nudges": {}, "pins": {}, "fluidity": None}
        # Vibes (the built-ins as reshaped, and Peter's own), and the one being shaped on the phone, shown on
        # the lights before it's saved (not remembered across a restart).
        self.vibes = VibeBook()
        self.vibe_trying: dict | None = None
        self.trying_by = None                  # the page shaping it: when it closes, the room goes back
        # Living through the day and Theatre's levels, as Peter sets them (scenes.py).
        self.day = clean_day(None)
        self.theatre_levels = clean_theatre(None)
        # The house: chooses the mode, palette, vibe, scene and brightness itself, from what it hears, the time
        # of day and Peter's habits (house.py). Anything he changes by hand is his until the situation changes.
        self.house = House(config_path.parent / "habits.json", clock.real_hour)   # (the real clock: clock.py)
        self.palette_use = PaletteUse()                 # what's really been on the lights: the phone's "most used"
        self.tv = Tv(cfg.get("tv"))            # the TV's own word on what's playing, a hint for the house (tv.py)
        self._loops: list[asyncio.Task] = []   # the desk's own background jobs, held so they keep running
        self.boss = Boss(self)                  # the one place each light's frame is decided, the flash limit last
        self.outputs = Outputs(self)            # the one thing that sends to the lights: what the boss decides

    def _resend_callback(self, light: Light):
        def resend():
            light.last_sent = None   # unknown after a reconnect (the next tick sends it everything)
        return resend

    # --- startup / shutdown ------------------------------------------------------------------

    async def start(self) -> None:
        """Output starts as soon as the saved state is loaded and the lights have said what they show (at most
        READ_SECONDS: the show's glide starts from what each really shows, so that must be known before the first
        frame replaces it). Looking for lights at new addresses goes on alongside, never ahead of the show: the
        network may not be up yet (the Pi just booted after a power cut), and the desk keeps looking.
        Every desk is held to live.py's answer from here till stop(), however it was started."""
        if not self._held:
            self._held = live.hold()
        FLASH.desk = self                       # (only used while the flash log is armed: the house's desk)
        try:
            await self._start()
        except BaseException:
            self._let_go()
            raise

    def _let_go(self) -> None:
        if FLASH.desk is self:                      # (a start that failed, or a stop)
            FLASH.desk = None
            try:
                FLASH.write_waiting()               # (lines still waiting their turn: the last before a restart)
            except Exception:  # noqa: BLE001 — stopping must go on
                log.exception("Flash log: couldn't write its last lines")
        if self._held:
            self._held = False
            live.release()

    async def _start(self) -> None:
        resume = self._load_state()
        try:
            read = await self._read_initial_states()
        except Exception as e:  # noqa: BLE001
            log.warning("Couldn't ask the lights how they are at startup (%s)", e)
            read = None
        shown, frames = read if isinstance(read, tuple) else ({}, {})
        self._health_loop, self._health_thread = asyncio.get_running_loop(), threading.get_ident()
        self.health.begin({i: (l.name, l.driver.online) for i, l in self.lights.items()}, time.time())
        for light in self.lights.values():
            await light.driver.start()
        self.outputs.start()
        self._loops.append(asyncio.create_task(self._keep_shown()))
        self._loops.append(asyncio.create_task(self._keep_finding(first=True)))
        if resume and self._resume_lights == []:
            self.mode = resume                          # chosen, but every light had been set aside (All off by hand):
            log.info("Resumed: %s, no lights in it", resume)   # they stay as they were
        elif resume:
            self._resume_show(resume, shown, frames)
            log.info("Resumed: %s", resume)
        self._schedule_save()                           # (what the lights showed at the stop is used once, not again)
        if self.master == 0 or (self.run is None and not any(self.lights[i].state.on for i in self._all_ids())):
            self.house.switched_off()                   # switched off before the restart: stay off (since when it went off)
        else:
            self.house.off_since = None
        if self.house.on:
            listener.start()                            # the house listens all the time, to hear what's on
        self._loops.append(asyncio.create_task(self.tv.run()))   # (the house runs in the frame: begin_frame)

    def _resume_show(self, mode: str, shown: dict[str, Output],
                     frames: dict[str, np.ndarray] | None = None) -> None:
        """Pick the mode back up where it was after a restart, gliding each light in from what it really shows."""
        self.set_mode(mode, by=None, ids=self._resume_lights)
        # A light read showing something (_read_initial_states: the bulbs hold the desk's last frame, posted by their
        # stop; the bar its own, or the desk's last stream frame) glides on from exactly that, its pattern too, never
        # from its own setting (a white or a colour set by hand long ago, which it used to jump to first).
        # A light that couldn't be read has nothing true to glide from: glided in from its own setting (a white,
        # unused since the show took it) it went white on every restart, the lamps for about a second (Peter,
        # 9 Nov). The lamps can't be read (Lamp OS holds a paint for a minute or more and eases to the next itself),
        # and take the show as it is from the first frame, as does any light that didn't answer.
        frames = frames or {}
        for i in self.run_lights:
            if i in shown:
                self.run_from[i] = shown[i]
                if i in frames:
                    self.run_from_frames[i] = frames[i]
                else:
                    self.run_from_frames.pop(i, None)
            else:
                self.run_from.pop(i, None)
                self.run_from_frames.pop(i, None)

    def begin_frame(self, now: float, house: bool, lap=lambda stage: None) -> Frame:
        """A frame begins (frames.py, called by Outputs.tick): the hour and what the listener hears read once, for every
        part of this frame; on its turn, the house (house_frame); then the running shows' world model moved on to now,
        once (and the show a glide leaves, which still plays under it). The house first, so a show the house starts
        is moved on this frame too, never sent from an engine that hasn't heard it. lap (Outputs.tick's,
        outputs.TickStats.lap) times the house and the music as stages of the frame."""
        f = listener.features
        self.frame = Frame(now, clock.hour(), f)
        if house:
            lap(None)
            self.house_frame(now)
            lap("house")
        # Every light's real top, once for the frame and before any light is drawn: Music's room scale and the beat's
        # headroom read the whole room, so no light's frame depends on which lights were drawn before it.
        tops = self.light_tops()
        for show in (self.run, self.run_prev):
            if show is not None:
                show.engine.out_scale = dict(tops)
        if f is not None and f.active:
            lap(None)
            for show in (self.run, self.run_prev):
                if show is None:
                    continue
                try:
                    show.engine.update(now, f)
                    self._engine_failing.discard(show.engine)
                except Exception:  # noqa: BLE001 — a show's world model failing must not stop the frame
                    if show.engine not in self._engine_failing:    # said once, until it moves on again
                        log.exception("The show's world model couldn't move on")
                    self._engine_failing.add(show.engine)
            lap("music")
        return self.frame

    def end_frame(self) -> None:
        """The frame is over (Outputs.tick): anything read between frames (the phone, a change of mode) reads the
        hour afresh (_hour), never the last frame's."""
        self.frame = None

    def house_frame(self, now: float) -> None:
        """The house's turn (every frames.HOUSE_SECONDS): it looks at what's on and decides, the Follows-the-sun test
        run moves on, and the palette's time in use is counted. Nothing here may stop the frame: the lights go out
        after it."""
        dt = min(1.0, now - self._house_at) if self._house_at is not None else 0.0
        self._house_at = now
        try:
            if self.house.tick(now, self.frame.features, self, self.tv.state):
                self._changed([])                   # the situation changed: show it on the phone
            self._sun_test_tick()
        except Exception:  # noqa: BLE001 — the house must never stop the desk
            log.exception("The house couldn't decide")
        if FLASH.on:
            try:
                FLASH.situation(self.flash_situation(now), now)
            except Exception:  # noqa: BLE001 — nor may the flash log
                FLASH.desk_trouble()
        else:
            FLASH.forget()
        try:
            if self.palette_use.tick(self._palette_on(), dt, time.time()):
                self._changed([])                   # (saved, and the phone's most used kept up to date)
        except Exception:  # noqa: BLE001 — nor may counting the palette's use
            log.exception("Couldn't count the palette's use")

    # --- the flash log (flashlog.py) -----------------------------------------------------------

    def power_on(self) -> bool:
        """Is anything lit? As the app's power button sees it: not with the brightness at 0."""
        return self.master > 0 and any(l.state.on for l in self.lights.values())

    def tick_context(self) -> dict:
        """What the desk is doing, for each window of the tick stats (outputs.TickStats: a slow spell matched to a
        change): the mode, and whether the colour test or the Follows-the-sun test run is on."""
        return {"mode": self.mode, "colourTest": self.colour_test.running(), "sunTest": clock.CLOCK.running()}

    def flash_situation(self, now: float) -> dict:
        """What the flash log notes a change of (every house frame, while it's on)."""
        return {"power": self.power_on(), "mode": self.mode, "scene": self.theatre_scene, "palette": self.palette,
                "look": self.active_look, "colour_test": self.colour_test.running(now),
                "sun_test": clock.CLOCK.running(), "sound": self.house.hearing.situation,
                "music": self.house.hearing.is_music}

    def _light_of(self, driver: Driver):
        return next((l for l in self.lights.values() if l.driver is driver), None)

    def flash_driver(self, driver: Driver, now: float) -> str | None:
        """What moves this light in jumps by design now, for the flash log (flashlog.py: a jump the desk asked is then
        intended, only counted): 'colour test' (the test has the light), 'music' (the light is on the run, in a
        scene (Theatre or Music: not Living's default layer) and the one Hearing says music, the is_music every
        reacting part of the desk reads; a glide or fade into it carries music's own jumps), else None: Living's
        day, firelight and a light of his own move smoothly by design, so a jump in them is unexplained."""
        light = self._light_of(driver)
        if light is None:
            return None
        layer = self.boss.layer(light, now)
        if layer == "manual":
            return "colour test" if self.colour_test.holds(light.id, now) is not None else None
        return "music" if layer == "scenes" and self.house.hearing.is_music else None

    def flash_context(self, driver: Driver, now: float) -> dict:
        """The desk's side of a flash log line (asked only when a light jumped): which light, the layer it's on, the
        glide or fade it's in, and the situation."""
        light = self._light_of(driver)
        c: dict = {"light": None if light is None else light.id, "master": self.master,
                   "sun_hour": round(clock.CLOCK.hour(), 3), **self.flash_situation(now)}
        if light is None:
            return c
        c["layer"] = self.boss.layer(light, now)
        if self.run is not None and light.id in self.run_from:
            if (g := self.glide_seen(now)) < 1:
                c["glide"] = round(g, 3)
        if light.fade is not None and (f := light.fade.progress()) < 1:
            c["fade"] = round(f, 3)
        return c

    # --- the Follows-the-sun test run ---------------------------------------------------------

    def start_sun_test(self, sunset: float | None, hold: float | None = None, dry_run: bool = False,
                       start: float | None = None) -> str | None:
        """Start a Follows-the-sun test run (clock.py), or say why not. The run is judged in Living, the sun's
        own look, so it puts Living on for its length (Theatre keeps the light by the TV daylight white, and plays
        to the music) and the house waits: no switch of mode when the TV or music starts, no brightness glide
        (House.tick, House.decide). When the run is over (_sun_test_tick) the mode and scene it found go back, or
        the house makes the decision it held off (music starting during the run: it takes over as usual). Music
        playing: refused, since the run would hide it and hold off the music taking over. Nothing is learned: it
        is the house's change (by "house"), not his. Saved, the mode is still the one it found (_state_dict), so a
        restart part-way (back on the real time) puts that back.
        hold: hold the clock at that hour instead (Clock.hold, the photo run): the same Living and waiting house; held
        again, it moves on and the mode found at the first hold is still the one that goes back. start: play the run
        from that hour instead of the real time (Clock.start_run). dry_run: only whether it would start (the reason if
        not); nothing changes."""
        if self.house.hearing.situation == "music":
            return "music is playing, stop it first"
        if self.colour_test.running():
            return "the colour test is running, let it finish first"
        if self.mode is None:
            return "the lights are on colours of your own: put Living or Theatre on first"
        if not clock.CLOCK.free(hold=hold is not None):
            return "a test run is already going (stop it first)"
        if dry_run:
            return None
        started = clock.CLOCK.start_run(sunset, start) if hold is None else clock.CLOCK.hold(hold)
        if not started:
            return "a test run is already going (stop it first)"
        if self.sun_test is None:                       # (held again: the run's own start is the one that counts)
            self.sun_test = (self.mode, self.theatre_scene)
            if self.mode != "living":
                self.set_mode("living", by="house")
        return None

    def _sun_test_tick(self) -> None:
        """A test run over (by itself, or back from a stop): the house has the room again. A decision it held off
        during the run is made now; otherwise the mode and scene the run found go back. Either way the house's slow
        glide. If he chose the mode himself during the run (set_mode), his choice stays."""
        if self.sun_test is None or clock.CLOCK.running():
            return
        mode, scene = self.sun_test
        self.sun_test = None
        take_back, self.house.missed = self.house.missed, None
        if take_back is not None:
            self.house.decide(self, bars=MODE_GLIDE_BARS, take_back=take_back)
        elif mode is not None and mode != self.mode:
            self.set_mode(mode, scene=scene, by="house", bars=MODE_GLIDE_BARS)
        self._changed([])                               # (saved: the mode it is on now)

    def sun_test_lights(self) -> list[dict]:
        """What each light in the show was last really sent (Light.last_sent, kept by the outputs; read, not worked
        out again, which would move the show on), its colour in words: [{"id", "name", "shows"}]. For the run's
        terminal, so it reads what the lights do."""
        out = []
        for i in self._all_ids():
            if i not in self.run_lights:
                continue
            light = self.lights[i]
            o = light.last_sent
            out.append({"id": i, "name": light.name, "shows": "nothing sent yet" if o is None else shows(o)})
        return out

    # --- the colour-match test (colourtest.py) ---------------------------------------------------

    def colour_test_refusal(self) -> str | None:
        """Why the colour test can't hold the room now, or None. Music playing: the house would want it, and the
        show would hide the colours. The Follows-the-sun run: it is judged on these same lights."""
        if self.house.hearing.situation == "music":
            return "music is playing - stop it first"
        if self.sun_test is not None or clock.CLOCK.running():
            return "the Follows-the-sun test is running - let it finish or stop it first"
        return None

    def show_colour_test(self, spec, dry_run: bool = False) -> tuple[list[dict], str | None]:
        """Hold these lights on these colours, every other light off (colourtest.parse), until stopped or the
        timeout. A dry run checks the same and says what would be sent, holding nothing. Gives (the held lights in
        words and wire numbers, why not or None)."""
        why = self.colour_test_refusal()
        if why:
            return [], why
        try:
            held, others, seconds = colourtest.parse(spec, self.lights, self._sun_step,
                                                     {i: l.profile for i, l in self.lights.items()})
        except ValueError as e:
            return [], str(e)
        if not dry_run:
            self.colour_test.show(held, others, seconds)
        return self.colour_test_lights(held), None

    def _sun_step(self, light_id: str, hour: float, gain: float = 1.0) -> Output:
        """What Follows the sun sends this light at an hour, held steady (calibration: colourtest.py): a Living show of
        the whole room at that hour, built as _start builds one, asked for its frame with the fire's flicker at zero
        (Engine.steady: the live frame's own pieces), made into an Output as the show's are (Boss.look_output). At the
        look's own level, no trim, at gain (the master's share, 0-1: scaled as Boss.show_output scales a show)."""
        ids = list(self.lights)
        engine = Engine(self._positions(ids), self._layout(ids), self._mounts(), self._bias_light(), lambda: hour, 0.0,
                        pool=self.palettes, vibes=self.vibes)
        cfg = {**self._config("living"), "whites": True, "white_look": "white-sun"}
        engine.configure(**cfg, **self._room_settings(ids), now=0.0)
        engine.set_layout(self._layout(ids), path=self.order, centre=self.room.centre())
        rgb, level, kelvin, flame = engine.steady(light_id)
        if level <= 0:
            return Output(False, 1, rgb=rgb)
        return self.boss.look_output(rgb, kelvin, flame, min(100.0, level * gain), engine.white_under(light_id))

    def colour_test_lights(self, held: dict | None = None) -> list[dict]:
        """The held lights: [{"id", "name", "shows" (the hold in words), "wire" (the numbers it is sent)}]. held None:
        the running test, its wire what each light was last really sent (after the flash guard); held given: a show
        or dry run's answer, its wire what that hold would send (colourtest.wire)."""
        if held is None:
            return [{"id": i, "name": self.lights[i].name, "shows": shows(o), "wire": colourtest.wire(self.lights[i])}
                    for i, o in self.colour_test.held.items()]
        return [{"id": i, "name": self.lights[i].name, "shows": shows(o), "wire": colourtest.wire(self.lights[i], o)}
                for i, o in held.items()]

    def _palette_on(self) -> str | None:
        """The palette really on the lights now: a mode running with something in it lit, the brightness above 0."""
        lit = self.run is not None and self.master > 0 and any(self.lights[i].state.on for i in self.run_lights)
        return self.palette if lit else None

    # --- following lights whose address changes ----------------------------------------------

    # A health check, not a show cue, so it runs on a clock. Every light answering: check addresses every two
    # minutes. A light missing (a power cut, the router moving it): look again every 15 s until it's back, and
    # at once when the light bar stops answering (it notices within 10 s, and a power cut takes it too).
    RELOCATE_SECONDS = 120
    RELOCATE_SOON = 15
    # Asking every address on the network for a missing WLED light: again at most this often while it's still missing
    # (Claude's pick, kept from before 7 Dec: about 5 s of traffic every 5 min). Steady, not doubling: the sweep is
    # the net under the neighbour table (finder.find_wled_nearby, every look), so a light the table can't name is
    # still found within minutes, not an hour; and none is booked once nothing is missing.
    WLED_SEARCH_SECONDS = 300
    # ... and only for a light gone this long (Claude's pick, kept from before 7 Dec). Most go because their wall
    # switch is off and come back where they were; the sweep is a burst of traffic on the Wi-Fi the show's frames
    # share (23 Nov: bulbs flashed while one ran), so it waits until a light is more likely to have moved than to be
    # switched off. A light proven moved (another light answers at its address: Driver.moved) doesn't wait.
    WLED_SEARCH_AFTER = 60
    # A light the start's read found missing has been gone at least as long as the desk was down, so the first look
    # sweeps for it without that wait, but only once the restart's glide in (EFFECT_FADE_IN) has settled: the sweep's
    # burst never shares the Wi-Fi with the glide's frames.
    START_SEARCH_AFTER = 10

    def _look_soon(self) -> None:
        self._look_now.set()

    def _missing(self) -> list[Light]:
        """Lights found on the network by their hardware ID that aren't answering right now."""
        return [l for l in self.lights.values() if l.finding]

    async def _keep_finding(self, first: bool = False) -> None:
        """Look for lights at new addresses now and then, and check their health. first (the start): look once the
        restart's glide has settled (START_SEARCH_AFTER), alongside the show (which doesn't wait for it), sweeping for
        any light the start's read found missing without the usual minute's wait (_relocate), then as usual."""
        while True:
            if first:
                await asyncio.sleep(self.START_SEARCH_AFTER)
            else:
                wait = self.RELOCATE_SOON if self._missing() else self.RELOCATE_SECONDS
                try:
                    await asyncio.wait_for(self._look_now.wait(), wait)
                except asyncio.TimeoutError:
                    pass
            self._look_now.clear()               # (a light lost meanwhile, the start's included, is in this look)
            try:
                await self._relocate(at_start=first)
            except Exception as e:  # noqa: BLE001 — never let this stop the desk
                log.warning("Couldn't check light addresses (%s)", e)
            if first:
                first = False                    # (the health check waits for the lights' first minute)
                continue
            try:
                self._health_check()
            except Exception:  # noqa: BLE001 — nor this
                log.exception("Couldn't check the lights' health")

    # --- light health (health.py) ----------------------------------------------------------------------------

    def _note_online(self, light_id: str, online: bool) -> None:
        """A light started or stopped answering. The wisp's writer thread can say so too: that goes to the desk's
        own loop, so health.py is only ever touched from one thread."""
        now = time.time()
        loop = self._health_loop
        if loop is not None and threading.get_ident() != self._health_thread:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self.health.went, light_id, online, now)
            return
        self.health.went(light_id, online, now)

    def _health_check(self, force_save: bool = False) -> None:
        now = time.time()
        changed, email, summary = self.health.tick(now)
        if summary:
            log.info("%s", summary)
        if email is not None:
            self._health_task = asyncio.create_task(self._send_health_email(email))
        self._save_health(now, force_save)
        if changed:                            # a light flagged or cleared: show it on the phone (nothing in
            for cb in list(self.listeners):    # state.json changed, so no save of that)
                cb()

    def _save_health(self, now: float, force: bool = False) -> None:
        data = self.health.to_save(now, force)
        if data is not None:
            save_json(self.health_path, data, indent=None)

    async def _send_health_email(self, email: dict) -> None:
        ok = False
        try:
            ok = await self._send_alert(email["subject"], email["body"], email["all_clear"])
        except Exception:  # noqa: BLE001 — an email that can't go is tried again later
            log.exception("Couldn't send the health email")
        self.health.sent(email, ok, time.time())
        self._save_health(time.time())

    ALERT_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pi" / "pi-alert.sh"
    ALERTS_CLONE = Path.home() / "lightdesk-alerts"     # set up once on the Pi (docs/reference/light-health.md)

    async def _send_alert(self, subject: str, body: str, all_clear: bool) -> bool:
        """Email Peter through the backup project on GitHub (pi-alert.sh). Where that isn't set up (the laptop, a
        test (tests/__init__.py sets LIGHTDESK_NO_ALERTS), a muted desk, a Pi before the one-time setup) the message goes to the
        log only, and counts as told."""
        log.warning("Health: %s", subject)
        # A muted desk (live.py) doesn't email: the script's git push runs in another process, past the interlock,
        # and a rehearsal or trial on the Pi mustn't speak for the house's desk.
        if live.muted() or os.environ.get("LIGHTDESK_NO_ALERTS") or not (self.ALERT_SCRIPT.exists()
                                                         and (self.ALERTS_CLONE / ".git").is_dir()):
            log.info("Health email not set up here, so only logged:\n%s", body.rstrip())
            return True
        proc = await asyncio.create_subprocess_exec(
            "sh", str(self.ALERT_SCRIPT), "clear" if all_clear else "problem", subject,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(body.encode("utf-8")), 120)
        except asyncio.TimeoutError:
            proc.kill()
            log.warning("The health email took too long; will try again")
            return False
        said = out.decode("utf-8", "replace").strip()
        if proc.returncode != 0:
            log.warning("The health email didn't go (%s); will try again", said[-300:])
            return False
        log.info("Health email sent: %s", subject)
        return True

    async def _relocate(self, at_start: bool = False) -> None:
        """Find each missing light by its hardware ID; if the router gave it a new address, follow it. Every look asks
        the addresses the Pi's neighbour table names for those IDs (finder.find_wled_nearby: a few requests, so the
        light that moved is usually followed in this same look). The sweep of every address (finder.find_wled) is
        the net under it, for a light gone WLED_SEARCH_AFTER, or proven moved (Driver.moved), or at_start (the first
        look, _keep_finding: one that didn't answer the start's read has been gone at least as long as the desk was
        down, so it may well have moved meanwhile). A sweep runs when one is due (WLED_SEARCH_SECONDS after the last)
        or a light it hasn't looked for yet is missing; the next is booked only while one is still missing. The
        start's sweep books nothing: after a power cut the network or the bulb may not be up yet, and the usual
        sweep still comes WLED_SEARCH_AFTER after it went. Both run on the finder's own thread, never the tick's."""
        loop = asyncio.get_running_loop()
        now = time.monotonic()
        missing = [l.driver for l in self._missing()]
        self._swept &= {norm_mac(str(d.cfg["mac"])) for d in missing}   # (one back since isn't missed any more)
        wled: dict[str, str] = {}
        if not missing:
            self._wled_search_at = 0.0
        else:
            taken = [l.driver.ip for l in self.lights.values() if l.driver.online and getattr(l.driver, "ip", None)]
            try:
                wled = await loop.run_in_executor(
                    _finder, find_wled_nearby, {norm_mac(str(d.cfg["mac"])): d.ip for d in missing}, taken)
            except OSError as e:                   # no network (yet)
                log.warning("Couldn't ask the network's neighbours for lights (%s)", e)
            due = [norm_mac(str(d.cfg["mac"])) for d in missing
                   if norm_mac(str(d.cfg["mac"])) not in wled and d.lost_at is not None
                   and (at_start or d.moved or now - d.lost_at >= self.WLED_SEARCH_AFTER)]
            if due and (at_start or now >= self._wled_search_at or set(due) - self._swept):
                found: dict[str, str] = {}
                try:                               # one sweep looks for every lost WLED light
                    found = await loop.run_in_executor(_finder, find_wled, due, taken + list(wled.values()))
                except OSError as e:
                    log.warning("Couldn't search the network for lights (%s)", e)
                wled.update(found)
                if not at_start:
                    self._swept = {m for m in due if m not in found}
                    self._wled_search_at = now + self.WLED_SEARCH_SECONDS if self._swept else 0.0
        moved = {}
        for light in self.lights.values():
            drv = light.driver
            if not (light.profile.findable and drv.cfg.get("mac") and not drv.online):
                continue
            ip = wled.get(norm_mac(str(drv.cfg["mac"])))
            if ip and ip != drv.ip:
                log.info("%s moved from %s to %s; following it", light.name, drv.ip, ip)
                drv.ip = drv.cfg["ip"] = ip
                moved[light.id] = ip
                light.last_sent = None             # send everything again at the new address
        if moved:
            self.addresses.update(moved)
            save_json(self.addresses_path, self.addresses)

    # --- remembering state across restarts ---------------------------------------------------

    def _state_dict(self, shown: bool = False) -> dict:
        """What's remembered across a restart. shown (the desk's stop, after the last frame): what each light was last
        sent too, so the restart can tell whether a light still shows it (_read_initial_states)."""
        # (A Follows-the-sun test run's Living is not saved: a restart is back on the real time, in what it found.)
        mode, scene = self.sun_test if self.sun_test is not None and self.sun_test[0] else (self.mode, self.theatre_scene)
        state = {"master": self.master, "lift": self.lift, "active_look": self.active_look, "mode": mode,
                "role_settings": self.role_settings,
                "house_on": self.house.on, "hall_dimmer": self.hall_dimmer,
                "house_off_since": self.house.off_since if self.house.off else None,
                "house": self.house.to_dict(), "palette_use": self.palette_use.to_dict(),
                "theatre_scene": scene, "mode_settings": self.mode_settings,
                "palette": self.palette, "colour_palette": self.colour_palette, "flow_off_once": True,
                "vibes": self.vibes.to_dict(), "day": self.day, "theatre_levels": self.theatre_levels,
                "place": sun.clean_place(sun._place), "firelight_burn": fire.burn_down(),
                "show_lights": sorted(self.run_lights) if self.run is not None else [],
                "room": self.run.engine.room_now() if self.run is not None else self._room_left,
                "trims": {i: l.trim for i, l in self.lights.items() if l.trim != 1.0},
                "lights": {i: asdict(l.state) for i, l in self.lights.items()}}
        if shown and not self.colour_test.running():   # (a colour test's levels are calibration, never a look)
            now = self._shown_now()
            if now is not None and now[0]:               # (a stop before anything was sent leaves the one in memory)
                state.update(self._shown_record(time.time(), *now))
        return state

    def _shown_now(self) -> tuple[dict[str, Output], dict[str, np.ndarray]] | None:
        """What each light was last sent, and the bar's pixels (copied), for the record of it (_shown_record). A light
        this run hasn't sent to yet keeps what the record read at the start said (_saved_shown): it still shows that,
        if anything of ours; once sent to, that's dropped for good (a reconnect's unknown last_sent never brings the
        start's value back as new). None till this run has sent a frame, so a start that crashes before then never
        wipes a good record (a crash loop); empty during a colour test: its levels are calibration, never a look, and
        an empty record that's newer means the one from before the test isn't trusted either."""
        sent = {i: l for i, l in self.lights.items() if l.last_sent is not None}
        for i in sent:
            self._saved_shown.pop(i, None)
            self._saved_frames.pop(i, None)
        if not sent:
            return None
        if self.colour_test.running():
            return {}, {}
        looks = {i: l for i, l in sent.items() if l.last_sent.raw is None}
        shown = {i: o for i, o in self._saved_shown.items() if i not in sent}
        frames = {i: np.array(f, dtype=float) for i, f in self._saved_frames.items() if i in shown}
        shown.update({i: l.last_sent for i, l in looks.items()})
        frames.update({i: np.array(l.frame, dtype=float) for i, l in looks.items()
                       if l.profile.frame and l.frame is not None})
        return shown, frames

    @staticmethod
    def _shown_record(at: float, shown: dict[str, Output], frames: dict[str, np.ndarray]) -> dict:
        """The record of what each light was last sent (read back by _load_shown): saved in state.json by the stop,
        and in memory every SHOWN_EVERY while the desk runs (_keep_shown). at: when (the wall clock)."""
        return {"shown_at": at, "shown": {i: asdict(o) for i, o in shown.items()},
                "frames": {i: rgb_many(f).round(3).tolist() for i, f in frames.items()}}   # (saved as the bar's RGB)

    async def _keep_shown(self) -> None:
        """Keep the record of what each light was last sent in memory (live_path) while the desk runs, so a restart
        after a crash knows what a light still on the desk's stream shows. Only a copy is taken here: the JSON and
        the write happen on the memory writer's thread (files.save_json_to_memory), never in the way of the frames."""
        while True:
            await asyncio.sleep(SHOWN_EVERY)
            try:
                at, now = time.time(), self._shown_now()
                if now is None:
                    continue                 # (nothing sent yet: the record there stays as it is)
                save_json_to_memory(self.live_path, lambda a=at, s=now[0], f=now[1]: self._shown_record(a, s, f))
            except Exception:  # noqa: BLE001 — the record is a help at the start, never a reason to stop
                log.exception("Couldn't take a copy of what the lights were sent")

    def _save_state_now(self) -> None:
        self._save_pending, self._save_timer = False, None
        if self._stopping:
            return                               # (the stop's save, with what each light was sent, is the last)
        save_json(self.state_path, self._state_dict())

    def _schedule_save(self) -> None:
        """Save a second after changes settle (a dragged slider shouldn't write the file 20 times a second)."""
        if self._save_pending or self._stopping:
            return
        self._save_pending = True
        try:
            self._save_timer = asyncio.get_running_loop().call_later(1.0, self._save_state_now)
        except RuntimeError:
            self._save_state_now()

    def _load_state(self) -> str | None:
        s = load_json(self.state_path, "saved state (state.json)")
        self._saved_shown, self._saved_frames = {}, {}
        self._restored = s is not None
        self._load_shown(s or {})
        if s is None:
            return None
        master = _finite(s.get("master", 100), 0, 100)
        self.master = 100 if master is None else round(master, 2)
        lift = _finite(s.get("lift", 1.0), 1.0, LIFT_MAX)
        self.lift = lift if lift is not None and self.master == 100 else 1.0
        trims = s.get("trims")
        for i, v in (trims.items() if isinstance(trims, dict) else ()):
            t = _finite(v, 0.01, TRIM_MAX)
            if i in self.lights and t is not None:
                self.lights[i].trim = t
        self._lit_master = self.master or 100
        self._resume_lights = None
        room = s.get("room") if isinstance(s.get("room"), dict) else {}
        phase, rich = _finite(room.get("phase"), 0, 1), _finite(room.get("richness"), 0.8, 1)
        self._room_left = {"phase": phase, "richness": rich} if phase is not None and rich is not None else None
        self.active_look = s.get("active_look") if isinstance(s.get("active_look"), str) else None
        self.house.on = bool(s.get("house_on", True))
        self.house.off_since = _finite(s.get("house_off_since"), 0, 1e12)   # when the lights went off (waking up)
        # (an "evening_palette" from before 9 Nov 2026 is let go: Follows the sun is home now, house.HOME_PALETTE)
        self.house.load(s.get("house"))                 # waking, holds, choices, a glide in progress
        self.palette_use.load(s.get("palette_use"))
        self.hall_dimmer = Hall.clean(s.get("hall_dimmer"))
        o = s.get("role_settings", s.get("orchestra"))   # ("orchestra" before 27 Nov 2026; the next save renames it)
        if isinstance(o, dict):
            for k in ("leans", "nudges"):
                if isinstance(o.get(k), dict):
                    lo = -1.0 if k == "nudges" else 0.0      # a nudge is -1..1, a lean 0..1; anything unusable is dropped
                    self.role_settings[k] = {i: {p: x for p, x in ((p, _finite(a, lo, 1.0)) for p, a in v.items())
                                                 if x is not None}
                                             for i, v in o[k].items() if isinstance(v, dict)}
            if isinstance(o.get("pins"), dict):
                self.role_settings["pins"] = {i: v for i, v in o["pins"].items() if isinstance(v, str)}
            self.role_settings["fluidity"] = _finite(o.get("fluidity"), 0, 1)
        self.theatre_scene = s.get("theatre_scene") if s.get("theatre_scene") in THEATRE else "casual"
        self.vibes.load(s.get("vibes"))
        self.day = clean_day(s.get("day") if isinstance(s.get("day"), dict) else None)
        sun.set_place(s.get("place"))
        fire.set_burn_down(s.get("firelight_burn") is True)
        self.theatre_levels = clean_theatre(s.get("theatre_levels") if isinstance(s.get("theatre_levels"), dict) else None)
        saved_modes = s.get("mode_settings") if isinstance(s.get("mode_settings"), dict) else {}
        for m, v in saved_modes.items():
            if m in self.mode_settings and isinstance(v, dict):
                for k, default in MODE_DEFAULTS[m].items():
                    if k not in v:
                        continue
                    if isinstance(default, bool):
                        self.mode_settings[m][k] = bool(v[k])
                    elif isinstance(default, float):
                        x = _finite(v[k], 0, 1)
                        if x is not None:
                            self.mode_settings[m][k] = x
                    elif v[k] is None or isinstance(v[k], str):
                        self.mode_settings[m][k] = v[k]
        music = self.mode_settings["music"]
        if not self.palettes.get(music["palette"]):
            music["palette"] = MODE_DEFAULTS["music"]["palette"]
        self._load_palette(s)
        if music["vibe"] != "auto" and music["vibe"] not in self.vibes:
            music["vibe"] = "auto"
        saved_music = saved_modes.get("music") if isinstance(saved_modes.get("music"), dict) else {}
        if music.get("lean") is not None and music["lean"] not in self.vibes and "lean" in saved_music:
            music["lean"] = None
        if "lean" not in saved_music:
            # From before the rebuild: the vibe music followed, its range and palette flow.
            old = s.get("music_vibe")
            music["lean"] = old if old in VIBES else "groove"
            freedom = _finite(s.get("rig_freedom", 0.25), 0, 1)
            music["freedom"] = 0.25 if freedom is None else freedom
            music["flow"] = bool(s.get("rig_flow", True))
        if not s.get("flow_off_once"):
            # Peter, 18 Oct: the palette should "only change when a specific palette is chosen". Flow (the palette
            # moving with the songs) is now off unless he turns it on; saves from before are switched off once.
            music["flow"] = False
        for i, st in (s.get("lights") if isinstance(s.get("lights"), dict) else {}).items():
            if i in self.lights:
                self.lights[i].state = light_state(st)
        log.info("Restored saved settings")
        shown = s.get("show_lights")
        self._resume_lights = [i for i in shown if i in self.lights] if isinstance(shown, list) else None
        mode = s.get("mode")
        if mode not in MODES and s.get("run"):
            mode = "music"                     # an effect was running before the rebuild
        return mode if mode in MODES else None

    def _load_shown(self, s: dict) -> None:
        """What each light was last sent before the stop or a crash, for its reading at the start: the newer of the
        stop's record (in state.json, s) and the one kept in memory while the desk ran (_keep_shown, live_path). The
        stop's is the desk's last frame; the start's first save drops it (used once). The one in memory is at most
        SHOWN_EVERY behind the last frame, whatever its age: each light's reading (driver.read) trusts it only while
        the light still shows it, which no age here can tell. One dated in the future (the clock went back) isn't
        used: neither can be told newer. Only what's whole and makes sense is kept: anything else is as if it wasn't saved (the light can't be matched
        to it, and is read as best it can be)."""
        def at(r) -> float:
            t = r.get("shown_at") if isinstance(r, dict) else None
            if not isinstance(t, (int, float)) or isinstance(t, bool):
                return 0.0
            try:
                t = float(t)                 # (a huge int in a damaged file can't be one: OverflowError)
            except OverflowError:
                return 0.0
            return t if math.isfinite(t) else 0.0
        live = load_json(self.live_path, "what the lights were last sent (in memory)")
        if isinstance(live, dict) and at(live) > at(s):
            s = live if at(live) <= time.time() else {}
        shown = s.get("shown") if isinstance(s.get("shown"), dict) else {}
        for i, d in shown.items():
            if i not in self.lights or not isinstance(d, dict):
                continue
            try:
                out = Output(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})
            except TypeError:
                continue
            if not _sane_output(out):
                continue
            self._saved_shown[i] = out
        frames = s.get("frames") if isinstance(s.get("frames"), dict) else {}
        for i, f in frames.items():
            if i not in self._saved_shown or not self.lights[i].profile.frame:   # (only the bar's are saved)
                continue
            try:
                frame = np.asarray(f, dtype=float)
            except (TypeError, ValueError):
                continue
            if frame.shape == (self.lights[i].profile.pixels, 3) and np.isfinite(frame).all():
                self._saved_frames[i] = xyz_many(np.clip(frame, 0, 255))   # (as desk colour: the boss's frames)

    async def stop(self) -> None:
        """The desk's graceful stop, all inside one deadline (STOP_SECONDS): the saves and every bulb's last post
        (WledE131SunBulb.stop) run at once, each bulb waiting on its own bulb only; what's still going when its share
        runs out is let go and logged; then the listener lets go of the sound card in the time kept back for it.
        Held to live.py's answer to the end: the bulbs' last posts too."""
        try:
            await self._stop()
        finally:
            self._let_go()

    async def _stop(self) -> None:
        self.outputs.watchdog.stopping()   # (systemd: the stop has begun, so it stops watching for pings)
        loop = asyncio.get_running_loop()
        end = loop.time() + STOP_SECONDS
        for task in self._loops:
            task.cancel()
        self._save_health(time.time(), force=True)  # (a restart keeps the hour's drops and what was emailed)
        if self.house.habits._save_pending:
            self.house.habits.save()
        self.outputs.stop()
        # Saved after the last frame: a change in the last second isn't lost on the way out, and what each light
        # was last sent goes with it (the restart glides on from what each light says it still shows). It's the last
        # save: a pending one (without what was sent) mustn't replace it while the stop waits on the bulbs.
        self._stopping = True
        if self._save_timer is not None:
            self._save_timer.cancel()
        self._save_pending, self._save_timer = False, None
        save_json(self.state_path, self._state_dict(shown=True))
        share = max(0.0, end - LISTENER_STOP_SECONDS - loop.time())
        saved = asyncio.ensure_future(asyncio.to_thread(wait_saved, share))   # what's saved reaches the disk
        stops = {asyncio.ensure_future(l.driver.stop()): l for l in self.lights.values()}
        done, late = await asyncio.wait([saved, *stops], timeout=share)
        for task in late:
            task.cancel()                        # let go: the stop doesn't wait past its deadline
        if saved in late or (saved.done() and not saved.cancelled() and saved.exception() is None
                             and saved.result() is False):
            log.warning("Some settings hadn't reached the disk when the desk stopped")
        for task, light in stops.items():
            if task in late:
                log.warning("%s: its driver didn't stop in time", light.name)
            elif not task.cancelled() and task.exception() is not None:
                log.warning("%s: its driver didn't stop cleanly (%s)", light.name, task.exception())
        close = getattr(listener, "close", None)
        if close is not None:
            closing = loop.run_in_executor(None, close)   # the listener process lets go of the sound card
            if not (await asyncio.wait([closing], timeout=max(0.0, end - loop.time())))[0]:
                log.warning("The listener didn't close in time")

    READ_SECONDS = 3.0      # the longest the show waits at the start for the lights to say what they show

    async def _read_initial_states(self) -> tuple[dict[str, Output], dict[str, np.ndarray]]:
        """Ask every light at once what it shows, for at most READ_SECONDS: (what each light really shows, in the
        room's terms before the hall dimmer; the bar's pixels when it still shows the desk's last frame). Only a light
        that said is in them. The show can't start before this: its first frame would replace what it asks about.
        A light the desk can look for (Light.finding's kind) that didn't answer, answered as another light (moved), or
        was still asking when the time was up is taken as gone: the first look (_relocate, at_start) sweeps for it.
        One still asking isn't read, and isn't waited for; if it was only slow, its health check finds it within
        CHECK_SECONDS (dark meanwhile: the show sends nothing to a light that isn't answering)."""
        asks = {asyncio.ensure_future(l.driver.read(self._saved_shown.get(l.id), self._saved_frames.get(l.id))): l
                for l in self.lights.values()}
        late: set = set()
        if asks:
            _, late = await asyncio.wait(list(asks), timeout=self.READ_SECONDS)
        shown: dict[str, Output] = {}
        frames: dict[str, np.ndarray] = {}
        for task, l in asks.items():
            if task in late:
                self._loops.append(task)          # (held, so it isn't dropped mid-request; let go at the stop)
                log.warning("%s: didn't say what it shows in time; the show takes it from its first frame", l.name)
                if l.profile.findable:
                    l.driver.lose(moved=l.driver.moved)
                continue
            r = None if task.cancelled() or task.exception() is not None else task.result()
            if r is None:
                if l.profile.findable:
                    l.driver.lose(moved=l.driver.moved)   # (the first look sweeps for it: _keep_finding)
                    log.warning("%s: didn't answer at startup", l.name)
                continue
            if r.shown is None:
                continue
            out = Hall.undim(r.shown, self.hall_dimmer) if l.id in self.hall_ids else r.shown
            shown[l.id] = out
            if r.frame is not None:
                frames[l.id] = r.frame
            if self._restored:
                continue                          # (its own setting is as it was saved)
            if l.profile.fallback_white:
                l.state.on = out.on               # (what it shows on its own is the warm-white fallback, not a look)
            elif out.rgb is not None:
                h, sat = rgb_to_hs(*(round(c) for c in out.rgb))
                l.state = LightState(on=out.on, brightness=max(1, out.brightness), mode="colour", hue=h, sat=sat)
            else:
                l.state = LightState(on=out.on, brightness=max(1, out.brightness), mode="white",
                                     kelvin=out.kelvin or WHITE_DEFAULT_KELVIN)
        return shown, frames

    # --- output ------------------------------------------------------------------------------

    def _hall_ids(self) -> set[str]:
        return {i for g in self.groups if g["id"] == "hallway" for i in g["lights"]}

    def run_glide(self, now: float) -> float:
        """How far (0-1) the show is through gliding in from where the lights were. The house's own mode changes
        count it in bars of the music as it goes (a change of tempo on the way carries on from where it is; before
        any tempo is heard, the house's 120 bpm)."""
        if self.run_bars is None:
            return self.glide_seen(now)
        if now > self._glide_at and self._glide_done < 1:
            beat = self.house.hearing.period
            self._glide_done = min(1.0, self._glide_done + (now - self._glide_at) / (4 * self.run_bars * beat))
            self._glide_at = now
        if self._glide_done >= 1:
            self.run_prev, self.run_prev_lights, self.boss.prev_out = None, set(), {}   # it has faded out: let it go
        return self._glide_done

    def glide_seen(self, now: float) -> float:
        """run_glide's answer, only read: a glide in bars isn't moved on (that's the tick's), so a look from outside
        the tick (the flash log's) gets where the last tick left it."""
        return (now - self.run.start) / self.run_fade if self.run_bars is None else self._glide_done

    def _plain_glide(self, start: float, fade: float) -> None:
        """A glide in seconds from the still picture in run_from (a slow glide of the house's under way gives way
        to it, from where it had got to: run_from was taken from what the lights show)."""
        self.run.start, self.run_fade = start, fade
        self.run_bars, self.run_prev, self.run_prev_lights, self.run_prev_t = None, None, set(), 1.0
        self.boss.prev_out = {}

    def _glide_look(self, dur: float = LOOK_CHANGE) -> None:
        """The running show is about to show a changed look (palette, white, scene, levels): every light, the bar and
        the lamps glide there from what they show now, instead of jumping (_configure says when)."""
        if self.run is None:
            return
        now = time.monotonic()
        lights = [self.lights[i] for i in self.run_lights]
        self.run_from = {l.id: self.boss.effect_output(l) for l in lights}
        self.run_from_frames = {l.id: l.frame for l in lights if l.frame is not None}
        for l in lights:
            l.fade = None                       # (a light fading on or off: the glide starts from where it had got to)
        self._plain_glide(now, dur)

    def _configure(self, mode: str) -> None:
        """The running show takes a mode's changed settings, gliding to them. Living and Theatre glide every change.
        Music glides its colours itself (the engine's colour glide, palette to palette, and the music keeps moving
        through it); but a change to or from a white, or between two whites, swaps how every light is drawn (the
        music's colours or the look with the music on top: Engine._over_look), the bar's patterns for the hearth and
        the lamps' palette, all in one frame, so it glides here as Living's does (Peter, 18 Oct 2026: "There is
        nothing like a rough transition to pull you out of something")."""
        cfg = self._config(mode)
        eng = self.run.engine
        was = eng.white_look if eng.whites else None
        new = cfg["white_look"] if cfg["whites"] else None
        if mode != "music" or (was != new and (was or new)):
            self._glide_look()
        eng.configure(**cfg, now=time.monotonic())

    def _fade_from_frame(self, light: Light) -> None:
        """A light of many colours starting a fade: it starts from the pattern (or palette) it shows now."""
        light.fade_frame = (light.fade, light.frame) if light.fade is not None and light.frame is not None else None

    def _changed(self, lights) -> None:
        self._schedule_save()
        for cb in list(self.listeners):
            cb()

    # --- controls (called by the web server) -------------------------------------------------

    def set(self, ids: list[str], on=None, brightness=None, hue=None, sat=None, kelvin=None) -> None:
        # Check every value before changing anything, so a bad message from a phone changes nothing at all
        # (it used to apply half of itself and stop, without saving or telling the other phones).
        for name, v, lo, hi in (("brightness", brightness, 1, 100), ("hue", hue, -1e6, 1e6), ("sat", sat, 0, 100),
                                ("kelvin", kelvin, 1000, 40000)):
            if v is not None and _finite(v, lo, hi) is None:
                raise ValueError(f"{name} {v!r} isn't a number")
        targets = [self.lights[i] for i in ids if isinstance(i, str) and i in self.lights]
        self.active_look = None
        if on is not None and brightness is None and hue is None and sat is None and kelvin is None:
            self._switch(targets, bool(on))
            return
        if brightness is not None and hue is None and sat is None and kelvin is None and self.run is not None:
            # Peter, 5 Nov: a ceiling dimmed by hand "just stayed white" as the room moved on to fire. A brightness alone
            # keeps a light in the look, at its own share of it. Only a colour or a white of his own takes it out.
            dimmed = [l for l in targets if l.id in self.run_lights]
            if dimmed:
                self._dim_in_look(dimmed, brightness, on)
                targets = [l for l in targets if l not in dimmed]
                if not targets:
                    return
        self._leave_effect(targets, fade=0.6)   # a light set by hand leaves the show until the mode is chosen again, gliding briefly
        for l in targets:
            l.trim = 1.0
            if l.id not in self._just_left:
                l.fade = None                    # a manual change cancels any look fade
            s = l.state
            if on is not None:
                s.on = bool(on)
            if brightness is not None:
                s.brightness = max(1, min(100, round(float(brightness))))
                s.on = True
            if hue is not None or sat is not None:
                s.mode = "colour"
                if hue is not None:
                    s.hue = float(hue) % 360
                if sat is not None:
                    s.sat = max(0.0, min(100.0, float(sat)))
                s.on = True
            if kelvin is not None:
                s.mode = "white"
                s.kelvin = clamp_white(kelvin)
                s.on = True
            if on is False:
                s.on = False                     # (the brightness bar dragged to the bottom: off, not 1%)
        if targets:
            if self.run_lights or any(self.lights[i].state.on for i in self._all_ids()):
                self.house.switched_on()
                self.house.chose("mode", self.mode, None)   # lights set by hand: the house leaves the mode alone
            else:
                self.house.switched_off()                   # every light off by hand: off until he turns one on
        self._changed(targets)

    def _dim_in_look(self, lights: list[Light], brightness, on) -> None:
        """Lights in the look, set by hand to a brightness: the level they really show (Peter, 8 Nov 2026: the island
        light up for writing, past its place in the look). One light lands at it; several land there on average,
        keeping their places in the look. They stay in the look (its colour or fire, following its curve and the
        music) at that many times its level (trim, above 1 for brighter), up to 100%. They keep following it, and the
        house keeps running the room. The bar dragged to the bottom switches them off, in the look, as _switch does."""
        if on is False:
            self._switch(lights, False)
            return
        now = time.monotonic()
        share = self._trim_for(lights, max(dimmer.FLOOR, min(100.0, float(brightness))))
        for l in lights:
            frm = self.boss.effect_output(l)
            l.trim = share
            if l.state.on:
                l.fade = Fade(now, TRIM_GLIDE, frm)
                self._fade_from_frame(l)
            else:
                self._fade_switch(l, True, now)
        self.house.switched_on()
        self._changed(lights)

    def _readable(self) -> bool:
        """Are the running look's levels fixed per light, so a light's real level can be read off and set? Living and
        Theatre with any palette, and Music over a white (Engine._over_look). Music with colours: the music sets every
        level from moment to moment, so a light's bar is its share of the show (100% at most)."""
        return self._own_level_look() is not None

    def _light_levels(self) -> dict[str, float]:
        """Each light in the look: the level it really shows now, before the flicker and the music (its place in the
        look, his trim and the master with any lift, stopping at 100%, with the hall dimmer's cut). Empty when the
        look's levels can't be read off (_readable)."""
        if not self._readable():
            return {}
        levels, in_look = self._look_levels()
        bases = {i: levels[i] * self.lights[i].trim for i in in_look}
        return self._at_master(bases, self.full_master)

    def _trim_for(self, lights: list[Light], level: float) -> float:
        """The trim that puts these lights at this level as they show it (on average, for several), the master and its
        lift as they are. A light the look keeps dark has no level to lift, and a look whose levels can't be read off
        (_readable) none to measure: there the brightness is a share of the look, as before."""
        share = level / 100
        if not self._readable() or self.full_master <= 0:
            return share
        ids = {l.id for l in lights}
        levels, in_look = self._look_levels(also=ids)
        bases = {i: levels[i] for i in ids if i in in_look and levels[i] > 0}
        if not bases:
            return share

        def shown(f):
            at = self._at_master({i: b * f for i, b in bases.items()}, self.full_master)
            return sum(at.values()) / len(at)
        lo, hi = 0.01, TRIM_MAX
        for _ in range(40):     # halving to the least trim that reaches it (past 100% more trim shows nothing more)
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if shown(mid) < level else (lo, mid)
        return hi

    def _describe_light(self, light: Light, levels: dict[str, float]) -> dict:
        """A light for the phone. In the look, its bar is the level it really shows (_light_levels; the bar runs to
        100% whatever its place in the look), and "share" is his trim (100: as the look has it). Where the look's
        levels can't be read off, its bar is that share, 100% at most."""
        if light.id not in self.run_lights:
            return light.describe()
        share = round(light.trim * 100)
        lv = levels.get(light.id)
        shown = dimmer.shown(min(100.0, light.trim * 100) if lv is None else lv)
        return {**light.describe(), "brightness": shown, "share": share}

    def health_report(self) -> dict:
        """Every light's health: answering or not, drops in the last hour, and its flag; and how the output tick is
        keeping up (outputs.TickStats) (/api/health)."""
        now = time.time()
        return {"lights": [{"id": i, "name": l.name, "online": l.driver.online, "finding": l.finding,
                            "dropsLastHour": self.health.drops_last_hour(i, now),
                            "health": self.health.describe(i, now), **l.driver.reported()}
                           for i, l in self.lights.items()],
                "output": self.outputs.stats.report()}

    def _with_health(self, d: dict) -> dict:
        """A light for the phone with its health flag, when it has one ("health": state, the line why, drops)."""
        h = self.health.describe(d["id"], time.time())
        return {**d, "health": h} if h else d

    def reset_all(self) -> None:
        """Reset all (Peter, 5 Nov: to get the lights back in step he was switching everything off and on): every light
        back in the look as it is now, at the look's own level, gliding there. Nothing else changes: the mode, the
        palette, the master, what the house is doing, and it's no choice for the house to learn. With everything off it
        does nothing: All on is the way back."""
        if self.master == 0 or not any(self.lights[i].state.on for i in self._all_ids()):
            return
        for i in self._all_ids():
            self.lights[i].state.on = True
        self.set_mode(self.mode or "living", by="house", whole=True)

    def _switch(self, targets: list[Light], on: bool) -> None:
        """Lights switched on or off by hand, nothing else changed (Peter, 29 Oct: he switched a ceiling light off for a
        show, as it reflects in the TV, and back on later it "just went to an abrasive bright colour": it had left the
        look, and came back at its own setting from long ago). Switched off inside the look, a light stays in it, dark,
        so it keeps up with the look as it moves on; switched on, it fades up from dark to the look as it is now. One
        the look doesn't have (set by hand, then off) joins it. Only a brightness or a colour of his own takes a light
        out of the look. Nothing else changes: the other lights, the mode, what the house is doing."""
        now = time.monotonic()
        if on:
            waking = [l for l in targets if not l.state.on]
            joining = [l for l in waking if self.mode in MODES and l.id in self._all_ids() and l.id not in self.run_lights]
            for l in waking:
                if l not in joining:
                    self._fade_switch(l, True, now)
            if joining:
                self._join_show(joining)
        else:
            going = {l.id for l in targets}
            stays_lit = any(self.lights[i].state.on for i in self.run_lights if i not in going)
            if not stays_lit:                            # every light in the look off (All off): it stops, as before
                self._leave_effect(targets + [self.lights[i] for i in self.run_lights if i not in going], fade=0.6)
            for l in targets:
                if l.state.on and l.id not in self._just_left:
                    self._fade_switch(l, False, now)
                l.state.on = False
        if any(self.lights[i].state.on for i in self._all_ids()):
            self.house.switched_on()
        elif targets:
            self.house.switched_off()                    # every light off by hand: off until he turns one on
        self._changed(targets)

    def _fade_switch(self, light: Light, on: bool, now: float, dur: float | None = None) -> None:
        """Switch one light on or off, fading from what it shows now (on: up to the look, or to its own setting)."""
        frm = self.boss.room(light)
        light.state.on = on
        light.fade = Fade(now, (EFFECT_FADE_IN if on else 0.6) if dur is None else dur, frm)
        self._fade_from_frame(light)

    def _join_show(self, lights: list[Light]) -> None:
        """Lights switched on that the look doesn't have: it picks them up, each fading up from dark. With the look
        running it starts again with them, the others gliding on from what they show; with every light off (nothing
        running) it starts on them."""
        ids = set(self.run_lights) if self.run is not None else set()
        ids |= {l.id for l in lights}
        self.set_mode(self.mode, by=None, ids=sorted(ids))
        dark = Output(False, 1, rgb=(0, 0, 0))
        for l in lights:
            l.state.on = True
            if l.id in self.run_lights:
                self.run_from[l.id] = dark
                self.run_from_frames.pop(l.id, None)

    def set_master(self, value: float, by: str | None = "you", shown: float | None = None) -> None:
        """by "you": his choice (held, learned); "test": a tool's change (acts like his, never held or learned);
        "house": the house's own. shown: the level the phone shows at this master, when already worked out. Above 100:
        the master at 100 and the rest a lift above the look's own level (full_master; only while the bar is the
        room's real level, Desk.gain). Light, not the fader: the phone's fader goes through dimmer.light first."""
        v = round(max(0.0, min(100 * LIFT_MAX, float(value))), 2)
        self.master = min(100, v)
        self.lift = v / 100 if v > 100 else 1.0
        if self.master > 0:
            self._lit_master = self.master
        if by in ("you", "test"):
            if self.master == 0:
                self.house.switched_off()
            else:
                self.house.switched_on()                # back on (waking up comes only with All on)
                if by == "you":                     # learned as the number he saw (the room's real level)
                    self.house.chose("brightness", self.shown_level() if shown is None else shown, self.mode,
                                     look=self._own_level_look())
        self._changed(self.lights.values())

    # --- the room's real brightness --------------------------------------------------------------
    # With Follows the sun the master sits at 100 and each light's level comes from the sun's curve, so the master
    # says nothing about how bright the room is (Peter, 25 Oct 2026: "The app said 100%... I don't know what the
    # lights are actually set to"). Nor does it with any other look whose levels are fixed per light: Firelight (the
    # sconces brighter than the ceilings, all of it low), Candle at its low glow, Living's whites and colours on the
    # day's curve, Theatre's scenes. With every one of them (in Living, Theatre, or Music running a white with the
    # music on top: scenes.level_look) the phone shows the lights' real level instead, a drag moves the master so the
    # room's level lands where his finger is, and past the look's own level a lift takes every light up together
    # (Peter, 8 Nov 2026: "should never be restricted"). Music with colours keeps the master's bar: the music sets
    # its levels from moment to moment. His brightness habits are kept in the same numbers: what he saw and set
    # (shown_level), put back as the master that gives that level then (master_for_level).

    def _lifting(self) -> bool:
        """Does the lift count now? Only at the master's 100, while the bar is the room's real level: with Music's
        colours the bar is the master, and its 100 is the most it shows."""
        return self.master >= 100 and self.lift > 1.0 and self._own_level_look() is not None

    def light_tops(self) -> dict[str, float]:
        """Each light's real top, as a share of the look's level: its trim x the master's gain (gain). Set on the
        running shows' engines once a frame (begin_frame) and when a show starts (Engine.out_scale)."""
        gain = self.gain()
        return {light.id: light.trim * gain for light in self.lights.values()}

    def gain(self) -> float:
        """What the look's levels are multiplied by before each light stops at 100%: the master (0-1), and above the
        look's own level his lift."""
        return self.master / 100 * (self.lift if self._lifting() else 1.0)

    @property
    def full_master(self) -> float:
        """The master on one scale with the lift: 0-100 as ever, above 100 the lift (250: every light in the look at
        2.5 times its level, each stopping at 100%). What the house glides and master_for_level gives."""
        return self.master * (self.lift if self._lifting() else 1.0)

    def _level_look(self, mode: str | None) -> str | None:
        """How the bar shows the brightness in this mode (scenes.level_look): "sun", "fire", "level" (the lights' real
        level) or None (the master). The running mode: what the engine is actually rendering (Music over a white:
        Engine._over_look); another mode (the house about to switch to it): what it would render."""
        if mode not in MODES:
            return None
        if self.run is not None and mode == self.mode:
            eng = self.run.engine
            if mode == "music" and not eng.whites:
                return None
            return (fire_look(eng.white_look) if eng.whites else None) or "level"
        return level_look(mode, self.mode_settings[mode]["palette"])

    def _own_level_look(self) -> str | None:
        """How the bar shows the brightness right now (None: nothing running, or the master is the level)."""
        return self._level_look(self.mode) if self.run is not None else None

    def _room_bases(self, mode: str | None = None) -> dict[str, float]:
        """Each light in All: its level before the master (0 when off), in this mode (the one running if None): the
        look's level for it (_look_levels) times its trim, or one set by hand outside the look, its own brightness.
        Above 100 where his trim lifts a light past its place (it stops at 100% after the master: _at_master)."""
        levels, in_look = self._look_levels(mode)
        return {i: v * self.lights[i].trim if i in in_look else v for i, v in levels.items()}

    def _look_levels(self, mode: str | None = None, also=()) -> "tuple[dict[str, float], set[str]]":   # (quoted: Desk.set)
        """Each light in All: its level before the master and his trim (0 when off), in this mode (the one running if
        None), and which of them the look sets. A light in the mode: the look's own level now, before the flicker and
        the music, the engine's own (Engine.home_base), and a light in a following
        room (the hallway) where it settles (Engine.followed: its share of that, never below the floor); one set by
        hand: its own brightness. For a mode that isn't running (the house about to switch to it): every light that's
        on, or all of them when the room is off (All on lights them). also: lights counted as on (about to be)."""
        mode = mode or self.mode
        running = self.run is not None and mode == self.mode
        hour = self.run.engine.hour_fn() if self.run is not None else self._hour()
        look = self.mode_settings[mode]["palette"]
        ids = self._all_ids()
        lit = [i for i in ids if (self.lights[i].state.on or i in also) and (i in self.run_lights or not running)]
        if not running and not lit:
            lit = ids
        if running:                            # the engine's own answer (Engine.home_base, Engine.followed)
            engine = self.run.engine

            def level(i):
                return engine.followed(i, engine.home_base(i)[0])
        else:                                  # what an engine for this mode would be given
            every = self._mounts()
            rs = self._room_settings(lit)
            night = day_curve(hour, self.day)[2] if mode == "living" else None
            t = home_targets(mode, {i: every[i] for i in lit}, hour, self.day, look, self.theatre_scene,
                             self._bias_light(), self.theatre_levels)

            def level(i):                      # (the one hall rule, with this mode's rooms)
                lv = (t[i].exact if t[i].exact is not None else float(t[i].brightness)) if t[i].on else 0.0
                return Hall.follow(i, lv, rs["echo"], rs["night_path"], night)
        lit_set = set(lit)
        out, in_look = {}, set()
        for i in ids:
            if running and i not in self.run_lights:
                out[i] = float(self.lights[i].state.brightness) if self.lights[i].state.on else 0.0
            elif i in lit_set and (self.lights[i].state.on or i in also):
                out[i] = level(i)
                in_look.add(i)
            else:
                out[i] = 0.0
        return out, in_look

    @property
    def palettes_version(self) -> int:
        """Counts every change to his palettes and colours (the page refreshes its list)."""
        return self.palettes.version

    def _at_master(self, bases: dict[str, float], master: float) -> dict[str, float]:
        """Each light's level at this master (on the full_master scale: above 100, the lift), stopping at 100%, with
        the hall dimmer's cut."""
        out = {}
        for i, b in bases.items():
            lv = min(100.0, b * master / 100)
            out[i] = Hall.dimmed(lv, self.hall_dimmer) if i in self.hall_ids else lv
        return out

    @staticmethod
    def _room_average(levels: dict[str, float]) -> float:
        """The room's level: the average of the lights that are on."""
        on = [v for v in levels.values() if v > 0]
        return sum(on) / len(on) if on else 0.0

    def _room(self) -> tuple[dict[str, float], float, float] | None:
        """(each light's base, the room's level now, the room at the master's 100) while the look sets each
        light's level and something in it is lit; None otherwise: the master is the brightness (every light in the
        look switched off by hand leaves nothing to measure, so the phone goes back to the master's bar)."""
        if self._own_level_look() is None:
            return None
        bases = self._room_bases()
        top = self._room_average(self._at_master(bases, 100))
        if top <= 0:
            return None
        return bases, self._room_average(self._at_master(bases, self.full_master)), top

    @staticmethod
    def _most(bases: dict[str, float]) -> int:
        """The full_master at which every lit light has reached 100% (no higher than the lift allows): past it the room
        can't get brighter."""
        lit = [b for b in bases.values() if b > 0]
        if not lit:
            return 100
        return max(100, min(round(100 * LIFT_MAX), math.ceil(100 * 100 / min(lit))))

    def _master_for(self, bases: dict[str, float], level: float) -> float:
        """The full_master that puts the room at this level: up to the look's own level a master, above it a lift (the
        room's level rises with it, so halving finds it; the most is every light at 100%). Not whole numbers: at the
        bottom of the dimmer curve a whole step of the master is several steps of the fader (dimmer.py)."""
        if level <= 0:
            return 0

        def room(m):
            return self._room_average(self._at_master(bases, m))
        lo, hi = 0.0, float(self._most(bases))
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if room(mid) < level else (lo, mid)
        return round(hi, 2)

    def _level_by(self, look: str, on: str, own: str, full: float) -> tuple[str, str]:
        """Who set the room's level, for the bar: ("you", ...) while his brightness holds (until a hand-back), or with
        the house off and the master his; else the look itself (look: "sun", "fire", "day", "scene") at the master's
        100; below it "house": the level he had, kept across the house's own switch (KEPT_LABEL), or a master the house kept or
        one of his habits put back. on: what the level sits on ("the sun's curve"); own: what sets it ("the sun")."""
        if "brightness" in self.house.held or (not self.house.on and full != 100):
            return "you", f"Set by you, on {on}"
        if full == 100:
            return look, f"Set by {own}"
        if self.house.kept_level():
            return "house", KEPT_LABEL.get(self.mode, "Your level, kept")
        return "house", f"Set by the house, on {on}"

    def room_level(self, room=None, exact: bool = False) -> dict | None:
        """What the lights are actually at, as light, while the look sets the lights' levels (None otherwise: the
        master is the brightness). level: the room now; top: the room at the master's 100, the look's own level (marked
        on the bar, never a stop: a drag goes on above it, every light rising together); most: the room with every
        light at 100% (below 100 only by the hall dimmer's cut); by and label: who set it (_level_by). Whole percent
        unless exact. room: _room(), when already worked out. The phone gets it on its fader (_describe_room_level)."""
        room = self._room() if room is None else room
        if room is None:
            return None
        bases, level, top = room
        full = self.full_master
        kind = self._own_level_look()
        if kind == "sun":
            source = "the scene" if self.mode == "theatre" else "the sun"     # (Music runs Living's look: the sun)
            who = ("sun", f"{source}'s curve", source)
        else:
            who = (("fire", "the firelight", "the fire") if kind == "fire" else
                   ("scene", "the scene", "the scene") if self.mode == "theatre" else
                   ("day", "the day's curve", "the day"))   # (Living's whites and colours, Music over a white)
        by, label = self._level_by(*who, full)

        def lv(v):
            return v if exact else (max(1, round(v)) if v > 0 else 0)
        return {
            "level": lv(level) if exact else round(level),
            "top": lv(top) if exact else round(top),
            "most": lv(self._room_average(self._at_master(bases, self._most(bases)))),
            "by": by,
            "label": label,
            "lights": [{"id": i, "name": self.lights[i].name, "level": lv(v)}
                       for i, v in self._at_master(bases, full).items()],
        }

    def _describe_room_level(self, room) -> dict | None:
        """room_level for the phone: every level on its fader (dimmer.py)."""
        r = self.room_level(room, exact=True) if room is not None else None
        if r is None:
            return None
        return {**r, "level": dimmer.shown(r["level"]), "top": dimmer.shown(r["top"]),
                "most": dimmer.shown(r["most"]),
                "lights": [{**x, "level": dimmer.shown(x["level"])} for x in r["lights"]]}

    def set_room_level(self, value, by: str | None = "you") -> None:
        """The brightness bar while the look sets each light's level (every look but Music's colours): he moves the
        room's real level, and the master moves so the room's average lands there. Every light keeps its place on the
        curve (the ceilings stay brighter than the bar on the floor) and keeps following the sun or the fire. Above the
        look's own level the master stays at 100 and a lift takes every light up together, each stopping at 100% (so
        the look's shape holds until a light is full), to every light at 100%. Grabbing it at the level shown changes
        nothing. Any other look: this is the master. (Up to 20 a second while dragging: the lights' bases are worked
        out once.)"""
        v = _finite(value, 0, 100)
        if v is None:
            return
        room = self._room()
        if room is None:
            self.set_master(v, by)
            return
        bases, now, _ = room
        master = self.full_master if dimmer.shown(now) == dimmer.shown(v) else self._master_for(bases, v)
        self.set_master(master, by, shown=round(self._room_average(self._at_master(bases, master)), 1))

    def shown_level(self) -> float:
        """The brightness as the phone shows it, as light (dimmer.shown gives the fader): the lights' real level while
        a look sets it (above the look's own level with his lift), else the master."""
        room = self._room()
        return self.master if room is None else round(room[1], 1)

    def master_for_level(self, level, mode: str | None = None) -> float:
        """The master that puts the room at this level (as the phone shows it) in this mode now, on the full_master
        scale. A look that sets each light's level (scenes.level_look): the one whose lights' average is nearest
        (above the look's own level, a lift). Any other look: the level is the master."""
        mode = mode or self.mode
        v = _finite(level, 0, 100)
        if v is None:
            return self.full_master
        if self._level_look(mode) is None or v <= 0:
            return v
        bases = self._room_bases(mode)
        if self._room_average(bases) <= 0:
            return v                            # nothing lit to measure against
        return self._master_for(bases, v)

    # --- looks -------------------------------------------------------------------------------

    def save_look(self, name: str, fade: float, ids: list[str]) -> str:
        """Save the lights as a look. Returns its id."""
        name = (name or "").strip()[:40] or "Untitled look"
        lights = {i: asdict(self.lights[i].state) for i in ids if i in self.lights}
        look = Look(self.store.new_id(name), name, max(0.0, min(120.0, float(fade))), lights)
        self.store.looks.append(look)
        self.store.save()
        self.active_look = look.id
        self._changed([])
        return look.id

    def recall_look(self, look_id: str, fade: float | None = None) -> None:
        look = self.store.get(look_id)
        if look is None:
            return
        duration = look.fade if fade is None else max(0.0, min(120.0, float(fade)))
        targets = []
        now = time.monotonic()
        for lid, saved in look.lights.items():
            light = self.lights.get(lid)
            if light is None:
                continue
            frm = self.boss.room(light)   # wherever it is right now, even mid-fade or mid-effect
            self._leave_effect([light], fade=None)
            light.state = light_state(saved)
            light.fade = Fade(now, duration, frm) if duration > 0 else None
            self._fade_from_frame(light)
            targets.append(light)
        self.active_look = look.id
        if not self.run_lights:
            self.mode = None
        self.house.switched_on()
        self.house.chose("mode", self.mode, None)       # a look: his until the situation changes
        self._changed(targets)

    def update_look(self, look_id: str) -> None:
        look = self.store.get(look_id)
        if look is None:
            return
        lights = {i: asdict(self.lights[i].state) for i in look.lights if i in self.lights}
        look.lights = lights
        self.store.save()
        self.active_look = look.id
        self._changed([])

    def edit_look(self, look_id: str, name: str | None = None, fade: float | None = None) -> None:
        look = self.store.get(look_id)
        if look is None:
            return
        if name is not None and name.strip():
            look.name = name.strip()[:40]
        if fade is not None:
            look.fade = max(0.0, min(120.0, float(fade)))
        self.store.save()
        self._changed([])

    def delete_look(self, look_id: str) -> None:
        self.store.looks = [l for l in self.store.looks if l.id != look_id]
        self.store.save()
        if self.active_look == look_id:
            self.active_look = None
        self._changed([])

    def move_look(self, look_id: str, delta: int) -> None:
        looks = self.store.looks
        i = next((n for n, l in enumerate(looks) if l.id == look_id), None)
        if i is None:
            return
        j = max(0, min(len(looks) - 1, i + int(delta)))
        looks.insert(j, looks.pop(i))
        self.store.save()
        self._changed([])

    # --- the show: Living, Theatre and Music -------------------------------------------------

    def _positions(self, ids: list[str]) -> dict[str, int]:
        chosen, pos, n = set(ids), {}, 0
        for group in self.order:
            members = [i for i in group if i in chosen]
            if members:
                for i in members:
                    pos[i] = n
                n += 1
        for i in ids:                      # anything not in the room order goes on the end
            if i not in pos:
                pos[i] = n
                n += 1
        return pos

    def _config(self, mode: str) -> dict:
        """The engine's settings for a mode, from the phone's choices."""
        s = self.mode_settings[mode]
        pal = self.palettes.get(s["palette"])
        whites = is_white(s["palette"])
        cfg = {"mode": mode, "scene": self.theatre_scene, "whites": whites, "white_look": s["palette"] if whites else None,
               "colours": self.palettes.rgbs(s["palette"]) or list(NIGHT_SAFE),
               "palette_name": pal["name"] if pal else look_name(s["palette"], mode) or WHITES_NAME.get(mode, ""),
               "excitement": s["excitement"], "background": s["background"],
               "day": self.day, "levels": self.theatre_levels}
        if mode == "music":
            cfg.update(vibe=s["vibe"], lean=s["lean"], freedom=s["freedom"], flow=s["flow"], trying=self.vibe_trying)
        o = self.role_settings
        cfg.update(nudges=o["nudges"], pins=o["pins"], leans=o["leans"], fluidity=o["fluidity"])
        return cfg

    def tune_role_settings(self, nudge: dict | None = None, pin: dict | None = None, lean: dict | None = None,
                           fluidity="") -> None:
        """Nudge a light towards a part ({"light", "part", "amount" -1..1}), pin or unpin one ({"light",
        "part" or None}), change what a kind of light leans towards ({"kind", "part", "amount" 0..1}), or set
        how freely roles move (0..1, or None to let the vibe decide). Applies at once."""
        o = self.role_settings
        if nudge and nudge.get("light") in self.lights:
            amount = _finite(nudge.get("amount", 0), -1.0, 1.0)
            if amount is not None:
                o["nudges"].setdefault(nudge["light"], {})[nudge.get("part")] = amount
        if pin and pin.get("light") in self.lights:
            if pin.get("part"):
                o["pins"][pin["light"]] = pin["part"]
            else:
                o["pins"].pop(pin["light"], None)
        if lean and lean.get("kind"):
            amount = _finite(lean.get("amount", 0), 0.0, 1.0)
            if amount is not None:
                o["leans"].setdefault(lean["kind"], {})[lean.get("part")] = amount
        if fluidity != "":
            o["fluidity"] = None if fluidity is None else _finite(fluidity, 0.0, 1.0)
        if self.run is not None:
            self.run.engine.configure(nudges=o["nudges"], pins=o["pins"], leans=o["leans"], fluidity=o["fluidity"])
        self._changed([])

    # --- rooms ---------------------------------------------------------------------------------

    def _room_of(self, light_id: str) -> dict:
        name = self.lights[light_id].room
        return next((r for r in self.rooms if r["name"] == name), {"name": name, "in_all": True, "on_plan": True})

    def _all_ids(self) -> list[str]:
        """All: every light in a room that's part of the whole (the bedroom and office stay on their own)."""
        return [i for i in self.lights if self._room_of(i).get("in_all", True)]

    def _plan_ids(self) -> list[str]:
        return [i for i in self.lights if self._room_of(i).get("on_plan", True)]

    def _layout(self, ids: list[str]) -> dict:
        """Where each light is, as fractions of the room plan. Lights in rooms off the plan (the hallway) sit
        just beyond its edge, so the show treats them as far-off: they carry the whole mix, softly."""
        layout = self.room.layout([i for i in ids if i in self.room.data["lights"]])
        for i in ids:
            layout.setdefault(i, (0.5, 1.2))
        return layout

    def _room_settings(self, ids: list[str]) -> dict:
        echo = {i: float(self._room_of(i).get("level", 0.6)) for i in ids if self._room_of(i).get("follows")}
        path = [i for i in ids if self._room_of(i).get("night_path")]
        fine = [i for i in ids if self.lights[i].profile.fine]      # the bar (its roles in the show)
        deep = [i for i in ids if self.lights[i].profile.deep]      # fade smoothly to black
        slow = [i for i in ids if self.lights[i].profile.slow]      # the lamps: two palettes a second
        cut = {fid: zs.only(ids) for fid, zs in self.fixture_zones.items()        # (just its bulbs in the show)
               if any(b in ids for b in zs.names)}
        fixtures = {fid: zs for fid, zs in cut.items() if len(zs.names) > 1}    # (one bulb left plays as a bulb)
        zones = {i: self.lights[i].profile.zones for i in ids if self.lights[i].profile.zones}   # (the vine's runs)
        white = {i: self.lights[i].profile.white for i in ids}     # the whites each makes (the white gate, the fire)
        models = {i: m for i in ids if (m := getattr(self.lights[i].driver, "translator", None)) is not None}
        return {"echo": echo, "night_path": path, "fine": fine, "deep": deep, "slow": slow, "fixtures": fixtures,
                "zones": zones, "white_range": white, "light_models": models}   # (models: the light each colour gives)

    def set_trials(self, names) -> None:
        """Look calls on trial (director.TRIALS) for the virtual room's demo reel: on this show and every new one.
        Never sent by the app, so the real desk always plays the shipped looks."""
        self.trials = set(names or [])
        if self.run is not None and hasattr(self.run.engine, "director"):
            self.run.engine.director.set_trials(self.trials)

    def set_mode(self, mode: str, scene: str | None = None, by: str | None = "you", ids: list[str] | None = None,
                 whole: bool = False, bars: float | None = None) -> None:
        """Start Living, Theatre (in a scene) or Music. Peter, 18 Oct: nothing changes that he didn't change, so a
        light he switched off stays off (All on is the way back). by "you" (held and learned): on the lights that
        are on or in the show, bringing back any he set to a colour of his own. by "house": on the lights in the
        show; whole (All on, letting the house decide again) also takes back the ones he set to his own colour.
        by None: a restart, on the lights that were in the show (ids). bars: the house changing the mode by itself
        (what's on changed): the room glides from what it shows over this many bars of the music, eased, with the
        show it leaves still playing underneath (otherwise the quick glide in, EFFECT_FADE_IN)."""
        if mode not in MODES:
            return
        if mode != self.mode:
            log.info("Mode: %s (was %s), by %s%s", mode, self.mode, by or "a restart",
                     f", gliding over {bars:g} bars" if bars else "")
        if scene in THEATRE:
            self.theatre_scene = scene
        if by == "you" and self.sun_test is not None:
            self.sun_test = (None, None)            # his choice during a test run: it stays when the run is over
        if by == "you":
            self.house.chose("mode", mode, self.house.hearing.situation)
            if scene in THEATRE:
                self.house.chose("scene", scene, "theatre")
        if ids is None:
            if by == "house" and not whole:
                ids = self.run_lights
            else:
                ids = [i for i in self._all_ids() if i in self.run_lights or self.lights[i].state.on]
        ids = [i for i in self._all_ids() if i in ids]
        if not ids:
            if by == "you":
                self.mode = mode                    # his choice, for when he switches the lights on
                self._changed([])
            return
        # The lights switched off are in it too, dark: switched back on, each fades up into the look as it is then
        # (Peter, 29 Oct: "Whenever a light is turned on, it should automatically be set the same as whatever the
        # rest of the lights are doing").
        ids = [i for i in self._all_ids() if i in ids or not self.lights[i].state.on]
        if by == "you" or whole:                        # the look again, whole: its own level on every light
            for i in ids:
                self.lights[i].trim = 1.0
        now = time.monotonic()
        old = self.run if bars else None
        k = 1.0 if old is None else max(0.0, min(1.0, self.run_glide(now)))

        # Glide in from wherever they are. A glide of the house's still under way: the new one starts from where that
        # one started, as it is now, with the show it was going to playing on (so nothing jumps).
        midway = {i for i in ids if old is not None and k < 1 and i in self.run_lights and i in self.run_from}
        frm = {i: self.boss.from_output(self.lights[i], now) if i in midway else self.boss.room(self.lights[i], now)
               for i in ids}
        frames = {}
        for i in ids:
            light = self.lights[i]
            if i in midway and light.profile.frame:
                frames[i] = self.boss.from_frame(light, now)
            elif light.frame is not None:
                frames[i] = light.frame
        self.run_from, self.run_from_frames = frm, frames
        old_lights = set(self.run_lights)
        for i in ids:
            self.lights[i].fade = None
        # The room's colours as the last show left them (how far Living's had drifted, how rich): Living drifts on from
        # there, and Music anchors its level to the light they gave (Engine.keep_room; audit, 5 Dec: from the palette's
        # start instead, Music sat up to 4.5% over Living's light, or a quarter under). With no show running, where a
        # new Living starts. Kept across a restart or deploy (state "room"): reloaded mid-song from the palette's start,
        # Music's level jumped by where the drift had been (audit, 5 Dec).
        if self.run is not None:
            left = self.run.engine.room_now()
        elif self._room_left is not None:
            left = self._room_left
        else:
            left = {"phase": 0.0, "richness": Engine.richness(0.3, self.mode_settings["living"]["excitement"])}
        engine = Engine(self._positions(ids), self._layout(ids), self._mounts(), self._bias_light(), self._hour,
                        now, pool=self.palettes, vibes=self.vibes, hearing=self.house.hearing,
                        votes=self.votes, flash=self.boss.limit)
        engine.configure(**self._config(mode), **self._room_settings(ids), now=now)
        engine.keep_room(left)
        engine.flow.night_deep = self.mode_settings["music"]["night_deep"]
        engine.director.set_trials(self.trials)
        engine.set_layout(self._layout(ids), path=self.order, centre=self.room.centre())
        self.run = Show(engine, now)
        self._plain_glide(now, EFFECT_FADE_IN)
        if old is not None:                             # the house's own change: over bars, the old show playing on
            self.run_bars, self._glide_done, self._glide_at = float(bars), 0.0, now
            self.run_prev, self.run_prev_lights, self.run_prev_t = old, old_lights, k
        self.run_lights = set(ids)
        self.mode = mode
        self.active_look = None
        # Every light's top from the new show's first frame, even one drawn before the next (begin_frame): worked out
        # once it is the running show in its mode, since the master's lift counts only in some modes (gain).
        engine.out_scale = self.light_tops()
        listener.start()
        self._changed([self.lights[i] for i in ids])

    def tune_mode(self, mode: str, palette: str | None = None, excitement: float | None = None,
                  background: float | None = None, vibe: str | None = None, lean: str | None = "",
                  freedom: float | None = None, flow: bool | None = None, scene: str | None = None,
                  by: str | None = "you", night_deep: bool | None = None) -> None:
        """Change a mode's settings. If that mode is running they apply at once, without a restart."""
        if mode not in MODES:
            return
        s = self.mode_settings[mode]
        mine = self.house.chose if by == "you" else (lambda *a: None)   # Peter's choices are held and learned
        was_palette, was_vibe = self.palette, s.get("vibe")
        if palette is not None and self.choose_palette(palette):
            if palette != was_palette:
                log.info("Palette: %s (was %s), by %s", self.house_name("palette", palette),
                         self.house_name("palette", was_palette), by or "a restart")
            if by == "you":
                self.house.chose_palette(palette)
        if excitement is not None:
            s["excitement"] = max(0.0, min(1.0, float(excitement)))
        if background is not None:
            s["background"] = max(0.0, min(1.0, float(background)))
        if mode == "music":
            if vibe == "auto" or vibe in self.vibes:
                if vibe != was_vibe:
                    log.info("Vibe: %s (was %s), by %s", vibe, was_vibe, by or "a restart")
                s["vibe"] = vibe
                mine("vibe", vibe, "music")
            if lean != "":
                s["lean"] = lean if lean in self.vibes else None
            if freedom is not None:
                s["freedom"] = max(0.0, min(1.0, float(freedom)))
            if flow is not None:
                s["flow"] = bool(flow)
            if night_deep is not None:
                s["night_deep"] = bool(night_deep)
                if self.run is not None:
                    self.run.engine.flow.night_deep = s["night_deep"]
        if scene in THEATRE:
            self.theatre_scene = scene
            mine("scene", scene, "theatre")
        if self.mode == mode and self.run is not None:
            self._configure(mode)
        self._changed([])

    def stop_show(self) -> None:
        if self.run is None:
            return
        self._leave_effect([self.lights[i] for i in self.run_lights], fade=EFFECT_FADE_OUT)
        self.mode = None
        self.house.chose("mode", None, None)
        self._changed([])

    # --- shaping vibes, the day curve and Theatre's levels -------------------------------------

    def _retune(self, mode: str | None = None) -> None:
        """A running show picks up changed settings at once (its mode's, or whichever is running)."""
        if self.run is not None and self.mode and (mode is None or mode == self.mode):
            self._configure(self.mode)

    def try_vibe(self, vibe: str | None, settings: dict | None, start: str | None = None, by=None) -> None:
        """Show a vibe as it's being shaped, before it's saved: Music plays it in place of the chosen vibe.
        vibe: the one being shaped (None for a new one, starting from `start`); settings: its dials, bar,
        room and colours so far. settings None ends it and the chosen vibe comes back."""
        if settings is None:
            self.vibe_trying, self.trying_by = None, None
        else:
            if vibe not in self.vibes:
                vibe = None
            base = vibe if vibe is not None else (start if start in self.vibes else "groove")
            self.vibe_trying = {"id": vibe or "new", "name": self.vibes.name(vibe) if vibe else "a new vibe",
                                "from": self.vibes.style(base), **clean_vibe(settings, self.vibes.get(base))}
            self.trying_by = by
        self._retune("music")
        self._changed([])

    def save_vibe(self, vibe: str | None, settings: dict, name: str | None = None, start: str | None = None) -> str | None:
        """Save a vibe's settings: a built-in or one of Peter's (vibe), or a new one of his (vibe None, named,
        starting from `start`). Ends any shaping. Returns the vibe's id."""
        vid = self.vibes.save(vibe, settings or {}, name, start)
        self.vibe_trying, self.trying_by = None, None
        self._retune("music")
        self._changed([])
        return vid

    def reset_vibe(self, vibe: str) -> None:
        """A built-in back to how it started."""
        self.vibes.reset(vibe)
        if self.vibe_trying and self.vibe_trying["id"] == vibe:
            self.vibe_trying = None
        self._retune("music")
        self._changed([])

    def delete_vibe(self, vibe: str) -> None:
        """Delete one of Peter's vibes. If it was playing, Auto takes over; if Auto leaned on it, it leans on
        the built-in it came from."""
        if vibe not in self.vibes.mine:
            return
        style = self.vibes.style(vibe)
        self.vibes.delete(vibe)
        music = self.mode_settings["music"]
        if music["vibe"] == vibe:
            music["vibe"] = "auto"
        if music["lean"] == vibe:
            music["lean"] = style
        if self.vibe_trying and self.vibe_trying["id"] == vibe:
            self.vibe_trying = None
        self._retune("music")
        self._changed([])

    def set_day(self, **values) -> None:
        """Living through the day: day, evening, night (levels 0-1), warmth (0 neutral .. 1 candle-warm) and
        overhead (the ceilings drop back at night). Applies at once."""
        self.day = clean_day({**self.day, **{k: v for k, v in values.items() if v is not None}})
        self._retune("living")
        self._changed([])

    def set_theatre_levels(self, **values) -> None:
        """Theatre's levels: bias (the bias light in Movie), casual (Casual's lamps), bright (Bright's room),
        music (how far a musical scene moves the room). 0-1, applies at once."""
        self.theatre_levels = clean_theatre({**self.theatre_levels, **{k: v for k, v in values.items() if v is not None}})
        self._retune("theatre")
        self._changed([])

    def page_closed(self, page) -> None:
        """A phone page closed: if it was shaping a vibe, the chosen vibe comes back."""
        if page is not None and self.trying_by is page:
            self.try_vibe(None, None)

    def _describe_vibes(self) -> dict:
        t = self.vibe_trying
        return {"list": self.vibes.describe(),
                "builtIn": BUILT_IN_VIBES,
                "barPatterns": [[k, n, BAR_ABOUT.get(k, "")] for k, n in BAR_PATTERNS.items()],
                "roomPatterns": [[k, n, engine_mod.ROOM_DESCRIPTIONS.get(k, "")] for k, n in ROOM_PATTERNS.items()],
                "trying": None if t is None else {"vibe": None if t["id"] == "new" else t["id"], "from": t["from"],
                                                  "dials": dict(t["dials"]), "bar": list(t["bar"]),
                                                  "room": list(t["room"]), "colours": t["colours"]}}

    def _describe_day(self) -> dict:
        kelvin, level, night = living_white(self._hour(), self.day, self.palette if is_white(self.palette) else None)
        return {**self.day, **_faders(self.day, DAY_LEVELS),
                "now": {"kelvin": round(kelvin), "level": dimmer.shown(level), "night": round(night, 2)},
                "defaults": {**DAY_DEFAULTS, **_faders(DAY_DEFAULTS, DAY_LEVELS)}}

    def _describe_theatre(self) -> dict:
        scenes = {}
        for sc in THEATRE:
            plan = theatre_plan(sc, self.theatre_levels)
            scenes[sc] = {m: None if v is None else dimmer.shown(v[1]) for m, v in plan.items()}
        return {**self.theatre_levels, **_faders(self.theatre_levels, THEATRE_FADERS), "scenes": scenes,
                "defaults": {**THEATRE_DEFAULTS, **_faders(THEATRE_DEFAULTS, THEATRE_FADERS)}}

    # --- the house -----------------------------------------------------------------------------

    def mode_whole(self) -> bool:
        """Is the mode running on every light that's on (none set to a colour of his own)?"""
        return self.run is not None and all(i in self.run_lights for i in self._all_ids() if self.lights[i].state.on)

    def house_name(self, what: str, value) -> str:
        """A choice's name as the phone shows it."""
        if what == "mode":
            return MODE_NAMES.get(value, str(value))
        if what == "palette":
            if is_white(value):
                return look_name(value, self.mode or "living")
            pal = self.palettes.get(value) if value else None
            return pal["name"] if pal else str(value)
        if what == "vibe":
            return "Auto" if value == "auto" else self.vibes.name(value)
        if what == "scene":
            return THEATRE_NAMES.get(value, str(value))
        return f"{dimmer.shown(value)}%"

    def set_place(self, place) -> None:
        """Where the house is (from the phone), for "Follows the sun". None goes back to the time-zone guess."""
        sun.set_place(place)
        self._retune()
        self._changed([])

    def set_firelight_burn(self, on) -> None:
        """Firelight's switch: off (the default) a steady fire, as it is in the middle of the night, until he changes
        the look; on, it burns down with the evening as Follows the sun's fire does. With Firelight showing (Living,
        Theatre, or Music over it) every light, the bar's hearth and the lamps glide to the new fire: the glide's
        starting picture is taken before the burn changes (taken after, it would already be the new fire and the
        room would jump), and Music, which only glides a change of look itself, glides this one too. The engine reads
        the burn afresh every frame (fire.look_state), so nothing else needs telling."""
        on = on is True
        if on == fire.burn_down():
            return
        eng = self.run.engine if self.run is not None else None
        if eng is not None and eng.whites and eng.white_look == "white-fire":
            self._glide_look()
        fire.set_burn_down(on)
        self._changed([])

    def set_hall_dimmer(self, on=None, full=None, low=None) -> None:
        """The hall bulbs' cut below the room: on/off, and the cut (percent) at full and at low brightness."""
        change = {k: v for k, v in (("on", on), ("full", full), ("low", low)) if v is not None}
        self.hall_dimmer = Hall.clean(change, self.hall_dimmer)
        self._changed([self.lights[i] for i in self.hall_ids if i in self.lights])

    def house_auto(self, on: bool) -> None:
        """Turn the house on (it decides) or off (Peter's manual desk, as before)."""
        self.house.set_on(on, self)
        if on:
            listener.start()
        elif self.run is None:
            listener.stop()
        self._changed([])

    def all_on(self) -> None:
        """All on (the phone's power button). With the house on, the room is the house's again and it decides, waking
        up to a morning look if it's the first switch-on of the morning. With the house off, as before: the mode
        again on every light (choosing it, so held), or every light on if no mode was running."""
        if self.master == 0:
            self.master = self._lit_master              # switched off with the brightness: back to where it was
            if self.run is not None:                    # the show kept running in the dark: it glides up, not snaps on
                self.run_from = {i: Output(False, 1, rgb=(0, 0, 0)) for i in self.run_lights}
                self.run_from_frames = {}
                self._plain_glide(time.monotonic(), EFFECT_FADE_IN)
        if self.house.on or self.mode:
            # Every light on again. All off switched each one off, and a mode coming back didn't switch them on: the
            # lamps stayed dark, and the phone still showed every light off (its button stuck on All on).
            now = time.monotonic()
            for i in self._all_ids():                  # (not the rooms kept out of All: the bedroom, the office)
                l = self.lights[i]
                if not l.state.on and self.run is not None and i in self.run_lights:
                    self._fade_switch(l, True, now)    # dark in the look: fades up into it
                l.state.on = True
        if self.house.on:
            self.house.all_on(self)
            if self.run is None or not self.mode_whole():
                self.set_mode(self.mode or "living", by="house", whole=True)   # (the house hasn't heard what's on yet)
        elif self.mode:
            self.set_mode(self.mode)
        else:
            self.set(self._all_ids(), on=True)
        self._changed(self.lights.values())

    def palette_exists(self, pid) -> bool:
        return isinstance(pid, str) and (is_white(pid) or self.palettes.get(pid) is not None)

    def house_release(self, what: str | None = None) -> None:
        """Let the house decide again: everything, or one of mode, palette, vibe, scene, brightness."""
        self.house.release(self, what)
        self._changed([])

    def habit_forget(self, habit_id: str) -> None:
        self.house.forget(habit_id)
        self._changed([])

    def set_room(self, data: dict) -> None:
        """Save the room plan; a running show picks up the new positions, mounts and bias light at once."""
        self.room.set(data)
        if self.run is not None:
            self.run.engine.set_layout(self._layout(sorted(self.run_lights)), self._mounts(), self._bias_light(),
                                       path=self.order, centre=self.room.centre())
        self._changed([])

    def vote_pattern(self, kind: str, key: str, vote: int) -> None:
        """More (+1) or Less (-1) of a pattern. Liked patterns come round more often; voted-down ones are
        left out. Saved in votes.json."""
        if kind not in ("bar", "room") or not key:
            return
        name = f"{kind}:{key}"
        votes = self.votes                 # (the engine's director holds this same dict)
        votes[name] = max(-1, min(2, votes.get(name, 0) + (1 if vote > 0 else -1)))
        save_json(self.votes_path, votes)
        self._changed([])

    def save_palette(self, name: str, colours: list[str], pid: str | None = None) -> str:
        pid = self.palettes.add(name, colours, pid)
        if pid and pid == self.palette_for(self.mode or "living"):
            self._retune()                      # the palette on show was changed: the room shows the new colours
        self._changed([])
        return pid

    def save_colour(self, name: str, rgb, old: str | None = None) -> str:
        """Make a colour of his own (or change one: old is its name before), for his palettes. Returns its name."""
        saved = self.palettes.save_colour(name, rgb, old)
        if saved:
            if old and self.mode and self.run is not None:
                self._retune()                  # a palette in use that holds it shows the change at once
            self._changed([])
        return saved

    def delete_colour(self, name: str) -> list[str]:
        """Delete one of his colours. If a palette of his uses it, nothing changes: returns those palettes' names."""
        used = self.palettes.delete_colour(name)
        if not used:
            self._changed([])
        return used

    def delete_palette(self, pid: str) -> None:
        self.palettes.delete(pid)
        self.palette_use.forget(pid)
        if self.colour_palette == pid:
            self.colour_palette = MODE_DEFAULTS["music"]["palette"]
        if self.palette == pid:
            self.palette = self.colour_palette
        self._sync_palette()
        self._retune()                          # (the palette on show may have been the one deleted)
        self._changed([])

    # --- the one palette -------------------------------------------------------------------------

    def palette_for(self, mode: str) -> str:
        """The palette a mode shows: the current one, in every mode (Music runs a white look with the music on top)."""
        return self.palette

    def _sync_palette(self) -> None:
        for m in MODES:
            self.mode_settings[m]["palette"] = self.palette_for(m)

    def choose_palette(self, pid: str) -> bool:
        """Pick the palette for every mode (a white is one too: WHITE_LOOKS). Applies at once to whatever is running.
        False if it doesn't exist."""
        if not (is_white(pid) or self.palettes.get(pid)):
            return False
        self.palette = pid
        if not is_white(pid):
            self.colour_palette = pid
        self._sync_palette()
        if self.run is not None and self.mode in MODES:
            self._configure(self.mode)
        return True

    def _load_palette(self, s: dict) -> None:
        """The palette from saved state. Older saves kept one per mode: the running mode's becomes the palette."""
        saved = s.get("mode_settings") if isinstance(s.get("mode_settings"), dict) else {}
        if "palette" in s:
            pid, colour = s.get("palette"), s.get("colour_palette")
        else:
            mode = s.get("mode") if s.get("mode") in MODES else "music"
            pid = saved[mode].get("palette") if isinstance(saved.get(mode), dict) else None
            colour = saved["music"].get("palette") if isinstance(saved.get("music"), dict) else None
        pid, colour = (v if isinstance(v, str) else None for v in (pid, colour))
        default = MODE_DEFAULTS["music"]["palette"]
        self.colour_palette = colour if colour and not is_white(colour) and self.palettes.get(colour) else default
        self.palette = pid if is_white(pid) or (pid and self.palettes.get(pid)) else self.colour_palette
        self._sync_palette()

    def _mounts(self) -> dict[str, str]:
        lights = self.room.data["lights"]
        return {i: lights.get(i, {}).get("mount", "wall" if not self._room_of(i).get("on_plan", True) else "ceiling")
                for i in self.lights}

    def _bias_light(self) -> str | None:
        """The light at the TV on the room plan (within a metre), which is the bias light in Theatre."""
        tv = next((it for it in self.room.data["items"] if it["kind"] == "tv"), None)
        if tv is None:
            return None
        dist = {i: ((p["x"] - tv["x"]) ** 2 + (p["y"] - tv["y"]) ** 2) ** 0.5
                for i, p in self.room.data["lights"].items() if i in self.lights}
        best = min(dist, key=dist.get, default=None)
        return best if best is not None and dist[best] <= 1.0 else None

    def _hour(self) -> float:
        """The hour the lights follow: the real one, or a Follows-the-sun test run's (clock.py), as this frame read it
        (Desk.begin_frame), so every light in a frame follows the same hour."""
        return self.frame.hour if self.frame is not None else clock.hour()

    def _leave_effect(self, lights, fade: float | None) -> None:
        self._just_left = set[str]()
        if self.run is None:
            return
        now = time.monotonic()
        for l in lights:
            if l.id in self.run_lights:
                frm = self.boss.effect_output(l)
                self.run_lights.discard(l.id)
                self._just_left.add(l.id)
                if fade:
                    l.fade = Fade(now, fade, frm)
                    self._fade_from_frame(l)
        if not self.run_lights:
            self._room_left = self.run.engine.room_now() if self.run is not None else self._room_left
            self.run, self.run_from, self.run_from_frames = None, {}, {}
            self.run_bars, self.run_prev, self.run_prev_lights = None, None, set()
            if not self.house.on:
                listener.stop()                 # the house keeps listening while it's on

    def debug(self) -> dict:
        """Read-only snapshot for tuning: what each light was last sent, and the engine's inner values."""
        out = {i: (l.last_sent.on, l.last_sent.brightness) if l.last_sent else None for i, l in self.lights.items()}
        f = listener.features
        d = {"t": time.monotonic(), "lights": out,
             "features": {"bass": round(f.bass, 3), "mids": round(f.mids, 3), "highs": round(f.highs, 3),
                          "energy": round(f.energy, 3), "conf": round(f.beat_confidence, 2), "bpm": round(f.bpm),
                          "perc": round(f.perc, 2), "harm": round(f.harm, 2), "lead": round(f.lead, 2),
                          "drive": round(f.drive, 2), "key": f.key, "mood": round(f.mood, 2),
                          "peak": round(f.input_peak, 1), "song": f.song, "source": f.source}}
        if self.run is not None:
            d["engine"] = self.run.engine.debug()
        return d

    def _describe_look(self, look: Look) -> dict:
        swatches = []
        for s in look.lights.values():
            st = light_state(s)
            if not st.on:
                swatches.append("#222222")
            elif st.mode == "colour":
                swatches.append(swatch(hs_to_rgb(st.hue, st.sat)))
            else:
                swatches.append(white_swatch(st.kelvin))
        return {"id": look.id, "name": look.name, "fade": look.fade,
                "lights": list(look.lights), "swatches": swatches}

    def _live(self) -> dict:
        """What each light is actually showing right now (after effects and the master): on, level (on the fader),
        colour."""
        out = {}
        for lid, l in self.lights.items():
            o = l.last_sent
            if o is None:
                continue
            level = dimmer.shown(o.exact if o.exact is not None else o.brightness)   # (on the fader, as every level)
            out[lid] = [o.on, level, shown_swatch(o)]
            frame = None
            if l.profile.frame:
                frame = l.driver.shown_frame                   # as meant, before the bar's whites
                if frame is None:
                    frame = l.driver.last_frame
            if frame is not None and len(frame) and l.driver.online:
                # A light made of many LEDs: a dozen samples along it, scaled up so dim colours still read.
                n = len(frame)
                picks = [frame[min(n - 1, int((k + 0.5) * n / 12))] for k in range(12)]
                if l.driver.reverse:
                    picks.reverse()                    # back to left-to-right as you face the room
                peak = max(1.0, max(max(px) for px in picks))
                out[lid].append(["#%02x%02x%02x" % tuple(int(min(255, c * 255 / peak)) for c in px) for px in picks])
        return out

    def snapshot(self, include_palettes: bool = True) -> dict:
        """Everything the phone shows. The palette list rarely changes, so regular updates can leave it out
        (the page keeps the last one it had)."""
        eng = self.run.engine if self.run is not None else None
        room = self._room()                    # (the lights' real level: worked out once for the snapshot)
        levels = self._light_levels()          # (and each light's)
        snap = {
            "live": self._live(),
            "type": "state",
            "palettesVersion": self.palettes_version,
            "master": dimmer.shown(self.master),
            "roomLevel": self._describe_room_level(room),
            "lights": [self._with_health({**self._describe_light(l, levels), **l.driver.reported()})
                       for l in self.lights.values()],
            "groups": [{"id": "all", "name": "All", "lights": self._all_ids()}] + [g for g in self.groups if g["id"] != "all"],
            "fixtures": self.fixtures,
            "rooms": [{**r, "lights": [i for i in self.lights if self.lights[i].room == r["name"]]} for r in self.rooms],
            "room": {**self.room.describe(), "order": [i for g in self.order for i in g]},
            "looks": [self._describe_look(l) for l in self.store.looks],
            "activeLook": self.active_look,
            "music": None if not listener.state.active else {
                "source": listener.state.source, "intensity": round(listener.state.intensity, 2),
                "bpm": round(listener.state.bpm), "silent": listener.state.silent,
                "peak": round(listener.features.input_peak, 1), "clipping": listener.features.clipping},
            "mode": {"name": self.mode, "scene": self.theatre_scene, "scenes": THEATRE_NAMES,
                     "sceneAbout": THEATRE_ABOUT,
                     "living": describe_living(self._hour(), self.day, self.palette if is_white(self.palette) else None),
                     "theatreWhite": describe_theatre(self._hour(), self.palette if is_white(self.palette) else None),
                     "held": sorted(set(self._all_ids()) - self.run_lights) if self.mode and self.run else [],
                     "bias": self._bias_light(), "settings": self.mode_settings, "whitesName": WHITES_NAME,
                     "whites": {m: describe_whites(m) for m in ("living", "theatre", "music")},
                     "sun": sun.describe(self._hour()), "firelightBurn": fire.burn_down(),
                     "vibes": {"auto": VIBE_NAMES["auto"], **self.vibes.names()},
                     "vibeHints": {**VIBE_HINTS, **{v: f"Yours, shaped from {self.vibes.name(m['from'])}."
                                                    for v, m in self.vibes.mine.items()}},
                     "day": self._describe_day(), "theatreLevels": self._describe_theatre(),
                     "vibeNow": eng.vibe_now() if eng and eng.mode == "music" else None,
                     "musicScene": round(eng.theatre_music, 2) if eng else 0},
            "running": None if eng is None else {
                "lights": sorted(self.run_lights), "show": eng.describe(), "patterns": eng.now_playing(),
                "palette": eng.palette_name, "arrangement": eng.arrangement()},
            "role_settings": self.role_settings,
            "vibes": self._describe_vibes(),
            "house": self.house.describe(self, shown=self.master if room is None else room[1]),
            "paletteUse": self.palette_use.top(time.time(), self.palette_exists),   # most used first (usage.py)
            "hallDimmer": {**self.hall_dimmer, "lights": sorted(self.hall_ids), "max": Hall.MAX_CUT},
        }
        if include_palettes:
            snap["palettes"] = self.palettes.describe()
            snap["myColours"] = self.palettes.my_colours()
        return snap
