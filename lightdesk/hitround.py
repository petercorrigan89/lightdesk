"""The hit round (PR 4): the colours the camera shoots to measure how much light a paler colour gives on each light
model (what a deep palette's hit lifts its level by, perception.hit), and to check the calm vibes give the same light on every palette on the real lights (scripts/calibration-capture.ps1
-HitRound). Each colour is shot on the bar and on one bulb, alone, at HIT_LEVEL:

  - six of deep favez's colours (Peter's own palette on the Pi, copied in tests/test_vibe_any_palette.DEEP_FAVEZ),
    spread round its hues from red to blue-violet, each as itself and at each share of HIT_SHARES paler
    (colour.paler: the same lift a hit gives), so the round measures what each paler share adds on each model;
  - the colours of Lavender haze and Neon night (the soft and the bright palette the Chill test compares deep favez
    with), as themselves.

The paler colours are worked out here, ahead of the run, so the round doesn't depend on the desk's hit setting.
Every level is the same: the level response is close to linear on both models (the 2 Dec pair round), so one level
says it for all, and HIT_LEVEL keeps the bar's brightest colours clear of clipping at the fast shutter.

`python -m lightdesk.hitround` rewrites scripts/hit-round.json, the copy the capture script reads (it runs on the PC
without the desk's Python); a test checks that copy matches this list."""
import json
import re
from pathlib import Path

from .colour import paler
from .colournames import COLOURS
from .palettes import PALETTES

DEEP = (("deep-red", (165, 0, 15)), ("deep-crimson", (160, 0, 45)), ("deep-magenta", (150, 0, 70)),
        ("deep-plum", (115, 0, 115)), ("deep-violet", (80, 0, 170)), ("deep-blue-violet", (100, 40, 195)))
HIT_SHARES = (0.25, 0.5, 0.75, 1.0)
CHECK_PALETTES = ("lavender-haze", "neon-night")
HIT_LEVEL = 75
COPY = Path(__file__).resolve().parent.parent / "scripts" / "hit-round.json"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def colours() -> list[dict]:
    """The round's colours in order: id (for file names), name (what it is), the colour it came from, the paler
    share (0 = the colour itself) and the rgb the light is asked for."""
    out = []
    for cid, rgb in DEEP:
        out.append({"id": cid, "name": f"deep favez {rgb}", "from": list(rgb), "pale": 0, "rgb": list(rgb)})
        for share in HIT_SHARES:
            out.append({"id": f"{cid}-pale{round(share * 100)}", "name": f"deep favez {rgb} {share:g} paler",
                        "from": list(rgb), "pale": share, "rgb": [round(c) for c in paler(rgb, share)]})
    seen = set()
    for pid in CHECK_PALETTES:
        palette = next(p for p in PALETTES if p["id"] == pid)
        for name in palette["colours"]:
            if name in seen:
                continue
            seen.add(name)
            rgb = list(COLOURS[name])
            out.append({"id": _slug(name), "name": f"{name}, {palette['name']}", "from": rgb, "pale": 0, "rgb": rgb})
    return out


def as_json() -> str:
    return json.dumps({"level": HIT_LEVEL, "colours": colours()}, indent=1) + "\n"


if __name__ == "__main__":
    COPY.write_text(as_json(), encoding="utf-8", newline="\n")
    print(f"wrote {COPY}")
