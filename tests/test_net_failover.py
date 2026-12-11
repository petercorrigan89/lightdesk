"""The cable-first, Wi-Fi-backup switch (scripts/pi/net-failover.sh): it drops to Wi-Fi when the cable fails or
flaps, and only goes back to the cable after minutes of it being steady. Drives the script's own check() with
stand-ins for the network (no real network is touched). Needs bash: skipped on the Windows laptop, run on the Pi and
on GitHub."""
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).absolute().parent.parent / "scripts" / "pi" / "net-failover.sh"
GOOD, BAD = 100, 1000


def run(steps, steady_s=180):
    """steps: list of (seconds, carrier 0/1, has_address, router_answers[, bash run just before the check]). Returns the cable's metric after each
    check (None: no address) and the log lines."""
    lines = ["set -u", f"NET_FAILOVER_NO_LOOP=1 NET_STEADY_S={steady_s} source '{SCRIPT.as_posix()}'",
             f"M={GOOD}",                       # the metric NetworkManager gives the cable when it has an address
             "now() { echo $T; }", "carrier() { echo $C; }",
             'live_metric() { [ "$A" = 1 ] && echo $M; }',
             'router_answers() { [ "$R" = 1 ]; }',
             'PF=0',                            # PF=1: nmcli fails
             'prefer() { [ "$PF" = 1 ] && return 1; M=$1; echo "LOG $2"; }']
    for t, c, a, r, *extra in steps:
        if extra:
            lines.append(extra[0])           # something NetworkManager (or nmcli) does just before this check
        # Losing the address resets the metric: when it comes back NetworkManager puts the cable in front again.
        lines.append(f'T={t} C={c} A={a} R={r}; [ "$A" = 0 ] && M={GOOD}; check; '
                     f'if [ "$A" = 1 ]; then echo "M $M"; else echo "M -"; fi')
    out = subprocess.run(["bash", "-c", "\n".join(lines)], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    metrics, logs = [], []
    for line in out.stdout.splitlines():
        if line.startswith("M "):
            v = line[2:]
            metrics.append(None if v == "-" else int(v))
        elif line.startswith("LOG "):
            logs.append(line[4:])
    return metrics, logs


def good(t0, t1, every=3):
    return [(t, 1, 1, 1) for t in range(t0, t1, every)]


@unittest.skipUnless(sys.platform == "linux", "needs bash on Linux")
class NetFailover(unittest.TestCase):
    def test_a_working_cable_at_boot_is_used_straight_away(self):
        metrics, logs = run(good(0, 60))
        self.assertEqual(set(metrics), {GOOD})
        self.assertEqual(logs, [])

    def test_a_slow_first_address_at_boot_is_no_flap(self):
        metrics, logs = run([(0, 1, 0, 0), (3, 1, 0, 0)] + good(6, 30))
        self.assertEqual(metrics[-1], GOOD)
        self.assertEqual(logs, [])

    def test_a_dead_router_moves_to_wifi_after_three_misses(self):
        steps = good(0, 30) + [(30, 1, 1, 0), (33, 1, 1, 0), (36, 1, 1, 0)]
        metrics, _ = run(steps)
        self.assertEqual(metrics[-3:], [GOOD, GOOD, BAD])

    def test_back_on_the_cable_only_after_three_steady_minutes(self):
        steps = good(0, 30) + [(30, 1, 1, 0), (33, 1, 1, 0), (36, 1, 1, 0)] + good(39, 39 + 200)
        metrics, logs = run(steps)
        back = [i for i, m in enumerate(metrics) if i > 12 and m == GOOD]
        self.assertTrue(back, "never went back to the cable")
        self.assertGreaterEqual(steps[back[0]][0] - 39, 180)
        self.assertIn("back on the cable", logs[-1])

    def test_one_miss_starts_the_wait_again(self):
        steps = (good(0, 30) + [(30, 1, 1, 0), (33, 1, 1, 0), (36, 1, 1, 0)] + good(39, 150)
                 + [(150, 1, 1, 0)] + good(153, 153 + 200))
        metrics, _ = run(steps)
        first_back = next(steps[i][0] for i, m in enumerate(metrics) if i > 12 and m == GOOD)
        self.assertGreaterEqual(first_back - 153, 180)

    def test_a_dhcp_flap_keeps_the_room_on_wifi(self):
        # The 16 Nov fault: the address drops and comes back; NetworkManager would put the cable straight back in front.
        steps = good(0, 30) + [(30, 1, 0, 0), (33, 1, 0, 0)] + good(36, 90) + [(90, 1, 0, 0)] + good(93, 93 + 200)
        metrics, logs = run(steps)
        self.assertEqual(metrics[steps.index((36, 1, 1, 1))], BAD)      # held behind the Wi-Fi as soon as it's back
        for (t, *_), m in zip(steps, metrics):
            if 36 <= t < 93 + 180 and m is not None:
                self.assertEqual(m, BAD, f"back on a flapping cable at {t} s")
        self.assertEqual(metrics[-1], GOOD)                                # and back once steady for 3 minutes
        self.assertTrue(any("dropped and came back" in line for line in logs))

    def test_a_replug_after_working_waits_too(self):
        steps = good(0, 30) + [(30, 0, 0, 0), (33, 0, 0, 0)] + good(36, 36 + 200)
        metrics, _ = run(steps)
        self.assertEqual(metrics[steps.index((36, 1, 1, 1))], BAD)
        self.assertEqual(metrics[-1], GOOD)

    def test_a_flap_between_two_checks_is_caught(self):
        # The address dropped and came back between checks (or NetworkManager reapplied the cable): its metric is
        # back at 100 though the script chose 1000. Held back again, and the 3-minute wait starts again.
        steps = (good(0, 30) + [(30, 1, 1, 0), (33, 1, 1, 0), (36, 1, 1, 0)] + good(39, 120)
                 + [(120, 1, 1, 1, f"M={GOOD}")] + good(123, 123 + 200))
        metrics, _ = run(steps)
        self.assertEqual(metrics[steps.index((120, 1, 1, 1, f"M={GOOD}"))], BAD)
        first_back = next(steps[i][0] for i, m in enumerate(metrics) if i > 12 and m == GOOD)
        self.assertGreaterEqual(first_back - 120, 180)

    def test_a_failed_demotion_is_tried_again(self):
        steps = good(0, 30) + [(30, 1, 0, 0), (33, 1, 1, 1, "PF=1"), (36, 1, 1, 1), (39, 1, 1, 1, "PF=0")] + good(42, 60)
        metrics, _ = run(steps)
        self.assertEqual(metrics[steps.index((33, 1, 1, 1, "PF=1"))], GOOD)   # nmcli failed: still in front
        self.assertEqual(metrics[steps.index((39, 1, 1, 1, "PF=0"))], BAD)    # tried again until it worked
        self.assertEqual(metrics[-1], BAD)

    def test_the_wait_is_timed_by_the_uptime(self):
        text = SCRIPT.read_text()
        self.assertIn("/proc/uptime", text)
        self.assertNotIn("date +%s", text)


if __name__ == "__main__":
    unittest.main()
