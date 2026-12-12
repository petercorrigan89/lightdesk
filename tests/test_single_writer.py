"""Phase 0 (30 Nov 2026): one writer. Only the output path sends anything to the lights.

The output path is four modules: boss.py decides which layer has each light and puts every frame through the one flash
limit (safety.py), output_stage.py decides every per-light rule, outputs.py is the one tick that hands each light its
frame, and drivers.py turns that frame into packets (UDP, E1.31, DDP, WLED's JSON, the wisp's serial
line). Nothing else in lightdesk/ may talk to a light: an AST scan fails on

  - a network or serial primitive (a socket, urllib, requests, a serial port, an asyncio connection) anywhere outside
    drivers.py, unless the module is in NOT_LIGHTS (it talks to something that isn't a light, said why), and
  - a call that makes a driver send (apply, send_frame, send_pixels, send_palette, start, stop) outside outputs.py and
    drivers.py, unless it's in KNOWN_EXCEPTIONS with its reason.

Both lists only shrink: a new offender fails, and an entry that no longer happens fails too (take it off).

Run: .venv/Scripts/python.exe -m unittest tests.test_single_writer
"""
import ast
import unittest
from collections import Counter
from pathlib import Path

DESK = Path(__file__).resolve().parent.parent / "lightdesk"
WIRE = "drivers.py"                                        # the only module that puts bytes on the wire
TICK = "outputs.py"                                        # the only module that hands drivers their frames
SENDS = {"apply", "send_frame", "send_pixels", "send_palette", "start", "stop"}   # a driver's calls that can send
DRIVER_NAMES = {"driver", "drv", "_driver"}                # an attribute or parameter that is a driver
PRIMITIVES = {"socket", "urlopen", "Request", "requests", "Session", "Serial", "open_connection",
              "create_datagram_endpoint", "create_connection", "sendto", "sendall", "HTTPConnection"}

NET_MODULES = ("socket", "requests", "serial", "urllib.request", "http.client", "aiohttp", "httpx")   # not urllib.parse

# Modules that use the network for something that isn't a light. Never add a light's traffic here.
NOT_LIGHTS = {
    "finder.py": "finds WLED lights by asking each address for /json/info (read only, sends them nothing to show)",
    "tv.py": "asks the TV (Chromecast) what it's playing, for the TV-sound gate: TV sound never starts Music",
    "push.py": "sends phone notifications through Firebase",
    "systemd.py": "tells systemd the desk is up and alive (READY/WATCHDOG/STOPPING on its notify socket), not a light",
}

# (file, function, call) -> how many. Calls outside the output path that can still make a light change. Each needs a
# reason; the step that moves it into the output path deletes its line. Never add to this list.
KNOWN_EXCEPTIONS = Counter({
    # startup: starts each driver's own jobs (WLED's check-alive, the wisp's writer and reconnects); a WLED job's
    # first answer can post the bulb's JSON state (the warm fallback) before the tick's first frame
    ("desk.py", "_start", "light.driver.start"): 1,
    # shutdown: the tick has stopped by now, and each WLED light's stop sends one last post that holds its frame while
    # the desk is away (WledDriver.stop: the bulbs' and the bar's hold); the wisp's stop closes its port
    ("desk.py", "_stop", "l.driver.stop"): 1,
})


class _Scan(ast.NodeVisitor):
    """Every primitive and every driver send, under the innermost function it's in."""

    def __init__(self, name: str):
        self.name, self.where = name, ["<module>"]
        self.primitives: Counter = Counter()
        self.sends: Counter = Counter()
        self.aliases: list[set] = [set()]                  # names bound to a driver in each function (drv = l.driver)

    def visit_FunctionDef(self, node):
        self.where.append(node.name)
        a = node.args                                      # a parameter called driver/drv is one (def push(drv): ...)
        self.aliases.append({x.arg for x in a.posonlyargs + a.args + a.kwonlyargs if x.arg in DRIVER_NAMES})
        self.generic_visit(node)
        self.aliases.pop()
        self.where.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def _is_driver(self, node) -> bool:
        """l.driver, or a name already bound to one in this function."""
        return ((isinstance(node, ast.Attribute) and node.attr in DRIVER_NAMES)
                or (isinstance(node, ast.Name) and any(node.id in a for a in self.aliases)))

    def _bind(self, target, value):
        if isinstance(target, ast.Name) and self._is_driver(value):
            self.aliases[-1].add(target.id)

    def _bind_each(self, target, it):
        # for drv in (l.driver for l in lights) / [l.driver for ...]: each item is a driver
        if isinstance(it, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
            self._bind(target, it.elt)

    def visit_Assign(self, node):
        for t in node.targets:
            self._bind(t, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self._bind(node.target, node.value)
        self.generic_visit(node)

    def visit_NamedExpr(self, node):
        self._bind(node.target, node.value)
        self.generic_visit(node)

    def visit_For(self, node):
        self._bind_each(node.target, node.iter)
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_ListComp(self, node):
        for g in node.generators:                          # the loops bind before the item is read
            self._bind_each(g.target, g.iter)
        self.generic_visit(node)

    visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_ListComp

    def visit_Import(self, node):
        for a in node.names:
            if any(a.name == m or a.name.startswith(m + ".") for m in NET_MODULES):
                self.primitives[(self.name, self.where[-1], f"import {a.name}")] += 1

    def visit_ImportFrom(self, node):
        mod = node.module or ""
        if node.level == 0 and any(mod == m or mod.startswith(m + ".") for m in NET_MODULES):
            self.primitives[(self.name, self.where[-1], f"from {node.module} import")] += 1

    def visit_Call(self, node):
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
        if name in PRIMITIVES:
            self.primitives[(self.name, self.where[-1], ast.unparse(f))] += 1
        if isinstance(f, ast.Attribute) and f.attr in SENDS:
            recv = f.value
            if self._is_driver(recv):
                self.sends[(self.name, self.where[-1], ast.unparse(f))] += 1
        self.generic_visit(node)


def scan(name: str, source: str) -> _Scan:
    s = _Scan(name)
    s.visit(ast.parse(source))
    return s


def found() -> tuple[Counter, Counter]:
    """(primitives outside drivers.py, driver sends outside outputs.py and drivers.py), over all of lightdesk/."""
    prims, sends = Counter(), Counter()
    for path in sorted(DESK.rglob("*.py")):
        name = path.relative_to(DESK).as_posix()
        s = scan(name, path.read_text(encoding="utf-8"))
        if name != WIRE:
            prims += s.primitives
        if name not in (WIRE, TICK):
            sends += s.sends
    return prims, sends


class SingleWriter(unittest.TestCase):
    def test_only_the_drivers_touch_the_network_for_lights(self):
        prims, _ = found()
        offenders = sorted({k for k in prims if k[0] not in NOT_LIGHTS})
        self.assertEqual(offenders, [], "network or serial code outside drivers.py: lights are sent to only "
                                        "through the output path (outputs.py -> drivers.py)")

    def test_only_the_output_tick_makes_drivers_send(self):
        _, sends = found()
        extra = {k: v - KNOWN_EXCEPTIONS[k] for k, v in sends.items() if v > KNOWN_EXCEPTIONS[k]}
        self.assertEqual(extra, {}, "a driver made to send outside the output tick (outputs.py): send through it")

    def test_the_lists_only_shrink(self):
        """An exception that no longer happens comes off its list, so it can't creep back."""
        prims, sends = found()
        stale = {k: v - sends[k] for k, v in KNOWN_EXCEPTIONS.items() if sends[k] < v}
        self.assertEqual(stale, {}, "take these off KNOWN_EXCEPTIONS: they're gone")
        unused = sorted(m for m in NOT_LIGHTS if not any(k[0] == m for k in prims))
        self.assertEqual(unused, [], "take these off NOT_LIGHTS: they no longer use the network")

    def test_the_scan_sees_a_new_writer(self):
        """The scan itself works: a light sent to from the engine, directly or through a name, is caught."""
        src = ("import socket\nclass Engine:\n    def tick(self, light):\n        light.driver.apply(1)\n"
               "        drv = light.driver\n        drv.send_frame(2)\n        socket.socket().sendto(b'', ('x', 1))\n")
        s = scan("engine.py", src)
        self.assertEqual(s.sends, Counter({("engine.py", "tick", "light.driver.apply"): 1,
                                           ("engine.py", "tick", "drv.send_frame"): 1}))
        self.assertIn(("engine.py", "<module>", "import socket"), s.primitives)
        self.assertIn(("engine.py", "tick", "socket.socket().sendto"), s.primitives)

    def test_the_scan_sees_other_ways_to_name_a_driver(self):
        """An annotated name, a walrus, a loop over drivers, a comprehension and a parameter are all caught."""
        src = ("def a(l):\n    d: object = l.driver\n    d.apply(1)\n"
               "def b(l):\n    if (d := l.driver):\n        d.stop()\n"
               "def c(ls):\n    for d in (l.driver for l in ls):\n        d.send_frame(1)\n"
               "def e(ls):\n    [d.start() for d in [l.driver for l in ls]]\n"
               "def f(drv):\n    drv.send_pixels(1)\n")
        s = scan("engine.py", src)
        self.assertEqual(sorted(w for _, w, _ in s.sends), ["a", "b", "c", "e", "f"])


if __name__ == "__main__":
    unittest.main()
