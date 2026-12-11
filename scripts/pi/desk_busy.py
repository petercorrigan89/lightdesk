"""Is the desk busy? The one place that decides it (round-4 review of #7, 1 Dec 2026: no second copy anywhere).

Everything that restarts the desk asks this, right before the restart: the laptop's shared check before it sends
anything (PiPreflight in pi-common.ps1, over ssh), pi-release.sh before a deploy, a rollback or a room push stops
the desk (inside the Pi's release lock), and the service install before it restarts the desk under the watchdog (inside
the same lock). tests/test_desk_busy.py fails if the questions or the
words turn up anywhere else in scripts/.

    python3 -I desk_busy.py [--may-be-down] [URL]

URL: the desk to ask (else LIGHTDESK_URL, else http://127.0.0.1:8000, the desk on this computer).
Prints one line per reason, "busy: <reason>", and exits 1 if there is any; exits 0 when the desk is idle. A desk that
can't be asked counts as busy. --may-be-down: a desk that doesn't answer at all has nothing to interrupt (a rollback of
a broken desk, a switch between computers), so it only says so, in a "note: " line, and exits 0; one that answers,
busy or with a bad answer, still counts. Music playing is never a reason (Peter, 1 Dec 2026: a restart only drops the
lights out for a few seconds, and the music never goes through the desk); it only gets a "note: " line, so whoever
deploys knows. Each question is asked up to three times, so one dropped request isn't read as an answer.
Standard library only, ASCII only: the laptop sends this file to the Pi and runs it there with python3.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8000"
TRIES = 3
TIMEOUT = 5      # seconds per try
PAUSE = 1.0      # seconds between tries


class NoAnswer(Exception):
    """Nothing answered at all (no connection, or no reply in time)."""


class BadAnswer(Exception):
    """Something answered, but not with what the desk says."""


def ask(url):
    """The desk's answer at url, as JSON. Tries again on any failure, up to TRIES times."""
    last = None
    for attempt in range(TRIES):
        if attempt:
            time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT) as reply:
                body = reply.read()
            try:
                return json.loads(body)
            except ValueError:
                last = BadAnswer("its answer isn't JSON")
        except urllib.error.HTTPError as e:
            last = BadAnswer(f"it answered {e.code}")
            e.close()
        except (urllib.error.URLError, OSError) as e:
            last = NoAnswer(str(getattr(e, "reason", e)))
    raise last


def field(answer, name):
    value = answer.get(name) if isinstance(answer, dict) else None
    if value is None:
        raise BadAnswer("an answer is missing a field")
    return value


def reasons(desk, may_be_down=False):
    """(busy reasons, notes) for the desk at the base URL desk."""
    try:
        colour = ask(f"{desk}/api/colour-test")
    except NoAnswer as e:
        if may_be_down:
            return [], [f"No desk is answering at {desk}, so there's nothing there to interrupt."]
        return [f"Can't read what the desk is doing at {desk} ({e})."], []
    except BadAnswer as e:
        return [f"Can't read what the desk is doing at {desk} ({e})."], []
    try:
        sun = ask(f"{desk}/api/follow-sun-test")
        record = ask(f"{desk}/api/record-tonight")
        held, sun_running, record_on = field(colour, "running"), field(sun, "running"), field(record, "on")
    except (NoAnswer, BadAnswer) as e:
        return [f"Can't read what the desk is doing at {desk} ({e})."], []
    why = []
    notes = []
    if colour.get("music"):     # a notice only, never a refusal; a missing field isn't a bad answer for a notice
        notes.append("Music is playing: the lights will drop out for a few seconds while the desk restarts.")
    if held:
        why.append("A colour test or calibration is holding the lights.")
    if sun_running or colour.get("sunTest"):
        why.append("A sun test is running.")
    if record_on:
        why.append('"Record tonight" is on.')
    return why, notes


def main(argv):
    may_be_down = "--may-be-down" in argv
    rest = [a for a in argv if a != "--may-be-down"]
    if len(rest) > 1 or any(a.startswith("-") for a in rest):
        print("busy: The busy check was called wrongly (" + " ".join(argv) + ").")
        return 1
    desk = (rest[0] if rest else os.environ.get("LIGHTDESK_URL") or DEFAULT_URL).rstrip("/")
    why, notes = reasons(desk, may_be_down)
    for note in notes:
        print("note: " + note)
    for reason in why:
        print("busy: " + reason)
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
