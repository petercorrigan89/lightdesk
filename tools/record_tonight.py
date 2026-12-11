"""Switch "record tonight" on the desk on or off, or see how it's going. Silent: it only sends one request.

  python tools/record_tonight.py on        records the line input and what the lights were told, until 06:00
  python tools/record_tonight.py off       stops now
  python tools/record_tonight.py status    on or off, until when, and how big the recordings are so far

--host picks the desk (default: the Pi, lightdesk.local:8000). Afterwards, pull logs/ from the Pi and score the night:
  python -m tools.scorecard replay <the pulled logs folder>
"""
from __future__ import annotations

import argparse
import datetime
import json
import urllib.error
import urllib.request

HOST = "lightdesk.local:8000"


def call(host: str, on: bool | None) -> dict:
    url = f"http://{host}/api/record-tonight"
    req = urllib.request.Request(url) if on is None else urllib.request.Request(
        url, data=json.dumps({"on": on}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:         # the desk said no (not enough room on the disk): say why
        return json.loads(e.read() or b"{}")


def describe(s: dict) -> str:
    if not s.get("on"):
        head = "Record tonight is off."
    elif s.get("until"):
        head = "Record tonight is on, until " + datetime.datetime.fromtimestamp(s["until"]).strftime("%a %H:%M") + "."
    else:
        head = "Record tonight is on."
    if s.get("error"):
        head = f"Record tonight didn't start: {s['error']}. " + head
    sizes = ", ".join(f"{k} {v} MB" for k, v in (s.get("sizes_mb") or {}).items())
    return head + (f" Recorded so far: {sizes}." if sizes else "")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("on", "off", "status"))
    ap.add_argument("--host", default=HOST)
    a = ap.parse_args(argv)
    print(describe(call(a.host, {"on": True, "off": False}.get(a.what))))


if __name__ == "__main__":
    main()
