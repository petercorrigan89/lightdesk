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
import os
import shutil
import socket
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from lightdesk import housefiles
from lightdesk.live import local      # this computer: the same answer the desk's own interlock (live.py) uses

os.environ["LIGHTDESK_NO_ALERTS"] = "1"

HOUSE = housefiles.from_examples(Path(tempfile.mkdtemp(prefix="lightdesk-house-")))
os.environ[housefiles.ENV] = str(HOUSE)
atexit.register(shutil.rmtree, HOUSE, ignore_errors=True)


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
