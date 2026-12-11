"""The runbook (docs/reference/pi-onto-main.md) tells whoever runs it which words mean pass and which mean stop. Every
phrase it shows in bold must be words a script really prints, or someone following it stops on a healthy system (third
review of #7, 30 Nov 2026: step 2 quoted a pass line no script printed).

Read from the files, nothing run. The scripts' strings are read as their shell reads them; the parts filled in when
they run ($What, $(...), ${...}) stand in for a value. Each bold phrase must appear whole, in order, inside one string a
script prints (round-4 review of #7: matching it piece by piece let real drift through). In the runbook, <...> stands
for a value, and the example values listed below (7e0ea76, 30s, ...) are what the Pi gives today, so each may be a
value the script fills in or the same words printed as they are. Syntax this reader can't read for sure stops the test
rather than passing quietly."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNBOOK = ROOT / "docs" / "reference" / "pi-onto-main.md"
PI = ROOT / "scripts" / "pi"

# Bold words printed by other programs, not by our scripts, and where they come from. Only shrinks: a test fails if it
# holds anything outside FROZEN_OTHER_PROGRAMS, which is never added to (round-4 review of #7).
OTHER_PROGRAMS = {
    "Your branch is up to date with 'origin/main'": "git status",
    "[sudo] password for peter:": "sudo on the Pi",
    "active": "systemctl is-active",
}
FROZEN_OTHER_PROGRAMS = frozenset({
    "Your branch is up to date with 'origin/main'",
    "[sudo] password for peter:",
    "active",
})

# Values the scripts fill in when they run, as the runbook shows them: the Pi's commit, systemd's answers, the -What
# pi-deploy.ps1 passes, the ref pi-deploy -Check compares with.
EXAMPLE_VALUES = ["7e0ea76", "30s", "0", "notify", "simple", "active", "the deploy", "origin/main"]
FILLED_IN = "\x00"


class CantRead(ValueError):
    """Script syntax this reader doesn't read for sure. Raised, never skipped, so it can't pass quietly."""


HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1")


def _line(text, i):
    return text.count("\n", 0, i) + 1


def _interpolation_end(text, i):
    """Where a $... interpolation starting at text[i] == '$' ends, or i if it isn't one."""
    if text.startswith("$(", i) or text.startswith("${", i):
        close = ")" if text[i + 1] == "(" else "}"
        depth, j = 0, i + 1
        while j < len(text):
            if text[j] == text[i + 1]:
                depth += 1
            elif text[j] == close:
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return len(text)
    m = re.compile(r"\$(?:[A-Za-z_]\w*(?::\w+)?|[0-9?#@*!$])").match(text, i)
    return m.end() if m else i


def _fill(body):
    """A double-quoted string with each interpolation as FILLED_IN."""
    out, i = [], 0
    while i < len(body):
        end = _interpolation_end(body, i) if body[i] == "$" else i
        if end > i:
            out.append(FILLED_IN)
            i = end
        else:
            out.append(body[i])
            i += 1
    return "".join(out)


def string_literals(text, powershell):
    """Every quoted string in a script, read as its shell reads it (comments and shell here-documents skipped). In
    shell scripts, strings side by side (echo "a" "b", over a line continuation too) are joined with a space, as echo
    prints them. Raises CantRead on an unterminated string, a here-document with no end, a PowerShell here-string
    (@' '@, @" "@) or a bash $'...' or $"..." string."""
    found, i, n = [], 0, len(text)  # found: (start, end, value)
    while i < n:
        c = text[i]
        if c == "#" and (powershell or i == 0 or text[i - 1] in " \t\n;"):
            while i < n and text[i] != "\n":
                i += 1
        elif c == ("`" if powershell else "\\"):
            i += 2  # an escaped character outside a string: never the start of one
        elif not powershell and text.startswith("<<<", i):
            i += 3  # a here-string: the word after it is read as usual
        elif not powershell and text.startswith("<<", i):
            # A here-document: its body is text for another program, not words this script prints. Skip to its end.
            m = HEREDOC.match(text, i)
            body_at = text.find("\n", m.end()) + 1 if m else 0
            if not m or not body_at:
                raise CantRead(f"line {_line(text, i)}: a here-document this reader can't follow")
            end = re.compile(r"^\t*" + m.group(2) + r"\r?$", re.M).search(text, body_at)
            if not end:
                raise CantRead(f"line {_line(text, i)}: a here-document with no end ({m.group(2)})")
            i = end.end()
        elif c in "\"'":
            prev = text[i - 1] if i else ""
            if (not powershell and prev == "$") or (powershell and prev == "@" and text[i + 1:i + 2] in ("\n", "\r")):
                raise CantRead(f"line {_line(text, i)}: a {prev}{c} string, which this reader doesn't read")
            start, j, buf = i, i + 1, []
            while j < n:
                d = text[j]
                if c == "'":
                    if d == "'":
                        if powershell and text.startswith("''", j):
                            buf.append("'")
                            j += 2
                            continue
                        break
                    buf.append(d)
                else:
                    if powershell and d == "`" and j + 1 < n:
                        buf.append(text[j:j + 2])
                        j += 2
                        continue
                    if not powershell and d == "\\" and j + 1 < n:
                        buf.append(text[j + 1] if text[j + 1] in "\"\\$`" else text[j:j + 2])
                        j += 2
                        continue
                    if d == '"':
                        if powershell and text.startswith('""', j):
                            buf.append('"')
                            j += 2
                            continue
                        break
                    if d == "$":
                        end = _interpolation_end(text, j)
                        if end > j:
                            buf.append(text[j:end])
                            j = end
                            continue
                    buf.append(d)
                j += 1
            if j >= n:
                raise CantRead(f"line {_line(text, start)}: a string that never ends")
            body = "".join(buf)
            found.append((start, j + 1, _fill(body) if c == '"' else body))
            i = j + 1
        else:
            i += 1
    if powershell:
        return [v for _, _, v in found]
    joined = []
    for k, (start, _end, value) in enumerate(found):
        if k and re.fullmatch(r"[ \t]+|[ \t]*\\\r?\n[ \t]*", text[found[k - 1][1]:start]):
            joined[-1] += " " + value
        else:
            joined.append(value)
    return joined


def printed_strings():
    """Every string in the Pi scripts, whitespace collapsed, with FILLED_IN where a value goes."""
    strings = set()
    for path in sorted(PI.glob("*.ps1")) + sorted(PI.glob("*.sh")):
        try:
            found = string_literals(path.read_text(encoding="utf-8"), path.suffix == ".ps1")
        except CantRead as e:
            raise CantRead(f"{path.name}: {e}") from None
        strings.update(s for s in (" ".join(s.split()) for s in found) if s)
    return strings


def bold_phrases(text):
    return [" ".join(m.split()) for m in re.findall(r"\*\*(.+?)\*\*", text, re.S)]


VALUE = re.compile(r"<[^>]+>|" + "|".join(r"(?<![\w/])" + re.escape(v) + r"(?![\w/])" for v in EXAMPLE_VALUES))


def phrase_pattern(phrase):
    """The phrase as a pattern for one printed string: its words exactly, each value either a filled-in part or (for an
    example value) the same words printed as they are, and not cut out of the middle of a word."""
    parts, pos = [], 0
    for m in VALUE.finditer(phrase):
        value = m.group()
        parts.append(re.escape(phrase[pos:m.start()]))
        parts.append(FILLED_IN if value.startswith("<") else f"(?:{FILLED_IN}|{re.escape(value)})")
        pos = m.end()
    parts.append(re.escape(phrase[pos:]))
    return re.compile(r"(?<!\w)" + "".join(parts) + r"(?!\w)")


def printed(phrase, strings):
    """Whether one string a script prints holds the whole phrase."""
    pattern = phrase_pattern(phrase)
    return any(pattern.search(s) for s in strings)


class RunbookQuotesWhatTheScriptsPrint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.strings = printed_strings()
        cls.phrases = bold_phrases(RUNBOOK.read_text(encoding="utf-8"))

    def test_every_bold_phrase_is_printed_by_a_script(self):
        self.assertGreater(len(self.phrases), 20)
        wrong = [p for p in self.phrases if p not in OTHER_PROGRAMS and not printed(p, self.strings)]
        self.assertEqual(wrong, [], "the runbook quotes words no Pi script prints whole")

    def test_other_programs_words_are_still_quoted(self):
        # The list of other programs' words only shrinks: one the runbook no longer quotes comes off it.
        self.assertEqual(sorted(set(OTHER_PROGRAMS) - set(self.phrases)), [])

    def test_other_programs_list_only_shrinks(self):
        # Round-4 review of #7: "only shrinks" was a comment. Anything new here must be printed by a script instead.
        self.assertEqual(sorted(set(OTHER_PROGRAMS) - FROZEN_OTHER_PROGRAMS), [])

    def test_the_example_values_are_what_the_scripts_fill_in(self):
        deploy = (PI / "pi-deploy.ps1").read_text(encoding="utf-8")
        self.assertIn("-What 'the deploy'", deploy)
        common = (PI / "pi-common.ps1").read_text(encoding="utf-8")
        self.assertIn('"Checks passed for $What."', common)
        self.assertIn('"A check only: $What now would be REFUSED (above)."', common)

    def test_catches_the_old_step_2_lines(self):
        # What step 2 said before the third review: a pass line and a fail line no script printed.
        for old in ("Checks passed: on origin/main, Desk checks passed, the desk is idle.",
                    "REFUSED: the deploy would be refused now."):
            self.assertFalse(printed(old, self.strings), old)

    def test_catches_real_words_put_together_wrongly(self):
        # Round-4 review of #7: each piece was looked for on its own, so real words from different lines, or a real
        # line with words added or cut mid-word, passed.
        self.assertTrue(printed("Checks passed for the deploy.", self.strings))
        for wrong in ("Checks passed for the deploy. Nothing was sent.",   # a real line with another glued on
                      "Checks passed for the deploy and the room.",       # a real line with words added
                      "hecks passed for the deploy.",                     # cut mid-word
                      "NOT INSTALLED: the desk is playing"):               # a real start, a made-up end
            with self.subTest(phrase=wrong):
                self.assertFalse(printed(wrong, self.strings), wrong)

    def test_reads_strings_as_the_shells_do(self):
        sh = 'echo "Done: (Type=$(systemctl show -p Type)," \\\n     "watchdog $(x))."  # it\'s a comment\n'
        self.assertEqual(string_literals(sh, False), [f"Done: (Type={FILLED_IN}, watchdog {FILLED_IN})."])
        ps = "Write-Host 'COULDN''T'; Write-Host \"for $What, $($a.B(0, 7)) ok\" # don't\n"
        self.assertEqual(string_literals(ps, True), ["COULDN'T", f"for {FILLED_IN}, {FILLED_IN} ok"])
        # Escaped quotes outside a string, and a here-document's body, aren't strings the script prints.
        sh = "echo don\\'t \"ok\"\ncat <<'EOF'\nit's \"not printed\"\nEOF\ngrep x <<< \"$y\"\necho \"after\"\n"
        self.assertEqual(string_literals(sh, False), ["ok", FILLED_IN, "after"])
        ps = "Write-Host don`'t 'ok'; $m = 'a@'\n"
        self.assertEqual(string_literals(ps, True), ["ok", "a@"])

    def test_stops_on_syntax_it_cant_read(self):
        # Round-4 review of #7: read wrongly, these would turn into strings no script prints, or hide real ones.
        for text, powershell in (('echo "never ends\n', False),
                                 ("echo $'a\\tb'\n", False),
                                 ('echo $"hello"\n', False),
                                 ("cat <<EOF\nno end\n", False),
                                 ("$x = @'\nhere\n'@\n", True),
                                 ('$x = @"\nhere\n"@\n', True),
                                 ("Write-Host 'never ends\n", True)):
            with self.subTest(text=text), self.assertRaises(CantRead):
                string_literals(text, powershell)


if __name__ == "__main__":
    unittest.main()
