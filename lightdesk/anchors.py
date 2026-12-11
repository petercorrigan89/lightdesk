"""The 12 anchor colours the bulbs are matched to the bar on (PR 4): the camera's pair round
(scripts/calibration-capture.ps1 -PairRound) and Peter's eye check use the same list. The colours in between take
their correction from the nearest anchors. Every value comes from where the desk itself defines that colour:
the named whites (scenes.NAMED_WHITES), firelight and embers (fire.FIRE_K, fire.EMBER_K), and the phone's quick
colour buttons (colour.COLOUR_PRESETS).

Each anchor is asked of a light the way /api/colour-test takes it: a white or firelight by kelvin (through the
light's profile, as the desk sends it); embers (below the kelvin scale's 1000 K end) and the colours by rgb.

`python -m lightdesk.anchors` rewrites scripts/pair-anchors.json, the copy the capture script reads (it runs on the
PC without the desk's Python); a test checks that copy matches this list."""
import json
import re
from pathlib import Path

from .colour import COLOUR_PRESETS, hs_to_rgb
from .fire import EMBER_K, FIRE_K, fire_rgb
from .scenes import NAMED_WHITES

PRESET_ANCHORS = ("Red", "Amber", "Green", "Blue")
COPY = Path(__file__).resolve().parent.parent / "scripts" / "pair-anchors.json"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def anchors() -> list[dict]:
    """The anchors in order: name (as Peter sees it), id (for file names), and kelvin or rgb."""
    out = [{"name": f"{name} {k}K", "kelvin": k} for name, k in NAMED_WHITES]
    out.append({"name": f"Fire {FIRE_K}K", "kelvin": FIRE_K})
    out.append({"name": "Embers", "rgb": [round(c) for c in fire_rgb(EMBER_K)]})
    presets = {name: (hue, sat) for name, hue, sat in COLOUR_PRESETS}
    out += [{"name": name, "rgb": list(hs_to_rgb(*presets[name]))} for name in PRESET_ANCHORS]
    return [{"id": _slug(a["name"]), **a} for a in out]


def as_json() -> str:
    return json.dumps(anchors(), indent=1) + "\n"


if __name__ == "__main__":
    COPY.write_text(as_json(), encoding="utf-8", newline="\n")
    print(f"wrote {COPY}")
