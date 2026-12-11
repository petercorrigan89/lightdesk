"""The TV, as one more hint for the house: which app is open on it, and whether it's playing or paused.

Peter's Proscan is a Google TV. Google TVs answer the Cast protocol on the home network without any pairing, so
the desk can ask (read-only) what the TV is doing: "Spotify, playing", "YouTube, paused", or nothing open. It
never sends the TV anything but status questions, and never changes a setting.

The TV is found by itself (a quick network search for Cast devices, preferring one with "TV" in its name, or the
one named in lights.json as "tv"). If none is found, the house simply goes by what it hears, as before.
"""
import asyncio
import json
import logging
import socket
import ssl
import struct
import time
import urllib.request

from . import live
from .finder import local_ip

log = logging.getLogger("lightdesk")

POLL_SECONDS = 3.0        # how often it asks the TV (a status question, nothing changes on this clock)
FIND_SECONDS = 120.0      # while no TV is found, look again this often
OFF_AFTER = 3             # unanswered questions in a row before the TV counts as off
REFIND_AFTER = 40         # unanswered for this many questions (two minutes): look for it at a new address

MUSIC_APPS = {"spotify", "youtube music", "pandora", "soundcloud", "amazon music", "apple music", "tidal",
              "deezer", "iheartradio", "tunein radio", "tunein", "siriusxm", "plexamp", "qobuz", "bandcamp"}
IDLE_APPS = {"backdrop", "ambient mode", "screensaver", "home"}

CONNECTION = "urn:x-cast:com.google.cast.tp.connection"
RECEIVER = "urn:x-cast:com.google.cast.receiver"
MEDIA = "urn:x-cast:com.google.cast.media"

# Made once, and with no list of trusted certificates (Cast devices use their own, so none is checked): loading that
# list took over 100 ms on the Pi, on the desk's loop, so asking the TV froze the light bar for 4 frames every 3 s.
_TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
_TLS.check_hostname = False
_TLS.verify_mode = ssl.CERT_NONE


# --- the Cast protocol's messages (a length, then a small protobuf) -------------------------------------

def _varint(n: int) -> bytes:
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _text(no: int, s: str) -> bytes:
    b = s.encode()
    return _varint(no << 3 | 2) + _varint(len(b)) + b


def encode(dst: str, namespace: str, payload: dict, src: str = "sender-0") -> bytes:
    msg = (_varint(1 << 3) + _varint(0) + _text(2, src) + _text(3, dst) + _text(4, namespace)
           + _varint(5 << 3) + _varint(0) + _text(6, json.dumps(payload)))
    return struct.pack(">I", len(msg)) + msg


def _read_varint(b: bytes, i: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        x = b[i]
        i += 1
        n |= (x & 0x7F) << shift
        shift += 7
        if not x & 0x80:
            return n, i


def decode(buf: bytes) -> tuple[str, dict]:
    """(namespace, payload) of one message."""
    i, fields = 0, {}
    while i < len(buf):
        key, i = _read_varint(buf, i)
        no, kind = key >> 3, key & 7
        if kind == 0:
            v, i = _read_varint(buf, i)
        elif kind == 2:
            n, i = _read_varint(buf, i)
            v, i = buf[i:i + n], i + n
        else:
            raise ValueError(f"unexpected field type {kind}")
        fields[no] = v
    try:
        payload = json.loads(fields.get(6, b"{}").decode() or "{}")
    except ValueError:
        payload = {}
    return fields.get(4, b"").decode(errors="replace"), payload


# --- what the TV's answers mean --------------------------------------------------------------------------

def classify(receiver: dict | None, media: dict | None) -> dict:
    """The TV's state from its receiver status and the open app's media status:
    kind "music" (a music app), "video" (anything else open), "idle" (nothing open, or the screensaver);
    playing True / False (paused or stopped) / None (the app doesn't say)."""
    status = (receiver or {}).get("status", {})
    apps = [a for a in status.get("applications", []) if not a.get("isIdleScreen")]
    apps = [a for a in apps if a.get("displayName", "").lower() not in IDLE_APPS]
    if not apps:
        return {"kind": "idle", "app": None, "playing": None}
    app = apps[0].get("displayName", "") or "an app"
    playing = None
    for st in (media or {}).get("status", []) or []:
        state = st.get("playerState")
        if state in ("PLAYING", "BUFFERING"):
            playing = True
        elif state in ("PAUSED", "IDLE") and playing is None:
            playing = False
    return {"kind": "music" if app.lower() in MUSIC_APPS else "video", "app": app, "playing": playing}


async def ask(ip: str, timeout: float = 3.0) -> dict:
    """One read-only status question: receiver status, then the open app's media status."""
    live.check((ip, 8009))                     # asyncio's connect on Windows passes by live's audit hook
    reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, 8009, ssl=_TLS), timeout)
    try:
        async def recv(want: str) -> dict:
            while True:
                n = struct.unpack(">I", await reader.readexactly(4))[0]
                ns, payload = decode(await reader.readexactly(n))
                if ns == want and payload.get("type") in ("RECEIVER_STATUS", "MEDIA_STATUS"):
                    return payload

        writer.write(encode("receiver-0", CONNECTION, {"type": "CONNECT"}))
        writer.write(encode("receiver-0", RECEIVER, {"type": "GET_STATUS", "requestId": 1}))
        receiver = await asyncio.wait_for(recv(RECEIVER), timeout)
        media = None
        for app in receiver.get("status", {}).get("applications", []):
            if any(n.get("name") == MEDIA for n in app.get("namespaces", [])) and app.get("transportId"):
                t = app["transportId"]
                writer.write(encode(t, CONNECTION, {"type": "CONNECT"}))
                writer.write(encode(t, MEDIA, {"type": "GET_STATUS", "requestId": 2}))
                try:
                    media = await asyncio.wait_for(recv(MEDIA), timeout)
                except asyncio.TimeoutError:
                    pass
                break
        return classify(receiver, media)
    finally:
        writer.close()


def find(wanted: str | None = None, wait: float = 3.0) -> tuple[str, str] | None:
    """Look for Cast devices on the network (SSDP); returns (ip, name) of the TV, or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    my_ip = local_ip()                         # ask on the home network, not through Tailscale
    s.bind((my_ip, 0))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(my_ip))
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           "ST: urn:dial-multiscreen-org:service:dial:1\r\n\r\n").encode()
    found: dict[str, str] = {}
    try:
        end, again = time.time() + wait, 0.0
        while time.time() < end:
            if time.time() >= again:               # asked twice, in case the first goes astray
                s.sendto(msg, ("239.255.255.250", 1900))
                again = time.time() + 1.0 if again == 0.0 else end
            try:
                data, (ip, _) = s.recvfrom(4096)
            except socket.timeout:
                continue
            if b"chromecast" in data.lower() or b"dial" in data.lower():
                found.setdefault(ip, "")
    finally:
        s.close()
    for ip in found:
        try:
            with urllib.request.urlopen(f"http://{ip}:8008/ssdp/device-desc.xml", timeout=2) as r:
                text = r.read().decode(errors="replace")
            start = text.find("<friendlyName>")
            found[ip] = text[start + 14:text.find("</friendlyName>")] if start >= 0 else ""
        except OSError:
            pass
    if wanted:
        return next(((ip, n) for ip, n in found.items() if n.lower() == wanted.lower()), None)
    tvs = [(ip, n) for ip, n in found.items() if "tv" in n.lower()]
    return tvs[0] if tvs else (next(iter(found.items())) if len(found) == 1 else None)


class Tv:
    """Keeps .state current: {"found", "name", "on", "kind", "app", "playing"}."""

    def __init__(self, wanted: str | None = None):
        self.wanted = wanted
        self.ip: str | None = None
        self.state = {"found": False, "name": None, "on": None, "kind": None, "app": None, "playing": None}
        self.misses = 0

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                if self.ip is None:
                    try:
                        hit = await loop.run_in_executor(None, find, self.wanted)
                    except OSError as e:           # no network (yet): look again later, not every 3 s
                        log.debug("Couldn't look for the TV (%s)", e)
                        hit = None
                    if hit is None:
                        await asyncio.sleep(FIND_SECONDS)
                        continue
                    self.ip, name = hit
                    self.state.update(found=True, name=name)
                    log.info("Found the TV: %s at %s", name, self.ip)
                try:
                    now = await ask(self.ip)
                    self.misses = 0
                    self.state.update(on=True, **now)
                except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError):
                    self.misses += 1
                    if self.misses >= OFF_AFTER:
                        self.state.update(on=False, kind="off", app=None, playing=None)
                    if self.misses >= REFIND_AFTER:
                        self.ip, self.misses = None, 0      # it may have a new address: look again
            except Exception as e:  # noqa: BLE001 — the TV must never stop the desk
                log.warning("Couldn't ask the TV (%s)", e)
            await asyncio.sleep(POLL_SECONDS)
