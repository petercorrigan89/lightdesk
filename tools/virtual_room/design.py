"""Peter's designs for new fittings, drawn in the virtual room: the LED vine (paths of addressable pixels on the walls)
and the photos of his walls he draws over.

Kept outside the repository, in Documents\\LightDesk\\virtual-room\\design\\ (design_root()), so a design survives
every branch, worktree and update of the code. Not under %LOCALAPPDATA%: the Claude app keeps a private copy of that
folder for the programs it starts, so a page Peter opened and a check Claude ran saw two different designs (16 Nov).
The first start after the move copies the old folder across (migrate(): nothing is deleted or overwritten).

    design/vine.json            the vine: its paths, each path's LED settings and every LED's place in the room
    design/history/             earlier versions (vine-<time>.json): one at each start, then one every 5 minutes
    design/walls/<wall>.jpg     a straight-on photo of a wall (dj, dining, tv, kitchenback...; .jpg, .png or .webp)

vine.json (version 1) is written for the desk to use later as each pixel's position:

    {"version": 1, "units": "metres",
     "axes": "x along the TV wall from its left corner, y into the room (the plan's y), z up from the floor",
     "paths": [{"name": "...", "wall_points": [[s, h], ...],    # the drawn points: along the walls (s), height (h)
                "settings": {...}, "length": 3.42,
                "art": {"murge-print": "behind"},                        # each crossing of framed art: over it or behind it
                "leds": [[x, y, z], ...]}],                      # LED 0 first, in the order the data runs
     "photos": {"dj": {"left": 0, "width": 4.216, "bottom": 0, "height": 2.139}},   # his own photo placings
     "placed": {"dj": {"left": -0.125, "width": 4.26, "bottom": 0, "height": 2.14}},  # where each photo was when saved
     "run": [["tv", 3.785], ["dj", 4.216], ...]}                  # the walls `s` was measured round, and their lengths

`s` is metres along the room's walls, round the room from the TV wall's left corner (TV wall, DJ wall, the back wall,
the kitchen's far wall, the hallway, the tiger wall: room_model.json outline), so a path carries round a corner
without a break. `run` lets the page carry a design over when the walls are redrawn (a design without one was drawn
round the walls as they were before 17 Nov); `placed` lets it move the points with a wall photo that has moved since
(wallfit.py fits the photos to the tape). The page works the LEDs' places out; this file only checks and keeps
them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

# kitchenend: the step-in wall by the hallway, gone since 17 Nov (the kitchen's far wall runs straight on into the
# hallway); kept so a design saved round it still loads and is carried onto today's walls.
WALLS = ("tv", "dj", "dining", "kitchenback", "kitchen", "kitchenend", "hallfar", "hallend", "hallnear", "tiger", "jog")
PHOTO_TYPES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"RIFF": ".webp"}
MAX_PHOTO = 40 * 1024 * 1024
MAX_DESIGN = 8 * 1024 * 1024
KEEP = 30                       # copies kept in history
HISTORY_EVERY = 300             # seconds: the page saves half a second after each change, so a copy goes to history
                                # at the first save of each run and then at most this often (30 copies: hours of work)
MAX_PATHS, MAX_POINTS, MAX_LEDS = 50, 400, 5000
MIN_SIZE = 0.1                  # a photo's smallest width or height on its wall (metres)


ART_MODES = ("over", "behind")
ART_KEY = r"[a-z0-9-]{1,44}(\.\d{1,2})?"   # a crossing: the art's id, then .2, .3 for its later crossings
MOVED_NOTE = "MOVED.txt"


def design_root() -> Path:
    """Where designs live: LIGHTDESK_DESIGN if set, else Documents\\LightDesk\\virtual-room\\design (the user's
    Documents folder as Windows has it, so a Documents moved to another drive or OneDrive is followed)."""
    if os.environ.get("LIGHTDESK_DESIGN"):
        return Path(os.environ["LIGHTDESK_DESIGN"]).expanduser().absolute()
    docs = None
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:     # CSIDL_PERSONAL: Documents
                docs = Path(buf.value)
        except (OSError, AttributeError):
            docs = None
    if docs is None or not docs.is_dir():
        docs = Path.home() / "Documents"
    if not docs.is_dir():
        docs = Path.home()
    return docs / "LightDesk" / "virtual-room" / "design"


def migrate(old: Path, new: Path) -> list[str]:
    """Copy a design from its old folder into the new one, once. Never deletes or overwrites anything: a file the new
    folder lacks is copied; two different vine.json files both stay (the newer is the design, the other goes to
    history); a different photo of the same name is kept under from-old-folder\\. The old folder is left as it was,
    with MOVED.txt saying where it went (so it is copied once). Returns what it did, in words."""
    said: list[str] = []
    if old.resolve() == new.resolve() or not old.is_dir() or (old / MOVED_NOTE).exists():
        return said
    files = [f for f in old.rglob("*") if f.is_file() and f.name != MOVED_NOTE]
    if not files:
        return said
    new.mkdir(parents=True, exist_ok=True)
    (new / "history").mkdir(exist_ok=True)
    copied = kept = 0
    for f in files:
        rel = f.relative_to(old)
        dest = new / rel
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            copied += 1
            continue
        if dest.read_bytes() == f.read_bytes():
            continue
        if rel.as_posix() == "vine.json":
            stamp = time.strftime("%Y%m%d-%H%M%S")
            if f.stat().st_mtime > dest.stat().st_mtime:        # the old folder's is newer: it becomes the design
                shutil.copy2(dest, _free(new / "history" / f"vine-{stamp}-before-move.json"))
                shutil.copy2(f, dest)
                said.append("The old folder's vine was newer: it is the design now; the other is in history.")
            else:
                shutil.copy2(f, _free(new / "history" / f"vine-{stamp}-old-folder.json"))
                said.append("The old folder's vine was older: it is in history.")
        else:
            shutil.copy2(f, _free(new / "from-old-folder" / rel))
        kept += 1
    (old / MOVED_NOTE).write_text(
        f"This design was copied to {new} on {time.strftime('%Y-%m-%d %H:%M')}.\n"
        "The virtual room uses that folder now. Nothing here was deleted; you can remove this folder when you like.\n",
        encoding="utf-8")
    said.insert(0, f"Moved the design from {old} to {new}: {copied} files copied"
                   + (f", {kept} kept beside the new ones" if kept else "") + ".")
    return said


def _free(dest: Path) -> Path:
    """`dest`, or the same name with -2, -3... if it is taken (nothing is ever overwritten)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    k, out = 2, dest
    while out.exists():
        out, k = dest.with_name(f"{dest.stem}-{k}{dest.suffix}"), k + 1
    return out


class Design:
    def __init__(self, root: Path):
        self.root = root
        self.walls = root / "walls"
        self.history = root / "history"
        for d in (self.root, self.walls, self.history):     # made at the server's start, so the folders are there
            d.mkdir(parents=True, exist_ok=True)
        self._kept_at: float | None = None          # when this run last put a copy in history

    # --- the vine ---
    @property
    def vine_file(self) -> Path:
        return self.root / "vine.json"

    def load(self) -> dict:
        try:
            return json.loads(self.vine_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "paths": [], "photos": {}}

    def save(self, data: dict) -> dict:
        """Check and keep a design. The one it replaces goes to history first, at the first save of this run and then
        at most every HISTORY_EVERY seconds (the last KEEP copies are kept)."""
        clean = check(data)
        text = json.dumps(clean, indent=1)
        if len(text) > MAX_DESIGN:
            raise ValueError("design too large")
        if self.vine_file.is_file():
            old = self.vine_file.read_text(encoding="utf-8")
            if old.strip() == text.strip():
                return clean
            if self._kept_at is None or time.monotonic() - self._kept_at >= HISTORY_EVERY:
                self._keep(old)
        tmp = self.vine_file.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.vine_file)
        return clean

    def _keep(self, old: str) -> None:
        self._kept_at = time.monotonic()
        now = time.time()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        dest, k = self.history / f"vine-{stamp}.json", 1
        while dest.exists():                        # two in the same millisecond: keep both
            dest, k = self.history / f"vine-{stamp}-{k}.json", k + 1
        dest.write_text(old, encoding="utf-8")
        for f in sorted(self.history.glob("vine-*.json"))[:-KEEP]:
            f.unlink(missing_ok=True)

    def earlier(self) -> list[dict]:
        """The copies in history, newest first, each with when it was kept and what it held."""
        out = []
        for f in sorted(self.history.glob("vine-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                paths = d.get("paths", [])
                leds = sum(len(p.get("leds", [])) for p in paths)
                metres = sum(float(p.get("length", 0)) for p in paths)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            out.append({"file": f.name, "when": time.strftime("%d %b %H:%M", time.localtime(f.stat().st_mtime)),
                        "paths": len(paths), "leds": leds, "metres": round(metres, 2)})
        return out

    def restore(self, name: str) -> dict:
        """Make an earlier copy the design again. The design it replaces goes to history first, always."""
        if not re.fullmatch(r"vine-[\w.-]{1,80}\.json", name) or not (self.history / name).is_file():
            raise ValueError("no such earlier version")
        data = json.loads((self.history / name).read_text(encoding="utf-8"))
        if self.vine_file.is_file():
            self._kept_at = None                    # so the save below keeps the current one, however recent
        return self.save(data)

    # --- wall photos ---
    def photo(self, wall: str) -> Path | None:
        if wall not in WALLS:
            return None
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            f = self.walls / f"{wall}{ext}"
            if f.is_file():
                return f
        return None

    def photos(self) -> dict:
        """Each wall with a photo, and when it changed (for the page to fetch a new one)."""
        out = {}
        for wall in WALLS:
            f = self.photo(wall)
            if f:
                out[wall] = int(f.stat().st_mtime)
        return out

    def save_photo(self, wall: str, data: bytes) -> Path:
        if wall not in WALLS:
            raise ValueError(f"no wall {wall!r}")
        if len(data) > MAX_PHOTO:
            raise ValueError("photo too large")
        ext = next((e for magic, e in PHOTO_TYPES.items() if data.startswith(magic)), None)
        if ext is None or (ext == ".webp" and data[8:12] != b"WEBP"):
            raise ValueError("not a JPEG, PNG or WebP photo")
        for old in self.walls.glob(f"{wall}.*"):
            old.unlink(missing_ok=True)
        f = self.walls / f"{wall}{ext}"
        f.write_bytes(data)
        return f

    def open_photos_folder(self, opener=None) -> Path:
        """Show the photos folder in this computer's file window, made first if it went (Windows says "Location is
        not available" for a missing one). Opens a window on Peter's screen: tests pass their own `opener`."""
        self.walls.mkdir(parents=True, exist_ok=True)
        opener = opener or getattr(os, "startfile", None)
        if opener:
            opener(self.walls)
        return self.walls

    def remove_photo(self, wall: str) -> None:
        if wall in WALLS:
            for old in self.walls.glob(f"{wall}.*"):
                old.unlink(missing_ok=True)


def _num(v, lo: float, hi: float) -> float:
    v = float(v)
    if not (lo <= v <= hi):
        raise ValueError(f"{v} out of range")
    return round(v, 4)


def check(data: dict) -> dict:
    """A design as the page sent it, checked: numbers in range, names short, nothing else kept. Anything malformed or
    over the limits is refused whole (ValueError), never cut short."""
    if not isinstance(data, dict):
        raise ValueError("not a design")
    raw = data.get("paths", [])
    if not isinstance(raw, list) or len(raw) > MAX_PATHS:
        raise ValueError(f"at most {MAX_PATHS} paths")
    paths = []
    for p in raw:
        if not isinstance(p, dict) or not isinstance(p.get("settings") or {}, dict):
            raise ValueError("a path is not a path")
        wp, lp = p.get("wall_points", []), p.get("leds", [])
        if not isinstance(wp, list) or len(wp) > MAX_POINTS:
            raise ValueError(f"at most {MAX_POINTS} points a path")
        if not isinstance(lp, list) or len(lp) > MAX_LEDS:
            raise ValueError(f"at most {MAX_LEDS} LEDs a path")
        pts = [[_num(s, -100, 100), _num(h, -1, 5)] for s, h in wp]
        leds = [[_num(x, -20, 20), _num(y, -20, 20), _num(z, -1, 5)] for x, y, z in lp]
        settings = {k: v for k, v in (p.get("settings") or {}).items()
                    if re.fullmatch(r"[a-z_]{1,24}", k) and isinstance(v, (int, float, str, bool)) and len(str(v)) < 40}
        art = p.get("art") or {}
        if not isinstance(art, dict) or len(art) > 200:
            raise ValueError("art crossings are not a list of crossings")
        art = {str(k): v for k, v in art.items() if re.fullmatch(ART_KEY, str(k)) and v in ART_MODES}
        # The chosen crossings Auto puts back, each with its reason (hover text): {key: {"mode": ..., "why": ...}}.
        picks = p.get("picks") or {}
        if not isinstance(picks, dict) or len(picks) > 200:
            raise ValueError("picks are not a list of crossings")
        picks = {str(k): {"mode": v["mode"], "why": str(v.get("why", ""))[:300]} for k, v in picks.items()
                 if re.fullmatch(ART_KEY, str(k)) and isinstance(v, dict) and v.get("mode") in ART_MODES}
        out_p = {"name": str(p.get("name", "Path"))[:60], "wall_points": pts, "settings": settings,
                 "length": _num(p.get("length", 0), 0, 500), "leds": leds}
        if art:
            out_p["art"] = art
        if picks:
            out_p["picks"] = picks
        paths.append(out_p)
    photos = {}
    raw_photos = data.get("photos") or {}
    if not isinstance(raw_photos, dict):
        raise ValueError("photos is not a list of walls")
    for wall, ph in raw_photos.items():
        if wall in WALLS and isinstance(ph, dict):
            photos[wall] = {k: _num(ph[k], -20, 20) for k in ("left", "width", "bottom", "height") if k in ph}
            for k in ("width", "height"):
                if k in photos[wall]:
                    photos[wall][k] = max(MIN_SIZE, photos[wall][k])
    out = {"version": 1, "units": "metres",
           "axes": "x along the TV wall from its left corner, y into the room (the plan's y), z up from the floor",
           "paths": paths, "photos": photos}
    raw_placed = data.get("placed")
    if raw_placed is not None:
        if not isinstance(raw_placed, dict) or not all(
                w in WALLS and isinstance(pl, dict) and all(k in pl for k in ("left", "width", "bottom", "height"))
                for w, pl in raw_placed.items()):
            raise ValueError("placed is not a list of walls with their photo's place")
        out["placed"] = {w: {"left": _num(pl["left"], -20, 20), "width": _num(pl["width"], MIN_SIZE, 20),
                             "bottom": _num(pl["bottom"], -20, 20), "height": _num(pl["height"], MIN_SIZE, 20)}
                         for w, pl in raw_placed.items()}
    run = data.get("run")
    if run is not None:
        if not isinstance(run, list) or len(run) > 40 or not all(
                isinstance(w, list) and len(w) == 2 and isinstance(w[0], str) and re.fullmatch(r"[a-z]{1,16}", w[0])
                for w in run):
            raise ValueError("run is not a list of walls")
        out["run"] = [[w[0], _num(w[1], 0, 50)] for w in run]
    for k in ("show_photos",):
        if isinstance(data.get(k), str) and len(data[k]) < 24:
            out[k] = data[k]
    return out
