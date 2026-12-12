"""Follows the sun, light by light: each light's colour (named, with its red/green/blue) and level at key times of a
day, in Living, and Firelight (chosen by hand) in Living. No lights contacted.

Levels are before the master fader. With Follows the sun the house leaves the master at 100% (the curve is the
brightness); his own brightness, or Firelight's, multiplies every light. The hallway follows
the room more softly and isn't listed. The flicker moves the low lights a little either side of these levels.

Run:  .venv/Scripts/python.exe tools/firelight_table.py [YYYY-MM-DD] [lat lon]
      (default: today, at the place the desk has saved: state.json, next to lights.json; else the time zone's guess)
"""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent))

from lightdesk import fire, housefiles, sun  # noqa: E402
from lightdesk.fire import LEVELS  # noqa: E402
from lightdesk.scenes import living_targets  # noqa: E402


def lights() -> tuple[dict, dict]:
    """The living room and kitchen lights: id -> mount, id -> name."""
    cfg = json.loads(housefiles.path("lights.json").read_text(encoding="utf-8"))
    room = json.loads(housefiles.path("room.json").read_text(encoding="utf-8"))
    names, mounts = {}, {}
    for l in cfg["lights"]:
        if l.get("room") in ("Living room", "Lamps", "Kitchen"):
            names[l["id"]] = l["name"]
            mounts[l["id"]] = room["lights"].get(l["id"], {}).get("mount", "wall")
    return mounts, names


def cell(t) -> str:
    if not t.on:
        return "off"
    lv = t.exact if t.exact is not None else t.brightness
    r, g, b = (round(c) for c in fire.fire_rgb(t.kelvin))
    return f"{lv:5.1f}%  {t.kelvin:4d} K {fire.colour_name(t.kelvin)} ({r}/{g}/{b})"


def saved_place() -> dict:
    """The place the phone gave the desk (state.json's "place", beside the house files), or the time zone's guess."""
    try:
        saved = json.loads((housefiles.folder() / "state.json").read_text(encoding="utf-8")).get("place")
    except (OSError, ValueError, AttributeError):
        saved = None
    return sun.clean_place(saved) or sun.guess_place()


def main() -> None:
    args = sys.argv[1:]
    day = date.fromisoformat(args[0]) if args else date.today()
    here = saved_place()
    lat, lon = (float(args[1]), float(args[2])) if len(args) >= 3 else (here["lat"], here["lon"])
    sun.set_place({"lat": lat, "lon": lon, "name": "here"})
    rise, set_ = sun.sun_times(day)
    mounts, names = lights()
    dawn = fire._dawn(day, lat, lon)
    times = sorted([("03:00 (embers)", 3.0), ("dawn (morning fire)", dawn), ("sunrise", rise), ("noon", 12.0), ("sunset", set_), ("sunset + 30 min", set_ + 0.5), ("sunset + 1 h", set_ + 1),
                    ("21:00", 21.0), ("23:00", 23.0), ("01:00", 25.0)], key=lambda t: t[1])
    print(f"Follows the sun on {day}, at {lat}, {lon}: sunrise {sun.clock(rise)}, sunset {sun.clock(set_)}.")
    print(f"His levels: day {LEVELS['day']:.0%}, evening {LEVELS['evening']:.0%}, "
          f"night {LEVELS['night']:.0%} (the defaults; the desk uses his saved ones). Before the master fader.\n")
    for label, hour in times:
        daylight, lit, burn, _ = fire.state(hour, day)
        print(f"== {label} ({sun.clock(hour)}): daylight {daylight:.2f}, firelit {lit:.2f}, burned down {burn:.2f}")
        print("   " + _at(day, hour, lambda: fire.describe(hour % 24, day)))
        hour %= 24
        liv = _at(day, hour, lambda: living_targets(mounts, hour, look="white-sun"))
        fir = _at(day, hour, lambda: living_targets(mounts, hour, look="white-fire"))
        for lid in mounts:
            print(f"   {names[lid]:<14} {mounts[lid]:<8} Living  {cell(liv[lid])}")
            print(f"   {'':<14} {'':<8} Fire    {cell(fir[lid])}")
        print()


def _at(day: date, hour: float, fn):
    """Work the targets out as on this day (fire.state takes today by default)."""
    real = fire.state

    def on_day(h, when=None):
        return real(h, when or day)
    fire.state = on_day
    try:
        return fn()
    finally:
        fire.state = real


if __name__ == "__main__":
    main()
