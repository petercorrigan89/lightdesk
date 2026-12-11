"""The virtual room's server: runs one or two desks (workers) on fake lights, and serves the page that draws the room.

    python -m tools.virtual_room            (scripts/virtual-room.ps1 starts it)

It never touches the real lights, the Pi or the running desk: each desk is a worker process on a fake network
(worker.py), with its own copy of the desk's settings. The page talks to it over a WebSocket: controls go to the
desks as the app's own messages; what each light was told comes back, stamped with the song position.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, Request, WebSocket, WebSocketDisconnect   # (at the top: FastAPI reads the annotations)
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from lightdesk import housefiles, profiles, space
from lightdesk.room import clean

from .capture import LAMP_GAMMA_TABLE
from .design import Design, design_root, migrate
from .songs import SongList
from . import wallfit

HERE = Path(__file__).absolute().parent
REPO = HERE.parent.parent
RATE = 48000                        # the listener's rate (lightdesk/audio.py RATE): songs arrive at it
STATE_FILES = ("lights.json", "room.json", "looks.json", "palettes.json", "state.json", "habits.json")
log = logging.getLogger("virtual-room")


def pi_desk() -> str:
    """The house desk (the Pi), for Save to the house only: LIGHTDESK_PI if set, else the Pi's cable address
    (house.json, lightdesk/housefiles.py)."""
    return os.environ.get("LIGHTDESK_PI") or f"{housefiles.fact('desk_cable')}:8000"


def cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) / "LightDesk" / "virtual-room" if base else Path.home() / ".cache" / "lightdesk-virtual-room"
    root.mkdir(parents=True, exist_ok=True)
    return root


# --- the desk's settings: a copy, never the live ones ---------------------------------------------------------

def gh_path() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    win = Path(r"C:\Program Files\GitHub CLI\gh.exe")
    return str(win) if win.exists() else None


def fetch_state(dest: Path, say=print) -> str:
    """The desk's settings as last night's backup of the Pi has them (read only, from GitHub), into dest. Falls back
    to the files in this repository (no palettes or saved state of Peter's). Returns where they came from."""
    dest.mkdir(parents=True, exist_ok=True)
    gh = gh_path()
    try:
        backup_repo = housefiles.fact("backup_repo")     # the Pi's nightly backup's GitHub project (house.json)
    except housefiles.Missing:
        gh = None                                        # a fresh clone: no house.json, so no backup to fetch
    if gh:
        got = {}
        for name in STATE_FILES + ("LAST_BACKUP.txt",):
            try:
                r = subprocess.run([gh, "api", f"repos/{backup_repo}/contents/{name}",
                                    "-H", "Accept: application/vnd.github.raw"],
                                   capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                break
            if r.returncode == 0 and r.stdout:
                got[name] = r.stdout
        if "lights.json" in got and "room.json" in got:
            for f in STATE_FILES:
                (dest / f).unlink(missing_ok=True)
            for name, data in got.items():
                (dest / name).write_bytes(data)
            when = got.get("LAST_BACKUP.txt", b"").decode(errors="replace").splitlines()
            return ("the Pi's nightly backup" + (f" ({when[0].split(':', 1)[1].strip()})" if when and ":" in when[0] else "")
                    + add_planned(dest))
    housefiles.copy_to(dest)
    for name in ("lights.json", "room.json"):            # a fresh clone has no house files: use the made-up ones
        if not (dest / name).exists():
            shutil.copyfile(housefiles.example(name), dest / name)
    add_planned(dest)
    return "this repository's files (your own palettes and settings weren't available)"


def add_planned(dest: Path) -> str:
    """The lights designed but not installed yet (planned-lights.json: the vine) added to a fetched lights.json, so
    the virtual room shows them as designed. A light the Pi's file already has wins. Returns a note for where the
    settings came from."""
    path = dest / "lights.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    before = json.dumps(cfg.get("lights", []))
    space.with_planned(cfg)
    if json.dumps(cfg["lights"]) == before:
        return ""
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return ", with the planned lights from this repository"


# --- desk versions: this copy, a git branch or commit, or another folder ------------------------------------------

def git(*args, cwd=REPO) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def resolve_version(spec: str, cache: Path) -> tuple[Path, str]:
    """A version to run: "here" (this folder's lightdesk, with any changes not yet committed), "git:<branch or
    commit>" (extracted from git, read only), or "path:<folder>" (another checkout, such as a session's worktree).
    Returns the folder holding lightdesk/ and a label for the page."""
    if spec in ("", "here"):
        try:
            branch = git("rev-parse", "--abbrev-ref", "HEAD")
        except (OSError, subprocess.CalledProcessError):
            branch = "?"
        return REPO, f"this copy ({branch})"
    if spec.startswith("path:"):
        p = Path(spec[5:]).expanduser().absolute()
        if not (p / "lightdesk" / "desk.py").exists():
            raise ValueError(f"no lightdesk in {p}")
        try:
            branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=p)
        except (OSError, subprocess.CalledProcessError):
            branch = p.name
        return p, f"{p.name} ({branch})"
    if spec.startswith("git:"):
        ref = spec[4:]
        if not re.fullmatch(r"[\w./@^~+-]+", ref) or ref.startswith("-"):
            raise ValueError(f"not a branch or commit: {ref!r}")
        sha = git("rev-parse", "--verify", f"{ref}^{{commit}}")
        dest = cache / "versions" / sha[:12]
        if not (dest / "lightdesk" / "desk.py").exists():
            data = subprocess.run(["git", "archive", sha, "lightdesk"], cwd=REPO, capture_output=True, check=True).stdout
            tmp = dest.with_name(dest.name + ".part")
            shutil.rmtree(tmp, ignore_errors=True)
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                tar.extractall(tmp, filter="data")
            shutil.rmtree(dest, ignore_errors=True)
            tmp.rename(dest)
        return dest, f"{ref} ({sha[:7]})"
    raise ValueError(f"unknown version {spec!r}: use here, git:<branch> or path:<folder>")


def known_versions() -> list[dict]:
    """Branches and worktrees the page can offer for B."""
    out = [{"spec": "here", "label": "This copy"}]
    try:
        for b in git("for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads").splitlines()[:25]:
            out.append({"spec": f"git:{b}", "label": f"Branch {b}"})
        wt, path = git("worktree", "list", "--porcelain").splitlines(), None
        for line in wt:
            if line.startswith("worktree "):
                path = line[9:]
            elif line.startswith("branch ") and path and Path(path).absolute() != REPO:
                out.append({"spec": f"path:{path}", "label": f"Working copy {Path(path).name} (uncommitted changes too)"})
    except (OSError, subprocess.CalledProcessError):
        pass
    return out


# --- one desk -----------------------------------------------------------------------------------------------

class Pane:
    """A worker process running one desk, and what it last said about itself."""

    def __init__(self, name: str, spec: str, room: "Room"):
        self.name, self.spec, self.room = name, spec, room
        self.label = spec
        self.proc: asyncio.subprocess.Process | None = None
        self.ready: dict | None = None
        self.snap: dict | None = None
        self.palettes: list | None = None
        self.pos: dict | None = None
        self.error: str | None = None
        self.tasks: list[asyncio.Task] = []

    async def start(self, house: bool = False) -> None:
        src, self.label = resolve_version(self.spec, self.room.cache)
        work = self.room.cache / "work" / f"{self.name}-{os.getpid()}"
        shutil.rmtree(work, ignore_errors=True)
        args = [sys.executable, "-X", "utf8", str(HERE / "worker.py"), "--src", str(src),
                "--state", str(self.room.state_dir), "--work", str(work)]
        if house:
            args.append("--house")
        logf = open(self.room.cache / f"worker-{self.name}.log", "w", encoding="utf-8")
        self.proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE,
                                                        stdout=asyncio.subprocess.PIPE, stderr=logf,
                                                        limit=1 << 22)
        self.tasks = [asyncio.create_task(self._read())]

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.kill()
                await self.proc.wait()
            except ProcessLookupError:
                pass
        self.proc = None
        self.ready = self.snap = None

    def send(self, cmd: dict) -> None:
        if self.proc and self.proc.stdin and self.proc.returncode is None:
            self.proc.stdin.write((json.dumps(cmd) + "\n").encode())

    async def _read(self) -> None:
        assert self.proc and self.proc.stdout
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            k = msg.get("k")
            if k == "ready":
                self.ready = msg
                self.error = None
            elif k == "snap":
                if "palettes" in msg:
                    self.palettes = msg["palettes"]
                self.snap = msg
            elif k == "pos":
                self.pos = msg
            msg["p"] = self.name
            self.room.publish(msg)
        code = await self.proc.wait() if self.proc else None
        if code not in (None, 0, -9, 1 - 2 ** 32) and self.proc is not None:
            self.error = f"the {self.name} desk stopped (exit {code}); see worker-{self.name}.log in {self.room.cache}"
            self.room.publish({"k": "error", "p": self.name, "msg": self.error})


# --- recordings ---------------------------------------------------------------------------------------------

SAFE_FILE = re.compile(r"^(clip\.webm|contact-sheet\.png|audio\.wav|still-\d{4}\.png|notes\.md)$")


class Recording:
    """Everything the desks said while recording, with the page's clip and stills dropped in beside it."""

    def __init__(self, folder: Path, meta: dict):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        self.f = open(folder / "events.jsonl", "w", encoding="utf-8")
        self.started = time.time()

    def add(self, msg: dict) -> None:
        if msg.get("k") in ("b", "s", "l", "pos", "snap", "ended", "ack"):
            self.f.write(json.dumps(msg, separators=(",", ":")) + "\n")

    def close(self) -> None:
        self.f.close()
        try:
            write_timeline(self.folder)
        except Exception as e:  # noqa: BLE001 — the events are kept whatever happens to the summary
            log.warning("Couldn't write the timeline: %s", e)


def write_timeline(folder: Path, step: float = 0.5) -> Path:
    """timeline.md: each light's level and colour in words every half second, per desk, from events.jsonl, so a
    recording can be read without watching it (Peter is colour blind: words, not swatches)."""
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    states: dict = {}
    rows: dict = {}
    feats: dict = {}
    counts: dict = {}
    first: dict = {}
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines() if line]
    live = bool(meta.get("live"))
    for p in sorted({e.get("p", "A") for e in events}):
        mine = [e for e in events if e.get("p", "A") == p]
        plays = [e for e in mine if e["k"] == "ack" and e.get("cmd") == "play"]
        if plays and not live:                    # the stretch recorded: the desk's last play of the song
            mine = [e for e in mine if e.get("e") == plays[-1]["e"]]
        evs = sorted((e for e in mine if e["k"] in ("b", "s", "l", "pos")), key=lambda e: e["t"])
        if not evs:
            continue
        if live:
            t0, t_end = evs[0]["t"], evs[-1]["t"]
        else:
            t0 = float(meta.get("from", 0))
            t_end = t0 + float(meta.get("seconds_recorded") or meta.get("seconds") or 0)
        first[p] = t0
        for e in evs:
            if e["k"] != "pos" and t0 <= e["t"] <= t_end:
                counts.setdefault(p, {}).setdefault(e["id"], []).append(e["t"])
        cur, i, out, ft = {}, 0, [], {}
        t = t0
        while t <= t_end + 1e-9:
            while i < len(evs) and evs[i]["t"] <= t:
                e = evs[i]
                if e["k"] == "pos":
                    if "f" in e:
                        ft = e["f"]
                        if e.get("show"):
                            ft = {**ft, "show": e["show"]}
                elif "n" in e:
                    cur[e["id"]] = (e.get("pc"), e["n"])
                i += 1
            out.append((t, dict(cur), dict(ft)))
            t += step
        rows[p], states[p], feats[p] = out, cur, ft
    lines = [f"# Virtual room recording: {meta.get('name', folder.name)}", ""]
    lines.append(f"Song: {meta.get('song') or 'live (laptop audio)'}; from {meta.get('from', 0):.1f} s. "
                 f"Recorded {meta.get('when', '')}.")
    for p, pane in (meta.get("panes") or {}).items():
        lines.append(f"- Desk {p}: {pane.get('label')}; {pane.get('settings', '')}")
    lines.append("")
    lines.append("Levels are each light's own output as a share of its full (0-100%); colours in the desk's own words. "
                 "Time is the song position (live: seconds from the start of the recording).")
    for p, out in rows.items():
        ids = sorted({k for _, cur, _ in out for k in cur})
        lines += ["", f"## Desk {p}", ""]
        span = max(1e-6, out[-1][0] - out[0][0]) if out else 1
        rates = ", ".join(f"{i} {len([x for x in counts.get(p, {}).get(i, []) if x >= first[p]]) / span:.1f}/s"
                          for i in ids)
        lines.append(f"Messages a second (a bulb gets its colour and its brightness as two): {rates}")
        lines.append("")
        lines.append("| time | heard | " + " | ".join(ids) + " |")
        lines.append("|---|---|" + "---|" * len(ids))
        for t, cur, ft in out:
            rel = t - first[p] if live else t
            heard = ""
            if ft:
                heard = f"{ft.get('bpm', 0)} bpm, energy {ft.get('energy', 0):.2f}"
                if ft.get("show"):
                    heard += f"; {ft['show']}"
            cells = []
            for i in ids:
                pc, n = cur.get(i, (None, "-"))
                cells.append(f"{pc:.0f}% {n}" if isinstance(pc, (int, float)) else n)
            lines.append(f"| {rel:6.1f} | {heard} | " + " | ".join(cells) + " |")
    path = folder / "timeline.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def place_lamps(plan: dict, model: dict) -> dict:
    """The Lamp OS lamps where Peter's plan has them (its `lamp` items, by name); room_model.json only adds how tall
    each stands and where on the wisp's palette it is drawn. A lamp the plan doesn't have keeps the model's own spot."""
    on_plan = {str(it.get("name", "")).lower(): it for it in plan.get("items", []) if it.get("kind") == "lamp"}
    placed = []
    for lp in model.get("lamps", {}).get("list", []):
        it = on_plan.get(str(lp.get("name", "")).lower())
        placed.append({**lp, "x": it["x"], "y": it["y"], "w": it.get("w"), "from_plan": True} if it
                      else {**lp, "from_plan": False})
    model.setdefault("lamps", {})["list"] = placed
    return model


def fix_plan(plan: dict, model: dict) -> dict:
    """The plan with Peter's measurements (room_model.json plan_fix): its depth and the places it sets, by item kind
    and light id. Only while the plan has one of the depths being corrected (when_depth), so a corrected room.json is
    used as it is, apart from tape newer than the Pi's plan (newer_than_pi, by item kind and light id), drawn over any
    plan until the Pi has it. For the picture only: the desk itself keeps the Pi's plan."""
    fix = model.get("plan_fix")
    if not fix:
        return plan
    old = any(abs(float(plan.get("depth", 0)) - d) <= 0.005 for d in fix["when_depth"])
    newer = fix.get("newer_than_pi", {})

    def tape_for(group, key, it):                # newer tape while it still has the Pi's old value: a later
        f = newer.get(group, {}).get(key)        # re-measure on the Pi wins
        return f["set"] if f and all(it.get(k) == v for k, v in f["was"].items()) else None

    def newer_in(p):
        return ([(it, t) for it in p.get("items", []) if (t := tape_for("items", it.get("kind"), it))] +
                [(lt, t) for lid, lt in (p.get("lights") or {}).items() if (t := tape_for("lights", lid, lt))])

    stale = bool(newer_in(plan))
    if not old and not stale:
        return plan
    plan = json.loads(json.dumps(plan))
    if old:
        plan["depth"] = fix["depth"]
        if "width" in fix:
            plan["width"] = fix["width"]
        seen: dict = {}
        for it in plan.get("items", []):         # by kind, by kind and name ("lamp:Bounty"), or by kind and its place
            kind = it.get("kind")                # among that kind on the plan ("speaker#1": the second speaker)
            nth = seen[kind] = seen.get(kind, -1) + 1
            for key in (kind, f"{kind}:{it.get('name')}", f"{kind}#{nth}"):
                it.update(fix.get("items", {}).get(key, {}))
        for lid, place in fix.get("lights", {}).items():
            if lid in plan.get("lights", {}):
                plan["lights"][lid].update(place)
    for it, t in newer_in(plan):
        it.update(t)
    return plan


# --- the house: one vibe saved to the Pi, only when Peter presses Save to the house -----------------------------

VIBE_ID = re.compile(r"(ambient|chill|groove|party|hype|my-[\w-]{1,40})")


class HouseRefused(Exception):
    """The house desk answered but didn't take the vibe (or doesn't have it)."""


def merge_vibe(house: dict, changes: dict) -> dict:
    """The house's own settings for a vibe with only what Peter changed in this room on top: the dials he moved, the
    patterns he added or took off. Everything else stays as the house has it (an unchanged built-in value is never
    sent as an edit of his)."""
    dials = changes.get("dials") or {}
    if not isinstance(dials, dict):
        raise ValueError("dials is not a list of dials")
    out = {"dials": dict(house.get("dials") or {}), "bar": list(house.get("bar") or []),
           "room": list(house.get("room") or []), "colours": house.get("colours")}
    for k, v in dials.items():
        if k not in out["dials"] or not isinstance(v, (int, float)) or not 0 <= float(v) <= 1:
            raise ValueError(f"not a dial: {k}")
        out["dials"][k] = round(float(v), 4)
    for key in ("bar", "room"):
        ch = changes.get(key) or {}
        add, remove = ch.get("add") or [], ch.get("remove") or []
        if not all(isinstance(x, str) and len(x) < 40 for x in [*add, *remove]):
            raise ValueError(f"not a list of {key} patterns")
        out[key] = [x for x in out[key] if x not in remove] + [x for x in add if x not in out[key]]
    return out


async def save_vibe_to_house(vibe: str, changes: dict, host: str | None = None, timeout: float = 6.0) -> dict:
    """Send Peter's changes to one vibe to the house desk: read its settings for that vibe first (the snapshot it sends
    on connecting), merge only what he changed onto them (merge_vibe), and save with the phone app's own message
    (lightdesk/server.py vibe_save). The only thing the virtual room ever sends the Pi. Returns {vibe, settings}; raises
    HouseRefused if the desk doesn't have the vibe or answers that it didn't save it."""
    import websockets
    if not VIBE_ID.fullmatch(str(vibe)) or not isinstance(changes, dict):
        raise ValueError("not a vibe")
    host = host or pi_desk()
    async with asyncio.timeout(timeout):
        async with websockets.connect(f"ws://{host}/ws", open_timeout=timeout) as ws:
            house = None
            while house is None:                       # its snapshot comes first; anything else is skipped
                got = json.loads(await ws.recv())
                for m in got if isinstance(got, list) else [got]:
                    v = m.get("vibes") if isinstance(m, dict) else None
                    if isinstance(v, dict) and isinstance(v.get("list"), list):
                        house = next((x for x in v["list"] if isinstance(x, dict) and x.get("id") == vibe), {})
            if not house:
                raise HouseRefused(f"the house desk has no vibe called {vibe}")
            settings = merge_vibe(house, changes)
            await ws.send(json.dumps({"type": "vibe_save", "vibe": vibe, "settings": settings}))
            while True:
                got = json.loads(await ws.recv())
                for m in got if isinstance(got, list) else [got]:
                    if isinstance(m, dict) and m.get("type") == "vibe_saved":
                        if not m.get("vibe"):
                            raise HouseRefused("the house desk didn't take it")
                        return {"vibe": str(m["vibe"]), "settings": settings}


def same_site_json(headers) -> bool:
    """A request this page made: JSON, from this server's own address (a form or another site can't send it, so a
    page elsewhere on the web can't make the room save anything to the house)."""
    ctype = (headers.get("content-type") or "").split(";")[0].strip().lower()
    origin, host = headers.get("origin"), headers.get("host")
    return ctype == "application/json" and bool(origin) and bool(host) and origin in (f"http://{host}", f"https://{host}")


# --- the room: panes, music, pages ----------------------------------------------------------------------------

class Room:
    def __init__(self, cache: Path, state_dir: Path, state_from: str):
        self.cache, self.state_dir, self.state_from = cache, state_dir, state_from
        self.panes: dict[str, Pane] = {}
        self.pages: set = set()
        self.recording: Recording | None = None
        self.songs = SongList(cache / "songs")       # the song list (songs.py), remembered across restarts
        self.song: dict | None = self.songs.entry(self.songs.current) if self.songs.current else None
        self.live = False
        self.house = False
        self.outbox: asyncio.Queue | None = None
        self.startup_songs: list[Path] = []       # songs named when the server was started (--song), for the page
        self.startup_done: set[int] = set()       # ... those the page has prepared and added to the list
        self.design_root = cache / "design"       # main() points it at design.design_root()
        self.shared: list[dict] = []              # controls sent to both desks, in order: a desk started later gets them
        self.house_host = None                    # the house desk Save to the house sends to: None, pi_desk() (tests: a stand-in)

    def model(self) -> dict:
        """What the page draws: the plan (each light on it with its height, and a straight strip its length, as the
        desk's room.clean gives them), every light's points in the room (space.points: a pixel map's for the vine),
        the vine map's outputs (which drawn path each output's pixels run along, and from which end), the model."""
        room = json.loads((self.state_dir / "room.json").read_text(encoding="utf-8"))
        lights = profiles.read(self.state_dir / "lights.json")
        model = wallfit.load_model()   # the walls' photos and frames placed by the fit to the tape
        room = fix_plan(room, model)
        room["lights"] = clean(room, list(room.get("lights") or {}))["lights"]   # (only the lights: fix_plan's items stay)
        model = place_lamps(room, model)
        maps = {lc["id"]: space.load_map(lc["map"]) for lc in lights["lights"] if "map" in lc}
        return {"plan": room, "model": model,
                "fixtures": lights.get("fixtures", []), "stateFrom": self.state_from,
                "lights": [{k: lc.get(k) for k in ("id", "name", "room", "driver", "pixels", "reverse", "runs_along")} for lc in lights["lights"]],
                "space": space.points(room, lights["lights"]),
                "maps": {lid: {"per_metre": m["per_metre"], "outputs": m["outputs"]} for lid, m in maps.items()},
                "lampGamma": list(LAMP_GAMMA_TABLE)}

    def hello(self) -> dict:
        return {"k": "hello", "room": self.model(), "song": self.song, "live": self.live, "house": self.house,
                "recording": None if self.recording is None else self.recording.folder.name,
                "recordings": str(self.cache / "recordings"),
                "songs": self.songs.listing(),
                "startupSongs": [{"i": i, "name": f.name} for i, f in enumerate(self.startup_songs)
                                 if i not in self.startup_done],
                "panes": {n: {"spec": p.spec, "label": p.label, "ready": p.ready, "snap": p.snap,
                              "palettes": p.palettes, "error": p.error} for n, p in self.panes.items()}}

    def publish(self, msg: dict) -> None:
        if self.recording is not None:
            self.recording.add(msg)
        if self.outbox is not None and self.pages:
            self.outbox.put_nowait(json.dumps(msg, separators=(",", ":")))

    async def pump(self) -> None:
        """Sends to every open page from one place, so a slow page holds up only itself."""
        self.outbox = asyncio.Queue()
        while True:
            msg = await self.outbox.get()
            batch = [msg]
            while not self.outbox.empty() and len(batch) < 200:
                batch.append(self.outbox.get_nowait())
            text = "[" + ",".join(batch) + "]"
            for ws in list(self.pages):
                try:
                    await asyncio.wait_for(ws.send_text(text), 2.0)
                except Exception:  # noqa: BLE001
                    self.pages.discard(ws)

    async def set_pane(self, name: str, spec: str | None) -> None:
        old = self.panes.pop(name, None)
        if old:
            await old.stop()
        if spec is None:
            self.publish({"k": "pane", "p": name, "gone": True})
            return
        pane = Pane(name, spec, self)
        self.panes[name] = pane
        try:
            await pane.start(self.house)
        except (ValueError, OSError, subprocess.CalledProcessError) as e:
            self.panes.pop(name, None)
            self.publish({"k": "error", "p": name, "msg": f"couldn't start {spec}: {e}"})
            return
        self.publish({"k": "pane", "p": name, "spec": spec, "label": pane.label})
        for cmd in self.shared:                   # the settings both desks have been given, so they start alike
            pane.send(cmd)
        if self.song:
            pane.send({"cmd": "song", "path": self.song["path"]})
        if self.live:
            pane.send({"cmd": "live", "on": True})

    def to(self, target: str, cmd: dict) -> None:
        if target == "both" and cmd.get("cmd") in ("app", "hour"):
            self.shared.append(cmd)
        for n, p in self.panes.items():
            if target in ("both", n):
                p.send(cmd)

    def add_song(self, data: bytes, name: str) -> dict:
        return self.songs.add(data, name)

    def stamp(self, pos: float) -> dict:
        """"That bit was bad": what the room knows (the song, or the live input, and the position), kept in the
        room's own bad_bits.jsonl, apart from the desk's line-input stamps."""
        song = None if self.live or not self.song else self.song.get("name")
        entry = {"song": song, "live": bool(self.live), "pos": round(max(0.0, pos), 2), "wall": round(time.time(), 3)}
        path = self.cache / "bad_bits.jsonl"
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            log.warning("Couldn't note a bad bit: %s", e)
            return {"error": f"couldn't note it ({e})"}
        return {**entry, "file": str(path)}

    def select_song(self, sid: str) -> dict:
        """Play this song from the list: the desks load it from its file at once (it was prepared when added)."""
        self.song = self.songs.select(sid)
        self.live = False
        self.to("both", {"cmd": "song", "path": self.song["path"]})
        return self.song

    def remove_song(self, sid: str) -> None:
        playing = self.song is not None and self.song["id"] == sid
        self.songs.remove(sid, in_use=playing)     # the desks may be playing it: its file stays till next time


def song_wav(song_path: str, start: float, seconds: float, dest: Path) -> None:
    """The stretch of the song a recording covers, as a WAV beside it (so a reviewer hears what was shown)."""
    import wave
    pcm = np.load(song_path, mmap_mode="r")
    a, b = int(max(0, start) * RATE), int(max(0, start + seconds) * RATE)
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.ascontiguousarray(pcm[a:b]).tobytes())


DEMO = HERE / "demo.json"


def demo_reels() -> list:
    """The Demo button's reels (demo.json): which song, which stretch, and each scene's caption and cue."""
    return json.loads(DEMO.read_text(encoding="utf-8"))["reels"]


def demo_song_pcm(reel: dict) -> bytes:
    """The reel's song as the song list keeps it (16-bit stereo at RATE), read from Peter's music folder."""
    from tools.listening_check.run import read_wav
    path = Path(os.path.expanduser(reel["folder"])) / reel["song"]
    if not path.exists():
        raise FileNotFoundError(f"{reel['song']} isn't in {reel['folder']}")
    return read_wav(path).tobytes()


def song_file_pcm(data: bytes, name: str) -> bytes:
    """A chosen song file (MP3, M4A, WAV, FLAC...) as the song list keeps it (16-bit stereo at RATE), decoded here
    by Windows (tools/listening_check/decode.py) the way the scorecard reads songs, not by the browser."""
    import tempfile
    from tools.scorecard.cli import read_song
    suffix = "".join(c for c in Path(name).suffix.lower() if c.isalnum() or c == ".")[:8]
    if suffix in ("", ".", ".npy"):
        suffix = ".bin"
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / f"song{suffix}"
        path.write_bytes(data)
        return np.ascontiguousarray(read_song(path)).tobytes()


def startup_song_pcm(path: Path) -> bytes:
    """A song named on the command line (--song), read from its file the same way."""
    from tools.scorecard.cli import read_song
    return np.ascontiguousarray(read_song(path)).tobytes()


def make_app(room: Room, first: dict):
    @asynccontextmanager
    async def lifespan(app):
        pump = asyncio.create_task(room.pump())
        for name, spec in first.items():
            await room.set_pane(name, spec)
        yield
        pump.cancel()
        for p in list(room.panes.values()):
            await p.stop()
        if room.recording:
            room.recording.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/api/versions")
    async def versions():
        return await asyncio.to_thread(known_versions)

    def songs_changed():
        room.publish({"k": "songs", **room.songs.listing()})

    async def add_decoded(read, name: str):
        try:
            data = await asyncio.to_thread(read)
        except Exception:  # noqa: BLE001 — anything Windows can't decode (or a broken file)
            log.warning("Couldn't read the song %s", name, exc_info=True)
            return JSONResponse({"error": "couldn't read it"}, status_code=400)
        if len(data) < RATE * 4:
            return JSONResponse({"error": "too short"}, status_code=400)
        try:
            out = await asyncio.to_thread(room.add_song, data, name[:200])
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        songs_changed()
        return out

    @app.post("/api/songs")
    async def song_add(request: Request, name: str = "song"):
        """A song file chosen on the page, sent as it is: decoded here (song_file_pcm)."""
        data = await request.body()
        if not data:
            return JSONResponse({"error": "empty file"}, status_code=400)
        return await add_decoded(lambda: song_file_pcm(data, name), name)

    @app.post("/api/startup-song/{i}")
    async def startup_song(i: int):
        """A song named on the command line, onto the list (once)."""
        if not 0 <= i < len(room.startup_songs):
            return JSONResponse({"error": "none"}, status_code=404)
        path = room.startup_songs[i]
        out = await add_decoded(lambda: startup_song_pcm(path), path.name)
        if isinstance(out, dict):
            room.startup_done.add(i)
        return out

    @app.post("/api/bad-bit")
    async def bad_bit(body: dict = Body(default={})):
        """"That bit was bad", pressed in the room: the song and the position the page was playing, noted in the
        room's own bad_bits.jsonl. Not the desk's recording stamps: those are on the Pi's clock, for its line input."""
        try:
            pos = float(body.get("pos"))
        except (TypeError, ValueError):
            return JSONResponse({"error": "no song position"}, status_code=400)
        return await asyncio.to_thread(room.stamp, pos)

    @app.get("/api/demo")
    async def demo_list():
        return {"reels": await asyncio.to_thread(demo_reels)}

    @app.post("/api/demo/{rid}/song")
    async def demo_song(rid: str):
        """Put the reel's song on the list (once: it's found if it's there already) and say which it is."""
        reel = next((r for r in await asyncio.to_thread(demo_reels) if r["id"] == rid), None)
        if reel is None:
            return JSONResponse({"error": "no such reel"}, status_code=404)
        try:
            data = await asyncio.to_thread(demo_song_pcm, reel)
            out = await asyncio.to_thread(room.add_song, data, reel["song"][:200])
        except (OSError, ValueError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        songs_changed()
        return out

    @app.get("/api/songs")
    async def song_list():
        return room.songs.listing()

    @app.get("/api/songs/{sid}.pcm")
    async def song_pcm(sid: str):
        if room.songs.get(sid) is None:
            return JSONResponse({"error": "no such song"}, status_code=404)
        return StreamingResponse(room.songs.pcm_parts(sid), media_type="application/octet-stream")

    @app.post("/api/songs/{sid}/play")
    async def song_select(sid: str):
        if room.songs.get(sid) is None:
            return JSONResponse({"error": "no such song"}, status_code=404)
        out = room.select_song(sid)
        room.publish({"k": "song", **out})
        songs_changed()
        return out

    @app.delete("/api/songs/{sid}")
    async def song_remove(sid: str):
        room.remove_song(sid)
        songs_changed()
        return room.songs.listing()

    @app.post("/api/songs/{sid}/move")
    async def song_move(sid: str, to: int):
        room.songs.move(sid, to)
        songs_changed()
        return room.songs.listing()

    @app.post("/api/record/start")
    async def record_start(request: Request):
        meta = await request.json()
        if room.recording:
            room.recording.close()
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        name = re.sub(r"[^\w-]+", "-", str(meta.get("name") or "demo"))[:60].strip("-") or "demo"
        folder = room.cache / "recordings" / f"{stamp}_{name}"
        meta.update(when=time.strftime("%Y-%m-%d %H:%M:%S"), live=room.live, song=(room.song or {}).get("name"),
                    panes={n: {"label": p.label, "spec": p.spec, **(meta.get("panes", {}).get(n) or {})}
                           for n, p in room.panes.items()})
        room.recording = Recording(folder, meta)
        return {"folder": str(folder), "id": folder.name}

    @app.post("/api/record/stop")
    async def record_stop(request: Request):
        info = await request.json()
        rec, room.recording = room.recording, None
        if rec is None:
            return {"error": "not recording"}
        meta_path = rec.folder / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["seconds_recorded"] = float(info.get("seconds") or 0)
        meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        await asyncio.to_thread(rec.close)
        if room.song and not room.live and info.get("seconds"):
            await asyncio.to_thread(song_wav, room.song["path"], float(info.get("from", 0)),
                                    float(info["seconds"]), rec.folder / "audio.wav")
        return {"folder": str(rec.folder), "id": rec.folder.name}

    @app.get("/api/recording/{rid}/{fname}")
    async def recording_file(rid: str, fname: str):
        folder = room.cache / "recordings" / rid
        if fname not in ("meta.json", "events.jsonl", "audio.wav", "timeline.md") or not re.fullmatch(r"[\w-]+", rid) \
                or not (folder / fname).is_file():
            return JSONResponse({"error": "no"}, status_code=404)
        return FileResponse(folder / fname)

    @app.put("/api/record/{rid}/{fname}")
    async def record_file(rid: str, fname: str, request: Request):
        folder = (room.cache / "recordings" / rid)
        if not SAFE_FILE.match(fname) or not re.fullmatch(r"[\w-]+", rid) or not folder.is_dir():
            return JSONResponse({"error": "no"}, status_code=400)
        (folder / fname).write_bytes(await request.body())
        return {"saved": str(folder / fname)}

    # --- the vine and the wall photos (design.py) ---
    design = Design(room.design_root)

    @app.get("/api/vine")
    async def vine_get():
        return {**design.load(), "photoFiles": design.photos(), "folder": str(design.root)}

    @app.put("/api/vine")
    async def vine_put(request: Request):
        try:
            saved = await asyncio.to_thread(design.save, json.loads(await request.body()))
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            return JSONResponse({"error": f"not saved: {e}"}, status_code=400)
        return {"saved": str(design.vine_file), "paths": len(saved["paths"])}

    @app.post("/api/house/vibe")
    async def house_vibe(request: Request):
        import websockets
        if not same_site_json(request.headers):
            return JSONResponse({"error": "only this page can send to the house"}, status_code=403)
        try:
            host = room.house_host or pi_desk()
        except housefiles.Missing as e:
            return JSONResponse({"error": str(e)}, status_code=500)
        try:
            body = await request.json()
            done = await save_vibe_to_house(body.get("vibe"), body.get("changes"), host=host)
        except (ValueError, AttributeError, TypeError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except HouseRefused as e:
            return JSONResponse({"error": str(e)}, status_code=502)
        except (OSError, TimeoutError) as e:
            return JSONResponse({"error": f"couldn't reach the house desk at {host} ({e.__class__.__name__})"},
                                status_code=502)
        except (websockets.exceptions.WebSocketException, json.JSONDecodeError) as e:
            return JSONResponse({"error": f"the house desk at {host} didn't answer as expected ({e.__class__.__name__})"},
                                status_code=502)
        return {"saved": done["vibe"], "to": host}

    @app.get("/api/vine/sides")
    async def vine_sides():
        # The LED side of each run of stem, decided by vine/housing/make_pieces.py (build_order) for the saved design,
        # so the room's glow and the printed pieces agree. Empty, with the reason (the room shows it), when make_pieces
        # can't cut it; empty with no reason when nothing is drawn yet. Only reads: make_pieces.load() derives the route
        # without writing route.json (a make_pieces.py run is its one writer).
        def sides():
            d = design.load()
            if not d.get("paths"):
                return {}   # nothing drawn (and so nothing placed on a photo yet): no runs, nothing stale
            housing = str(Path(__file__).resolve().parents[2] / "vine" / "housing")
            if housing not in sys.path:
                sys.path.insert(0, housing)
            import make_pieces
            d, route, _ = make_pieces.load(d)   # the same checks as a make_pieces run (moved wall photos)
            return make_pieces.led_sides(d, route["art"])
        try:
            return {"sides": await asyncio.to_thread(sides)}
        except (SystemExit, Exception) as e:   # make_pieces exits with its reason when the design can't be cut
            return {"sides": {}, "error": str(e)}

    @app.get("/api/vine/earlier")
    async def vine_earlier():
        return await asyncio.to_thread(design.earlier)

    @app.post("/api/vine/restore")
    async def vine_restore(request: Request):
        try:
            name = (await request.json()).get("file", "")
            saved = await asyncio.to_thread(design.restore, str(name))
        except (ValueError, AttributeError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return {"paths": len(saved["paths"])}

    @app.get("/api/wall-photo/{wall}")
    async def wall_photo(wall: str):
        f = design.photo(wall)
        if f is None:
            return JSONResponse({"error": "no photo"}, status_code=404)
        response = FileResponse(f)
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.put("/api/wall-photo/{wall}")
    async def wall_photo_put(wall: str, request: Request):
        try:
            f = await asyncio.to_thread(design.save_photo, wall, await request.body())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return {"saved": str(f), "photoFiles": design.photos()}

    @app.delete("/api/wall-photo/{wall}")
    async def wall_photo_delete(wall: str):
        design.remove_photo(wall)
        return {"photoFiles": design.photos()}

    @app.post("/api/open-photos-folder")
    async def open_photos(request: Request):
        # Only the page itself: a JSON request can't be sent from another website without the browser asking this
        # server first (a plain form post could), so another site can't open windows on this computer.
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return JSONResponse({"error": "JSON only"}, status_code=415)
        return {"folder": str(design.open_photos_folder())}

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        await sock.send_text(json.dumps([room.hello()]))
        room.pages.add(sock)
        try:
            while True:
                msg = json.loads(await sock.receive_text())
                await handle(msg)
        except WebSocketDisconnect:
            pass
        finally:
            room.pages.discard(sock)

    async def handle(msg: dict) -> None:
        op = msg.get("op")
        target = msg.get("to", "both")
        if op == "app":                                  # a control, as the app sends it
            room.to(target, {"cmd": "app", "msg": msg.get("msg") or {}})
        elif op == "play":
            room.live = False
            room.to("both", {"cmd": "play", "pos": float(msg.get("pos", 0))})
        elif op == "pause":
            room.to("both", {"cmd": "pause", "pos": msg.get("pos")})
        elif op == "live":
            room.live = bool(msg.get("on"))
            room.to("both", {"cmd": "live", "on": room.live})
            room.publish({"k": "live", "on": room.live})
        elif op == "hour":
            room.to(target, {"cmd": "hour", "value": msg.get("value")})
        elif op == "house":
            room.house = bool(msg.get("on"))
            room.to(target, {"cmd": "app", "msg": {"type": "house_auto", "on": room.house}})
        elif op == "pane":
            await room.set_pane(msg.get("pane", "B"), msg.get("spec"))

    app.mount("/", FreshFiles(directory=HERE / "web", html=True), name="web")
    return app


class FreshFiles(StaticFiles):
    """The page's files, which the browser checks for a newer copy on every load (its ETag makes that cheap): without
    this a browser keeps an old room3d.js for a while and an updated room is drawn with the old code."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def clear_folder(folder: Path) -> None:
    """Empty folder (making it if needed), or stop with a clear message: on Windows a file another program holds open
    can't be deleted, and silently skipping it would leave the last backup's settings mixed in with this run's."""
    folder.mkdir(parents=True, exist_ok=True)
    for item in folder.iterdir():
        try:
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()
        except OSError as e:
            raise SystemExit(f"Couldn't clear {item} ({e.strerror or e}). Something has it open: maybe another "
                             "virtual room is still running. Close it and try again.") from e


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m tools.virtual_room", description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--a", default="here", help="desk A: here, git:<branch> or path:<folder> (default: this copy)")
    ap.add_argument("--b", default=None, help="desk B, for comparing (default: none; choose on the page)")
    ap.add_argument("--state", default=None, help="a folder with the desk's settings to use instead of the backup")
    ap.add_argument("--song", nargs="+", action="extend", default=[],
                    help="music files for the page to prepare and add to its song list when it opens")
    ap.add_argument("--design", default=None,
                    help="the folder for the vine and wall photos (default: Documents/LightDesk/virtual-room/design)")
    ap.add_argument("--offline", action="store_true", help="don't fetch the backup; use this repository's files")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cache = cache_root()
    print(f"Virtual room: files in {cache}", flush=True)
    if args.state:
        state_dir, state_from = Path(args.state).absolute(), f"the folder {args.state}"
    else:
        state_dir = cache / "state"
        if args.offline:
            clear_folder(state_dir)
            housefiles.copy_to(state_dir)
            state_from = "this repository's files (--offline)"
        else:
            print("Getting the desk's settings from last night's backup of the Pi (read only)...", flush=True)
            state_from = fetch_state(state_dir)
    print(f"  Settings from {state_from}.", flush=True)
    room = Room(cache, state_dir, state_from)
    for f in args.song:
        p = Path(f).expanduser().absolute()
        if not p.is_file():
            raise SystemExit(f"No such song: {p}")
        room.startup_songs.append(p)
    room.design_root = Path(args.design).expanduser().absolute() if args.design else design_root()
    if not args.design:
        for line in migrate(cache / "design", room.design_root):    # the design's old place (before 17 Nov)
            print(f"  {line}", flush=True)
    print(f"  Vine and wall photos in {room.design_root}", flush=True)
    first = {"A": args.a}
    if args.b:
        first["B"] = args.b
    import uvicorn
    print("Starting the desk on fake lights (nothing is sent to the real lights)...", flush=True)
    print(f"\n  Open this in your browser:  http://127.0.0.1:{args.port}/\n", flush=True)
    uvicorn.run(make_app(room, first), host="127.0.0.1", port=args.port, log_level="warning")
