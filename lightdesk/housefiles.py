"""The house's own facts, kept out of the code: the one place Python finds them.

Three files describe one particular house, and none of them is in git (docs/adr/0004-room-files-are-truth.md):
  lights.json  the lights: their addresses, hardware IDs and colour profiles
  room.json    the room plan: its size and where the lights and furniture are
  house.json   the house's network: the Pi's addresses, the router, the phone, the backup project
The Pi's copies are the truth; this computer keeps a mirror (scripts/pi/pi-config.ps1 -Pull, fingerprints in
pi-mirror.json). Each ships with a made-up
twin (lights.example.json, ...) that the tests and a new house start from: copy them to the real names and fill in.

They live in the desk's own folder, or the folder LIGHTDESK_HOUSE_DIR names (the tests point it at the examples:
tests/__init__.py). A missing house.json is an error that says what to do, never a quiet fall back to the examples."""
import json
import os
import shutil
from pathlib import Path

DESK = Path(__file__).absolute().parent.parent        # the desk's folder (the repository, or ~/lightdesk on the Pi)
NAMES = ("lights.json", "room.json", "house.json")
ENV = "LIGHTDESK_HOUSE_DIR"


class Missing(RuntimeError):
    """A house file isn't there: the message says which and how to make it."""


def folder() -> Path:
    """Where the house files are: LIGHTDESK_HOUSE_DIR when set, else the desk's own folder."""
    return Path(os.environ[ENV]) if os.environ.get(ENV) else DESK


def path(name: str) -> Path:
    """Where one house file is (it may not exist yet: lights.json's reader says so in its own words)."""
    if name not in NAMES:
        raise ValueError(f"{name} is not a house file ({', '.join(NAMES)})")
    return folder() / name


def example(name: str) -> Path:
    """The made-up twin of a house file that ships in the repository (lights.json -> lights.example.json)."""
    stem, dot, ext = path(name).name.rpartition(".")
    return DESK / f"{stem}.example{dot}{ext}"


def facts() -> dict:
    """house.json: the house's network addresses (house.example.json shows every key)."""
    p = path("house.json")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Missing(f"{p} is missing: this house's addresses (the Pi, the router, the phone) live there. Copy "
                      f"house.example.json to {p} and fill it in.") from None
    except ValueError as e:
        raise Missing(f"{p} can't be read as JSON ({e}): fix it, house.example.json shows its shape.") from None
    if not isinstance(data, dict):
        raise Missing(f"{p} should be a JSON object like house.example.json")
    return data


def fact(key: str) -> str:
    """One of house.json's addresses, by its key; a missing one says which."""
    value = facts().get(key)
    if not isinstance(value, str) or not value:
        raise Missing(f"{path('house.json')} has no \"{key}\": house.example.json shows it")
    return value


def desk_urls() -> list[str]:
    """The desk's addresses as a laptop reaches it: the Pi's cable, its Wi-Fi (port 8000), then Tailscale (https)."""
    return [f"http://{fact('desk_cable')}:8000", f"http://{fact('desk_wifi')}:8000", f"https://{fact('desk_tailscale')}"]


def copy_to(into, names=("lights.json", "room.json", "looks.json")) -> Path:
    """Copies the files a desk starts from into a folder (a test's desk, a bench's, the virtual room's): the house
    files from folder(), the rest (looks.json, ...) from the desk's own folder. A file that isn't there is left out.
    Returns the folder."""
    into = Path(into)
    for name in names:
        source = path(name) if name in NAMES else DESK / name
        if source.exists():
            shutil.copy(source, into / name)
    return into


def from_examples(into: Path) -> Path:
    """Fill a folder with the examples under the real names (the tests' house, or a new house to edit). Returns it."""
    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        shutil.copyfile(example(name), into / name)
    return into
