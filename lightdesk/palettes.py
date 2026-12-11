"""Colours and palettes: the named colour library, the built-in palettes, your own palettes, and palette
flow (choosing where the colours go next when the music turns).

Palettes are gradients: the engine moves along them smoothly (blended in Oklab), and a palette is shared
out round the room, walls and ceilings taking different parts of it.
"""
import colorsys
import functools
import itertools
import logging
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path

from . import clock
from .colour import contract, from_oklab, from_kelvin, lightness, mix, paler, to_oklab, with_lightness
from .colournames import COLOURS, NIGHT_SAFE, UnknownColour, known, resolve
from .files import load_json, save_json
from .perception import clamp01, deep_amount, depth
from .scenes import NAMED_WHITES

log = logging.getLogger("lightdesk")

# The colour library in families, for browsing on the phone: each family lightest first. A colour goes in the
# family its name says (so "Congo Blue" is with the blues and "Lavender" with the purples, and nobody has to
# judge by eye), otherwise the one its hue falls in. Whites, and colours too pale to have a hue, go with the whites.
COLOUR_GROUPS = ["Yours", "Whites", "Reds", "Oranges and browns", "Ambers and golds", "Yellows",
                 "Greens", "Teals and cyans", "Blues", "Purples and violets", "Pinks and magentas"]
_GROUP_WORDS = {
    "white": "Whites", "red": "Reds", "orange": "Oranges and browns", "brown": "Oranges and browns",
    "peach": "Oranges and browns", "amber": "Ambers and golds", "gold": "Ambers and golds",
    "yellow": "Yellows", "straw": "Yellows", "green": "Greens", "teal": "Teals and cyans", "cyan": "Teals and cyans",
    "aqua": "Teals and cyans", "turquoise": "Teals and cyans", "blue": "Blues", "navy": "Blues",
    "lavender": "Purples and violets", "violet": "Purples and violets", "purple": "Purples and violets",
    "lilac": "Purples and violets", "pink": "Pinks and magentas", "rose": "Pinks and magentas",
    "magenta": "Pinks and magentas", "fuchsia": "Pinks and magentas",
}
_WHITES = {"Candle", "Daylight", "Halogen", "Ivory"}
_HUE_GROUPS = [(12, "Reds"), (35, "Oranges and browns"), (50, "Ambers and golds"), (70, "Yellows"), (155, "Greens"),
               (200, "Teals and cyans"), (258, "Blues"), (300, "Purples and violets"), (345, "Pinks and magentas"),
               (361, "Reds")]


def colour_group(name: str, rgb) -> str:
    """The family a colour is shown in on the phone."""
    words = [w for w in re.findall(r"[a-z]+", short_name(name).lower()) if w in _GROUP_WORDS]
    if words:
        return _GROUP_WORDS[words[-1]]                 # the last colour word is the noun: "Rose Purple" is a purple
    L, a, b = to_oklab(rgb)
    if name in _WHITES or (a * a + b * b) ** 0.5 < 0.05:
        return "Whites"
    hue = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[0] * 360
    return next(g for limit, g in _HUE_GROUPS if hue < limit)


def short_name(name: str) -> str:
    """A colour's name as the phone shows it: without the gel number."""
    return re.sub(r" \(L\d+\)$", "", name)

# --- palettes (mood first) -------------------------------------------------------------------
PALETTES: list[dict] = [
    {"id": "golden-hour", "category": "Warm and cosy", "name": "Golden hour", "mood": "Late-afternoon sun, warm and easy",
     "colours": ["Golden Amber (L134)", "Peach", "Gold", "Candle"]},
    {"id": "fireside", "category": "Warm and cosy", "name": "Fireside", "mood": "Cosy hearth glow",
     "colours": ["Ember", "Rust (L777)", "Orange (L105)", "Candle"]},
    {"id": "candlelit", "category": "Warm and cosy", "name": "Candlelit", "mood": "Soft, flickering warmth for dinner",
     "colours": ["Candle", "Golden Amber (L134)", "Warm white"]},
    {"id": "deep-ocean", "category": "Nature", "name": "Deep ocean", "mood": "Calm and underwater",
     "colours": ["Medium Blue-Green (L116)", "Just Blue (L079)", "Deep Blue (L120)", "Congo Blue (L181)"]},
    {"id": "aurora", "category": "Nature", "name": "Aurora", "mood": "Slow and other-worldly",
     "colours": ["Medium Blue-Green (L116)", "Dark Green (L124)", "Dark Lavender (L180)", "Teal"]},
    {"id": "neon-night", "category": "City and party", "name": "Neon night", "mood": "The city after dark",
     "colours": ["Follies Pink (L328)", "Just Blue (L079)", "Dark Lavender (L180)", "Mauve (L126)"]},
    {"id": "sunset-strip", "category": "Festival", "name": "Sunset strip", "mood": "A festival at dusk",
     "colours": ["Coral", "Bright Pink (L128)", "Golden Amber (L134)", "Dark Lavender (L180)"]},
    {"id": "moonlight", "category": "Nature", "name": "Moonlight", "mood": "Quiet and cool",
     "colours": ["Moonlight", "Ice blue", "Pale Violet (L142)", "Daylight"]},
    {"id": "lava-lamp", "category": "Warm and cosy", "name": "Lava lamp", "mood": "Slow and gooey",
     "colours": ["Primary Red (L106)", "Orange (L105)", "Dark Magenta (L046)", "Mauve (L126)"]},
    {"id": "lavender-haze", "category": "Dreamy", "name": "Lavender haze", "mood": "Soft and dreamy",
     "colours": ["Pale Violet (L142)", "Dark Lavender (L180)", "Peach", "Mauve (L126)"]},
    {"id": "forest", "category": "Nature", "name": "Forest", "mood": "Dappled woodland light",
     "colours": ["Moss Green (L089)", "Dark Green (L124)", "Golden Amber (L134)", "Teal"]},
    {"id": "full-spectrum", "category": "Festival", "name": "Full spectrum", "mood": "Every colour, gently",
     "colours": ["Primary Red (L106)", "Orange (L105)", "Yellow", "Green", "Cyan", "Just Blue (L079)",
                 "Violet", "Follies Pink (L328)"]},
    # Added after researching Philips Hue's scene gallery and LIFX's themes (moods named after
    # everyday moments and places) and festival lighting practice. See docs/design/effects-design.md.
    {"id": "velvet-bloom", "category": "Dreamy", "name": "Velvet bloom",
     "mood": "Red, pink and purple with a flicker of orange",
     "colours": ["Primary Red (L106)", "Bright Pink (L128)", "Dark Lavender (L180)", "Rose",
                 "Mauve (L126)", "Plum", "Orange (L105)"]},
    {"id": "hygge", "category": "Warm and cosy", "name": "Hygge", "mood": "Blankets, tea and low warm light",
     "colours": ["Candle", "Golden Amber (L134)", "Peach", "Rust (L777)"]},
    {"id": "romance", "category": "Warm and cosy", "name": "Romance", "mood": "Low, rosy and intimate",
     "colours": ["Medium Red (L027)", "Rose", "Candle", "Mauve (L126)"]},
    {"id": "stardust", "category": "Dreamy", "name": "Stardust", "mood": "Deep space, slowly glittering",
     "colours": ["Congo Blue (L181)", "Dark Lavender (L180)", "Pale Violet (L142)", "Ice blue"]},
    {"id": "tropical-dusk", "category": "Nature", "name": "Tropical dusk", "mood": "Warm sea and the last light",
     "colours": ["Coral", "Teal", "Golden Amber (L134)", "Follies Pink (L328)"]},
    {"id": "savanna-sunset", "category": "Nature", "name": "Savanna sunset", "mood": "Dusty gold sinking to rust",
     "colours": ["Gold", "Orange (L105)", "Rust (L777)", "Coral"]},
    {"id": "spring-blossom", "category": "Nature", "name": "Spring blossom", "mood": "Fresh, soft and floral",
     "colours": ["Peach", "Bright Pink (L128)", "Pale Violet (L142)", "Moss Green (L089)"]},
    {"id": "arctic", "category": "Nature", "name": "Arctic", "mood": "Ice, snow and clean cold air",
     "colours": ["Ice blue", "Teal", "Cyan", "Pale Violet (L142)"]},
    {"id": "night-market", "category": "City and party", "name": "Night market", "mood": "Lanterns and busy warmth",
     "colours": ["Golden Amber (L134)", "Mauve (L126)", "Teal", "Ember"]},
    {"id": "main-stage", "category": "Festival", "name": "Main stage", "mood": "The big magenta, cyan and green festival look",
     "colours": ["Follies Pink (L328)", "Cyan", "Green"]},
    {"id": "headliner", "category": "Festival", "name": "Headliner", "mood": "Amber for lift, magenta for mood",
     "colours": ["Golden Amber (L134)", "Dark Magenta (L046)", "Mauve (L126)"]},
    {"id": "jam-band", "category": "Festival", "name": "Jam band", "mood": "Cyan, purple and amber, loose and warm",
     "colours": ["Cyan", "Dark Lavender (L180)", "Golden Amber (L134)"]},
    {"id": "warm-and-cool", "category": "Festival", "name": "Warm and cool",
     "mood": "The classic theatre split: amber against steel blue", "colours": ["Candle", "Moonlight"]},
    {"id": "uv-night", "category": "Festival", "name": "UV night", "mood": "Deep blues and violets, like a blacklight tent",
     "colours": ["Congo Blue (L181)", "Violet", "Deep Blue (L120)"]},
    {"id": "autumn", "category": "Seasonal", "name": "Autumn", "mood": "Fallen leaves and low sun",
     "colours": ["Rust (L777)", "Golden Amber (L134)", "Moss Green (L089)", "Ember"]},
    {"id": "halloween", "category": "Seasonal", "name": "Halloween", "mood": "Pumpkin glow and something purple",
     "colours": ["Orange (L105)", "Violet", "Moss Green (L089)", "Ember"]},
    {"id": "holiday", "category": "Seasonal", "name": "Holiday glow", "mood": "Red, green, gold and candlelight",
     "colours": ["Medium Red (L027)", "Dark Green (L124)", "Gold", "Candle"]},
    # "Barely there": neighbouring colours, changing far below what people notice (gradual-change
    # blindness: Simons, Franconeri and Reimer 2000).
    {"id": "barely-warm", "category": "Barely there", "name": "Warm shades", "mood": "Neighbouring warm tones",
     "colours": ["Candle", "Golden Amber (L134)", "Peach", "Rose", "Coral"]},
    {"id": "barely-cool", "category": "Barely there", "name": "Cool shades", "mood": "Neighbouring cool tones",
     "colours": ["Moonlight", "Ice blue", "Pale Violet (L142)", "Teal"]},
    # "Light and colour": palettes built from the research (docs/research/light-and-colour-research.html). Each is
    # ordered warm half then cool half, so walls and ceilings (which take opposite halves) light the
    # room in contrasting colours and throw coloured shadows.
    {"id": "monets-water", "category": "Light and colour", "name": "Monet's water",
     "mood": "Warm and cool at the same lightness, so it shimmers (Livingstone)",
     "colours": ["Apricot", "Salmon", "Aqua", "Sage"]},
    {"id": "vibrating-edge", "category": "Light and colour", "name": "Vibrating edge",
     "mood": "Orange against azure at equal lightness: the edges hum (Albers)",
     "colours": ["Glow orange", "Ochre", "Azure", "Aqua"]},
    {"id": "goethes-shadows", "category": "Light and colour", "name": "Goethe's shadows",
     "mood": "Warm lamps, cool ceiling: every shadow in the room takes a colour",
     "colours": ["Warm white", "Peach", "Ice blue", "Moonlight"]},
    {"id": "turrell", "category": "Light and colour", "name": "Turrell",
     "mood": "One slow field of colour, magenta through coral to honey",
     "colours": ["Magenta glow", "Soft coral", "Honey"]},
    {"id": "homage", "category": "Light and colour", "name": "Homage",
     "mood": "Nested golds and ambers, after Albers' squares",
     "colours": ["Pale gold", "Honey", "Deep amber", "Ochre"]},
    {"id": "cruz-diez", "category": "Light and colour", "name": "Cruz-Diez",
     "mood": "Red, green and blue rooms of pure colour, for big nights",
     "colours": ["Primary Red (L106)", "Green", "Just Blue (L079)"]},
    {"id": "blue-hour", "category": "Light and colour", "name": "Blue hour",
     "mood": "Blue-greens hold in dim light, with one warm glow (Purkinje)",
     "colours": ["Warm umber", "Deep amber", "Deep teal", "Night teal"]},
    # "Deep and moody": rich, dark, saturated reds and purples (warm half first, as above).
    {"id": "deep-reds-purples", "category": "Deep and moody", "name": "Deep reds and purples",
     "mood": "Rich and dark: crimson and wine sinking into deep purple",
     "colours": ["Crimson", "Deep rose", "Wine", "Grape", "Deep Purple (L797)"]},
    {"id": "velvet-night", "category": "Deep and moody", "name": "Velvet night",
     "mood": "Late and low: oxblood and burgundy under a purple glow",
     "colours": ["Oxblood", "Blood Red (L789)", "Burgundy", "Medium Purple (L049)"]},
    {"id": "amethyst", "category": "Deep and moody", "name": "Amethyst",
     "mood": "Nothing but purples, from light orchid down to deep grape",
     "colours": ["Orchid", "Fuchsia", "Amethyst", "Medium Purple (L049)", "Grape"]},
    # Peter, 18 Oct: blues and greens are too bright late at night, and he loves the deep colours: the late
    # palette is wine and plum under one low amber glow (Blue hour stays too: he may want blue-greens some nights).
    {"id": "late-and-low", "category": "Deep and moody", "name": "Late and low",
     "mood": "For late at night: wine and plum under one low amber glow",
     "colours": ["Deep amber", "Warm umber", "Merlot", "Deep plum", "Damson"]},
    {"id": "port-and-plum", "category": "Deep and moody", "name": "Port and plum",
     "mood": "Claret, plum and a magenta glow, deep enough for the small hours",
     "colours": ["Claret", "Boysenberry", "Magenta night", "Imperial purple"]},
    {"id": "black-cherry", "category": "Deep and moody", "name": "Black cherry",
     "mood": "The darkest reds: black cherry, Bordeaux and blood red, barely lit",
     "colours": ["Mahogany", "Black cherry", "Bordeaux", "Blood Red (L789)"]},
]

CATEGORY_ORDER = ["Light and colour", "Barely there", "Warm and cosy", "Nature", "Dreamy", "Deep and moody",
                  "City and party", "Festival", "High energy", "Seasonal"]


MAX_MY_COLOURS = 200
# Colours in one palette of his: no real limit (the room shows a few at a time, whatever the length), only a
# guard against a runaway list. The lamps take 50 at most; a longer palette is thinned evenly for them.
MAX_PALETTE_COLOURS = 64


class PaletteStore:
    """The built-in palettes plus your own, and colours you made (both saved in palettes.json)."""

    def __init__(self, path: Path):
        self.path = path
        self.mine: list[dict] = []
        self.custom: dict[str, tuple[int, int, int]] = {}   # colours Peter made: name -> RGB
        self._logged: set = set()   # unknown colour names already logged
        self.version = 0          # counts every change (the page refreshes its list; palette flow re-reads)
        data = load_json(path, "palettes.json") or {}
        for c in data.get("colours") if isinstance(data.get("colours"), list) else []:
            if not isinstance(c, dict):
                continue
            rgb = c.get("rgb")
            if (isinstance(c.get("name"), str) and c["name"].strip() and c["name"] not in COLOURS
                    and isinstance(rgb, list) and len(rgb) == 3
                    and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in rgb)):
                self.custom[c["name"]] = tuple(rgb)
        saved = data.get("palettes") if isinstance(data.get("palettes"), list) else []
        self.mine = [p for p in saved if isinstance(p, dict) and isinstance(p.get("id"), str)
                     and isinstance(p.get("name"), str) and self._colours(p)]   # (contrast: checked as one's saved)

    def known(self, name) -> bool:
        return known(name, self.custom)

    def rgb(self, name: str) -> tuple[int, int, int]:
        """A colour's RGB by its name (colournames.resolve, his colours included); a name the desk doesn't know is
        logged and shows the night-safe amber."""
        try:
            return resolve(name, self.custom).to_rgb(rounded=True)
        except UnknownColour:
            self._unknown(name)
            return NIGHT_SAFE[0]

    def _unknown(self, name) -> None:
        """Log a colour name the desk doesn't know, once each (a palette is read many times)."""
        if name not in self._logged:
            self._logged.add(name)
            log.warning("palettes: unknown colour %r left out (shown as the night-safe amber if asked for)", name)

    def _colours(self, p: dict) -> list[str]:
        colours = p.get("colours")
        if not isinstance(colours, list):
            return []
        for c in colours:
            if not self.known(c):
                self._unknown(c)
        return [c for c in colours if self.known(c)][:MAX_PALETTE_COLOURS]

    def all(self) -> list[dict]:
        built = sorted(PALETTES, key=lambda p: CATEGORY_ORDER.index(p["category"]))
        return [{**p, "category": "Yours"} for p in self.mine] + built

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.all() if p["id"] == pid), None)

    def rgbs(self, pid: str) -> list[tuple[int, int, int]]:
        p = self.get(pid)
        return [self.rgb(c) for c in self._colours(p)] if p else []

    def save(self) -> None:
        self.version += 1
        save_json(self.path, {"palettes": self.mine,
                              "colours": [{"name": n, "rgb": list(rgb)} for n, rgb in self.custom.items()]})

    def add(self, name: str, colours: list[str], pid: str | None = None) -> str:
        # a palette never holds the same colour twice (Peter, 24 Oct): a repeat is dropped, the first one kept
        colours = list(dict.fromkeys(self._colours({"colours": colours})))
        if not colours:
            return ""
        name = (name if isinstance(name, str) else "").strip()[:30] or "My palette"
        if pid and any(p["id"] == pid for p in self.mine):
            for p in self.mine:
                if p["id"] == pid:
                    p.update(name=name, colours=colours)
        else:
            base = "mine-" + (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "palette")
            taken = {p["id"] for p in self.all()}
            pid, n = base, 1
            while pid in taken:
                n += 1
                pid = f"{base}-{n}"
            self.mine.append({"id": pid, "name": name, "mood": "Your palette", "colours": colours})
        self.save()
        return pid

    def suggest(self, colours) -> dict:
        """Suggest order for the palette maker: his colours rearranged (unknown names kept, at the end)."""
        colours = [c for c in colours if isinstance(c, str)][:MAX_PALETTE_COLOURS] if isinstance(colours, list) else []
        known = [c for c in colours if self.known(c)]
        out = suggest_order(known, self.rgb)
        rest = [c for c in colours if not self.known(c)]
        options = [{**o, "colours": o["colours"] + rest, "same": o["colours"] + rest == colours} for o in out["options"]]
        return {**out, "colours": out["colours"] + rest, "same": out["colours"] + rest == colours, "options": options}

    def delete(self, pid: str) -> None:
        self.mine = [p for p in self.mine if p["id"] != pid]
        self.save()

    # --- colours Peter makes -----------------------------------------------------------------------------

    def _free_name(self, name: str, old: str | None = None) -> str:
        """The name, or with a number after it if a colour (in the library or his) already reads the same."""
        taken = {short_name(n).lower() for n in COLOURS} | {n.lower() for n in self.custom if n != old}
        out, n = name, 1
        while out.lower() in taken:
            n += 1
            out = f"{name[:27]} {n}"
        return out

    def save_colour(self, name: str, rgb, old: str | None = None) -> str:
        """Make a colour, or change one of his (old: its name before). Returns its name ("" if not saved). A
        renamed colour keeps its place in his palettes; a changed one changes in them, as palettes hold names."""
        if not (isinstance(rgb, (list, tuple)) and len(rgb) == 3
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rgb)):
            return ""
        rgb = tuple(max(0, min(255, round(float(v)))) for v in rgb)
        name = re.sub(r"\s+", " ", name if isinstance(name, str) else "").strip()[:30] or "My colour"
        if old not in self.custom:
            old = None
            if len(self.custom) >= MAX_MY_COLOURS:
                return ""
        name = self._free_name(name, old)
        if old is None:
            self.custom[name] = rgb
        else:
            # Keep his colours in the order he made them, under the new name.
            self.custom = {(name if n == old else n): (rgb if n == old else v) for n, v in self.custom.items()}
            for p in self.mine:
                p["colours"] = [name if c == old else c for c in p["colours"]]
        self.save()
        return name

    def colour_used_in(self, name: str) -> list[str]:
        """The names of his palettes that use this colour."""
        return [p["name"] for p in self.mine if name in p.get("colours", [])]

    def delete_colour(self, name: str) -> list[str]:
        """Delete one of his colours, unless a palette of his uses it: then nothing changes and the palettes'
        names come back, so the phone can say which to change first."""
        used = self.colour_used_in(name)
        if name in self.custom and not used:
            del self.custom[name]
            self.save()
        return used

    def my_colours(self) -> list[dict]:
        return [{"name": n, "hex": "#%02x%02x%02x" % rgb, "group": "Yours", "mine": True,
                 "light": round(to_oklab(rgb)[0] * 100), "usedIn": self.colour_used_in(n)} for n, rgb in self.custom.items()]

    def pool(self) -> list[tuple[str, list[tuple[int, int, int]]]]:
        """Every palette, for palette flow (yours included)."""
        return [(p["name"], [self.rgb(c) for c in self._colours(p)]) for p in self.all() if self._colours(p)]

    def describe(self) -> list[dict]:
        return [{"id": p["id"], "name": p["name"], "category": p["category"], "mood": p.get("mood", ""),
                 "colours": self._colours(p), "mine": p["id"].startswith("mine-"),
                 "swatches": ["#%02x%02x%02x" % self.rgb(c) for c in self._colours(p)]} for p in self.all()]


@functools.lru_cache(maxsize=1)
def _library_colours() -> tuple:
    rows = [(COLOUR_GROUPS.index(colour_group(n, rgb)), -to_oklab(rgb)[0], n, rgb) for n, rgb in COLOURS.items()]
    # "light": Oklab lightness (0-100), so the phone can point out colours of equal lightness in other families:
    # those shimmer together (Livingstone).
    return tuple({"name": n, "short": short_name(n), "hex": "#%02x%02x%02x" % rgb, "group": COLOUR_GROUPS[g],
                  "light": round(-negL * 100)} for g, negL, n, rgb in sorted(rows))


def library() -> dict:
    """The colour library for the phone's palette maker: by family (in COLOUR_GROUPS order), each lightest first,
    every colour with its name and family. Peter's own colours come in the state (myColours), as they change.
    "contract" is colour.contract(): the names, white range and quick buttons the phone apps use (sent once a
    connection, as this is)."""
    return {"colours": list(_library_colours()), "groups": COLOUR_GROUPS, "categories": ["Yours"] + CATEGORY_ORDER,
            "contract": contract(NAMED_WHITES)}


# --- suggesting an order for a palette ----------------------------------------------------------------
# The palette maker's "Suggest order": the same colours, arranged the way the research says palettes work
# best here. A palette is a loop the room moves round (blended in Oklab), walls taking the first half and
# ceilings the second, so:
# - each colour sits next to its closest neighbour, and no fade passes through grey on the way (Oklab);
# - the halves contrast: warm first for the walls, cool second for the ceilings, so shadows take colour
#   (Goethe); a palette of one family splits lighter and deeper instead, a contrast Peter can always see;
# - across the halves, colours of equal lightness meet, so walls and ceilings shimmer (Livingstone, Albers);
# - the first colour leads: the most vivid, leaning to deep reds and purples (Peter's favourites).

def _warmth(lab) -> float:
    """-1 (blue) to 1 (orange), less for paler colours: Oklab hue against the warm/cool axis."""
    _, a, b = lab
    chroma = math.hypot(a, b)
    return math.cos(math.atan2(b, a) - math.radians(60)) * min(1.0, chroma / 0.08)


def _his_kind(lab) -> bool:
    """Deep reds, wines, purples and magentas: Peter's favourites (Oklab hue from purple round to red)."""
    _, a, b = lab
    return math.hypot(a, b) > 0.06 and not 45 <= math.degrees(math.atan2(b, a)) % 360 < 280


def _step(p, q) -> float:
    """How hard the fade from one colour to the next is: how far apart they are in Oklab, plus how much
    colour the middle of the fade loses (a fade between opposites passes through grey)."""
    (L1, a1, b1), (L2, a2, b2) = p, q
    mid = math.hypot((a1 + a2) / 2, (b1 + b2) / 2)
    dip = max(0.0, min(math.hypot(a1, b1), math.hypot(a2, b2)) - mid)
    return math.sqrt((L1 - L2) ** 2 + (a1 - a2) ** 2 + (b1 - b2) ** 2) + 1.5 * dip


def _loop(labs) -> list[int]:
    """The order round the loop with the gentlest fades: every order for a few colours, otherwise the best of
    several starts (by hue, and nearest neighbour from each colour) improved by swapping sections (2-opt)."""
    n = len(labs)
    cost = [[_step(p, q) for q in labs] for p in labs]

    def length(t):
        return sum(cost[t[i - 1]][t[i]] for i in range(len(t)))

    if n <= 3:
        return list(range(n))
    if n <= 8:
        best = min(((0,) + p for p in itertools.permutations(range(1, n)) if p[0] < p[-1]), key=length)
        return list(best)
    starts = [sorted(range(n), key=lambda i: math.atan2(labs[i][2], labs[i][1]))]
    for s in range(0, n, max(1, n // 8)):
        t, left = [s], set(range(n)) - {s}
        while left:
            t.append(min(left, key=lambda j: (cost[t[-1]][j], j)))
            left.discard(t[-1])
        starts.append(t)
    best = None
    for t in sorted(starts, key=length)[:2]:
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                for j in range(i + 2, n if i else n - 1):
                    a, b, c, d = t[i], t[i + 1], t[j], t[(j + 1) % n]
                    if cost[a][c] + cost[b][d] < cost[a][b] + cost[c][d] - 1e-9:
                        t[i + 1:j + 1] = reversed(t[i + 1:j + 1])
                        improved = True
        if best is None or length(t) < length(best) - 1e-9:
            best = t
    return best


def _smooth(names, labs) -> tuple[list[int], str]:
    """Smooth blend: the gentlest loop, warmer half for the walls and cooler for the ceilings (or lighter and
    deeper for one family), equal lightness meeting across the halves, the most vivid colour leading."""
    n = len(names)
    warm = [_warmth(p) for p in labs]
    two_families = max(warm) > 0.3 and min(warm) < -0.3
    loop = _loop(labs)
    first = n - n // 2                        # walls: the first half of the loop; ceilings: the rest

    def mean(xs):
        return sum(xs) / len(xs)

    def key(order):
        a, b = order[:first], order[first:]
        if two_families:
            split = mean([warm[i] for i in a]) - mean([warm[i] for i in b])
        else:
            split = mean([labs[i][0] for i in a]) - mean([labs[i][0] for i in b])
        shimmer = -mean([abs(labs[x][0] - labs[y][0]) for x, y in zip(a, b)])
        lead = math.hypot(labs[order[0]][1], labs[order[0]][2]) + (0.05 if _his_kind(labs[order[0]]) else 0.0)
        return round(split * 20), round(shimmer * 30), lead      # small differences don't count

    turns = [loop[s:] + loop[:s] for s in range(n)]
    turns += [list(reversed(t)) for t in turns]
    best = max(turns, key=key)
    a, b = [short_name(names[i]) for i in best[:first]], [short_name(names[i]) for i in best[first:]]
    if n == 2:
        why = (f"{a[0]} first for the walls, {b[0]} for the ceilings: "
               + ("warmer against cooler, so shadows take colour." if two_families else "lighter against deeper."))
    elif two_families:
        why = (f"Warmer half for the walls ({_span(a)}), cooler half for the ceilings ({_span(b)}); "
               "each colour fades into its neighbour without going grey.")
    else:
        why = (f"Lighter half for the walls ({_span(a)}), deeper half for the ceilings ({_span(b)}); "
               "each colour sits by its closest neighbour, so fades stay clean.")
    return best, why


def _span(xs) -> str:
    return xs[0] if len(xs) == 1 else f"{xs[0]} to {xs[-1]}"


def _rainbow(names, labs) -> tuple[list[int], str]:
    """Rainbow: round the colour wheel from red, through orange, yellow, green and blue to purple and pink, so the
    loop closes back on red. Colours too pale to have a hue (whites) go at the end, lightest first."""
    hued = [i for i, (_, a, b) in enumerate(labs) if math.hypot(a, b) >= 0.03]
    pale = [i for i in range(len(names)) if i not in hued]
    order = sorted(hued, key=lambda i: ((math.degrees(math.atan2(labs[i][2], labs[i][1])) - 15) % 360, -labs[i][0]))
    order += sorted(pale, key=lambda i: -labs[i][0])
    why = (f"Round the colour wheel, from {short_name(names[order[0]])} to {short_name(names[order[-1]])} and back: "
           "every fade stays rich, like a rainbow.")
    return order, why


def _light_to_deep(names, labs) -> tuple[list[int], str]:
    """Light to deep: lightest first (the walls), deepest last (the ceilings), a step he can always see."""
    order = sorted(range(len(names)), key=lambda i: (-labs[i][0], math.atan2(labs[i][2], labs[i][1])))
    first = len(order) - len(order) // 2
    a, b = [short_name(names[i]) for i in order[:first]], [short_name(names[i]) for i in order[first:]]
    return order, (f"Lightest for the walls ({_span(a)}), deepest for the ceilings ({_span(b)}): "
                   "a difference you can always see.")


def _take_turns(names, labs) -> tuple[list[int], str]:
    """Light and deep take turns: lightest, deepest, next lightest, next deepest, so every fade is a clear step.
    Lively, for upbeat music."""
    by_light = sorted(range(len(names)), key=lambda i: (-labs[i][0], math.atan2(labs[i][2], labs[i][1])))
    order = []
    while by_light:
        order.append(by_light.pop(0))
        if by_light:
            order.append(by_light.pop())
    first = ", ".join(short_name(names[i]) for i in order[:3])
    return order, f"Light and deep take turns ({first}{', ...' if len(order) > 3 else ''}): every fade is a clear step, lively for upbeat music."


# The suggested orders, each from a different idea, in plain names Peter can tell apart without seeing colour.
# The light-based two are left out when the colours are all about as light as each other (nothing to see).
ORDER_IDEAS = [("smooth", "Smooth blend", _smooth), ("rainbow", "Rainbow", _rainbow),
               ("light", "Light to deep", _light_to_deep), ("turns", "Light and deep take turns", _take_turns)]


def suggest_order(names: list[str], rgb_of) -> dict:
    """The palette maker's Suggest order: the same colours (every one kept, duplicates too), rearranged in several
    ways, each from a different colour idea, with a plain name and one line saying why. Orders that come out
    the same as one before are left out. colours/why/same are the first (Smooth blend), as before.
    rgb_of gives a colour's RGB from its name."""
    names = list(names)
    n = len(names)
    if n < 2:
        return {"colours": names, "why": "One colour: nothing to arrange yet.", "same": True, "options": []}
    labs = [to_oklab(rgb_of(c)) for c in names]
    spread = max(p[0] for p in labs) - min(p[0] for p in labs)
    options = []
    for key, label, idea in ORDER_IDEAS:
        if key in ("light", "turns") and spread < 0.08:
            continue
        order, why = idea(names, labs)
        out = [names[i] for i in order]
        if any(o["colours"] == out for o in options):
            continue
        options.append({"key": key, "name": label, "why": why, "colours": out, "same": out == names})
    best = options[0]
    return {"colours": best["colours"], "why": best["why"], "same": best["same"], "options": options}


# --- palette flow ------------------------------------------------------------------------------------

def palette_traits(rgbs) -> dict:
    """How warm, vivid and deep (dark and rich) a palette is, and its hues, for choosing where to flow next."""
    hsv = [colorsys.rgb_to_hsv(*(c / 255 for c in rgb)) for rgb in rgbs] or [(0, 0, 1)]
    warm = sum(s for h, s, _ in hsv if h < 0.17 or h > 0.88) / len(hsv)
    cool = sum(s for h, s, _ in hsv if 0.42 < h < 0.78) / len(hsv)
    return {"warmth": clamp01(0.5 + 0.5 * (warm - cool)), "vivid": sum(s for _, s, _ in hsv) / len(hsv),
            "depth": depth(rgbs), "hsv": hsv}


def late_night(hour: float) -> float:
    """How late at night it is for palette flow (0 until about 20:30, 1 from 22:30 to 5:00), from Living's day
    curve, so "late" means the same as it does for the room's whites."""
    from .scenes import day_curve, late_amount
    return late_amount(day_curve(hour)[2])


def night_fit(rgbs) -> float:
    """How well a palette suits late at night, -1 to 1. Peter, 18 Oct: "Blues and greens are too bright for late
    night ... I like the deep colours a lot." So deep palettes and reds, wines, purples and magentas score up; blues
    and greens score down unless they're very dark (in dim light the eye favours them, so they read brighter than
    their values: Purkinje), and so does anything light (evening light should be low: Brown et al. 2022)."""
    if not rgbs:
        return 0.0
    hsv = [colorsys.rgb_to_hsv(*(c / 255 for c in rgb)) for rgb in rgbs]
    ls = [lightness(rgb) for rgb in rgbs]
    redpurple = sum(s for (h, s, _) in hsv if h >= 0.75 or h <= 0.04) / len(hsv)
    bluegreen = sum(s * clamp01((L - 0.3) / 0.25) for (h, s, _), L in zip(hsv, ls) if 0.2 <= h <= 0.72) / len(hsv)
    light = clamp01((sum(ls) / len(ls) - 0.55) / 0.3)
    return max(-1.0, min(1.0, deep_amount(rgbs) + 0.6 * redpurple - 1.4 * bluegreen - 0.6 * light))


class PaletteFlow:
    """Chooses the next palette when the music turns: warmer for major keys, deeper for minor ones, softer
    when the music is calm and more vivid when it's big, deep reds and purples late at night (night_fit), and sharing some colour with the current palette
    so the change feels like one journey. After a couple of minutes in one colour family the eye has
    adapted (Cruz-Diez's colour rooms), so the choice leans towards the other family, which then looks
    extra vivid."""

    def __init__(self, pool, hour_fn=None, night_deep: bool = True):
        """pool: the palettes, as (name, colours), or the palette store itself, whose pool is read again whenever it
        changes (a palette or colour of his saved mid-show is in the next choice)."""
        self.source = pool if hasattr(pool, "version") else None
        self._seen = None
        self._pool = []
        if self.source is None:
            self._pool = self._traits(pool)
        self.recent: list[str] = []
        self.rng = random.Random()               # unseeded: a different journey every time
        self.openers: list[str] = []             # the last few songs' first palettes (a night doesn't repeat itself)
        self.song_first: str | None = None       # ... this song's
        self.hour_fn = hour_fn or clock.hour
        self.night_deep = night_deep             # late at night, lean to deep colours (Peter can turn it off)

    @staticmethod
    def _traits(pool) -> list:
        return [(name, [tuple(c) for c in rgbs], {**palette_traits(rgbs), "night": night_fit(rgbs)})
                for name, rgbs in pool if rgbs]

    @property
    def pool(self) -> list:
        if self.source is not None and self._seen != self.source.version:
            self._seen = self.source.version
            self._pool = self._traits(self.source.pool())
        return self._pool

    def new_song(self) -> None:
        """A new song: its opener joins the last few songs', which the next songs steer away from."""
        if self.song_first:
            self.openers = (self.openers + [self.song_first])[-3:]
        self.song_first = None

    def choose(self, current, mood: float, energy: float, settled: float = 0.0, seed: int | None = None):
        """seed: the same part of the same song gets the same pick (17 Nov); None: a fresh coin each time."""
        if not self.pool:
            return None
        late = late_night(self.hour_fn()) if self.night_deep else 0.0
        traits = palette_traits(current)
        cur, cur_warmth = traits["hsv"], traits["warmth"]
        contrast = min(1.0, settled / 120.0)
        want_warm, want_vivid = 0.5 + 0.35 * mood, 0.35 + 0.6 * energy

        def kinship(hsv):
            near = []
            for h, s, _ in hsv:
                d = min(min(abs(h - h2), 1 - abs(h - h2)) for h2, _, _ in cur)
                near.append(1 - min(1.0, d * 4) * max(s, 0.2))
            return sum(near) / len(near)

        def score(item):
            name, _, t = item
            if name in self.recent:
                return -9.0
            return (-abs(t["warmth"] - want_warm) - abs(t["vivid"] - want_vivid)
                    + 0.6 * (1 - 0.6 * contrast) * kinship(t["hsv"])
                    + 0.4 * contrast * abs(t["warmth"] - cur_warmth)
                    + 0.5 * (max(0.0, -mood) - 0.5 * max(0.0, mood)) * t["depth"]   # minor keys go deep
                    + 3.0 * late * t["night"]           # late at night: deep reds and purples, blues and greens out
                    - (1.2 if name in self.openers else 0.0)     # another song opened with it lately
                    + 0.35 * jitter[name])

        rng = random.Random(seed) if seed is not None else self.rng
        jitter = {name: rng.random() for name, _, _ in self.pool}
        name, rgbs, _ = max(self.pool, key=score)
        self.recent = (self.recent + [name])[-4:]
        if self.song_first is None:
            self.song_first = name
        return name, rgbs


# --- roles: the jobs a palette's colours do (intentional colour, step 1) ----------------------------------
# Peter, 10 Nov 2026: his palettes are built as primary, secondary and tertiary colours, coordinated by colour
# theory. So his order is the jobs: primary -> key (the room's face), secondary -> fill (and the colour that pops
# through on hits), tertiary -> accent (kept for the big moments, the drop). Shadow (the ceiling's colour, the
# breakdowns') is the darkest of the rest. Never reshuffled by lightness: each colour keeps the job his order gives it,
# at its own level (a near-black key lifted, KEY_FLOOR).

ROLE_NAMES = ("key", "fill", "accent", "shadow")


KEY_FLOOR = 0.2            # a key darker than this is lifted to it (a near-black palette)


def _headroom(rgb) -> float:
    """How far a colour's level can be raised before its brightest channel is full."""
    return 1.0 / max(1e-4, max(_lin_c(c) for c in rgb))


def _lin_c(c: float) -> float:
    c = max(0.0, min(255.0, float(c))) / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _scaled(rgb, k: float) -> tuple:
    """The colour at k of its level (the same mix of red, green and blue in linear light)."""
    def back(x):
        return 255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)
    return tuple(back(_lin_c(c) * k) for c in rgb)


def _gain_for(L: float, target: float) -> float:
    """The level (brightness) multiplier that takes a colour of lightness L to lightness target: a light's
    linear output scales with its level, Oklab L with that's cube root."""
    return (target / max(1e-4, L)) ** 3


@dataclass(frozen=True)
class Roles:
    key: tuple
    fill: tuple
    accent: tuple
    shadow: tuple
    made: tuple = ()          # the jobs that had to be made from another colour (the palette had too few)
    index: tuple = ()         # each job's colour's place in the palette (None for one that was made)
    gain: tuple = (1.0, 1.0, 1.0, 1.0)   # each job's level (1 but a near-black key's lift, KEY_FLOOR)
    L: tuple = ()             # each job's lightness as shown (after its gain)
    rest: tuple = ()          # the palette's other colours, in his order: they take turns (step 2)
    line: str = ""            # one plain line for the app

    def of(self, job: str):
        return getattr(self, job)

    def level(self, job: str) -> float:
        return self.gain[ROLE_NAMES.index(job)]


ACCENT_MIN_SAT = 0.25      # a made accent at least this saturated (HSV): never near-white (his rule)
ACCENT_MIN_CHROMA = 0.09   # ... and at least this much colour (Oklab chroma) when taken deeper


def roles(rgbs, names=None) -> Roles:
    """The jobs for a palette's colours (key, fill, accent, shadow), from his order. names (optional) are the
    colours' names, for the app's line. Quick and cached by palette."""
    rgbs = tuple(tuple(float(c) for c in rgb) for rgb in rgbs) or ((255.0, 160.0, 60.0),)
    return _roles(rgbs, tuple(names) if names else None)


@functools.lru_cache(maxsize=256)
def _near_white(rgb) -> bool:
    """A colour that reads as white on a bulb: light and nearly grey (his rule: no white)."""
    h, sat, v = colorsys.rgb_to_hsv(*(max(0.0, c) / 255 for c in rgb))
    return sat < ACCENT_MIN_SAT and v > 0.8


def _made_accent(base) -> tuple:
    """The accent a one- or two-colour palette doesn't give: its partner lifted (paler), so it differs from the key in
    lightness. A pale partner (white, cream) lifted goes white, so it is taken deeper instead: darker, with at least
    ACCENT_MIN_CHROMA of colour (a white's in a warm tint), never near-white."""
    accent = paler(base, 0.6)
    if not _near_white(accent):
        return accent
    L, a, b = to_oklab(base)
    C = math.hypot(a, b)
    if C < 0.02:                                           # no hue of its own: a warm one (candlelight)
        _, a, b = to_oklab(from_kelvin(2200).to_rgb(rounded=True))
        C = math.hypot(a, b)
        k = ACCENT_MIN_CHROMA / C
    else:
        k = max(ACCENT_MIN_CHROMA, C) / C
    return from_oklab((min(L - 0.15, 0.75), a * k, b * k))


# Cached: the engine asks for the jobs for every light, every frame (engine.roles), and working them out (lightness,
# headroom, a made shadow or accent) is too much to repeat per light per frame on the Pi. Roles is frozen, so every
# caller can share one.
@functools.lru_cache(maxsize=256)
def _roles(rgbs: tuple, names) -> Roles:
    n = len(rgbs)
    Ls = [lightness(c) for c in rgbs]
    made = []
    key, ik = rgbs[0], 0
    fill, ifl = (rgbs[1], 1) if n >= 2 else (None, None)
    accent, ia = (rgbs[2], 2) if n >= 3 else (None, None)
    jobs = {"key": key}
    gain = dict.fromkeys(ROLE_NAMES, 1.0)
    # A near-black key (L under KEY_FLOOR) is lifted to it, as far as its own headroom goes: below that there is no
    # room for a shadow under it.
    Lk = Ls[0]
    if Lk < KEY_FLOOR:
        gain["key"] = min(_headroom(key), _gain_for(Lk, KEY_FLOOR))
        Lk = Lk * gain["key"] ** (1 / 3)
    # shadow: the darkest of the colours after his first three that is under the key; else made from the key, darker
    # than the key and its partners (never above the key).
    later = [i for i in range(3, n) if Ls[i] < Lk]
    if later:
        ish = min(later, key=lambda i: Ls[i])
        shadow = rgbs[ish]
    else:
        floor = min([Lk] + [Ls[i] for i in (1, 2) if i < n]) - 0.15
        shadow, ish = (with_lightness(key, floor) if floor > 0.03 else _scaled(key, 0.35)), None
        made.append("shadow")
    if fill is None:
        fill, ifl = mix(key, shadow, 0.4), None
        made.append("fill")
    if accent is None:
        # a two-colour palette: the accent is the partner lifted, so it still differs from the key in lightness
        base = rgbs[1] if n >= 2 else key
        accent, ia = _made_accent(base), None
        made.append("accent")
    jobs.update({"fill": fill, "accent": accent, "shadow": shadow})
    L = {j: lightness(c) for j, c in jobs.items()}
    L["key"] = Lk
    idx = {"key": ik, "fill": ifl, "accent": ia, "shadow": ish}
    used = {i for i in idx.values() if i is not None}
    rest = tuple(i for i in range(n) if i not in used)
    nm = (lambda j: short_name(names[idx[j]]) if names and idx[j] is not None and idx[j] < len(names) else None)
    words = {j: nm(j) for j in ROLE_NAMES}
    if words["key"]:
        line = f"{words['key']} leads"
        line += f", {words['fill']} fills" if words["fill"] else ""
        line += f", {words['accent']} for the big moments" if words["accent"] else ""
        line += f", {words['shadow']} in the shadows" if words["shadow"] else ""
        line += "."
    else:
        line = ""
    return Roles(key=key, fill=fill, accent=accent, shadow=shadow, made=tuple(made),
                 index=tuple(idx[j] for j in ROLE_NAMES), gain=tuple(round(gain[j], 3) for j in ROLE_NAMES),
                 L=tuple(round(L[j], 3) for j in ROLE_NAMES), rest=rest, line=line)
