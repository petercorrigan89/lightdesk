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

from lightdesk import fire, housefiles, sun
from lightdesk.live import local      # this computer: the same answer the desk's own interlock (live.py) uses

os.environ["LIGHTDESK_NO_ALERTS"] = "1"

HOUSE = housefiles.from_examples(Path(tempfile.mkdtemp(prefix="lightdesk-house-")))
os.environ[housefiles.ENV] = str(HOUSE)
atexit.register(shutil.rmtree, HOUSE, ignore_errors=True)

# Every test runs on one winter's day in the house's own time zone (Pacific time, with its summer time, so a test that
# asks about a June day gets June's clock), whatever the computer's date and zone, so a test's sunset, and every hour
# worked out from it ("three hours after sunset"), is the same everywhere. Before this a test's evening moved with the
# date and the computer's zone (Linux runners keep Pacific, Windows ones fall back to UTC): a test could pass on one
# and fail on another. The same fakes as tests/helpers.py's pin_time_zone and pin_wall_clock, which a test uses to
# move either and which build on these.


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
        wall = dt.replace(tzinfo=None)
        summer = self._sunday(wall.year, 3, 2) <= wall < self._sunday(wall.year, 11, 1)
        return datetime.timedelta(hours=1 if summer else 0)

    def utcoffset(self, dt):
        return datetime.timedelta(hours=-8) + self.dst(dt)

    def tzname(self, dt):
        return "PDT" if self.dst(dt) else "PST"


HOUSE_ZONE = _Pacific()
HOUSE_DAY = datetime.date(2026, 12, 11)


class _HouseZone(sun.datetime):
    def astimezone(self, tz=None):
        if tz is None and self.tzinfo is None:          # a local clock time (sun.local_moment): the house's
            return self.replace(tzinfo=HOUSE_ZONE)
        return super().astimezone(HOUSE_ZONE if tz is None else tz)


class _HouseDay(datetime.date):
    @classmethod
    def today(cls):
        return cls(HOUSE_DAY.year, HOUSE_DAY.month, HOUSE_DAY.day)


sun.datetime, sun.date, fire.date = _HouseZone, _HouseDay, _HouseDay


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
