"""ENG-05: a bar's pattern seed is the same on every start. It was hash(light_id), and Python salts string hashes
per process, so the same music drew a different bar after every restart (and no reference recording could repeat)."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from lightdesk import engine
from lightdesk.engine import light_seed

ROOT = Path(__file__).resolve().parent.parent


def seed_in_new_process(light_id: str, hash_seed: str) -> int:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    code = f"from lightdesk.engine import light_seed; print(light_seed({light_id!r}))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


class LightSeed(unittest.TestCase):
    def test_same_in_every_process(self):
        here = light_seed("bar")
        self.assertEqual(seed_in_new_process("bar", "1"), here)
        self.assertEqual(seed_in_new_process("bar", "2"), here)

    def test_lights_differ_and_fit_the_patterns(self):
        a, b = light_seed("bar"), light_seed("bar-2")
        self.assertNotEqual(a, b)
        self.assertTrue(0 <= a <= 0xFFFF and 0 <= b <= 0xFFFF)

    def test_engine_seeds_bar_patterns_this_way(self):
        src = Path(engine.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"seed=hash\(", src), "a pattern seeded from hash() changes every start")
        self.assertEqual(src.count("seed=light_seed(light_id)"), 2)


if __name__ == "__main__":
    unittest.main()
