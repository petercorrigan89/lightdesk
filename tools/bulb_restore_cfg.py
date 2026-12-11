"""Put a bulb back from a file tools/bulb_to_3bus.py saved: its LEDs, E1.31 and power-on settings and its presets.

    .venv/Scripts/python.exe tools/bulb_restore_cfg.py --file <saved .json>          show it
    .venv/Scripts/python.exe tools/bulb_restore_cfg.py --file <saved .json> --yes    write it, restart it, check it

Only with Peter's yes, and only to the bulb the file was saved from: the MAC saved with it finds the bulb in
lights.json (at the address the desk last saw it at, so a bulb that has moved address is still found), and the bulb
must answer with that MAC. A file saved without its MAC needs --ip, and goes only to the bulb lights.json has there
with the MAC it answers with. Writes back the saved LED settings (hw.led), realtime settings (if.live) and power-on
settings (def: the preset it starts with), each whole, and its presets file, nothing else: the settings first (a
settings post can make WLED rewrite its files), then the presets file, then the restart, which starts it with both;
after the restart it reads them all back and says what didn't take.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo: lightdesk and tools import as packages)
from lightdesk.finder import norm_mac  # noqa: E402
from tools.bulb_to_3bus import check_ip, ip_for_mac, read_uptime, restart, restore_body, upload_presets  # noqa: E402
from tools.wled_setup import get_json, post_json  # noqa: E402


def find_bulb(saved: dict, ip: str | None) -> tuple:
    """(address, MAC) of the bulb the file goes back to, its MAC checked against the file and lights.json
    (SystemExit if it can't be matched)."""
    mac = norm_mac(str((saved.get("_target") or {}).get("mac") or ""))
    if mac:
        ip = ip or ip_for_mac(mac)
    elif not ip:
        raise SystemExit("That file has no MAC saved with it: give the bulb's address (--ip); nothing written.")
    answered = norm_mac(str(get_json(ip, "/json/info", timeout=5).get("mac") or ""))
    if mac and answered != mac:
        raise SystemExit(f"That file was saved from MAC {mac}, but {ip} answered as MAC {answered or '?'}; nothing "
                         f"written.")
    check_ip(ip, answered)
    return ip, answered


def differences(want, got, path: str) -> list:
    """Every value in want that got doesn't have the same (lists and objects compared item by item)."""
    if isinstance(want, dict):
        got = got if isinstance(got, dict) else {}
        return [d for k, v in want.items() for d in differences(v, got.get(k), f"{path}.{k}")]
    if isinstance(want, list) and want and isinstance(want[0], dict):
        got = got if isinstance(got, list) else []
        if len(got) != len(want):
            return [f"{path}: {len(got)} items, not {len(want)}"]
        return [d for i, (w, g) in enumerate(zip(want, got)) for d in differences(w, g, f"{path}.{i}")]
    return [] if got == want else [f"{path}: {got!r}, not {want!r}"]


def both_ways(want, got, path: str) -> list:
    """Each place want and got differ, once: a key only in want is missing, one only in got not saved, a value
    that differs is what got has, not what want has (lists and objects compared item by item)."""
    if isinstance(want, dict) and isinstance(got, dict):
        return [d for k in sorted(want.keys() | got.keys())
                for d in ([f"{path}.{k}: missing"] if k not in got else
                          [f"{path}.{k}: not saved"] if k not in want else
                          both_ways(want[k], got[k], f"{path}.{k}"))]
    if isinstance(want, list) and isinstance(got, list) and any(isinstance(x, dict) for x in want + got):
        if len(got) != len(want):
            return [f"{path}: {len(got)} items, not {len(want)}"]
        return [d for i, (w, g) in enumerate(zip(want, got)) for d in both_ways(w, g, f"{path}.{i}")]
    return [] if got == want else [f"{path}: {got!r}, not {want!r}"]


def preset_differences(want, got) -> list:
    """Where two presets files differ in what they mean, each difference once: a preset or value added on either
    side counts, numbers by value (1 and 1.0 the same), key order ignored, and WLED's empty preset 0 the same as
    none."""
    def meant(p):
        p = p if isinstance(p, dict) else {}
        return {k: v for k, v in p.items() if not (k == "0" and v == {})}
    return both_ways(meant(want), meant(got), "presets")


def mismatches(saved: dict, cfg: dict, presets) -> list:
    """What the bulb read back after the restore got wrong: each setting written, and its presets (if saved)."""
    body = restore_body(saved)
    bad = differences({**body, "hw": {"led": {k: v for k, v in body["hw"]["led"].items() if k != "total"}}}, cfg, "")
    if "_presets" in saved:
        bad += preset_differences(saved["_presets"], presets)
    return [b.lstrip(".") for b in bad]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, type=Path)
    ap.add_argument("--ip", help="its address (only needed for a file saved without its MAC)")
    ap.add_argument("--yes", action="store_true", help="write it (otherwise only show it)")
    a = ap.parse_args()
    saved = json.loads(a.file.read_text(encoding="utf-8"))
    ip, mac = find_bulb(saved, a.ip)
    body = restore_body(saved)
    has_presets = isinstance(saved.get("_presets"), dict)
    print(f"{ip} (MAC {mac}): back to {len(body['hw']['led']['ins'])} LED(s), DMX mode "
          f"{body['if']['live']['dmx'].get('mode')}, starting with preset {body.get('def', {}).get('ps', '?')}"
          + (f", {len(saved['_presets'])} preset(s)" if has_presets else
             " (no presets in this file: its presets stay as they are)"))
    if not a.yes:
        print(json.dumps(body, indent=1))
        print("Nothing written (add --yes).")
        return 0
    before = read_uptime(ip)             # first: if it can't be read, nothing is written (not half-applied)
    post_json(ip, "/json/cfg", body)
    if has_presets:
        upload_presets(ip, saved["_presets"])
    restart(ip, before)
    try:
        bad = mismatches(saved, get_json(ip, "/json/cfg", timeout=5),
                         get_json(ip, "/presets.json", timeout=5) if has_presets else None)
    except Exception as e:  # noqa: BLE001 — unchecked counts as wrong
        bad = [f"couldn't read it back ({e})"]
    if bad:
        print("Restored and back up, but these didn't take:\n  " + "\n  ".join(bad))
        return 1
    print("Restored, back up and checked. Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
