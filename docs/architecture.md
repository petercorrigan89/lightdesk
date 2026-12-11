# Architecture

How the desk is put together, and why. The [README](../README.md) has the overview picture.

## One process that must not stall, and one beside it

The desk is one asyncio program (`lightdesk/server.py` starts it under uvicorn). Everything that touches a light, a phone
or the house's decisions shares that one event loop, so anything that blocks shows up as a stutter in the light bar,
which needs a new frame every 25 ms.

- **The listener runs in its own process** (`audio.ListenerProcess`). Analysing a block of sound has a 21 ms budget, and
  Python runs one thread at a time for most work. If the process dies, it is started again.
- **One output tick sends to every light** (`outputs.Outputs.tick`). On one steady clock, each light has a slot at its
  profile's rate (`profiles.py`); when its slot comes, the tick asks the boss (`boss.py`) what the light shows now and
  sends only that. Controls can change many times a second, but only the latest state is ever sent, so nothing queues
  up behind a finger on a slider. A light that isn't answering is skipped, never queued, and an error sending to one
  light never costs another its frame. Each pass also beats systemd's watchdog, so a stuck loop restarts the desk.
- **Slow work is kept off the loop.** The threads below do it.
- **A stuck phone holds up only itself.** Each page gets its own send with a timeout, and is closed if it stops taking
  updates.

## Threads and processes

Everything that decides or sends runs on the one asyncio loop: the server and its WebSockets, the output tick
(`outputs.py`), the house loop and the TV watcher (`desk.py`, `tv.py`), and each driver's own checks. The rest, and what
each owns:

| Where | Owns | How data crosses |
| --- | --- | --- |
| Listener process (`audio.ListenerProcess`, `music-listener`) | Line-in capture and analysis (`audio.py`, `sensing.py`, `beats.py`) | Two one-way pipes: commands in, `Features` out. Restarted if it dies. `LIGHTDESK_LISTENER=thread` runs it as a thread in the desk instead (`audio.Listener`), as the tests do. |
| `music-listener-reader` thread (`ListenerProcess._read`) | Reading the listener's pipe | Swaps in the latest `Features` under a lock; the loop reads the newest each tick. |
| `wled-http`, `wled-check` pools (`drivers._DaemonPool`) | WLED HTTP requests and alive checks | Futures awaited from the loop; daemon threads, so a hung request can't hold up a stop. |
| `wisp-writer` thread, `wisp-open` pool, `wisp-log` thread (`drivers.py`) | The USB serial link to the lamps: writes, finding and opening the port, its log | The loop hands the writer the latest palette under a lock (an older one not yet sent is replaced); opening runs on its own one-thread pool. |
| Bar stall watcher (`WledStrip._watch_stalls`) | Only while recording the bar: logs where the desk was busy when the bar went 80 ms without a frame | Reads the other threads' stacks; changes nothing. |
| `lightdesk-files`, `lightdesk-memory` threads (`files.py`) | Saving JSON to disk, and to files in memory | A queue of the latest data per file, under a condition; only the newest save of a file is written. |
| `recordings` thread (`recording.py`) | Recordings made only when asked, and the flash log (`flashlog.py`, ADR 0009) | A bounded queue. The bulbs' sends hand the flash log each frame that went (`WledE131SunBulb._stream`); a line is only queued, never written from the loop. |
| `asyncio.to_thread` | One-off slow calls: the music library, palette suggestions, waiting for saves at stop | Awaited from the loop. |

## From sound to light

| Step | Module | What it does |
| --- | --- | --- |
| Hear | `audio.py`, `beats.py`, `sensing.py` | Turns line-in audio into `Features`, about 47 times a second: bands, energy at three time scales, a predicted beat grid, key, hits against held notes, stereo position. Audio is never recorded. |
| Read the song | `song.py` | Quiet parts, grooves, builds, drops and returning sections, judged against the song itself. |
| Decide the look | `engine.py`, `director.py`, `cues.py`, `club.py`, `moves.py`, `motion.py`, `musicnow.py`, `colourplan.py`, `vibes.py`, `scenes.py`, `fire.py`, `palettes.py`, `gels.py`, `sun.py` | One engine for all three modes; for music, the director picks who leads each phrase and the cues, club and moves play it. Seven dials describe the moment, and it thinks in moments, bars, phrases, sections and whole songs. Whites and levels come from the time of day or the sun. |
| Draw the bar | `pixels.py` | Patterns for the 108-LED bar, worked out with numpy for the whole bar at once to fit the Pi's budget. |
| Keep it safe | `safety.py` | No more than three flashes a second, for each light, each LED and the room (WCAG 2.3.1), judged on what each light actually shows after its colour translation (`output_stage.FlashGuard`): a fade by its share of the light's own white, a full on/off by its share of that colour's own most (`safety.DARK`), whatever the colour. One limit per desk: the guard applies it to every light's answer, and the shows book their quick retriggers with it. |
| Send | `boss.py`, `outputs.py`, `output_stage.py`, `translate.py`, `drivers.py` | The boss decides each light's answer by layer; the output tick sends it. The output stage sets the hallway's share and runs the flash guard, each light's translator turns desk colour into its own LEDs from its colour profile, and the drivers speak each brand's protocol. |

## Who is in charge

`house.py` chooses the mode, vibe, scene and brightness from what it hears (`Hearing`), what the TV reports (`tv.py`), the
time of day and learned habits (`Habits`, in `habits.json`). Three rules shape most of the code in `desk.py`:

1. **A hand choice wins.** Anything set by hand is held until the situation changes or there is an explicit hand-back.
2. **Nothing changes while the lights are on just because time passed.** Time-of-day changes wait for a switch-on.
3. **Everything glides.** Changes by the house take eight bars of the music; a tap takes 2.5 seconds. Waits are counted in
   bars of the music, not on a clock. Health checks, such as looking for a missing light, are the exception.

## Talking to phones

`server.py` serves `web/` and a WebSocket at `/ws`. Each page gets the whole state when it opens, and again when something
changes. `web/app.js` and `app/lib/desk.dart` speak the same JSON messages; `handle` in `server.py` is the list of them.
Two plain HTTP endpoints exist for the home-screen widget: `/api/power` and `/api/push/register`.

There is **no login**. It was an early decision for a home network; the desk does refuse pages from other websites, by
`Origin` and `Host`, so a page open on a home device can't drive it. Remote access is through Tailscale.

## Saved data

The Pi's `lights.json`, `room.json` and `house.json` are the real ones (ADR 0004); this computer keeps a gitignored
mirror of them (`scripts/pi/pi-config.ps1 -Pull`, fingerprints in `pi-mirror.json`), read through
`lightdesk/housefiles.py` and `scripts/house.ps1`; the repo ships `*.example.json` twins for tests. `looks.json` in the repo is a copy too: the Pi
keeps its own, and a deploy never overwrites any of them. Living data (`state.json`,
`habits.json`, `palettes.json`, `addresses.json`, `votes.json`, `push_tokens.json`) stays on the Pi, out of git. Every save
goes through `files.py`: written to a temporary file, flushed to disk, then swapped in one step, so a power cut leaves the
old file or the new one. A file that can't be read is kept aside as `name.bad.json`.

Lights are found by hardware ID, not address (`finder.py`), so the router moving one doesn't break anything.

## Failure, by design

The Pi has no battery and sometimes loses power. The desk is built to come back with no help: systemd restarts it, it
starts without a network and keeps looking for the lights, a restart resumes where it was without visibly changing the
room, and a failed send to one light never stops the others. The tests that pin this down are in `tests/test_robustness.py`,
`tests/test_house_restart.py` and `tests/test_transitions.py`.

## The app and the web page

The Flutter app (`app/`) is the main control surface. Its home-screen widget is native Kotlin
(`app/android/app/src/main/kotlin/`) and talks to the desk over plain HTTP, kept up to date by Firebase push. The web page
(`web/`) is a simple fallback with no build step, and gets no new features. Both are dark only.

## Why the odd choices

- **Python on a Pi 3, not something faster:** the libraries for sound analysis and colour maths are there, and profiling
  showed it fits once the listener has its own process and the bar is worked out with numpy (`tools/pi_bench.py`).
- **Custom firmware on the wisp:** a build that holds on to the lamps it has claimed. It is kept outside this repository.
- **A "laptop audio" source:** the virtual room's Live mode runs the desk's code on the laptop, and it
  hears whatever the laptop plays through that source ([reference/virtual-room.md](reference/virtual-room.md)). The
  desk itself runs only on the Pi; the laptop's own desk and its switch to and from the Pi were removed on 6 Dec 2026.
