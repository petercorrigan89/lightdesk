"""The light registry: what each light is, worked out once from lights.json and the colour profiles that ship with the
desk (colour_profiles.json). The one place that says which kind of light it is, which driver sends to it, which colour
channels it has and what it can do. Everything else asks the light's profile (light.profile) for a capability flag,
never its kind or its driver's class.

  load(path)   the registry: every installed light's Profile, by id (planned lights left out), and the file as read
  read(path)   lights.json as everything reads it (an older file's shape brought up to date, pixel maps applied)
  build(lc)    one light's Profile from its lights.json entry

A Profile:
  kind      "strip" (a WLED pixel strip: the light bar, the vine), "bulb" (a WLED bulb) or "lamps" (Peter's lamps
            through a wisp): what the registry worked out, for the log and --dry-run; nothing branches on it
  protocol  how its frames go: "ddp" for a strip, "e131" for a WLED bulb (sACN in WLED's DMX mode 5 on three LEDs,
            the desk mixing its whites: drivers.WledE131SunBulb), "osc" for the wisp
  driver    the driver class that sends to it; cfg its lights.json entry with its parsed colour profile under
            "colour" and its channels under "channels", as the driver takes them
  colour    its colour profile (colourprofile.ColourProfile; NONE without one)
  channels  its colour channels by name, in wire order: the colour profile's "channels", else the driver's own
            (a bulb red, green, blue, warm, cool; the bar red, green, blue; an RGBW strip red, green, blue, white)
  pixels    a strip's LED count, else 1;  zones a strip's zones (zones.py), if it has them
  frame     shows a pattern along itself, one colour per LED (a strip), not one colour
  palette   shows a palette of colours that it spreads itself (the lamps)
  deep      shows full-depth colour and black (WLED); the lamps never quite go dark
  fine      shows fine detail along itself (a strip)
  findable  a WLED light the desk looks for on the network by its hardware ID when it drops off
  fallback_white  shows WLED's warm-white fallback on its own (a WLED bulb: single-colour, it can't say what it
            shows, so an unanswered startup query marks it offline)
  raw_channels  how many raw LED levels the calibration hold takes (colourtest.py): one per channel; None: none
  raw_cap   the most a raw frame's levels may add up to, in channels' worth at full (a bulb's two), or None
  white     the whites it makes, in kelvin (warmest, coldest): the engine's white gate and fire read it
  lowest    the least light it gives while lit, in percent (dimmer.FLOOR: fader 1)
  rate      frames a second the output tick sends it (outputs.py). A strip: lights.json "fps", 20-120 (40 if
            missing or not a number). WLED bulbs 40, the wisp 2 (the lamps fade between paints themselves).
  latency   seconds from sending to the light showing it (the shows send that much early to land on the beat)
  slow      sends fewer than 5 frames a second: shows give it slow moves only
  override  this one unit's own corrections over its colour profile. Corrections belong to the model (the
            profile); a unit gets an override only where the camera fit or eye check shows it differs from
            its model's other units (PR 4): empty for now
"""
from __future__ import annotations

import functools
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Iterator, Mapping

from . import dimmer, space, translate
from .colourprofile import NONE, WHITE_RANGE, ColourProfile
from .drivers import Driver, WispDriver, WledE131SunBulb, WledStrip
from .zones import Zones

log = logging.getLogger(__name__)

PROFILES = Path(__file__).with_name("colour_profiles.json")   # the measured colour profiles, shipped with the desk
FPS_RANGE = (20, 120)             # lights.json "fps" for a strip
WLED_RATE = 40
WISP_RATE = 2


@dataclass(frozen=True)
class Kind:
    """What every light of one kind is and can do (the flags are Profile's)."""
    driver: type[Driver]
    protocol: str
    latency: float
    rate: float = WLED_RATE
    profiled: bool = False        # takes a colour profile
    raw: bool = False             # takes raw LED levels (the calibration hold)
    frame: bool = False
    palette: bool = False
    deep: bool = False
    fine: bool = False
    findable: bool = False
    fallback_white: bool = False


# Every kind of light the desk can run, by name: the one table. A new kind of light is a row here (and its driver).
# Keyed by each driver's KIND, so a kind's name is said once (translate.for_light dispatches on it too).
KINDS: dict[str, Kind] = {k.driver.KIND: k for k in (
    Kind(WledStrip, "ddp", 0.03, profiled=True, raw=True, frame=True, deep=True, fine=True, findable=True),
    Kind(WledE131SunBulb, "e131", 0.03, profiled=True, raw=True, deep=True, findable=True, fallback_white=True),
    Kind(WispDriver, "osc", 0.5, rate=WISP_RATE, palette=True),
)}


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    room: str
    kind: str
    protocol: str
    driver: type[Driver]
    channels: tuple[str, ...]
    colour: ColourProfile = NONE
    cfg: Mapping = field(default_factory=dict, compare=False, repr=False)
    placement: Mapping = field(default_factory=dict, compare=False, repr=False)
    pixels: int = 1
    zones: Zones | None = field(default=None, compare=False)
    frame: bool = False
    palette: bool = False
    deep: bool = False
    fine: bool = False
    findable: bool = False
    fallback_white: bool = False
    raw: bool = False
    raw_cap: float | None = None
    white: tuple[int, int] = WHITE_RANGE
    lowest: float = dimmer.FLOOR
    rate: float = WLED_RATE
    latency: float = 0.1
    override: Mapping = field(default_factory=lambda: MappingProxyType({}), compare=False)

    @property
    def slow(self) -> bool:
        return self.rate < 5

    @property
    def raw_channels(self) -> int | None:
        return len(self.channels) if self.raw else None


@dataclass(frozen=True)
class Registry:
    """Every installed light's Profile by id, in lights.json's order; the ids of the planned lights left out; and
    lights.json as read (read()), for what isn't a light (groups, fixtures, rooms, order, tv)."""
    lights: Mapping[str, Profile]
    planned: tuple[str, ...]
    cfg: dict = field(compare=False, repr=False)

    def __iter__(self) -> Iterator[Profile]:
        return iter(self.lights.values())

    def __len__(self) -> int:
        return len(self.lights)

    def __getitem__(self, light_id: str) -> Profile:
        return self.lights[light_id]

    def get(self, light_id: str) -> Profile | None:
        return self.lights.get(light_id)


REFERENCE = "ws2812-bar"   # the light bar's shipped profile: what the desk means by a colour (colourprofile's notes)


@functools.cache
def reference():
    """The reference light's model (its translator, as translate.for_light makes the bar's): the light a colour gives
    where no light's own model is asked (colour.light_output without one, the lamps, which are unmeasured)."""
    return translate.for_light(WledStrip, colour_profiles()[REFERENCE])


def presets() -> dict:
    """The colour profiles that ship with the desk (colour_profiles.json), as written."""
    return json.loads(PROFILES.read_text(encoding="utf-8"))


def colour_profiles(raw: dict | None = None) -> dict[str, ColourProfile]:
    """Named colour profiles parsed (raw: as colour_profiles.json writes them; None: the shipped ones). A name
    starting with "_" is a note, not a profile."""
    raw = presets() if raw is None else raw
    if not isinstance(raw, dict):
        raise ValueError('"colour_profiles" must be an object of named presets')
    return {n: ColourProfile.parse(n, p) for n, p in raw.items() if not n.startswith("_")}


def read(path) -> dict:
    """lights.json as everything takes it: an older file's shape brought up to date (migrate), and a light with a
    pixel map given its pixels, zones and dark pixels from it (space.apply_maps). The one reader of the file for
    everything that builds lights from it: the desk (load), the virtual room's worker and server."""
    return space.apply_maps(migrate(_shaped(json.loads(Path(path).read_text(encoding="utf-8")))))


def _shaped(cfg) -> dict:
    """cfg if it has lights.json's shape (an object whose "lights", if any, is a list of objects); otherwise a
    ValueError saying what's wrong, so a badly shaped file is refused with a reason, never a crash further in."""
    if not isinstance(cfg, dict):
        raise ValueError(f"lights.json is a {type(cfg).__name__}, not an object ({{\"lights\": [...]}})")
    lights = cfg.get("lights", [])
    if not isinstance(lights, list):
        raise ValueError(f"\"lights\" is a {type(lights).__name__}, not a list of lights")
    for i, lc in enumerate(lights):
        if not isinstance(lc, dict):
            raise ValueError(f"light {i + 1} in \"lights\" is a {type(lc).__name__} ({lc!r:.40}), not an object")
    return cfg


def migrate(cfg: dict) -> dict:
    """An older lights.json brought to today's shape (changed in place, and returned): what the shipped profiles now
    decide is taken out, with a line in the log, so it can't disagree with them. Its own "colour_profiles" (25 Nov,
    before they shipped with the code; the Pi's still has the uncalibrated ones), a light's own "white_point"
    (before 25 Nov), its "colour_white_gain" (before 27 Nov) and its "warm_base" (27 Nov: a colour is the colour LEDs
    alone, translate.BulbTranslator) are all dropped. A WLED light that names no "colour_profile" (before 25 Nov)
    is given the one shipped profile its kind can send (_fitting); with none or more than one, it's left for
    _colour to refuse, naming the light."""
    if cfg.pop("colour_profiles", None) is not None:
        log.info("lights.json: its own \"colour_profiles\" are ignored; the measured ones ship with the desk "
                 "(lightdesk/colour_profiles.json). Delete them from lights.json to quieten this.")
    for lc in cfg.get("lights", []):
        if lc.pop("warm_base", None) is not None:
            log.info("lights.json: %s's \"warm_base\" is ignored; a colour is the bulb's colour LEDs alone, as the "
                     "pixel lights show it (translate.BulbTranslator)", lc.get("name"))
        if lc.pop("colour_white_gain", None) is not None:
            log.info("lights.json: %s's \"colour_white_gain\" is ignored; its colour profile's measured LEDs give "
                     "it (ColourProfile.warm_on_colour_leds)", lc.get("name"))
        if lc.get("colour_profile") is None and lc.get("driver") == "wled" and not lc.get("planned"):
            fits = _fitting(lc)
            if len(fits) == 1:
                lc["colour_profile"] = fits[0]
                log.info("lights.json: %s names no \"colour_profile\"; given %r, the one shipped profile a %s can "
                         "send. Add it to lights.json to quieten this.", lc.get("name"), fits[0],
                         "strip" if "pixels" in lc else "bulb")
        if lc.pop("white_point", None) is not None:
            log.info("lights.json: %s's old \"white_point\" is ignored; its colour profile %r has its own whites",
                     lc.get("name"), lc.get("colour_profile"))
    return cfg


def _fitting(lc: dict) -> list[str]:
    """The shipped colour profiles a WLED light's kind can send (their "channels" among its driver's TAKES)."""
    takes = KINDS["strip" if "pixels" in lc else "bulb"].driver.TAKES
    return [n for n, c in colour_profiles().items() if tuple(c.channels or ()) in takes]


def _fps(lc: dict) -> int:
    try:
        fps = float(lc.get("fps", WLED_RATE))
    except (TypeError, ValueError):
        return WLED_RATE
    lo, hi = FPS_RANGE
    return round(max(lo, min(hi, fps))) if math.isfinite(fps) else WLED_RATE


def _white(lc: dict) -> tuple[int, int]:
    """The whites a light makes, in kelvin (warmest, coldest): its lights.json "white", or the desk's WHITE_RANGE."""
    if "white" not in lc:
        return WHITE_RANGE
    w = lc["white"]
    ok = (isinstance(w, (list, tuple)) and len(w) == 2 and all(isinstance(k, int) and not isinstance(k, bool) for k in w)
          and 1000 <= w[0] < w[1] <= 10000)
    if not ok:
        raise ValueError(f"{lc.get('name')}: \"white\" is [warmest, coldest] in whole kelvin, 1000-10000, "
                         f"warmest first")
    return int(w[0]), int(w[1])


def _kind(lc: dict) -> str:
    """Which kind of light a lights.json entry is: a WLED light with pixels is a strip, without them a bulb; the
    wisp is the lamps."""
    name, driver, protocol = lc.get("name"), lc.get("driver"), lc.get("protocol")
    if driver == "wled":
        if protocol not in (None, "ddp", "e131"):
            raise ValueError(f"unknown protocol {protocol!r} for {name}")
        if "pixels" in lc:
            if protocol == "e131":
                raise ValueError(f"{name}: only a WLED bulb can take \"protocol\": \"e131\"")
            return "strip"
        old = [k for k in ("protocol", "dmx_mode") if k in lc]
        if old:                                   # (an old lights.json mustn't stop the desk: ignored, logged)
            log.warning("%s: %s no longer needed (every bulb is E1.31 DMX mode 5); ignored",
                        name, " and ".join(f'"{k}"' for k in old))
        return "bulb"
    if driver == "wisp":
        return "lamps"
    raise ValueError(f"unknown driver {driver!r} for {name}")


def _colour(lc: dict, kind: Kind, colours: dict[str, ColourProfile]) -> ColourProfile:
    name = lc.get("name")
    if "white_point" in lc:
        raise ValueError(f"{name}: \"white_point\" is retired (the bar's whites are its colour profile's \"whites\", "
                         f"lightdesk/colour_profiles.json; read() drops an older file's)")
    preset = lc.get("colour_profile")
    if preset is None:
        if kind.profiled:
            raise ValueError(f"{name}: names no \"colour_profile\" and none could be chosen for it (the shipped ones "
                             f"its kind can send: {', '.join(_fitting(lc)) or 'none'}); add one from "
                             f"lightdesk/colour_profiles.json")
        return NONE
    if preset not in colours:
        raise ValueError(f"{name}: no colour profile called {preset!r} in lightdesk/colour_profiles.json")
    if not kind.profiled:
        raise ValueError(f"{name}: only WLED lights take a colour profile")
    if colours[preset].whites is not None and not kind.frame:
        raise ValueError(f"{name}: colour profile {preset!r} has \"whites\", which only a strip uses (a strip's own "
                         f"whites from red, green and blue)")
    return colours[preset]


def build(lc: dict, colours: dict[str, ColourProfile] | None = None) -> Profile:
    """One light's Profile from its lights.json entry (as read() gives it), its colour profile looked up in colours
    (colour_profiles(); None: the shipped ones). Anything it can't run raises ValueError naming the light and why."""
    name = lc.get("name")
    if "dark" in lc and "zones" not in lc:                # (never ignored: the pixels behind the art would light)
        raise ValueError(f"{name}: \"dark\" goes with \"zones\"")
    kind_name = _kind(lc)
    kind = KINDS[kind_name]
    colour = _colour(lc, kind, colour_profiles() if colours is None else colours)
    channels = tuple(colour.channels or kind.driver.CHANNELS)
    if channels not in kind.driver.TAKES:
        raise ValueError(f"{name}: a {kind_name} can't send the channels {', '.join(channels)} (its colour profile's "
                         f"\"channels\"); it takes {' or '.join(', '.join(t) for t in kind.driver.TAKES)}")
    pixels, zones, rate = 1, None, kind.rate
    if kind.frame:
        pixels = max(1, int(lc.get("pixels", 1)))
        try:
            zones = Zones.parse(lc["zones"], pixels, lc.get("dark", [])) if "zones" in lc else None
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from e
        rate = _fps(lc)
    placement = {k: lc[k] for k in ("map", "runs_along", "reverse") if k in lc}
    return Profile(
        id=lc.get("id"), name=name, room=lc.get("room"), kind=kind_name, protocol=kind.protocol, driver=kind.driver,
        channels=channels, colour=colour, cfg=MappingProxyType({**lc, "colour": colour, "channels": channels}),
        placement=MappingProxyType(placement), pixels=pixels, zones=zones, frame=kind.frame, palette=kind.palette,
        deep=kind.deep, fine=kind.fine, findable=kind.findable, fallback_white=kind.fallback_white, raw=kind.raw,
        raw_cap=kind.driver.RAW_CAP, white=_white(lc), rate=rate, latency=kind.latency)


def load(path) -> Registry:
    """The registry from lights.json (read()) and the shipped colour profiles: every installed light's Profile.
    A light that isn't installed yet (the vine, "planned") is left out before anything is looked up for it, so
    nothing is sent to it, looked for or flagged as gone, and a draft entry can't stop the desk loading. The virtual
    room (and tools/pi_bench.py --planned) put it in their fake world. Anything it can't run raises ValueError."""
    cfg = read(path)
    colours = colour_profiles()
    planned = tuple(lc.get("id") for lc in cfg.get("lights", []) if lc.get("planned"))
    for i in planned:
        log.info("lights.json: %s is planned, not installed: left out", i)
    lights = {}
    for lc in cfg.get("lights", []):
        if lc.get("planned"):
            continue
        p = build(lc, colours)
        lights[p.id] = p
    return Registry(MappingProxyType(lights), planned, cfg)


def describe(reg: Registry) -> list[str]:
    """One line a light for --dry-run: its kind, protocol, channels, flags and white range, then its translator's
    (translate.for_light: how desk colour reaches its channels)."""
    flags = ("frame", "palette", "deep", "fine", "findable", "fallback_white", "raw")
    out = []
    for p in reg:
        on = [f for f in flags if getattr(p, f)]
        out.append(f"{p.id} ({p.name}, {p.room}): {p.kind} over {p.protocol}, {p.driver.__name__}; "
                   f"channels {', '.join(p.channels)}; colour profile {p.colour.name or 'none'}; "
                   f"pixels {p.pixels}; {p.rate:g} fps; whites {p.white[0]}-{p.white[1]} K; "
                   f"raw {p.raw_channels or 'no'}; flags {', '.join(on) or 'none'}")
        t = translate.for_light(p.driver, p.colour, p.channels, float(p.cfg.get("level", 1.0)))
        if t is not None:
            out[-1] += f"; translator {t.describe()}"
    out += [f"{i}: planned, not installed (left out)" for i in reg.planned]
    return out
