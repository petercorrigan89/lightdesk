"""Where the sun is for Peter's house, worked out on the desk (no internet needed): its height in the sky, and
today's sunrise and sunset. "Follows the sun" (scenes.WHITE_LOOKS, fire.py) uses it: brightness and a daylight
white that follow the sun's height by day, warmer towards sunset, then firelight through the evening.

The position follows the NOAA / Astronomical Almanac low-precision formulas (good to about a minute, plenty here).
Until the phone has told the desk where the house is, it guesses from the computer's time zone.
"""
import functools
import math
import time
from datetime import date, datetime, timedelta, timezone

_place: dict | None = None      # {"lat", "lon", "name"} once set from the phone


def guess_place() -> dict:
    """The middle of the computer's time zone, at a typical latitude: right to within half an hour or so."""
    hours = -time.timezone / 3600                  # the zone's standard offset, without summer time
    return {"lat": 40.0, "lon": max(-180.0, min(180.0, hours * 15)), "name": None}


def place() -> dict:
    return _place or guess_place()


def clean_place(d) -> dict | None:
    """A place from the phone or the saved file, rounded to about a kilometre (all the sun needs), or None."""
    if not isinstance(d, dict):
        return None
    try:
        lat, lon = float(d.get("lat")), float(d.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    name = d.get("name") if isinstance(d.get("name"), str) else None
    return {"lat": round(lat, 2), "lon": round(lon, 2), "name": (name or "").strip()[:40] or None}


def set_place(d) -> dict | None:
    global _place
    _place = clean_place(d)
    _sun_times.cache_clear()
    return _place


def elevation(when: datetime, lat: float | None = None, lon: float | None = None) -> float:
    """The sun's height above the horizon in degrees (negative below it) at this moment."""
    p = place()
    lat = p["lat"] if lat is None else lat
    lon = p["lon"] if lon is None else lon
    n = when.astimezone(timezone.utc).timestamp() / 86400 + 2440587.5 - 2451545.0   # days since J2000
    mean_lon = (280.460 + 0.9856474 * n) % 360
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    ecl_lon = math.radians(mean_lon + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    tilt = math.radians(23.439 - 0.0000004 * n)
    dec = math.asin(math.sin(tilt) * math.sin(ecl_lon))
    ra = math.atan2(math.cos(tilt) * math.sin(ecl_lon), math.cos(ecl_lon))
    sidereal = math.radians(((18.697374558 + 24.06570982441908 * n) % 24) * 15 + lon)
    ha = sidereal - ra
    la = math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)))


def local_moment(hour: float, day: date | None = None) -> datetime:
    """Today (or day) at this local clock hour, as an aware time."""
    day = day or date.today()
    midnight = datetime(day.year, day.month, day.day).astimezone()
    return midnight + timedelta(hours=hour % 24)


@functools.lru_cache(maxsize=8)
def _sun_times(day: date, lat: float, lon: float) -> tuple[float | None, float | None]:
    """Sunrise and sunset as local clock hours (None in polar day or night), scanning the day in 2-minute steps."""
    rise = set_ = None
    prev = elevation(local_moment(0, day), lat, lon) + 0.833
    for i in range(1, 721):
        h = i / 30
        e = elevation(local_moment(h, day), lat, lon) + 0.833   # the sun's edge, with the air bending its light
        if prev < 0 <= e and rise is None:
            rise = h - (1 / 30) * e / (e - prev)
        elif prev >= 0 > e:
            set_ = h - (1 / 30) * e / (e - prev)
        prev = e
    return rise, set_


def sun_times(day: date | None = None) -> tuple[float | None, float | None]:
    p = place()
    return _sun_times(day or date.today(), p["lat"], p["lon"])


def clock(hour: float | None) -> str | None:
    if hour is None:
        return None
    m = round(hour * 60) % (24 * 60)
    return f"{m // 60}:{m % 60:02d}"


# The white for each height of the sun. From the research: bright, daylight-like light by day (Brown et al. 2022:
# at least 250 melanopic lux in the day, daylight first); warm through sunset; and from dusk, the blue filtered
# out (2200 K, the warmest white looks go): little light at the eye and little blue before bed.
SUN_WHITES = [(-18.0, 2200), (-6.0, 2700), (0.0, 3400), (25.0, 5500)]


def sun_kelvin(hour: float, day: date | None = None) -> float:
    """The white that follows the sun, at this local hour."""
    e = elevation(local_moment(hour, day))
    if e <= SUN_WHITES[0][0]:
        return float(SUN_WHITES[0][1])
    for (e1, k1), (e2, k2) in zip(SUN_WHITES, SUN_WHITES[1:]):
        if e <= e2:
            t = (e - e1) / (e2 - e1)
            t = t * t * (3 - 2 * t)                       # eased, no corners
            return k1 + (k2 - k1) * t
    return float(SUN_WHITES[-1][1])


def filtered(hour: float, day: date | None = None) -> bool:
    """Is the blue filter on (the sun below the horizon)?"""
    return elevation(local_moment(hour, day)) < 0


def describe(hour: float) -> dict:
    p = place()
    rise, set_ = sun_times()
    return {"place": p.get("name"), "set": _place is not None, "lat": p["lat"], "lon": p["lon"],
            "sunrise": clock(rise), "sunset": clock(set_), "kelvin": round(sun_kelvin(hour)), "filter": filtered(hour)}
