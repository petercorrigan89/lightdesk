"""Every PowerShell script in the repo parses. A slip like "$ref:" (read as a drive-qualified variable) stops a whole
script before it runs, and the Pi scripts dot-source pi-common.ps1, so one bad line there stops every deploy and check.
Runs where PowerShell is installed (the laptop; skipped elsewhere). Parses only: nothing is run, no network."""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHELL = shutil.which("pwsh") or shutil.which("powershell")

# The file list comes in PS_SCRIPTS ("|" between paths): -Command doesn't hand extra arguments to $args.
PARSE = r"""
$bad = 0; $seen = 0
foreach ($f in $env:PS_SCRIPTS -split '\|') {
    $seen++
    $errs = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$null, [ref]$errs)
    foreach ($e in $errs) { $bad++; "{0}:{1}: {2}" -f $f, $e.Extent.StartLineNumber, $e.Message }
}
"parsed $seen"
exit $bad
"""


@unittest.skipUnless(SHELL, "needs PowerShell")
class PowerShellScriptsParse(unittest.TestCase):
    def test_every_script_parses(self):
        scripts = sorted(str(p) for p in ROOT.glob("scripts/**/*.ps1"))
        self.assertTrue(scripts, "no PowerShell scripts found")
        out = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", PARSE],
                             env={**os.environ, "PS_SCRIPTS": "|".join(scripts)},
                             capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"parsed {len(scripts)}", out.stdout)  # every script was really looked at


if __name__ == "__main__":
    unittest.main()
