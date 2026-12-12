"""The desk's tests. None of them may email anyone: every desk made in a test only logs its health emails.

Every test runs in the made-up house the repository ships (lights.example.json, room.example.json,
house.example.json), never the real one: this is the one switch. LIGHTDESK_HOUSE_DIR points lightdesk/housefiles.py
at a folder filled from the examples, so whatever reads the house files reads the examples, wherever it runs.

None of them may reach a real light either. Many tests build a real desk from lights.json, and an address in it could
be a real light's on the network the tests run on, so every UDP send and every web request to anywhere but this computer is stopped here: a send
looks sent and goes nowhere, and a web request fails as if the light were unplugged. Tests that check what a light gets
catch it on their own fakes before it reaches the network, so they're unaffected. (A started desk is also held to
this computer by lightdesk/live.py, which refuses a send; this covers whatever a test uses without starting a desk.)
"""
import atexit
import datetime
import os
import shutil
import socket
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from lightdesk import clock, fire, housefiles, sun
from lightdesk.live import local      # this computer: the same answer the desk's own interlock (live.py) uses

os.environ["LIGHTDESK_NO_ALERTS"] = "1"

HOUSE = housefiles.from_examples(Path(tempfile.mkdtemp(prefix="lightdesk-house-")))
os.environ[housefiles.ENV] = str(HOUSE)
atexit.register(shutil.rmtree, HOUSE, ignore_errors=True)

# Every test runs on one winter's day in the house's own time zone (Pacific time, with its summer time, so a test that
# asks about a June day gets June's clock), whatever the computer's date and zone: the desk's clock (lightdesk/clock.py),
# the sun's local times and its guess at where the house is when no place is set, and the fire's day. So a test's
# sunset, and every hour worked out from it ("three hours after sunset"), is the same everywhere. Before this a test's
# evening moved with the date and the computer's zone (Linux runners keep Pacific, Windows ones fall back to UTC): a
# test could pass on one and fail on another. tests/helpers.py's pin_time_zone and pin_wall_clock, which a test uses to
# move the zone or the clock, build on these.


class _Pacific(datetime.tzinfo):
    """Pacific time: 8 hours behind UTC, 7 in summer time (second Sunday of March, 2:00, to the first Sunday of
    November, 2:00). Written out because Windows' Python has no time-zone database (zoneinfo needs tzdata there)."""

    @staticmethod
    def _sunday(year: int, month: int, nth: int) -> datetime.datetime:
        first = datetime.datetime(year, month, 1, 2)
        return first + datetime.timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))

    def dst(self, dt):
        if dt is None:
            return datetime.timedelta(0)
        wall, end = dt.replace(tzinfo=None), self._sunday(dt.year, 11, 1)
        repeated = end - datetime.timedelta(hours=1) <= wall < end      # 1:00-2:00 that night comes twice: the second
        summer = self._sunday(wall.year, 3, 2) <= wall < end and not (repeated and dt.fold)    # (fold) is standard
        return datetime.timedelta(hours=1 if summer else 0)

    def fromutc(self, dt):
        """A UTC time (as Python hands it over: in this zone's tzinfo) as the house's clock reads it, decided in UTC so
        the hour the clocks go back is read right both times round (the default fromutc reads it as summer time twice)."""
        utc = dt.replace(tzinfo=None)
        start = self._sunday(utc.year, 3, 2) + datetime.timedelta(hours=8)       # 2:00 standard time, in UTC
        end = self._sunday(utc.year, 11, 1) + datetime.timedelta(hours=7)        # 2:00 summer time, in UTC
        summer = start <= utc < end
        local = dt + datetime.timedelta(hours=-7 if summer else -8)
        return local.replace(fold=1) if end <= utc < end + datetime.timedelta(hours=1) else local

    def utcoffset(self, dt):
        return datetime.timedelta(hours=-8) + self.dst(dt)

    def tzname(self, dt):
        return "PDT" if self.dst(dt) else "PST"


HOUSE_ZONE = _Pacific()
HOUSE_DAY = datetime.date(2026, 12, 11)


def in_zone(base: type, zone: datetime.tzinfo) -> type:
    """`base` (a datetime class) with `zone` as the computer's local zone: what it reads as the local time now, and
    what a local clock time (no zone, as sun.local_moment makes) is in. The one zone fake: the house's below, and
    tests/helpers.py's pin_time_zone. Built on whatever `base` already fakes (pin_wall_clock's pinned time, say)."""

    class InZone(base):
        @classmethod
        def now(cls, tz=None):
            return super().now(zone).replace(tzinfo=None) if tz is None else super().now(tz)

        def astimezone(self, tz=None):
            local = self.replace(tzinfo=zone) if self.tzinfo is None else self
            return local if tz is None and self.tzinfo is None else super(InZone, local).astimezone(zone if tz is None else tz)

    return InZone


class _HouseDay(datetime.date):
    @classmethod
    def today(cls):
        return cls(HOUSE_DAY.year, HOUSE_DAY.month, HOUSE_DAY.day)


def _house_place() -> dict:
    """sun.guess_place as a computer in the house's zone works it out: the middle of the zone's standard time."""
    hours = HOUSE_ZONE.utcoffset(datetime.datetime(HOUSE_DAY.year, 1, 1)) / datetime.timedelta(hours=1)
    return {"lat": 40.0, "lon": hours * 15, "name": None}


clock.datetime, sun.datetime = in_zone(clock.datetime, HOUSE_ZONE), in_zone(sun.datetime, HOUSE_ZONE)
sun.date, fire.date, sun.guess_place = _HouseDay, _HouseDay, _house_place


class _NoRealLights(socket.socket):
    def sendto(self, data, *args):
        address = args[-1]
        if isinstance(address, tuple) and not local(address[0]):
            return len(data)
        return super().sendto(data, *args)


real_socket = socket.socket                 # (for the tests of live.py's own interlock)
socket.socket = _NoRealLights

_urlopen = urllib.request.urlopen


def _local_urlopen(url, *args, **kwargs):
    full = url.full_url if isinstance(url, urllib.request.Request) else str(url)
    if not local(urllib.parse.urlsplit(full).hostname or ""):
        raise urllib.error.URLError("tests never reach a real light")
    return _urlopen(url, *args, **kwargs)


urllib.request.urlopen = _local_urlopen
