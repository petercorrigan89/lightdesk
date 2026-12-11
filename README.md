# Lighting desk

[![Desk checks](https://github.com/petercorrigan89/lightdesk/actions/workflows/desk-checks.yml/badge.svg?branch=main)](https://github.com/petercorrigan89/lightdesk/actions/workflows/desk-checks.yml)
[![App checks](https://github.com/petercorrigan89/lightdesk/actions/workflows/app-checks.yml/badge.svg?branch=main)](https://github.com/petercorrigan89/lightdesk/actions/workflows/app-checks.yml)
[![Secret check](https://github.com/petercorrigan89/lightdesk/actions/workflows/secret-check.yml/badge.svg?branch=main)](https://github.com/petercorrigan89/lightdesk/actions/workflows/secret-check.yml)

A stage-style lighting desk for one house. A Python service on a Raspberry Pi hears the music through the hi-fi's line
output, asks the TV what it is doing and works out where the sun is, then runs 11 lights of three different kinds. The
room looks after itself, and a phone app, a home-screen widget or a web page can take over at any moment.

**This is a personal project, built with AI help.** The owner is not a programmer. He directs the work, sets the rules
and judges the results by eye; nearly all of the code was written by Claude Code, starting in October 2026. It is built
for one room, so addresses and light names are specific to it, and it isn't packaged for anyone else to install.

## What it does

- **Follows music, not a clock.** Beats, key, sections and song changes are tracked live, and the show's changes are
  cued in bars and phrases.
- **Three modes, one engine.** Living follows the day. Theatre lights the room around the TV, with a bias light at the
  screen. Music is the show. The house's own changes of mode glide over eight bars.
- **Runs itself.** It hears music, TV or quiet, and asks the TV what is playing. It learns habits from what is chosen by
  hand, and a hand choice holds until the situation changes.
- **Follows the sun.** Brightness and colour follow the sun's real position for the house, then burn down through
  firelight to embers at night.
- **Safe and readable.** A flash guard based on WCAG 2.3.1 checks the shows, down to each LED. Colours are always named,
  because the owner is colour blind.

## How it is built

```mermaid
flowchart LR
    subgraph pi["Raspberry Pi 3, systemd service"]
        listener["Listener process<br/>audio.py, beats.py, sensing.py"] -->|"musical features, ~47 a second"| desk
        desk["Desk and house<br/>desk.py, house.py"] <--> engine["Engine and flash guard<br/>engine.py, scenes.py, fire.py, pixels.py, safety.py"]
        desk --> drivers["Drivers<br/>drivers.py"]
        desk <--> server["Server<br/>server.py: FastAPI, WebSocket"]
    end
    hifi["Receiver line output"] -->|"USB sound adapter"| listener
    tv["Google TV"] -->|"Cast status, read only"| desk
    drivers -->|"E1.31 DMX mode 5 at 40 fps, JSON state as its fallback"| bulbs["9 WLED bulbs"]
    drivers -->|"DDP at 40 fps"| wled["WLED bar, 108 LEDs"]
    drivers -->|"USB serial, then radio"| lamps["Lamp OS lamps"]
    server <-->|"WebSocket, home network or Tailscale"| clients["Flutter app and web page"]
    server -->|"Firebase push"| widget["Home-screen widget"]
```

The lights are controlled on the home network with no cloud service in the path, so the room carries on if the internet
goes down. Firebase only tells phones that the room went on or off, and Tailscale only provides remote access.
[docs/architecture.md](docs/architecture.md) has more detail, including why things are the way they are.

| Folder or file | What it is |
| --- | --- |
| [`lightdesk/`](lightdesk) | The desk itself, and the only part that runs on the Pi. Python 3.13. |
| [`app/`](app) | Phone app and home-screen widget. Flutter (Dart) and Kotlin. |
| [`web/`](web) | Simple web page, served by the desk on port 8000. Plain JavaScript. |
| [`tests/`](tests) | Automatic checks. None of them touch a real light. |
| [`tools/`](tools) | Measuring and checking by hand. Some change the room, so read the top of each first. |
| [`laptop/`](laptop) | Runs on the laptop, not the Pi: sends rekordbox's beat grids, phrases and cues to the desk by itself. |
| [`scripts/`](scripts) | Deploying to the Pi, backing it up, installing the app. |
| [`docs/`](docs/README.md) | Architecture, research, design records and history. |
| `lights.json`, `room.json`, `looks.json` | A mirror of the Pi's files, which are the real ones (lights and room: [ADR 0004](docs/adr/0004-room-files-are-truth.md), pulled with `scripts/pi/pi-config.ps1 -Pull`). A deploy never overwrites the Pi's. |

## How to run it

Set up a copy for the tests and tools. These are Linux paths; on Windows use `.venv\Scripts\python.exe`.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

Start the desk, with its web page at `http://localhost:8000`:

```bash
.venv/bin/python -m lightdesk
```

**Don't run that on the home network while the Pi's desk is running.** It talks to the real lights in `lights.json`, and
two desks fight over them. How the real system is run and deployed is in [docs/operations.md](docs/operations.md).

## How it is tested

```bash
.venv/bin/python -m tests.tiers fast     # the quick tier (about 7 minutes on the desktop PC)
.venv/bin/python -m tests.tiers slow     # the long simulations and the deploy-script runs (about 9 minutes; the deploy-script runs are Linux-only)
```

Each prints how many tests are in each tier, then only failures and a one-line total. `all` runs both;
`tests/tiers.py` lists which tests are slow and why.

```bash
.venv/bin/ruff check .
```

GitHub runs them:

- **Desk checks** run on every commit on `main`, on each commit of a pull request into `main`, every Monday, and by
  hand. They run on 64-bit ARM with the Pi's Python version and time zone, with the network cut off, so they can't
  reach a light even by mistake.
- **App checks** run `flutter analyze` and `flutter test`, on the same triggers, when the app changes.
- **Secret check** runs gitleaks over the whole history on every push to any branch, and every Monday.

[tests/README.md](tests/README.md) says what each test covers. Python lint rules are in [`ruff.toml`](ruff.toml), for
running `ruff check .` by hand.

## Status and known limits

In daily use since October 2026. What a reviewer is most likely to pick at, and the owner knows about:

- **No login.** Any device on the home network can control the desk. Pages from other websites are refused, including
  through DNS rebinding, and remote access is only through Tailscale.
- **Two very large modules.** `lightdesk/desk.py` and `lightdesk/engine.py` each do several jobs.
- **The web page and the app have drifted.** The web page is a simple fallback; new features go in the app.
- **Not everything can be tested without the room.** Driver code against real hardware, and how a look actually looks,
  are checked by eye.

The full review from November 2026 is in [docs/history/audit-2026-11.md](docs/history/audit-2026-11.md).

## A note on the comments

Comments that quote "Peter" with a date record why a behaviour exists: the owner asked for it after seeing it in the
room. In comments and test names, "he" and "his" mean the person using the desk, as opposed to the house acting on its
own. The difference matters, because the house must not undo a hand choice.

## Licence

None. This is a private repository, and all rights are reserved.
