"""Whether this desk may reach the house (the lights, the lamps' USB board, the TV, the phones), and the interlock that
holds it to that answer.

Only the deployed desk may: the Pi's systemd service (scripts/pi/lightdesk.service starts it with --service, and
systemd sets NOTIFY_SOCKET), or a run told so in so many words with --drive-real-lights, a flag no test, check or
script ever passes. Every other desk runs muted: a copy started on the laptop, the deploy's rehearsal and trial, a test,
`python -m lightdesk` typed by mistake. A muted desk runs as usual but may only talk to this computer (loopback): every
connection and datagram to anywhere else is refused before it leaves, wherever in the desk it comes from.
Why: 1 Dec 2026, a stray `python -m lightdesk --help` on Peter's PC started a whole desk, which drove all 10 lights
against the Pi's for over an hour.

How: Python reports every socket connect and send to an audit hook (sys.addaudithook), whichever library makes it, so
the hook is the one place a send can be stopped. Two ways out don't pass through it, and check here themselves: the
lamps' USB board (a serial port, drivers.WispDriver._open) and asyncio's connections on Windows (tv.ask). The hook goes
in only when a muted desk starts (Desk.start holds, Desk.stop lets go: every desk, however it was started, a server,
uvicorn by hand or a tool's script), so the Pi's desk pays nothing for it."""
import ipaddress
import os
import sys
from contextlib import contextmanager

# Who may reach the house: chosen once at the start (__main__), before the server starts. Muted until then.
_house = False
# How many muted desks are running (held): while any is, the hook refuses anything beyond this computer.
_held = 0
_armed = False
_hooked = False


class Muted(PermissionError):
    """A send a muted desk refused. A PermissionError, so it's handled wherever a send that fails is (an OSError)."""


def may_reach_house(service: bool, drive_real_lights: bool, environ=os.environ) -> bool:
    """The one decision. service: started with --service; systemd's NOTIFY_SOCKET says it's really the service (the
    deploy's trial runs --service without systemd)."""
    return drive_real_lights or (service and bool(environ.get("NOTIFY_SOCKET")))


def choose(house: bool) -> None:
    global _house
    _house = house


def muted() -> bool:
    return _armed


def local(host) -> bool:
    """This computer: the name localhost or a loopback address (an IPv6 scope stripped)."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except (AttributeError, ValueError):
        return False


def check(address) -> None:
    """Raises Muted if a muted desk is running and address (a socket address) is beyond this computer. A path or bytes
    (a Unix socket, systemd's notify) is this computer."""
    if _armed and isinstance(address, tuple) and not local(address[0]):
        raise Muted(f"muted: not sending to {address[0]} (only the Pi's desk service drives the house)")


def check_device(name: str) -> None:
    """Raises Muted if a muted desk is running: a device on this computer's USB is part of the house too."""
    if _armed:
        raise Muted(f"muted: not opening {name} (only the Pi's desk service drives the house)")


def _audit(event: str, args: tuple) -> None:
    # socket.connect/sendto/sendmsg: (socket, address); sendmsg's address is None on a connected socket, whose
    # connect was checked already.
    if _armed and event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        check(args[1])


def hold() -> bool:
    """A desk starts (Desk.start): unless this desk may reach the house, refuse every send beyond this computer until
    each desk that held has let go. Counted, so two desks in one process (a tool's) both stay held till the last stops.
    True if it held (the one that held lets go)."""
    global _held, _armed, _hooked
    if _house:
        return False
    if not _hooked:
        sys.addaudithook(_audit)       # (can't be taken out again; _armed turns it off)
        _hooked = True
    _held += 1
    _armed = True
    return True


def release() -> None:
    """A desk that held has stopped (Desk.stop)."""
    global _held, _armed
    if _held:
        _held -= 1
    _armed = _held > 0


@contextmanager
def interlock():
    """hold() .. release() around a block (the tests)."""
    held = hold()
    try:
        yield
    finally:
        if held:
            release()
