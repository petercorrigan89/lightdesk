"""Rebuild step 3, chunk A (24 Nov 2026): one director. Nothing outside it rolls dice over the room or writes the plan.

An AST scan of the renderer's modules (engine, motion, pixels, song) for chance (random calls, an rng's draws) and for
writes to what the director owns (its plan, roles, colour slots, leans, Peter's arrangement settings). What's still
allowed is listed below by file and function; the list only shrinks (chunk C moves the rest into the director).

The director's own parts (club.py, moves.py, cues.py) roll the room's dice for it: they count as the director only
while the director alone makes them, so a scan of every module (and tools/) checks each is made once, in
Director.__init__, and nowhere else.

Run: .venv/Scripts/python.exe -m unittest tests.test_one_director_guard
"""
import ast
import unittest
from collections import Counter
from pathlib import Path

DESK = Path(__file__).resolve().parent.parent / "lightdesk"
TOOLS = DESK.parent / "tools"
PARTS = {"Club", "Cues", "Moves"}          # the director's parts: they pick for it, so only it makes them
SCANNED = ("engine.py", "motion.py", "pixels.py", "song.py")
DRAWS = {"random", "uniform", "choice", "choices", "shuffle", "sample", "randint", "randrange", "gauss",
         "getrandbits", "triangular", "betavariate", "expovariate"}
PLAN_OWNED = {"bar_plan", "light_job", "slots", "variation", "presence", "leans", "nudges", "pins", "fluidity",
              "votes", "lead", "support", "fill_bar", "drop_bar", "keeper"}

# (file, function, what) -> how many. Each is a decision the director doesn't own yet; the chunk that moves it
# deletes its line here. Never add to this list.
ALLOWED = Counter({
    # the engine's own chance: its seed, and the director's seed drawn from it
    ("engine.py", "__init__", "chance: random.getrandbits"): 1,
    ("engine.py", "__init__", "chance: self.rng.getrandbits"): 1,
    # pixel texture inside one strip (where the sparkles fall), not a decision about the room
    ("pixels.py", "_comets", "chance: self.rng.random"): 1,
    ("pixels.py", "_embers", "chance: self.rng.random"): 1,
    ("pixels.py", "_embers", "chance: self.rng.randrange"): 1,
    ("pixels.py", "_ripples", "chance: self.rng.random"): 1,
    ("pixels.py", "_ripples", "chance: self.rng.uniform"): 1,
    ("pixels.py", "_twinkle", "chance: self.rng.random"): 2,
    ("pixels.py", "_twinkle", "chance: self.rng.randrange"): 1,
    ("pixels.py", "_twinkle", "chance: self.rng.uniform"): 1,
    ("pixels.py", "heard", "chance: self.rng.uniform"): 2,
    ("pixels.py", "play", "chance: self.np_rng.random"): 1,
})


class _Scan(ast.NodeVisitor):
    """Each draw of chance and each write to a plan-owned name, under the innermost function it's in."""

    def __init__(self, name: str, out: Counter):
        self.name, self.out, self.where = name, out, ["<module>"]

    def visit_FunctionDef(self, node):
        self.where.append(node.name)
        self.generic_visit(node)
        self.where.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        f = node.func
        draw = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
        if draw in DRAWS:
            self.out[(self.name, self.where[-1], f"chance: {ast.unparse(f)}")] += 1
        self.generic_visit(node)

    def _writes(self, targets):
        for t in targets:
            for el in (t.elts if isinstance(t, ast.Tuple) else [t]):
                while isinstance(el, ast.Subscript):
                    el = el.value
                if isinstance(el, ast.Attribute) and el.attr in PLAN_OWNED:
                    self.out[(self.name, self.where[-1], f"writes: {ast.unparse(el)}")] += 1

    def visit_Assign(self, node):
        self._writes(node.targets)
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        self._writes([node.target])
        self.generic_visit(node)

    visit_AnnAssign = visit_AugAssign


def found() -> Counter:
    out: Counter = Counter()
    for name in SCANNED:
        _Scan(name, out).visit(ast.parse((DESK / name).read_text(encoding="utf-8")))
    return out


def made(name: str, source: str) -> Counter:
    """Each place a director's part is made: (file, function, part) -> how many."""
    out: Counter = Counter()

    class _Made(_Scan):
        def _writes(self, targets):
            pass                                   # only who makes the parts, here

        def visit_Call(self, node):
            f = node.func
            part = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if part in PARTS:
                self.out[(self.name, self.where[-1], part)] += 1
            self.generic_visit(node)

    _Made(name, out).visit(ast.parse(source))
    return out


def parts_made() -> Counter:
    out: Counter = Counter()
    for path in sorted(DESK.glob("*.py")) + sorted(TOOLS.rglob("*.py")):
        out += made(path.relative_to(DESK.parent).as_posix(), path.read_text(encoding="utf-8"))
    return out


class OneDirector(unittest.TestCase):
    def test_nothing_else_decides(self):
        now = found()
        extra = {k: v - ALLOWED[k] for k, v in now.items() if v > ALLOWED[k]}
        self.assertEqual(extra, {}, "a decision outside the director (move it into lightdesk/director.py)")

    def test_the_allow_list_only_shrinks(self):
        """A line that no longer happens comes off the list, so it can't creep back."""
        now = found()
        stale = {k: v - now[k] for k, v in ALLOWED.items() if now[k] < v}
        self.assertEqual(stale, {}, "take these off ALLOWED: they're gone")


    def test_only_the_director_makes_its_parts(self):
        """The club, the cues and the moves pick for the room; a second one made anywhere else would be a second
        brain rolling its own dice."""
        self.assertEqual(parts_made(), Counter({("lightdesk/director.py", "__init__", p): 1 for p in PARTS}))

    def test_the_scan_sees_a_part_made_elsewhere(self):
        src = "from .club import Club\nclass Engine:\n    def tick(self):\n        self.club = club.Club()\n"
        self.assertEqual(made("lightdesk/engine.py", src), Counter({("lightdesk/engine.py", "tick", "Club"): 1}))


if __name__ == "__main__":
    unittest.main()
