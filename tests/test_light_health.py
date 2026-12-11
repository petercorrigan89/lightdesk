"""Light health (lightdesk/health.py): lights that keep dropping off the network or have gone are flagged on the phone
and emailed to Peter once per change, a few a day at most (16 Nov 2026: the Govee bulbs dropped off ~25 times an hour
and nothing told him). Plus the desk's wiring: the drivers' online flag, the phone's snapshot, the email hand-off, and
the Pi's alert script (Linux only)."""
import asyncio
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from lightdesk import health as h
from lightdesk.files import wait_saved
from lightdesk.drivers import WispDriver, WledE131SunBulb
from tests.helpers import ROOT, DeskCase

T0 = datetime(2026, 11, 16, 13, 0).timestamp()
MIN = 60.0


def tracker(names=("ceiling1", "ceiling2", "hallway2"), saved=None, now=T0):
    t = h.Health(saved)
    t.begin({i: (i.capitalize(), True) for i in names}, now)
    return t


def flap(t, light, times, start, every=5 * MIN):
    """The light drops off and is back a minute later, `times` times, starting at `start`. Returns the last time."""
    now = start
    for _ in range(times):
        t.went(light, False, now)
        t.went(light, True, now + MIN)
        now += every
    return now


class Flags(unittest.TestCase):
    def test_four_drops_in_an_hour_is_flaky_and_says_why(self):
        t = tracker()
        now = flap(t, "ceiling1", 3, T0)
        t.tick(now)
        self.assertEqual(t.state("ceiling1", now), h.OK)
        now = flap(t, "ceiling1", 1, now)
        changed, _, _ = t.tick(now)
        self.assertTrue(changed)
        self.assertEqual(t.state("ceiling1", now), h.FLAKY)
        d = t.describe("ceiling1", now)
        self.assertEqual(d["state"], "flaky")
        self.assertEqual(d["dropsLastHour"], 4)
        self.assertEqual(d["why"], "Dropped off the network 4 times in the last hour")
        self.assertIsNone(t.describe("ceiling2", now))

    def test_flaky_holds_until_the_hour_has_at_most_one_drop(self):
        t = tracker()
        now = flap(t, "ceiling1", 4, T0)          # drops at 0, 5, 10, 15 minutes
        t.tick(now)
        self.assertEqual(t.state("ceiling1", now), h.FLAKY)
        t.tick(T0 + 61 * MIN)                     # two left in the hour: still flaky
        self.assertEqual(t.state("ceiling1", T0 + 61 * MIN), h.FLAKY)
        t.tick(T0 + 71 * MIN)                     # one left: steady again
        self.assertEqual(t.state("ceiling1", T0 + 71 * MIN), h.OK)

    def test_missing_after_ten_minutes_not_before(self):
        t = tracker()
        t.went("hallway2", False, T0)
        t.tick(T0 + 9 * MIN)
        self.assertEqual(t.state("hallway2", T0 + 9 * MIN), h.OK)
        changed, _, _ = t.tick(T0 + 10 * MIN)
        self.assertTrue(changed, "the phone hears when it turns missing, with no new drop")
        self.assertEqual(t.state("hallway2", T0 + 10 * MIN), h.MISSING)
        self.assertEqual(t.why("hallway2", T0 + 25 * MIN), "Not answering since 13:00", "a fixed time, never stale")
        self.assertEqual(t.why("hallway2", T0 + 20 * 3600), "Not answering since 16 Nov 13:00")
        t.went("hallway2", True, T0 + 30 * MIN)
        self.assertEqual(t.state("hallway2", T0 + 30 * MIN), h.OK)

    def test_changes_before_the_desk_is_up_are_not_drops(self):
        t = h.Health()
        t.went("ceiling1", False, T0)             # (not begun: the desk finding its lights at startup)
        t.begin({"ceiling1": ("Ceiling 1", False)}, T0)
        self.assertEqual(t.lights["ceiling1"].drops, [])
        t.went("ceiling1", True, T0 + 5)
        t.went("ceiling1", True, T0 + 6)          # (the same again is no change)
        self.assertEqual(t.lights["ceiling1"].drops, [])


class Emails(unittest.TestCase):
    def step(self, t, now):
        changed, email, summary = t.tick(now)
        return email

    def test_one_email_for_lights_going_one_after_another_then_one_when_clear(self):
        t = tracker()
        flap(t, "ceiling1", 4, T0)
        flap(t, "ceiling2", 4, T0 + 2 * MIN)
        self.assertIsNone(self.step(t, T0 + 18 * MIN), "flaky, but waiting HOLD so the others join")
        email = self.step(t, T0 + 23 * MIN)
        self.assertIsNotNone(email)
        self.assertFalse(email["all_clear"])
        self.assertIn("Ceiling1 dropping off", email["subject"])
        self.assertIn("Ceiling2 dropping off", email["subject"])
        self.assertIn("Ceiling1: dropped off the network 4 times in the last hour.", email["body"])
        self.assertIn("Deco", email["body"])
        self.assertIsNone(self.step(t, T0 + 24 * MIN), "nothing while one is being sent")
        t.sent(email, True, T0 + 24 * MIN)
        for m in range(25, 70, 5):
            self.assertIsNone(self.step(t, T0 + m * MIN), f"the same problem isn't emailed again ({m} min)")
        self.assertIsNone(self.step(t, T0 + 80 * MIN), "clear, but waiting HOLD")
        email = self.step(t, T0 + 86 * MIN)
        self.assertTrue(email["all_clear"])
        self.assertEqual(email["subject"], "Lights: all answering again")
        self.assertIn("Ceiling1 is steady again", email["body"])
        t.sent(email, True, T0 + 86 * MIN)
        self.assertEqual(t.reported, {})
        self.assertIsNone(self.step(t, T0 + 120 * MIN))

    def test_a_light_that_just_stopped_answering_is_never_in_an_all_clear(self):
        """23 Nov, 17:26: Island 2 stopped answering, the desk looked for it at once, and that same check emailed
        "all answering again" (a light gone for under 10 minutes counted as fine)."""
        t = tracker()
        flap(t, "ceiling1", 4, T0)
        flap(t, "ceiling2", 4, T0 + 2 * MIN)
        t.tick(T0 + 18 * MIN)
        email = self.step(t, T0 + 23 * MIN)
        t.sent(email, True, T0 + 24 * MIN)
        self.assertIsNone(self.step(t, T0 + 80 * MIN), "both clear, waiting HOLD")
        t.went("ceiling1", False, T0 + 86 * MIN)          # gone just as the clear email falls due
        email = self.step(t, T0 + 86 * MIN)
        self.assertFalse(email["all_clear"])
        self.assertEqual(email["subject"], "Lights: Ceiling2 fine again")
        self.assertIn("Not answering right now: Ceiling1.", email["body"])
        self.assertNotIn("ceiling1", email["states"], "its change waits until it answers or turns missing")
        t.sent(email, True, T0 + 86 * MIN)
        self.assertEqual(t.reported, {"ceiling1": h.FLAKY})
        t.went("ceiling1", True, T0 + 88 * MIN)            # back (its change already waited HOLD)
        email = self.step(t, T0 + 88 * MIN)
        self.assertTrue(email["all_clear"])
        self.assertEqual(email["subject"], "Lights: Ceiling1 is fine again")
        self.assertNotIn("Not answering", email["body"])

    def test_a_blip_inside_the_hold_sends_nothing(self):
        t = tracker()
        t.went("hallway2", False, T0)
        self.step(t, T0 + 10 * MIN)               # missing ...
        t.went("hallway2", True, T0 + 12 * MIN)   # ... and back before the email was due
        self.assertIsNone(self.step(t, T0 + 16 * MIN))
        self.assertIsNone(self.step(t, T0 + 30 * MIN))

    def test_missing_and_still_wrong_lines(self):
        t = tracker()
        flap(t, "ceiling1", 4, T0)
        self.step(t, T0 + 20 * MIN)
        email = self.step(t, T0 + 30 * MIN)
        t.sent(email, True, T0 + 30 * MIN)
        t.went("hallway2", False, T0 + 31 * MIN)
        self.step(t, T0 + 41 * MIN)
        email = self.step(t, T0 + 46 * MIN)
        self.assertEqual(email["subject"], "Lights: Hallway2 missing")
        self.assertIn("Hallway2: not answering since 13:31.", email["body"])
        self.assertIn("Still not right: Ceiling1 (dropped off the network", email["body"])
        self.assertFalse(email["all_clear"])

    def test_most_lights_at_once_points_at_the_network(self):
        t = tracker()
        for i in ("ceiling1", "ceiling2", "hallway2"):
            t.went(i, False, T0)
        self.step(t, T0 + 10 * MIN)
        email = self.step(t, T0 + 16 * MIN)
        self.assertIn("most likely the network", email["body"])

    def test_a_failed_send_is_tried_again_later(self):
        t = tracker()
        flap(t, "ceiling1", 4, T0)
        self.step(t, T0 + 20 * MIN)
        email = self.step(t, T0 + 30 * MIN)
        t.sent(email, False, T0 + 30 * MIN)
        self.assertIsNone(self.step(t, T0 + 35 * MIN))
        again = self.step(t, T0 + 41 * MIN)
        self.assertEqual(again["subject"], email["subject"])

    def test_a_broken_setup_backs_off_to_every_two_hours(self):
        t = tracker()
        t.went("hallway2", False, T0)
        now = T0 + 10 * MIN
        self.step(t, now)
        now += 6 * MIN
        gaps, last = [], None
        while len(gaps) < 6:
            e = self.step(t, now)
            if e:
                if last is not None:
                    gaps.append(round((now - last) / MIN))
                last = now
                t.sent(e, False, now)
            now += MIN
        self.assertEqual(gaps, [10, 20, 40, 80, 120, 120])
        t.sent(self.step(t, now + 120 * MIN), True, now + 120 * MIN)
        self.assertEqual(t.failures, 0, "a send that works starts the count again")

    def test_daily_cap(self):
        t = tracker()
        now, sent = T0, 0
        for _ in range(h.DAILY_CAP + 3):          # missing, back, missing, back ...
            t.went("hallway2", False, now)
            self.step(t, now + 10 * MIN)
            e = self.step(t, now + 16 * MIN)
            if e:
                sent += 1
                t.sent(e, True, now + 16 * MIN)
                last = e
            t.went("hallway2", True, now + 17 * MIN)
            self.step(t, now + 17 * MIN)
            e = self.step(t, now + 23 * MIN)
            if e:
                sent += 1
                t.sent(e, True, now + 23 * MIN)
                last = e
            now += 25 * MIN
        self.assertEqual(sent, h.DAILY_CAP)
        self.assertIn("the most it sends in a day", last["body"])
        tomorrow = datetime(2026, 11, 17, 9, 0).timestamp()
        t.went("hallway2", False, tomorrow)
        self.step(t, tomorrow + 10 * MIN)
        self.assertIsNotNone(self.step(t, tomorrow + 16 * MIN), "a new day sends again")


class Keeping(unittest.TestCase):
    def test_a_restart_keeps_the_drops_and_does_not_email_the_same_problem_again(self):
        t = tracker()
        flap(t, "ceiling1", 5, T0)
        t.tick(T0 + 25 * MIN)
        e = t.tick(T0 + 30 * MIN)[1]
        t.sent(e, True, T0 + 30 * MIN)
        saved = t.to_save(T0 + 31 * MIN, force=True)
        self.assertEqual(saved["reported"], {"ceiling1": "flaky"})
        t2 = tracker(saved=saved, now=T0 + 32 * MIN)
        self.assertEqual(t2.state("ceiling1", T0 + 32 * MIN), h.FLAKY, "the hour's drops survive the restart")
        for m in (33, 40, 50):
            self.assertIsNone(t2.tick(T0 + m * MIN)[1])

    def test_a_restart_while_a_light_is_missing_keeps_it_missing(self):
        t = tracker()
        t.went("hallway2", False, T0)
        t.tick(T0 + 10 * MIN)
        t.sent(t.tick(T0 + 16 * MIN)[1], True, T0 + 16 * MIN)
        saved = t.to_save(T0 + 20 * MIN, force=True)
        restart = T0 + 21 * MIN
        t2 = h.Health(saved)
        t2.begin({"ceiling1": ("Ceiling1", True), "ceiling2": ("Ceiling2", True), "hallway2": ("Hallway2", False)},
                 restart)
        self.assertEqual(t2.state("hallway2", restart), h.MISSING, "the phone keeps its marker")
        self.assertEqual(t2.why("hallway2", restart), "Not answering since 13:00")
        for m in (22, 30, 40, 60):
            self.assertIsNone(t2.tick(T0 + m * MIN)[1], f"no false 'fine again', no second 'missing' ({m} min)")
        t2.went("hallway2", True, T0 + 61 * MIN)
        t2.tick(T0 + 61 * MIN)
        email = t2.tick(T0 + 67 * MIN)[1]
        self.assertEqual(email["subject"], "Lights: Hallway2 is fine again")
        self.assertIn("Hallway2 is answering again.", email["body"])

    def test_an_older_save_without_outage_times_still_keeps_a_missing_light_missing(self):
        saved = {"reported": {"hallway2": "missing"}}      # (no "down": saved before outage times were kept)
        t2 = h.Health(saved)
        t2.begin({"hallway2": ("Hallway2", False), "ceiling1": ("Ceiling1", True)}, T0)
        self.assertEqual(t2.state("hallway2", T0), h.MISSING)
        t2.tick(T0 + MIN)
        self.assertIsNone(t2.tick(T0 + 7 * MIN)[1])

    def test_a_light_offline_but_not_yet_missing_is_never_called_fine(self):
        t = tracker()
        t.went("hallway2", False, T0)
        t.tick(T0 + 10 * MIN)
        t.sent(t.tick(T0 + 16 * MIN)[1], True, T0 + 16 * MIN)
        t.lights["hallway2"].down_since = T0 + 17 * MIN     # (its outage clock started again, as a restart would)
        t.tick(T0 + 18 * MIN)
        self.assertIsNone(t.tick(T0 + 25 * MIN)[1])

    def test_a_missing_light_that_blinks_back_keeps_its_marker_and_line(self):
        t = tracker()
        t.went("hallway2", False, T0)
        t.tick(T0 + 10 * MIN)
        t.sent(t.tick(T0 + 16 * MIN)[1], True, T0 + 16 * MIN)
        t.went("hallway2", True, T0 + 20 * MIN)           # back for a moment ...
        t.went("hallway2", False, T0 + 20.5 * MIN)        # ... and gone again
        now = T0 + 22 * MIN
        t.tick(now)
        self.assertEqual(t.describe("hallway2", now)["state"], "missing", "the phone keeps its marker")
        self.assertEqual(t.why("hallway2", now), "Not answering since 13:20")
        flap(t, "ceiling1", 4, now)                       # another light's email lists it properly
        t.tick(now + 20 * MIN)
        email = t.tick(now + 26 * MIN)[1]
        self.assertIn("Still not right: Hallway2 (not answering since 13:20).", email["body"])

    def test_a_restart_soon_after_the_outage_began_keeps_it_missing(self):
        t = h.Health({"reported": {"hallway2": "missing"}, "down": {"hallway2": T0 - 2 * MIN}})
        t.begin({"hallway2": ("Hallway2", False)}, T0)
        self.assertEqual(t.state("hallway2", T0), h.MISSING)
        self.assertEqual(t.why("hallway2", T0), "Not answering since 12:50")

    def test_retries_never_overflow(self):
        t = tracker()
        t.failures = 5000
        t.sent({"states": {}}, False, T0)
        self.assertEqual(t.retry_at, T0 + h.RETRY_MAX)

    def test_saves_are_spaced_out(self):
        t = tracker()
        t.went("ceiling1", False, T0)
        self.assertIsNotNone(t.to_save(T0))
        t.went("ceiling1", True, T0 + 5)
        self.assertIsNone(t.to_save(T0 + 10), "not again within a minute")
        self.assertIsNotNone(t.to_save(T0 + 10, force=True))
        self.assertIsNone(t.to_save(T0 + 200), "nothing new")

    def test_damaged_save_is_ignored(self):
        t = tracker(saved={"drops": "nonsense", "reported": [1], "sent_count": "x"})
        self.assertEqual(t.reported, {})
        self.assertEqual(t.sent_count, 0)


class Summary(unittest.TestCase):
    def test_a_line_a_day_with_yesterdays_drops(self):
        t = tracker()
        flap(t, "ceiling1", 3, T0)
        flap(t, "hallway2", 1, T0)
        self.assertIsNone(t.tick(T0 + 15 * MIN)[2])
        morning = datetime(2026, 11, 17, 0, 5).timestamp()
        line = t.tick(morning)[2]
        self.assertEqual(line, "Light health 2026-11-16: drops off the network: Ceiling1 3, Hallway2 1; the rest steady")
        self.assertIsNone(t.tick(morning + MIN)[2], "once a day")
        line = t.tick(datetime(2026, 11, 18, 0, 5).timestamp())[2]
        self.assertEqual(line, "Light health 2026-11-17: every light steady, no drops")


class Drivers(unittest.TestCase):
    def test_the_online_flag_tells_each_change_once(self):
        drv = WledE131SunBulb({"ip": "10.0.0.1"}, None)
        self.addCleanup(drv.sock.close)            # (it opened its own socket)
        told = []
        drv.on_online = told.append
        drv.online = True
        drv.online = False
        drv.online = False
        drv.online = True
        self.assertEqual(told, [False, True])

    def test_the_wisp_starts_offline_without_telling(self):
        drv = WispDriver({})
        self.assertFalse(drv.online)


class OnTheDesk(DeskCase):
    def test_a_missing_light_shows_on_the_phone_and_goes_to_the_log(self):
        d = self.desk
        lid = next(iter(d.lights))
        d.health.begin({i: (l.name, True) for i, l in d.lights.items()}, T0)
        with mock.patch("lightdesk.desk.time.time", return_value=T0):
            d.lights[lid].driver.online = False
        self.assertEqual(d.health.lights[lid].drops, [T0])
        sent = []

        async def run():
            with mock.patch("lightdesk.desk.time.time", return_value=T0 + 11 * MIN):
                d._health_check()
            snap = {l["id"]: l for l in d.snapshot(include_palettes=False)["lights"]}
            self.assertEqual(snap[lid]["health"]["state"], "missing")
            self.assertNotIn("health", snap[next(i for i in d.lights if i != lid)])
            with mock.patch("lightdesk.desk.time.time", return_value=T0 + 17 * MIN), \
                    mock.patch.object(d, "_send_alert", side_effect=lambda *a: sent.append(a) or True):
                d._health_check()
                await d._health_task
        asyncio.run(run())
        self.assertEqual(len(sent), 1)
        self.assertIn(d.lights[lid].name, sent[0][0])
        self.assertTrue(wait_saved(5))       # (the save has reached the file)
        self.assertTrue((Path(self.dir.name) / "health.json").exists())

    def test_a_change_from_another_thread_goes_through_the_desk_loop(self):
        d = self.desk
        lid = next(iter(d.lights))

        async def run():
            d._health_loop, d._health_thread = asyncio.get_running_loop(), threading.get_ident()
            d.health.begin({i: (l.name, True) for i, l in d.lights.items()}, time.time())
            t = threading.Thread(target=lambda: setattr(d.lights[lid].driver, "online", False))
            t.start()
            t.join()
            self.assertEqual(d.health.lights[lid].drops, [], "not from the other thread itself")
            await asyncio.sleep(0)
            self.assertEqual(len(d.health.lights[lid].drops), 1)
        asyncio.run(run())

    def test_health_report_for_the_api(self):
        d = self.desk
        d.health.begin({i: (l.name, True) for i, l in d.lights.items()}, time.time())
        lid = next(iter(d.lights))
        d.lights[lid].driver.online = False
        rows = {r["id"]: r for r in d.health_report()["lights"]}
        self.assertEqual(set(rows), set(d.lights))
        self.assertEqual(rows[lid]["dropsLastHour"], 1)
        self.assertFalse(rows[lid]["online"])
        self.assertIsNone(rows[lid]["health"], "one drop isn't a flag")

    def test_every_test_desk_has_alerts_off(self):
        self.assertEqual(os.environ.get("LIGHTDESK_NO_ALERTS"), "1")
        (Path(self.dir.name) / ".git").mkdir()
        with mock.patch.object(self.desk, "ALERTS_CLONE", Path(self.dir.name)), \
                mock.patch("asyncio.create_subprocess_exec") as run, self.assertLogs("lightdesk", "INFO"):
            self.assertTrue(asyncio.run(self.desk._send_alert("Lights: test", "body\n", False)))
        run.assert_not_called()

    def test_without_the_alerts_folder_it_only_logs(self):
        with self.assertLogs("lightdesk", "INFO") as logs:
            ok = asyncio.run(self.desk._send_alert("Lights: Hallway 2 missing", "Hallway 2: gone.\n", False))
        self.assertTrue(ok)
        self.assertTrue(any("only logged" in m for m in logs.output))


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class AlertScript(unittest.TestCase):
    """scripts/pi/pi-alert.sh against a throwaway project: it writes ALERT.md on the alerts branch and pushes it."""
    SCRIPT = ROOT / "scripts" / "pi" / "pi-alert.sh"

    def git(self, *args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        top = Path(folder.name)
        self.remote = top / "remote.git"
        self.git("init", "-q", "--bare", "-b", "alerts", str(self.remote), cwd=top)
        seed = top / "seed"
        self.git("clone", "-q", str(self.remote), str(seed), cwd=top)
        (seed / "README.md").write_text("alerts\n", encoding="utf-8")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m",
                 "Start", cwd=seed)
        self.git("push", "-q", "origin", "HEAD:alerts", cwd=seed)
        self.clone = top / "alerts"
        self.git("clone", "-q", "--branch", "alerts", str(self.remote), str(self.clone), cwd=top)
        self.env = {**os.environ, "ALERTS": str(self.clone), "KEY": str(top / "no-key")}

    def run_alert(self, *args, body="Hallway 2: not answering for 12 minutes.\n", env=None):
        return subprocess.run(["sh", str(self.SCRIPT), *args], input=body, env=env or self.env, capture_output=True,
                              text=True, timeout=60)

    def test_it_pushes_the_alert(self):
        r = self.run_alert("problem", "Lights: Hallway 2 missing\nsecond line")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = self.git("show", "alerts:ALERT.md", cwd=self.remote)
        self.assertEqual(text, "kind: problem\nsubject: Lights: Hallway 2 missing second line\n\n"
                               "Hallway 2: not answering for 12 minutes.\n")
        self.assertEqual(self.git("log", "-1", "--format=%s", "alerts", cwd=self.remote).strip(),
                         "Lights: Hallway 2 missing second line")
        r = self.run_alert("clear", "Lights: all answering again", body="Hallway 2 is answering again.\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("kind: clear", self.git("show", "alerts:ALERT.md", cwd=self.remote))

    def test_it_refuses_without_setup_or_with_a_wrong_kind(self):
        self.assertEqual(self.run_alert("problem", "x", env={**self.env, "ALERTS": "/nonexistent"}).returncode, 3)
        self.assertEqual(self.run_alert("other", "x").returncode, 2)


if __name__ == "__main__":
    unittest.main()
