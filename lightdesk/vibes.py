"""Vibes: the seven dials, the bar and room patterns each vibe may use, and how many colours it shows at once.

The built-in vibes (Ambient to Hype) can be reshaped and reset; Peter's own vibes start from one of them and can
be changed or deleted. Each vibe keeps the built-in it came from (its "style"): the bar's pattern for each part
of the song is picked from that style's list (pixels.BY_VIBE), filtered by the vibe's own set, and Auto leans
towards a vibe of his at the place its style sits on the Ambient-to-Hype scale.

Auto moves between the five built-ins with each song, so reshaping a built-in reshapes Auto too.
Saved in state.json with the rest of the desk's settings.
"""
import json
import re

from .pixels import NAMES as PIXEL_NAMES

MAX_COLOURS = 4   # the most palette colours a vibe puts in the room at once: one per job (key, fill, accent, shadow)
DIALS = ("contrast", "pulse", "motion", "colour", "darkness", "attack", "fade")
# attack: how fast light rises when something happens; fade: how long it takes to die away (engine.py).
# 0.5 on both is each vibe as it was before them, and saved vibes from before them load at 0.5 (since 16 Nov the
# lively built-ins are snappier than 0.5).
# The bar patterns a vibe's own set can hold (comets isn't one), in the phone's order, named by pixels.NAMES.
BAR_PATTERNS = {k: PIXEL_NAMES[k] for k in ("shimmer", "field", "edge", "pacifica", "embers", "twinkle", "phaser",
                                            "waterfall", "meter", "spectrum", "ripples", "stack")}
ROOM_PATTERNS = {"mirror": "Mirror", "ping-pong": "Ping-pong", "call-response": "Call and response",
                 "centre-out": "Centre out", "outside-in": "Outside in", "sweep": "Sweep", "rising": "Rising",
                 "sparkle": "Sparkle"}
NAMES = {"ambient": "Ambient", "chill": "Chill", "groove": "Groove", "party": "Party", "hype": "Hype"}
# Rescaled 16 Nov 2026 (Peter, 11 Nov: Hype "felt pretty similar all the time... a little slow and lacking", and he
# wants the house fun: movement, chases and big moments welcome, harsh strobing and random flashing not). Each vibe has a
# clear gap between its quiet and its big parts; Hype goes off at the top (a deeper beat, the room chasing on every
# beat at a peak, snappier attack and fade) and pulls right back in breakdowns. Before: ambient 0.25/0.00/0.05/0.25/
# 0.15, chill 0.45/0.25/0.15/0.40/0.30, groove 0.65/0.55/0.35/0.60/0.40, party 0.80/0.70/0.60/0.75/0.60, hype
# 0.95/0.85/0.75/0.90/0.80 (contrast/pulse/motion/colour/darkness), attack and fade 0.5 on all.
BUILT_IN = {
    "ambient": {"dials": {"contrast": 0.30, "pulse": 0.05, "motion": 0.10, "colour": 0.30, "darkness": 0.20, "attack": 0.5, "fade": 0.55},
                "bar": ["shimmer", "field", "pacifica", "waterfall", "embers", "stack"], "room": [], "colours": 2},
    "chill":   {"dials": {"contrast": 0.45, "pulse": 0.30, "motion": 0.25, "colour": 0.45, "darkness": 0.30, "attack": 0.5, "fade": 0.5},
                "bar": ["shimmer", "pacifica", "embers", "field", "phaser", "waterfall", "ripples", "stack", "twinkle"],
                "room": ["mirror", "call-response", "rising"], "colours": 2},
    "groove":  {"dials": {"contrast": 0.70, "pulse": 0.60, "motion": 0.50, "colour": 0.60, "darkness": 0.45, "attack": 0.45, "fade": 0.45},
                "bar": ["waterfall", "phaser", "shimmer", "edge", "ripples", "spectrum", "stack", "twinkle", "pacifica", "embers",
                        "field"],
                "room": ["mirror", "ping-pong", "call-response", "centre-out", "outside-in", "rising"], "colours": 3},
    "party":   {"dials": {"contrast": 0.85, "pulse": 0.80, "motion": 0.70, "colour": 0.80, "darkness": 0.65, "attack": 0.4, "fade": 0.4},
                "bar": ["meter", "spectrum", "edge", "waterfall", "ripples", "twinkle", "stack", "shimmer", "field",
                        "phaser"],
                "room": ["mirror", "ping-pong", "centre-out", "outside-in", "sweep", "rising", "sparkle"], "colours": 3},
    "hype":    {"dials": {"contrast": 1.00, "pulse": 0.95, "motion": 0.90, "colour": 0.90, "darkness": 0.85, "attack": 0.35, "fade": 0.35},
                "bar": ["meter", "spectrum", "edge", "ripples", "twinkle", "stack", "field", "phaser", "waterfall", "shimmer"],
                "room": ["mirror", "ping-pong", "centre-out", "outside-in", "sweep", "rising", "sparkle"], "colours": 4},
}
MAX_MINE = 30


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def clean(d: dict, base: dict) -> dict:
    """A vibe's settings from the phone (or the saved file), each checked, anything missing taken from base."""
    d = d if isinstance(d, dict) else {}
    dials = dict(base["dials"])
    if isinstance(d.get("dials"), dict):
        for k in ("attack", "fade"):
            if k not in d["dials"]:
                dials[k] = 0.5                  # a vibe saved before these dials: as it always was
    for k, v in (d.get("dials") or {}).items():
        if k in DIALS and isinstance(v, (int, float)):
            dials[k] = round(clamp01(float(v)), 3)
    bar = [p for p in dict.fromkeys(d["bar"]) if p in BAR_PATTERNS] if isinstance(d.get("bar"), list) else list(base["bar"])
    room = [p for p in dict.fromkeys(d["room"]) if p in ROOM_PATTERNS] if isinstance(d.get("room"), list) else list(base["room"])
    try:
        colours = max(1, min(MAX_COLOURS, int(d.get("colours", base["colours"]))))
    except (TypeError, ValueError):
        colours = base["colours"]
    return {"dials": dials, "bar": bar, "room": room, "colours": colours}


class VibeBook:
    """Every vibe: the built-ins (with Peter's changes) and his own. Ids: the built-in names, or "my-…"."""

    def __init__(self):
        self.edits: dict[str, dict] = {}       # built-in id -> its reshaped settings
        self.mine: dict[str, dict] = {}        # id -> {"name", "from", "dials", "bar", "room", "colours"}
        self.revision = 0                       # goes up at every change (the engine keeps its dials until then)

    # --- reading --------------------------------------------------------------------------------------

    def __contains__(self, vid) -> bool:
        return vid in BUILT_IN or vid in self.mine

    def get(self, vid: str) -> dict:
        """A vibe's settings (a built-in as reshaped). Unknown ids give Groove."""
        if vid in self.mine:
            return self.mine[vid]
        return self.edits.get(vid) or BUILT_IN.get(vid) or BUILT_IN["groove"]

    def dials(self, vid: str) -> dict:
        return self.get(vid)["dials"]

    def style(self, vid: str) -> str:
        """The built-in a vibe belongs with (itself, for a built-in)."""
        if vid in self.mine:
            return self.mine[vid]["from"]
        return vid if vid in BUILT_IN else "groove"

    def name(self, vid: str) -> str:
        if vid in self.mine:
            return self.mine[vid]["name"]
        return NAMES.get(vid, str(vid))

    def names(self) -> dict:
        return {**NAMES, **{v: m["name"] for v, m in self.mine.items()}}

    # --- changing -------------------------------------------------------------------------------------

    def save(self, vid: str | None, settings: dict, name: str | None = None, start: str | None = None) -> str | None:
        """Save a vibe. vid: a built-in or one of his (changed in place, and renamed if a name is given), or None
        for a new one of his, named `name`, starting from `start` (its style comes from that vibe)."""
        self.revision += 1
        if vid in BUILT_IN:
            self.edits[vid] = clean(settings, self.get(vid))
            if self.edits[vid] == BUILT_IN[vid]:
                self.edits.pop(vid)
            return vid
        if vid in self.mine:
            m = self.mine[vid]
            m.update(clean(settings, m))
            if name and name.strip():
                m["name"] = name.strip()[:30]
            return vid
        if vid is not None or len(self.mine) >= MAX_MINE:
            return None
        start = start if start in self else "groove"
        name = (name or "").strip()[:30] or f"My {self.name(start)}"
        new = {"name": name, "from": self.style(start), **clean(settings, self.get(start))}
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "vibe"
        vid, n = f"my-{slug}", 2
        while vid in self.mine:
            vid, n = f"my-{slug}-{n}", n + 1
        self.mine[vid] = new
        return vid

    def reset(self, vid: str) -> bool:
        self.revision += 1
        return self.edits.pop(vid, None) is not None

    def delete(self, vid: str) -> bool:
        self.revision += 1
        return self.mine.pop(vid, None) is not None

    # --- saving and the phone -------------------------------------------------------------------------

    def to_dict(self) -> dict:
        return json.loads(json.dumps({"edits": self.edits, "mine": self.mine}))   # a copy, not the live settings

    def load(self, d: dict) -> None:
        self.revision += 1
        d = d if isinstance(d, dict) else {}
        self.edits = {v: clean(s, BUILT_IN[v]) for v, s in (d.get("edits") or {}).items() if v in BUILT_IN}
        self.mine = {}
        for vid, m in (d.get("mine") or {}).items():
            if isinstance(m, dict) and str(vid).startswith("my-") and len(self.mine) < MAX_MINE:
                style = m.get("from") if m.get("from") in BUILT_IN else "groove"
                self.mine[vid] = {"name": str(m.get("name") or "My vibe")[:30], "from": style,
                                  **clean(m, BUILT_IN[style])}

    def describe(self) -> list[dict]:
        out = []
        for vid in [*BUILT_IN, *self.mine]:
            s = self.get(vid)
            out.append({"id": vid, "name": self.name(vid), "mine": vid in self.mine, "from": self.style(vid),
                        "changed": vid in self.edits, "dials": dict(s["dials"]), "bar": list(s["bar"]),
                        "room": list(s["room"]), "colours": s["colours"]})
        return out
