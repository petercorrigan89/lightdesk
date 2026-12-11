"""Switch one WLED bulb to DMX mode 5 on three LEDs (RGB, warm white, cool white), for "dmx_mode": 5 in lights.json.

    .venv/Scripts/python.exe tools/bulb_to_3bus.py --ip <address>            show what it would change (writes nothing)
    .venv/Scripts/python.exe tools/bulb_to_3bus.py --ip <address> --yes      save its settings, change them, restart it

Only with the owner's yes, and only for a bulb in lights.json whose MAC there matches the one it answers with. Before
anything is written its whole settings (/json/cfg, with its power-on settings, "def") and its presets
(presets.json) are saved to a file (--out) with its address and MAC, and tools/bulb_restore_cfg.py puts both back
(the desk later saves its own power-on preset there and makes it the one the bulb starts with). What it changes, and
nothing else:
  - its one 5-channel PWM LED becomes three: a 3-channel PWM (RGB, white management None) on the first three pins, then
    a 1-channel PWM each (white management Max) for warm white and cool white, all with dithering on, same frequency.
    The rest of its LED settings (frame rate, global white management, current limits, ...) go back with them as they
    were: WLED resets any it isn't sent (cfg.cpp: a missing "fps" is 0, which starves its web page; a missing "rgbwm"
    is the per-LED one);
  - E1.31's DMX mode becomes 5, Multi DRGB, and "force max brightness" goes off (with it on, the dimmer is ignored).
After the restart it reads the settings back; if any isn't what it should be, it puts the saved ones back and says so.
Warm white is the 5-channel LED's fourth pin and cool white its fifth (WLED's order, not yet checked on the bulb); if a
bench check shows them the other way round, --swap-whites swaps them. The desk checks these settings on connect
(WledE131SunBulb.SETUP). Run again on a bulb already changed, it says so and writes nothing; on one already split
into three LEDs but with DMX mode or force max brightness wrong, it keeps its three LEDs and changes only those.
"""
import argparse
import copy
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo: lightdesk and tools import as packages)
from lightdesk import housefiles  # noqa: E402
from lightdesk.finder import norm_mac  # noqa: E402
from tools.wled_setup import get_json, post_json  # noqa: E402

BACKUPS = Path.home() / "Documents" / "LightDesk" / "bulb-backups"   # (outside the repo: settings carry Wi-Fi names)
LIGHTS = housefiles.path("lights.json")
TYPES = [43, 41, 41]                      # PWM RGB, then PWM white twice
RGBWM = [0, 4, 4]                         # white management: None for the RGB, Max for each white
BOOT_WAIT = 60                            # seconds a restart may take before it's given up on


def bulbs(path: Path = LIGHTS) -> dict:
    """The WLED bulbs in lights.json (the strip has "pixels"; only bulbs are changed): address -> MAC ("" if it has
    none). Its address is the one the desk last saw it at (addresses.json, next to lights.json) if there is one."""
    lights = json.loads(path.read_text(encoding="utf-8"))["lights"]
    try:
        moved = json.loads((path.parent / "addresses.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        moved = {}
    moved = moved if isinstance(moved, dict) else {}
    found = {}
    for lc in lights:
        if lc.get("driver") == "wled" and "pixels" not in lc and lc.get("ip"):
            ip = moved.get(lc.get("id")) if isinstance(moved.get(lc.get("id")), str) else lc["ip"]
            found[ip] = norm_mac(str(lc.get("mac") or ""))
    return found


def bulb_ips(path: Path = LIGHTS) -> set:
    """The WLED bulbs' addresses (bulbs)."""
    return set(bulbs(path))


def check_ip(ip: str, mac: str, path: Path = LIGHTS) -> None:
    """The bulb at ip, which answered with mac, is the WLED bulb lights.json has there (SystemExit if not)."""
    known = bulbs(path)
    if ip not in known:
        raise SystemExit(f"{ip} isn't a WLED bulb in {path.name}; nothing written.")
    if not known[ip] or not mac or known[ip] != norm_mac(mac):
        raise SystemExit(f"{ip} answered as MAC {norm_mac(mac or '') or '?'}, but {path.name} has MAC {known[ip] or '?'} "
                         f"there: not the same bulb (or no MAC to check). Nothing written.")


def ip_for_mac(mac: str, path: Path = LIGHTS) -> str:
    """The address of the WLED bulb with this MAC in lights.json (SystemExit if there's none)."""
    want = norm_mac(mac or "")
    for ip, known in bulbs(path).items():
        if known and known == want:
            return ip
    raise SystemExit(f"No WLED bulb in {path.name} has MAC {want or '?'}; nothing written.")


def three_buses(ins: list, swap_whites: bool = False) -> list:
    """The bulb's LED list as three LEDs, from its one 5-channel PWM LED (ValueError if it isn't one)."""
    if len(ins) != 1 or len(ins[0].get("pin", [])) != 5:
        raise ValueError(f"expected one LED on five pins, found {json.dumps(ins)}")
    one = ins[0]
    pins = list(one["pin"])
    warm, cool = (pins[4], pins[3]) if swap_whites else (pins[3], pins[4])

    def bus(start, type_, pin, rgbwm):
        b = copy.deepcopy(one)
        b.update({"start": start, "len": 1, "type": type_, "pin": pin, "rgbwm": rgbwm, "ref": True, "skip": 0,
                  "rev": False})
        return b
    return [bus(0, TYPES[0], pins[:3], RGBWM[0]), bus(1, TYPES[1], [warm], RGBWM[1]),
            bus(2, TYPES[2], [cool], RGBWM[2])]


def is_split(cfg: dict) -> bool:
    """Its LEDs are already the three (RGB, warm, cool)."""
    ins = cfg.get("hw", {}).get("led", {}).get("ins", [])
    return [b.get("type") for b in ins] == TYPES and [b.get("rgbwm") for b in ins] == RGBWM


def is_converted(cfg: dict) -> bool:
    """Its LEDs are already the three and its E1.31 is mode 5 with force max brightness off."""
    live = cfg.get("if", {}).get("live", {})
    return is_split(cfg) and live.get("dmx", {}).get("mode") == 5 and live.get("maxbri") is False


def change(cfg: dict, swap_whites: bool = False) -> dict:
    """The settings to post: its whole LED settings as they are with only the LED list replaced by the three (WLED
    resets any LED setting it isn't sent; a bulb already split keeps its three as they are), DMX mode 5 and force max
    brightness off."""
    led = copy.deepcopy(cfg["hw"]["led"])
    if not is_split(cfg):
        led["ins"] = three_buses(led["ins"], swap_whites)
    return {"hw": {"led": led}, "if": {"live": {"maxbri": False, "dmx": {"mode": 5}}}}


def mismatches(before: dict, after: dict, swap_whites: bool = False) -> list:
    """What the settings read back after the restart got wrong: every LED setting but the list (and the count, which
    follows it) as it was, the three LEDs as sent (frequency and all), mode 5, force max brightness off."""
    want = change(before, swap_whites)
    led, got = want["hw"]["led"], after.get("hw", {}).get("led", {})
    bad = [f"hw.led.{k}: {got.get(k)!r}, not {v!r}" for k, v in led.items() if k not in ("ins", "total")
           and got.get(k) != v]
    ins = got.get("ins", [])
    if len(ins) != len(led["ins"]):
        bad.append(f"{len(ins)} LEDs, not {len(led['ins'])}")
    for i, (w, g) in enumerate(zip(led["ins"], ins)):
        bad += [f"LED {i} {k}: {g.get(k)!r}, not {w.get(k)!r}" for k in ("type", "pin", "rgbwm", "freq", "start",
                                                                         "len", "ref") if g.get(k) != w.get(k)]
    live = after.get("if", {}).get("live", {})
    if live.get("dmx", {}).get("mode") != 5:
        bad.append(f"DMX mode {live.get('dmx', {}).get('mode')!r}, not 5")
    if live.get("maxbri") is not False:
        bad.append(f"force max brightness {live.get('maxbri')!r}, not off")
    return bad


def restore_body(saved: dict) -> dict:
    """Saved settings to post back: its LEDs, its realtime (E1.31) settings and its power-on settings ("def": the
    preset it starts with, on, brightness), each whole."""
    body = {"hw": {"led": saved["hw"]["led"]}, "if": {"live": saved["if"]["live"]}}
    if isinstance(saved.get("def"), dict):
        body["def"] = saved["def"]
    return body


def save(ip: str, mac: str, cfg: dict, presets: dict, out: Path) -> Path:
    """Its whole settings (power-on settings and all) and its presets, with its address and MAC, to a new file."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{ip.replace('.', '-')}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({**cfg, "_presets": presets, "_target": {"ip": ip, "mac": norm_mac(mac or "")}}, indent=1),
                    encoding="utf-8")
    return path


def upload_presets(ip: str, presets: dict) -> None:
    """Its presets file replaced by these (WLED's file upload, as its own editor does it; refused while its settings
    PIN is locked). OSError if it isn't taken."""
    boundary = f"----lightdesk{uuid.uuid4().hex}"
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="data"; filename="/presets.json"\r\n'
            f"Content-Type: application/json\r\n\r\n").encode() + json.dumps(presets, separators=(",", ":")).encode() \
        + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"http://{ip}/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        said = r.read().decode(errors="replace")
    if "uploaded" not in said.lower():
        raise OSError(f"its presets weren't taken ({said.strip()[:80]!r})")


def is_back(uptime, before) -> bool:
    """Whether the uptime it answers with is a new start: below the uptime it had before the restart. Without that
    uptime it can't be told (a bulb started seconds before would pass any time-based guess), so never."""
    return isinstance(uptime, (int, float)) and isinstance(before, (int, float)) and uptime < before


def read_uptime(ip: str) -> float:
    """Its uptime (a few tries), what restart tells its return by; SystemExit if it can't be read."""
    for _ in range(3):
        try:
            up = get_json(ip, "/json/info", timeout=5).get("uptime")
        except Exception:  # noqa: BLE001 — tried again
            up = None
        if isinstance(up, (int, float)):
            return up
        time.sleep(1)
    raise SystemExit(f"{ip}: its uptime couldn't be read (its return from a restart couldn't be told), so nothing "
                     f"was written to it this time and it wasn't restarted.")


def restart(ip: str, before: float) -> dict:
    """Restart it and wait until it's back (its uptime starting again, is_back): its info, or SystemExit. before
    is its uptime from read_uptime, read before anything was written, so a bulb whose uptime can't be read is
    neither written to nor restarted."""
    asked = time.monotonic()
    try:
        post_json(ip, "/json/state", {"rb": True})
    except Exception:  # noqa: BLE001 — it may drop the connection as it restarts; it's checked below
        pass
    time.sleep(3)
    end = asked + BOOT_WAIT
    while time.monotonic() < end:
        try:
            info = get_json(ip, "/json/info", timeout=2)
            if is_back(info.get("uptime"), before):
                return info
        except Exception:  # noqa: BLE001 — still restarting
            pass
        time.sleep(2)
    raise SystemExit(f"{ip} didn't come back within {BOOT_WAIT} s; its saved settings are in the backup file.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", required=True)
    ap.add_argument("--yes", action="store_true", help="write it (otherwise only show it)")
    ap.add_argument("--swap-whites", action="store_true", help="warm white on the fifth pin, cool on the fourth")
    ap.add_argument("--out", type=Path, default=BACKUPS, help=f"where its settings are saved first ({BACKUPS})")
    a = ap.parse_args()
    mac = get_json(a.ip, "/json/info", timeout=5).get("mac", "")
    check_ip(a.ip, mac)
    cfg = get_json(a.ip, "/json/cfg", timeout=5)
    name = cfg.get("id", {}).get("name", "?")
    if is_converted(cfg):
        print(f"{a.ip} ({name}) is already converted: three LEDs, DMX mode 5. Nothing written.")
        return 0
    body = change(cfg, a.swap_whites)
    print(f"{a.ip}: {name}, DMX mode {cfg['if']['live']['dmx'].get('mode')} -> 5"
          + (" (already three LEDs: kept as they are)" if is_split(cfg) else ""))
    print(json.dumps(body, indent=1))
    if not a.yes:
        print("Nothing written (add --yes).")
        return 0
    presets = get_json(a.ip, "/presets.json", timeout=5)
    print(f"Saved its settings and presets to {save(a.ip, mac, cfg, presets, a.out)}")
    before = read_uptime(a.ip)           # first: if it can't be read, nothing is written (not half-applied)
    post_json(a.ip, "/json/cfg", body)
    restart(a.ip, before)
    try:
        bad = mismatches(cfg, get_json(a.ip, "/json/cfg", timeout=5), a.swap_whites)
    except Exception as e:  # noqa: BLE001 — unchecked counts as wrong
        bad = [f"couldn't read its settings back ({e})"]
    if bad:
        print("After the restart its settings aren't right:\n  " + "\n  ".join(bad))
        print("Putting the saved settings back.")
        before = read_uptime(a.ip)       # (as above: read before writing)
        post_json(a.ip, "/json/cfg", restore_body(cfg))
        restart(a.ip, before)
        print("Restored. Nothing changed on it.")
        return 1
    print("Changed and checked: three LEDs, DMX mode 5, everything else as it was. Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
