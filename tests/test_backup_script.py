"""The Pi's nightly backup (scripts/pi/pi-nightly-backup.sh), in a temporary folder: a pretend desk, a throwaway backup
project and a stand-in for curl, so the real bar and the real backup project are never touched. Needs Linux (sh, xargs
-r): skipped on the Windows laptop, run on the Pi and on GitHub."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT

SCRIPT = ROOT / "scripts" / "pi" / "pi-nightly-backup.sh"
LIGHTS = {"lights": [{"id": "ceiling1", "ip": "10.0.0.1"}, {"id": "bar", "driver": "wled", "ip": "10.0.0.2"}]}

# Writes down what it was asked for and answers with an empty settings file, or fails if CURL_FAILS is set.
FAKE_CURL = """#!/bin/sh
echo "$@" >> "$CURL_LOG"
[ -z "${CURL_FAILS:-}" ] || exit 7
while [ $# -gt 0 ]; do
    if [ "$1" = -o ]; then echo '{"pretend": true}' > "$2"; fi
    shift
done
"""


@unittest.skipUnless(sys.platform == "linux", "needs Linux")
class Backup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.desk = self.top / "desk"
        self.repo = self.top / "backup"
        self.desk.mkdir()
        self.write("lights.json", LIGHTS)
        self.remote = self.top / "remote.git"
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.top)
        self.git("clone", "-q", str(self.remote), str(self.repo), cwd=self.top)
        self.git("config", "user.name", "Test", cwd=self.repo)
        self.git("config", "user.email", "test@example.invalid", cwd=self.repo)
        self.git("symbolic-ref", "HEAD", "refs/heads/main", cwd=self.repo)
        (self.repo / "README.md").write_text("Backups\n", encoding="utf-8")
        self.git("add", "-A", cwd=self.repo)
        self.git("commit", "-q", "-m", "Start", cwd=self.repo)
        self.git("push", "-q", "-u", "origin", "HEAD", cwd=self.repo)
        tools = self.top / "tools"
        tools.mkdir()
        curl = tools / "curl"
        curl.write_text(FAKE_CURL, encoding="utf-8", newline="\n")
        curl.chmod(curl.stat().st_mode | stat.S_IEXEC)
        self.log = self.top / "curl.log"
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CURL_LOG": str(self.log),
                    "DESK": str(self.desk), "REPO": str(self.repo), "KEY": str(self.top / "no-key")}
        self.env.pop("BAR", None)

    def git(self, *args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout

    def write(self, name, value):
        text = value if isinstance(value, str) else json.dumps(value)
        (self.desk / name).write_text(text, encoding="utf-8")

    def run_backup(self):
        return subprocess.run(["sh", str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=60)

    def bar_asked(self):
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        words = self.log.read_text(encoding="utf-8").split()
        urls = [w for w in words if w.startswith("http://")]
        self.assertEqual(len(urls), 2)
        return {u.removeprefix("http://").split("/")[0] for u in urls}

    def test_where_the_bar_has_moved_to_comes_first(self):
        self.write("addresses.json", {"bar": "10.0.0.99", "ceiling1": "10.0.0.50"})
        self.assertEqual(self.bar_asked(), {"10.0.0.99"})

    def test_otherwise_where_it_was_set_up(self):
        self.write("addresses.json", {"ceiling1": "10.0.0.50"})
        self.assertEqual(self.bar_asked(), {"10.0.0.2"})

    def test_no_addresses_file(self):
        self.assertEqual(self.bar_asked(), {"10.0.0.2"})

    def test_damaged_addresses_file(self):
        self.write("addresses.json", "{ not json")
        self.assertEqual(self.bar_asked(), {"10.0.0.2"})

    def test_an_address_that_isnt_one_is_ignored(self):
        self.write("addresses.json", {"bar": "10.0.0.9/; rm -rf x"})
        self.assertEqual(self.bar_asked(), {"10.0.0.2"})

    def bar_skipped(self):
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.log.exists() and self.log.read_text(encoding="utf-8").strip())
        self.assertIn("bar: no address", self.git("show", "HEAD:LAST_BACKUP.txt", cwd=self.remote))

    def test_the_bar_is_skipped_when_neither_file_says(self):
        self.write("lights.json", {"lights": [{"id": "ceiling1", "ip": "10.0.0.1"}]})
        self.bar_skipped()

    def test_the_bar_is_skipped_when_lights_is_damaged(self):
        self.write("lights.json", "[1, 2")
        self.bar_skipped()

    def test_an_address_given_by_hand_wins(self):
        self.write("addresses.json", {"bar": "10.0.0.99"})
        self.env["BAR"] = "10.0.0.77"
        self.assertEqual(self.bar_asked(), {"10.0.0.77"})

    def test_only_the_named_files_are_sent(self):
        self.write("state.json", {"master": 40})
        self.write("push_tokens.json", {"tokens": []})
        (self.desk / "secrets").mkdir()
        (self.desk / "secrets" / "key.json").write_text("{}", encoding="utf-8")
        self.bar_asked()
        sent = self.git("ls-tree", "-r", "--name-only", "HEAD", cwd=self.remote).split()
        self.assertEqual(sorted(sent), ["LAST_BACKUP.txt", "README.md", "lights.json", "state.json",
                                        "wled-cfg.json", "wled-presets.json"])

    def test_a_bar_not_answering_keeps_last_nights_copy(self):
        self.bar_asked()
        self.env["CURL_FAILS"] = "1"
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("bar: not answering, last copy kept", result.stdout)
        self.assertIn('{"pretend": true}', self.git("show", "HEAD:wled-cfg.json", cwd=self.remote))

    def power_line(self, reading):
        fake = self.top / "tools" / "vcgencmd"
        fake.write_text(f'#!/bin/sh\necho "{reading}"\n', encoding="utf-8", newline="\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return self.git("show", "HEAD:LAST_BACKUP.txt", cwd=self.remote).splitlines()[-1]

    def test_power_clean(self):
        self.assertEqual(self.power_line("throttled=0x0"), "power: ok")

    def test_power_low_at_some_point_since_the_restart(self):
        self.assertIn("LOW-POWER WARNING", self.power_line("throttled=0x50000"))

    def test_power_low_right_now(self):
        self.assertIn("LOW-POWER WARNING", self.power_line("throttled=0x1"))

    def test_heat_alone_is_not_a_power_warning(self):
        self.assertEqual(self.power_line("throttled=0xa0000"), "power: ok")

    def test_power_unreadable_never_stops_the_backup(self):
        self.assertEqual(self.power_line("VCHI initialization failed"), "power: not known")
        self.assertEqual(self.power_line("throttled=0xzz"), "power: not known")

    def test_nothing_new_to_send_is_not_called_a_secret(self):
        """Two backups with identical files, which happens within one second, on a fast machine. The clock is the only
        thing that would differ, so a stand-in `date` holds it still and the test doesn't depend on timing."""
        fake = self.top / "tools" / "date"
        fake.write_text('#!/bin/sh\necho "2026-11-05 12:00:00"\n', encoding="utf-8", newline="\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.assertEqual(self.run_backup().returncode, 0)
        before = self.git("rev-parse", "HEAD", cwd=self.remote)
        result = self.run_backup()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("nothing new", result.stdout)
        self.assertNotIn("secret", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.remote), before)

    def test_a_file_that_looks_secret_stops_the_backup(self):
        before = self.git("rev-parse", "HEAD", cwd=self.remote)
        self.write("state.json", {"oops": "private_key"})
        result = self.run_backup()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Nothing was sent", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.remote), before)


if __name__ == "__main__":
    unittest.main()
