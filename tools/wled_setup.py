"""Find the WLED light bar on the network, set it up, and (with --switch) make it the desk's light bar.

    .venv/Scripts/python.exe tools/wled_setup.py              find it and show what it is
    .venv/Scripts/python.exe tools/wled_setup.py --configure  108 LEDs on GPIO 16, safe power limit, name
    .venv/Scripts/python.exe tools/wled_setup.py --switch     use it as "bar" in this repository's lights.json

The Pi's lights.json is the real one (docs/adr/0004): --switch changes this computer's copy of it (beside the repo,
gitignored); put it on the Pi with scripts/pi/pi-config.ps1 -Push lights.json.

Add --ip <address> to skip the search. Nothing here changes what the LEDs show.
"""
import argparse
import concurrent.futures
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent.parent))
from lightdesk import finder, housefiles  # noqa: E402
from lightdesk.drivers import WledStrip  # noqa: E402

LEDS = 108                 # 3 sections of 36
DATA_PIN = 16
# The bar's current limit and mA per LED are the desk's (WledStrip: its power cap stays under them), so the two can't
# disagree: 1300 mA on its 5 V 2.1 A supply.
POWER_LIMIT_MA = WledStrip.POWER_MA
LED_MA = WledStrip.LED_MA


def get_json(ip: str, path: str, timeout: float = 1.5):
    with urllib.request.urlopen(f"http://{ip}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode())


def post_json(ip: str, path: str, body: dict):
    req = urllib.request.Request(f"http://{ip}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.read().decode()


def subnet() -> str:
    return finder.local_ip().rsplit(".", 1)[0]   # the network the router (house.json) is on


def find() -> list[tuple[str, dict]]:
    base = subnet()

    def probe(n):
        ip = f"{base}.{n}"
        try:
            info = get_json(ip, "/json/info", 0.8)
            return (ip, info) if info.get("brand") == "WLED" else None
        except Exception:  # noqa: BLE001 — most addresses aren't WLED
            return None

    with concurrent.futures.ThreadPoolExecutor(64) as pool:
        return [r for r in pool.map(probe, range(1, 255)) if r]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip")
    ap.add_argument("--configure", action="store_true")
    ap.add_argument("--switch", action="store_true")
    a = ap.parse_args()

    if a.ip:
        found = [(a.ip, get_json(a.ip, "/json/info"))]
    else:
        print("Looking for WLED on the network…")
        found = find()
    if not found:
        print("No WLED found. Check the ESP32 is powered and joined to your Wi-Fi (see the install steps).")
        sys.exit(1)
    for ip, info in found:
        leds = info.get("leds", {})
        print(f"Found WLED at {ip}: name '{info.get('name')}', version {info.get('ver')}, "
              f"{leds.get('count')} LEDs set, power limit {leds.get('maxpwr')} mA")
    if len(found) > 1 and not a.ip:
        print("More than one WLED: run again with --ip to pick the light bar.")
        sys.exit(1)
    ip, info = found[0]

    if a.configure:
        cfg = {"id": {"name": "Light bar"},
               "hw": {"led": {"total": LEDS, "maxpwr": POWER_LIMIT_MA, "fps": 42,   # (fps: a cfg
                              # post without it sets it to 0)
                              "ins": [{"start": 0, "len": LEDS, "pin": [DATA_PIN], "order": 0, "rev": False,
                                       "skip": 0, "type": 22, "ledma": LED_MA}]}},   # (ledma is per output)
               "if": {"live": {"maxbri": True}}}   # Force max brightness: the desk decides the levels (WledStrip)
        post_json(ip, "/json/cfg", cfg)
        print(f"Configured: {LEDS} LEDs (WS281x, GRB order) on GPIO {DATA_PIN}, power limit {POWER_LIMIT_MA} mA. "
              "WLED restarts itself to apply this; give it 10 seconds.")

    if a.switch:
        path = housefiles.path("lights.json")   # this computer's copy of the house's lights.json
        cfg = json.loads(path.read_text(encoding="utf-8"))
        for i, light in enumerate(cfg["lights"]):
            if light["id"] == "bar":
                cfg["lights"][i] = {"id": "bar", "name": light.get("name", "Light bar"), "room": light.get("room", "Living room"),
                                    "driver": "wled", "ip": ip, "pixels": LEDS, "reverse": False,
                                    "placement": "On the floor under the TV. ESP32 with WLED; LED 0 at the cable end."}
        path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print("This repository's lights.json now uses the WLED bar. Commit and merge it, then put it on the Pi with "
              "scripts/pi/pi-config.ps1 -Push lights.json (it restarts the desk).")


if __name__ == "__main__":
    main()
