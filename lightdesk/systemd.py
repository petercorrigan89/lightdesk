"""systemd's service notifications (sd_notify), for the desk on the Pi (scripts/pi/lightdesk.service: Type=notify,
WatchdogSec). One datagram per message to the AF_UNIX socket systemd names in NOTIFY_SOCKET; no library needed.
Anywhere else (a laptop, the tests) NOTIFY_SOCKET isn't set and nothing here does anything.

The desk says READY=1 once its output tick has gone round once, and then WATCHDOG=1 while that tick keeps going
round (outputs.Outputs.run): it is the one loop every light's frames come from, so a desk whose event loop is stuck,
or whose tick fails every time, stops pinging, and systemd kills it and starts it again (Restart=always). On the way
out it says STOPPING=1 (Desk.stop).
"""
from __future__ import annotations

import math
import os
import socket
import time


def notify(message: str, env=None, make_socket=socket.socket) -> bool:
    """Send message to systemd (sd_notify). True if it went; False, and nothing done, when the desk isn't run by
    systemd (no NOTIFY_SOCKET), on a system with no AF_UNIX sockets, or when the send fails (never raises: a
    notification is never worth a crash). A NOTIFY_SOCKET starting with "@" is in the abstract namespace."""
    path = (os.environ if env is None else env).get("NOTIFY_SOCKET")
    family = getattr(socket, "AF_UNIX", None)
    if not path or family is None or path[0] not in "/@":
        return False
    if path[0] == "@":
        path = "\0" + path[1:]
    try:
        with make_socket(family, socket.SOCK_DGRAM) as s:
            s.connect(path)
            s.sendall(message.encode())
        return True
    except OSError:
        return False


def watchdog_interval(env=None) -> float | None:
    """Seconds between WATCHDOG=1 pings: a quarter of systemd's WatchdogSec (WATCHDOG_USEC), so a ping or two can
    be late or lost without a kill. None when there's no watchdog, or it's meant for another process
    (WATCHDOG_PID)."""
    env = os.environ if env is None else env
    try:
        usec = int(env.get("WATCHDOG_USEC", ""))
    except ValueError:
        return None
    pid = env.get("WATCHDOG_PID")
    if usec <= 0 or (pid and pid != str(os.getpid())):
        return None
    return usec / 1e6 / 4


class Watchdog:
    """The desk's side of systemd's watchdog. beat() is called only after the output tick went round without an
    error (Outputs.run): the first says READY=1, then WATCHDOG=1 goes at most every interval. With no NOTIFY_SOCKET
    it does nothing at all. env, send and clock can be swapped for tests."""

    def __init__(self, env=None, send=notify, clock=time.monotonic):
        self.env = dict(os.environ if env is None else env)
        self.send = send
        self.clock = clock
        self.on = bool(self.env.get("NOTIFY_SOCKET"))
        self.interval = watchdog_interval(self.env)
        self.ready = False
        self._last = -math.inf

    def beat(self) -> None:
        """The output tick went round: ready the first time, then a ping when one is due."""
        if not self.on:
            return
        now = self.clock()
        if not self.ready:
            self.ready = True
            self._last = now
            self.send("READY=1\nSTATUS=Sending to the lights", self.env)
        elif self.interval is not None and now - self._last >= self.interval:
            self._last = now
            self.send("WATCHDOG=1", self.env)

    def stopping(self) -> None:
        """The desk's graceful stop has begun."""
        if self.on:
            self.send("STOPPING=1\nSTATUS=Stopping", self.env)
