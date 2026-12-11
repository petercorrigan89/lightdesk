"""The one fake light every test can share: it records what each light of a real desk puts on the wire, at the very
last step before the wire, so the recording means the same thing however the code above it is rebuilt.

- WLED lights (the bulbs, the bar): every payload that goes out (`_transmit`, "the one way a WLED frame goes out"),
  with its real when-it-changes and keep-alive rule, on a socket that sends nothing.
- The lamps: every palette handed to the wisp (`_write`), as the whole 8-bit values the wisp is sent, on a port that
  writes nothing, plugged in from the start (the real one is only online once its port opens).

Nothing here talks to a light or the network. unittest only collects files named test_*.py, so nothing here runs by
itself."""
import time
from dataclasses import dataclass, field

from lightdesk.drivers import WispDriver, WledDriver, stepped


@dataclass
class Sent:
    """One thing a light put on the wire: when (the desk's monotonic clock) and the values (whole numbers, 0-255)."""
    t: float
    values: tuple


class _NoSocket:
    """Stands in for a WLED light's UDP socket: sends nothing (FakeLights records the payload before this)."""

    def sendto(self, data, address) -> int:
        return len(data)

    def close(self) -> None:
        pass


class _NoPort:
    """Stands in for the wisp's serial port: writes nothing."""

    def write(self, data) -> int:
        return len(data)

    def close(self) -> None:
        pass


@dataclass
class FakeLights:
    """Every light of `desk` recording what it sends. sends[light id] lists each Sent in order; last(light id) is
    what that light shows now (None: nothing sent yet). Lights of a kind it doesn't know are left alone and listed
    in `unknown`, so a new kind of light can't slip past a recording unnoticed."""
    desk: object
    sends: dict = field(default_factory=dict)
    unknown: list = field(default_factory=list)

    def __post_init__(self):
        for lid, light in self.desk.lights.items():
            d = light.driver
            if isinstance(d, WledDriver):
                self._wled(lid, d)
            elif isinstance(d, WispDriver):
                self._wisp(lid, d)
            else:
                self.unknown.append(lid)
                continue
            self.sends[lid] = []

    def _wled(self, lid, d) -> None:
        if getattr(d, "sock", None) is not None:
            d.sock.close()                                 # (the real socket goes: nothing can reach the house)
        d.sock = _NoSocket()
        real = d._transmit

        def transmit(wire: bytes, packets) -> bool:
            went = real(wire, packets)
            if went:
                self.sends[lid].append(Sent(time.monotonic(), tuple(wire)))
            return went
        d._transmit = transmit

    def _wisp(self, lid, d) -> None:
        d.ser = _NoPort()               # plugged in, as the wisp's connect does: online, the next palette sent whole
        d.online = True
        d.last_palette = None
        real = d._write

        def write(palette: list) -> None:
            real(palette)
            self.sends[lid].append(Sent(time.monotonic(), tuple(c for rgb in stepped(palette) for c in rgb)))
        d._write = write

    def last(self, lid) -> tuple | None:
        s = self.sends.get(lid)
        return s[-1].values if s else None
