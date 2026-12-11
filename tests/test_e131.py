"""The E1.31 bulb path (WledE131SunBulb): a WLED bulb with "protocol": "e131" in lights.json is streamed WLED's DMX
mode 5 (Multi DRGB, 10 slots: a dimmer and three pixels). The profile picks the driver, the packet is E1.31's, and on
the output tick an E1.31 bulb keeps its beat beside the bar's DDP while another light is gone. Mode 5 in depth (its
frames, fallback state and the virtual room's bulb) is tests/test_e131_mode5.py.

No lights contacted, nothing heard, a fake clock.

Run: .venv/Scripts/python.exe -m unittest tests.test_e131
"""
import asyncio
import tempfile
import unittest
from unittest import mock

from lightdesk import drivers
from lightdesk import outputs as outputs_mod
from lightdesk.drivers import E131_PORT, Output, WledDriver, WledE131SunBulb, e131_packet
from lightdesk.profiles import build
from tests.helpers import real_desk
from tests.test_outputs import FakeNet
from tools.virtual_room import capture

IP = "192.0.2.10"
CFG = {"name": "Test bulb", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP, "protocol": "e131"}


class Sock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((bytes(data), addr))
        return len(data)

    def close(self):
        pass


async def direct(fn, *args):
    """drivers.http without the pool: the call made here, at once."""
    return fn(*args)


class Profile(unittest.TestCase):
    def test_the_profile_decides_the_driver(self):
        p = build(CFG)
        self.assertEqual((p.kind, p.protocol), ("bulb", "e131"))
        self.assertIs(p.driver, WledE131SunBulb)
        plain = build({"name": "B", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP})
        self.assertIs(plain.driver, WledE131SunBulb)   # every bulb is E1.31

    def test_only_a_bulb_takes_e131(self):
        with self.assertRaises(ValueError):
            build({"name": "Bar", "driver": "wled", "ip": IP, "pixels": 10, "protocol": "e131"})
        with self.assertRaises(ValueError):
            build({"name": "B", "driver": "wled", "ip": IP, "protocol": "artnet"})


class Packet(unittest.TestCase):
    def test_header_universe_priority_and_slots(self):
        slots = WledE131SunBulb.slots(10, (20, 30, 40, 50, 60))
        p = e131_packet(slots, 7)
        self.assertEqual(len(p), 126 + 10)
        self.assertEqual(p[0:4], bytes([0x00, 0x10, 0x00, 0x00]))                       # preamble, postamble
        self.assertEqual(p[4:16], b"ASC-E1.17\0\0\0")
        self.assertEqual(int.from_bytes(p[16:18], "big"), 0x7000 | (len(p) - 16))     # root flags and length
        self.assertEqual(int.from_bytes(p[18:22], "big"), 4)                           # root vector: data
        self.assertEqual(p[22:38], drivers.E131_CID)
        self.assertEqual(int.from_bytes(p[38:40], "big"), 0x7000 | (len(p) - 38))     # framing layer
        self.assertEqual(int.from_bytes(p[40:44], "big"), 2)
        self.assertTrue(p[44:108].startswith(b"LightDesk\0"))
        self.assertEqual(p[108], 100)                                                  # priority
        self.assertEqual(p[111], 7)                                                    # sequence
        self.assertEqual(int.from_bytes(p[113:115], "big"), 1)                         # universe
        self.assertEqual(int.from_bytes(p[115:117], "big"), 0x7000 | (len(p) - 115))  # DMP layer
        self.assertEqual((p[117], p[118]), (2, 0xA1))
        self.assertEqual(int.from_bytes(p[121:123], "big"), 1)                         # address increment
        self.assertEqual(int.from_bytes(p[123:125], "big"), 11)                        # start code + 10 slots
        self.assertEqual(p[125], 0)                                                    # start code
        self.assertEqual(p[126:], slots)
        self.assertEqual(capture._e131_slots(p), (1, slots))                           # the virtual room reads it


    def test_one_packet_a_frame_and_the_sequence_wraps(self):
        sock = Sock()
        drv = WledE131SunBulb(dict(CFG), sock=sock)
        drv.keep_alive = 0.0                                                          # (every frame goes)
        with mock.patch.object(drivers, "record_bulb"), mock.patch.object(WledE131SunBulb, "_want_state"):
            for _ in range(300):
                drv.apply(Output(True, 50, rgb=(255, 0, 0)))
        self.assertEqual(len(sock.sent), 300)
        self.assertEqual({addr for _, addr in sock.sent}, {(IP, E131_PORT)})
        seqs = [p[111] for p, _ in sock.sent]
        self.assertEqual(seqs[:3], [1, 2, 3])
        self.assertEqual(seqs[254:258], [255, 0, 1, 2])


class Curve(unittest.TestCase):
    def test_the_curve_and_its_inverse(self):
        light = [drivers.wled_pwm_light(b) for b in range(256)]
        self.assertEqual((light[0], light[255]), (0.0, 1.0))
        self.assertEqual(light, sorted(set(light)))
        self.assertEqual([drivers.wled_pwm_bri(x) for x in light], list(range(256)))
        self.assertEqual((drivers.wled_pwm_bri(0.01), drivers.wled_pwm_bri(0.05)), (23, 68))
        self.assertEqual([capture._pwm_light(b) for b in range(256)], light)       # the virtual room's bulb agrees


class Beside(unittest.TestCase):
    """On the output tick: an E1.31 bulb beside the bar's DDP keeps its beat while another light is gone."""

    def test_steady_while_another_light_is_dead(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = real_desk(self.addCleanup, tmp.name)
        net = FakeNet()
        wled = [l for l in d.lights.values() if isinstance(l.driver, WledDriver)]
        bulbs = [l for l in wled if l.profile.kind == "bulb"]
        self.assertGreaterEqual(len(bulbs), 2)
        e131 = bulbs[0]
        old = e131.driver
        e131.driver = WledE131SunBulb(old.cfg)
        e131.driver.sock.close()
        old.sock.close()
        for light in wled:
            light.driver.sock.close()
            light.driver.sock = net.socket()
            light.driver.online = True
            light.driver.keep_alive = 0.0               # every frame goes: the beat under test is the tick's
        for light in d.lights.values():
            if not isinstance(light.driver, WledDriver):
                light.driver.online = False
        dead = bulbs[1]
        net.gone.add(dead.driver.ip)
        o = d.outputs
        end = net.now + 2.0

        async def go():
            while net.now < end:
                o.tick(net.now)
                net.now = o.frames.next_at(net.now)

        with mock.patch.object(WledE131SunBulb, "_want_state"), \
                mock.patch.object(outputs_mod.log, "warning"):
            asyncio.run(go())
        for light in [l for l in wled if l is not dead]:
            rate = light.profile.rate
            times = net.sent.get(light.driver.ip, [])
            self.assertGreater(len(times), 2, light.name)
            worst = max(b - a for a, b in zip(times, times[1:]))
            self.assertLessEqual(worst, 2 / rate + 1e-9, f"{light.name}: a {worst * 1000:.0f} ms gap")
            self.assertGreaterEqual(len(times), int((times[-1] - times[0]) * rate * 0.95), light.name)
        self.assertGreater(len(net.sent[e131.driver.ip]), 2 * 0.9 * e131.profile.rate)
        self.assertEqual(dead.driver.sock.stuck, FakeNet.BUFFER)


class Pools(unittest.TestCase):
    def test_dead_lights_checks_never_hold_up_a_live_bulbs_post(self):
        """Every health-check worker stuck on a dead light's timeout: a post to a light that answers still goes."""
        import threading
        release = threading.Event()

        async def go() -> bool:
            stuck = [drivers.check_http(release.wait, 5) for _ in range(drivers.CHECK_WORKERS)]
            try:
                return await asyncio.wait_for(drivers.http(lambda: True), 1.0)
            finally:
                release.set()
                await asyncio.gather(*stuck)
        self.assertTrue(asyncio.run(go()))


if __name__ == "__main__":
    unittest.main()
