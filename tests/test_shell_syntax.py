"""Every Pi shell script must parse. The tests that run them are Linux only, so on the laptop a script that bash can't
read slipped through: PR #7, 1 Dec 2026, a ' in "${busy:-...can't...}" broke pi-release.sh from line 88 on, and every
deploy, switch and room push would have failed. bash -n reads a script without running any of it; it works wherever
bash is (Git Bash on the laptop, GitHub's Linux)."""
import shutil
import subprocess
import unittest
from pathlib import Path

PI = Path(__file__).resolve().parent.parent / "scripts" / "pi"
BASH = shutil.which("bash")


@unittest.skipUnless(BASH, "needs bash")
class PiScriptsParse(unittest.TestCase):
    def test_every_pi_script_parses(self):
        scripts = sorted(PI.glob("*.sh"))
        self.assertGreater(len(scripts), 3)
        for path in scripts:
            with self.subTest(script=path.name):
                out = subprocess.run([BASH, "-n", path.name], cwd=PI, capture_output=True, text=True,
                                     stdin=subprocess.DEVNULL)
                self.assertEqual(out.returncode, 0, out.stderr)

    def test_catches_a_quote_inside_a_default_value(self):
        # The bug itself: bash takes the ' in can't as the start of a quote, and the script stops parsing.
        bad = 'f() {\n    echo "${x:-it can\'t be asked.}"\n}\necho "(ok)"\n'
        out = subprocess.run([BASH, "-n"], input=bad, capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)


if __name__ == "__main__":
    unittest.main()
