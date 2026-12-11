"""lightdesk-service-install.sh: the one-time install of the watchdog service file (docs/reference/pi-onto-main.md).
It must refuse, changing nothing, while the live version is from before the watchdog; install the live version's file
and restart the desk under it; leave an unchanged file alone only once the desk runs under it; keep only a file from
before the watchdog as lightdesk.service.before; put the old file back if the desk doesn't come up; and give "the old
file couldn't be put back" (2) and "the desk isn't running" (3) their own exit codes.
Scratch folders, a stand-in systemctl and a stand-in desk on 127.0.0.1 that the real busy check (scripts/pi/desk_busy.py)
asks: no sudo, no real service, no lights, nothing on the house network. Linux only (runs on GitHub)."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "pi" / "lightdesk-service-install.sh"
NEW_UNIT = (ROOT / "scripts" / "pi" / "lightdesk.service").read_text(encoding="utf-8")
OLD_UNIT = "[Unit]\nDescription=old desk\n\n[Service]\nType=simple\nRestart=always\n"

# Stands in for systemctl: logs each call; "show" reads the installed file; "restart" and "daemon-reload" fail while
# their counters (the files FAKE_FAILS, FAKE_RELOAD_FAILS) are above 0, the reloads only after FAKE_RELOAD_PASSES
# have passed. The desk's state (FAKE_STATE: active or failed) follows the last restart; FAKE_NEED_RELOAD says
# whether systemd has read the file in place (a reload clears it).
SYSTEMCTL = textwrap.dedent("""\
    #!/bin/bash
    echo "$*" >> "$FAKE_LOG"
    unit="$LIGHTDESK_UNIT_DIR/lightdesk.service"
    count() { n=$(cat "$1" 2>/dev/null || echo 0); [ "$n" -gt 0 ] && echo $((n - 1)) > "$1"; }
    case "$1" in
      show) key="${3}"; case "$key" in
              Type) t=$(sed -n 's/^Type=//p' "$unit"); echo "${t:-simple}" ;;
              WatchdogUSec) w=$(sed -n 's/^WatchdogSec=//p' "$unit"); echo "${w:-0}s" ;;
              FragmentPath) [ -f "$unit" ] && echo "$unit" ;;
              NeedDaemonReload) cat "$FAKE_NEED_RELOAD" ;;
            esac ;;
      restart) [ -n "${FAKE_RESTART_WAIT:-}" ] && sleep "$FAKE_RESTART_WAIT"
               if count "$FAKE_FAILS"; then echo failed > "$FAKE_STATE"; exit 1; fi; echo active > "$FAKE_STATE" ;;
      daemon-reload) if ! count "$FAKE_RELOAD_PASSES" && count "$FAKE_RELOAD_FAILS"; then exit 1; fi
                     echo no > "$FAKE_NEED_RELOAD" ;;
      is-active) [ "$(cat "$FAKE_STATE")" = active ] || exit 3 ;;
    esac
    exit 0
    """)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only (bash, readlink -f, install)")
class ServiceInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.desk = self.tmp / "lightdesk"
        self.units = self.tmp / "units"
        self.bin = self.tmp / "bin"
        for d in (self.desk / "versions", self.units, self.bin):
            d.mkdir(parents=True)
        (self.units / "lightdesk.service").write_text(OLD_UNIT, encoding="utf-8")
        self.stub("systemctl", SYSTEMCTL)
        self.stub("id", "#!/bin/bash\necho \"${FAKE_UID:-0}\"\n")
        # A stand-in desk for the real busy check (scripts/pi/desk_busy.py) to ask: each /api/<name> answers from
        # fake_desk/<name>.json, or 404 when there's no file. Idle unless a test says otherwise. On 127.0.0.1 only.
        self.fake_desk = self.tmp / "desk"
        self.fake_desk.mkdir()
        fake_desk = self.fake_desk

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                f = fake_desk / (self.path.rsplit("/", 1)[-1] + ".json")
                self.send_response(200 if f.exists() else 404)
                self.end_headers()
                self.wfile.write(f.read_bytes() if f.exists() else b"{}")

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.desk_url = f"http://127.0.0.1:{server.server_address[1]}"
        self.desk_says(**{"colour-test": {"music": False, "running": False, "sunTest": False},
                          "follow-sun-test": {"running": False}, "record-tonight": {"on": False}})
        self.log = self.tmp / "systemctl.log"

    def desk_says(self, **answers):
        for name, answer in answers.items():
            (self.fake_desk / f"{name}.json").write_text(json.dumps(answer), encoding="utf-8")

    def stub(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def version(self, name, watchdog=True, unit=None):
        v = self.desk / "versions" / name
        (v / "lightdesk").mkdir(parents=True)
        (v / "scripts" / "pi").mkdir(parents=True)
        text = unit or (NEW_UNIT if watchdog else OLD_UNIT)
        (v / "scripts" / "pi" / "lightdesk.service").write_text(text, encoding="utf-8")
        if watchdog:
            (v / "lightdesk" / "systemd.py").write_text("", encoding="utf-8")
        link = self.desk / "current"
        if link.is_symlink():
            link.unlink()
        link.symlink_to(Path("versions") / name)

    def run_it(self, fail_restarts=0, uid=0, fail_reloads=0, reload_passes=0, state="active", need_reload="no",
               args=()):
        env = self.env(fail_restarts, uid, fail_reloads, reload_passes, state, need_reload)
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)

    def env(self, fail_restarts=0, uid=0, fail_reloads=0, reload_passes=0, state="active", need_reload="no"):
        files = {"FAKE_FAILS": fail_restarts, "FAKE_RELOAD_FAILS": fail_reloads,
                 "FAKE_RELOAD_PASSES": reload_passes, "FAKE_STATE": state, "FAKE_NEED_RELOAD": need_reload}
        for name, value in files.items():
            (self.tmp / name).write_text(str(value), encoding="ascii")
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "LIGHTDESK_DIR": str(self.desk),
               "LIGHTDESK_UNIT_DIR": str(self.units), "FAKE_LOG": str(self.log), "FAKE_UID": str(uid),
               "LIGHTDESK_URL": self.desk_url,
               **{name: str(self.tmp / name) for name in files}}
        return env

    def installed(self):
        return (self.units / "lightdesk.service").read_text(encoding="utf-8")

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_refuses_while_the_live_version_is_from_before_the_watchdog(self):
        self.version("20261127-205819-7e0ea76", watchdog=False)
        out = self.run_it()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("NOT INSTALLED: the live version (20261127-205819-7e0ea76) is from before the watchdog", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual(self.calls(), [])                      # not even a daemon-reload

    def test_refuses_with_no_live_version(self):
        out = self.run_it()
        self.assertEqual(out.returncode, 1)
        self.assertIn("no live version", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)

    def test_refuses_without_sudo(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it(uid=1000)
        self.assertEqual(out.returncode, 1)
        self.assertIn("Run it with sudo", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)

    def test_installs_the_live_versions_file_and_restarts_under_it(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(self.installed(), NEW_UNIT)
        self.assertEqual((self.desk / "lightdesk.service.before").read_text(encoding="utf-8"), OLD_UNIT)
        calls = self.calls()
        self.assertLess(calls.index("daemon-reload"), calls.index("restart lightdesk"))
        self.assertIn("Done: the desk runs under the watchdog (Type=notify, watchdog 30s)", out.stdout)

    def test_an_unchanged_file_is_left_alone(self):
        self.version("20261201-100000-abcdef1")
        (self.units / "lightdesk.service").write_text(NEW_UNIT, encoding="utf-8")
        out = self.run_it()
        self.assertEqual(out.returncode, 0)
        self.assertIn("Already installed", out.stdout)
        self.assertNotIn("restart lightdesk", self.calls())

    def test_a_desk_that_doesnt_come_up_gets_the_old_file_back(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it(fail_restarts=1)
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("NOT INSTALLED: the old service file is back and the desk is running with it", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual(self.calls().count("restart lightdesk"), 2)

    def test_says_so_loudly_when_even_the_old_file_wont_start(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it(fail_restarts=2)
        self.assertEqual(out.returncode, 3, out.stdout)       # 3, its own code: 2 is the old file not put back
        self.assertIn("THE DESK ISN'T RUNNING", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)

    # Review findings, 30 Nov 2026: each failed before the fix.
    def test_a_later_install_keeps_the_file_from_before_the_watchdog(self):
        self.version("20261201-100000-abcdef1")
        self.assertEqual(self.run_it().returncode, 0)
        changed = NEW_UNIT + "# a later change\n"
        self.version("20261215-100000-1234567", unit=changed)
        out = self.run_it()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(self.installed(), changed)
        self.assertEqual((self.desk / "lightdesk.service.before").read_text(encoding="utf-8"), OLD_UNIT)

    def test_a_failed_reload_puts_the_old_file_back_and_doesnt_restart(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it(fail_reloads=1)
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("NOT INSTALLED: couldn't put the new file in place. The old one is back", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertNotIn("restart lightdesk", self.calls())

    def test_with_no_old_file_a_failed_start_leaves_no_new_file(self):
        (self.units / "lightdesk.service").unlink()
        self.version("20261201-100000-abcdef1")
        out = self.run_it(fail_restarts=1)
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("THE DESK ISN'T RUNNING", out.stdout)
        self.assertFalse((self.units / "lightdesk.service").exists())

    # Review findings on the pull request, 30 Nov 2026: each failed before the fix.
    def test_a_file_in_place_with_the_desk_not_running_under_it_is_restarted_and_checked(self):
        self.version("20261201-100000-abcdef1")
        (self.units / "lightdesk.service").write_text(NEW_UNIT, encoding="utf-8")
        out = self.run_it(state="failed")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertNotIn("Already installed", out.stdout)
        self.assertIn("isn't running under it yet", out.stdout)
        self.assertIn("Done: the desk runs under the watchdog", out.stdout)
        self.assertIn("restart lightdesk", self.calls())

    def test_a_file_in_place_that_systemd_hasnt_read_is_reloaded_first(self):
        self.version("20261201-100000-abcdef1")
        (self.units / "lightdesk.service").write_text(NEW_UNIT, encoding="utf-8")
        out = self.run_it(need_reload="yes")
        self.assertEqual(out.returncode, 0, out.stdout)
        calls = self.calls()
        self.assertLess(calls.index("daemon-reload"), calls.index("restart lightdesk"))

    def test_a_file_in_place_whose_desk_wont_start_goes_back_to_the_kept_old_file(self):
        self.version("20261201-100000-abcdef1")
        (self.units / "lightdesk.service").write_text(NEW_UNIT, encoding="utf-8")
        (self.desk / "lightdesk.service.before").write_text(OLD_UNIT, encoding="utf-8")
        out = self.run_it(state="failed", fail_restarts=1)
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual((self.desk / "lightdesk.service.before").read_text(encoding="utf-8"), OLD_UNIT)

    def test_a_kept_file_with_the_watchdog_is_refused(self):
        self.version("20261201-100000-abcdef1")
        (self.desk / "lightdesk.service.before").write_text(NEW_UNIT, encoding="utf-8")
        out = self.run_it()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("should be the service file from before the watchdog", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual(self.calls(), [])

    def test_a_file_with_the_watchdog_already_isnt_kept_as_the_one_from_before(self):
        self.version("20261201-100000-abcdef1")
        (self.units / "lightdesk.service").write_text(NEW_UNIT + "# an earlier watchdog file\n", encoding="utf-8")
        out = self.run_it()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(self.installed(), NEW_UNIT)
        self.assertFalse((self.desk / "lightdesk.service.before").exists())

    def test_an_old_file_that_cant_be_put_back_has_its_own_exit_code(self):
        self.version("20261201-100000-abcdef1")
        out = self.run_it(fail_restarts=1, reload_passes=1, fail_reloads=1)
        self.assertEqual(out.returncode, 2, out.stdout)
        self.assertIn("THE OLD SERVICE FILE COULDN'T BE PUT BACK", out.stdout)
        self.assertNotIn("THE DESK ISN'T RUNNING", out.stdout)

    # Re-review, 30 Nov 2026: the install takes the Pi's release lock, checks the commit the laptop checked, and
    # survives a dropped connection. Each failed before the fix.
    def deployed(self, commit):
        (self.desk / "DEPLOYED").write_text(commit + "\n", encoding="ascii")

    def test_refuses_while_another_job_holds_the_release_lock(self):
        self.version("20261201-100000-abcdef1")
        lock = self.desk / ".release.lock"
        holder = subprocess.Popen(["flock", str(lock), "sleep", "30"])
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        for _ in range(100):                                   # until the holder has it
            if subprocess.run(["flock", "-n", str(lock), "true"]).returncode != 0:
                break
            time.sleep(0.05)
        out = self.run_it()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("NOT INSTALLED: another deploy, rollback, room push or switch is running", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual(self.calls(), [])

    def test_refuses_when_the_pi_runs_another_commit_than_the_one_checked(self):
        self.version("20261201-100000-abcdef1")
        self.deployed("abcdef1234567890")
        out = self.run_it(args=("1234567890abcdef",))
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("not 1234567890abcdef, the one the laptop checked", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertEqual(self.calls(), [])

    def test_follow_logs_on_the_pi_and_gives_the_installs_exit_code(self):
        self.version("20261201-100000-abcdef1")
        self.deployed("abcdef1234567890")
        out = self.run_it(args=("follow", "abcdef1234567890"))
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("Done: the desk runs under the watchdog", out.stdout)     # printed as it went
        logs = sorted((self.desk / "deploy-logs").glob("*-service-install.log"))
        self.assertEqual(len(logs), 1)
        self.assertIn("Done: the desk runs under the watchdog", logs[0].read_text(encoding="utf-8"))
        self.assertEqual(Path(f"{logs[0]}.result").read_text(encoding="ascii").strip(), "0")
        self.assertEqual(self.installed(), NEW_UNIT)

    def test_follow_carries_on_when_the_connection_drops(self):
        # The follower (what the ssh session runs) is killed mid-restart, as a dropped connection would: the install
        # still finishes on the Pi and writes its result.
        self.version("20261201-100000-abcdef1")
        self.deployed("abcdef1234567890")
        env = self.env()
        env["FAKE_RESTART_WAIT"] = "2"
        follower = subprocess.Popen(["bash", str(SCRIPT), "follow", "abcdef1234567890"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.addCleanup(follower.wait)
        logs = self.desk / "deploy-logs"
        for _ in range(200):
            found = sorted(logs.glob("*-service-install.log")) if logs.exists() else []
            if found and "Restarting" in found[0].read_text(encoding="utf-8"):
                break
            time.sleep(0.05)
        else:
            self.fail("the install never got to the restart")
        follower.kill()
        result = Path(f"{found[0]}.result")
        for _ in range(200):
            if result.exists() and result.read_text(encoding="ascii").strip():
                break
            time.sleep(0.05)
        self.assertEqual(result.read_text(encoding="ascii").strip(), "0")
        self.assertEqual(self.installed(), NEW_UNIT)
        self.assertIn("Done: the desk runs under the watchdog", found[0].read_text(encoding="utf-8"))

    # Third review, 30 Nov 2026: the laptop asks whether the desk is busy before sudo's password prompt, so the
    # install asks again on the Pi, inside the lock, right before anything changes. Each failed before the fix.
    def test_refuses_when_a_colour_test_started_after_the_laptops_check(self):
        self.version("20261201-100000-abcdef1")
        self.desk_says(**{"colour-test": {"music": False, "running": True, "sunTest": False}})
        out = self.run_it()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("NOT INSTALLED: the desk is busy, and installing restarts it:", out.stdout)
        self.assertIn("  - A colour test or calibration is holding the lights.", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertNotIn("restart lightdesk", self.calls())
        self.assertNotIn("daemon-reload", self.calls())
        # Round-4 review of #7: it said "weren't touched" after it had already kept the old file.
        self.assertFalse((self.desk / "lightdesk.service.before").exists(), "a busy refusal keeps nothing")

    def test_installs_with_music_playing_and_says_so(self):
        # Peter, 1 Dec 2026 (reconfirmed 4 Dec): music is a notice, never a refusal.
        self.version("20261201-100000-abcdef1")
        self.desk_says(**{"colour-test": {"music": True, "running": False, "sunTest": False}})
        out = self.run_it()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("Note: Music is playing: the lights will drop out for a few seconds", out.stdout)
        self.assertNotIn("NOT INSTALLED", out.stdout)
        self.assertEqual(self.installed(), NEW_UNIT)
        self.assertIn("restart lightdesk", self.calls())

    def test_refuses_when_the_desk_cant_be_asked(self):
        self.version("20261201-100000-abcdef1")
        (self.fake_desk / "record-tonight.json").unlink()
        out = self.run_it()
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn(f"  - Can't read what the desk is doing at {self.desk_url} (it answered 404).", out.stdout)
        self.assertEqual(self.installed(), OLD_UNIT)
        self.assertNotIn("restart lightdesk", self.calls())


if __name__ == "__main__":
    unittest.main()
