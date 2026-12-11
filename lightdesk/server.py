"""Web server: serves the phone page and keeps every open page in sync over a WebSocket."""
import asyncio
import gzip
import io
import ipaddress
import json
import logging
import math
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import clock, dimmer, housefiles, recording, sun
from .desk import DAY_LEVELS, THEATRE_FADERS, Desk, from_faders
from .library import Library
from .palettes import library
from .scenes import WHITE_LOOKS
from .push import Push, default_key_path

# absolute(), not resolve(): on the Pi this folder is a link into versions/ (scripts/pi/pi-release.sh), and the desk's
# own files stay outside any version, so a deploy or a switch back can't lose or roll them back.
ROOT = Path(__file__).absolute().parent.parent
log = logging.getLogger("lightdesk")


def own_commit(stamp: Path) -> str | None:
    """The git commit this code is. `git archive` writes it into commit.txt (export-subst in .gitattributes), so every
    deploy carries its own; a checkout keeps git's placeholder, which isn't a commit, so that's None."""
    try:
        text = stamp.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if re.fullmatch(r"[0-9a-f]{7,64}", text) else None


# Read once: the code a process runs doesn't change under it (a deploy starts a new process).
COMMIT = own_commit(Path(__file__).absolute().parent / "commit.txt")

SEND_TIMEOUT = 5.0          # seconds a page gets to take an update before it's let go
CLOSE_TIMEOUT = 2.0         # seconds to close it: it sees the link end and reconnects (a dead link can't be told)
desk = Desk(housefiles.path("lights.json"))     # the house's own files: lightdesk/housefiles.py
clients: set[WebSocket] = set()
_broadcast_pending = False
_palettes_sent = -1         # palette list version the open pages last received
_background: set[asyncio.Task] = set()   # (asyncio keeps only a weak hold on a task: this one keeps them running)
push = Push(ROOT / "push_tokens.json", default_key_path(ROOT), lambda: power_on(desk))   # phones told of on/off
music_library = Library(ROOT / "library.db")    # what rekordbox knows of his tracks, sent by the laptop (lightdesk/library.py)
LIBRARY_POST_LIMIT = 4 * 1024 * 1024            # bytes, sent and unpacked; the laptop sends batches of about 64 KB


def in_background(work) -> asyncio.Task:
    task = asyncio.get_running_loop().create_task(work)
    _background.add(task)
    task.add_done_callback(_background.discard)
    return task


async def _send_to(ws: WebSocket, msg: str) -> None:
    try:
        await asyncio.wait_for(ws.send_text(msg), SEND_TIMEOUT)
    except Exception:  # noqa: BLE001 — a closed or stuck page drops out, and is closed so that it knows to reconnect
        clients.discard(ws)
        try:
            await asyncio.wait_for(ws.close(code=1011), CLOSE_TIMEOUT)
        except Exception:  # noqa: BLE001 — already closed, or the link is dead
            pass


def schedule_broadcast() -> None:
    """Coalesce bursts of changes into one state update for all open pages (~12 per second)."""
    global _broadcast_pending
    if _broadcast_pending:
        return
    _broadcast_pending = True

    async def send_later():
        global _broadcast_pending, _palettes_sent
        await asyncio.sleep(0.08)
        _broadcast_pending = False
        if not clients:             # nobody to tell (a page gets the whole state when it opens)
            return
        try:
            fresh = desk.palettes_version != _palettes_sent
            msg = json.dumps(desk.snapshot(include_palettes=fresh))
            _palettes_sent = desk.palettes_version
        except Exception:  # noqa: BLE001 — logged, and the next change tries again
            log.exception("Couldn't work out the state for the open pages")
            return
        # All at once: a phone on a poor link holds up only itself, not the others.
        await asyncio.gather(*(_send_to(ws, msg) for ws in list(clients)))

    in_background(send_later())


@asynccontextmanager
async def lifespan(app: FastAPI):
    desk.listeners.append(schedule_broadcast)
    desk.listeners.append(push.changed)
    await desk.start()
    push.changed()              # the phones learn what the room is after a restart too

    async def music_meter():
        # While a show runs, refresh the open pages twice a second so the meter and the room plan move.
        while True:
            await asyncio.sleep(0.5)
            if desk.run is not None and clients:
                schedule_broadcast()
    in_background(music_meter())
    log.info("Lighting desk ready")
    yield
    await desk.stop()
    push.close()


app = FastAPI(lifespan=lifespan)


def _home_name(name: str) -> bool:
    """A name only the home network or the tailnet can give: an address, a bare name, .local, or Tailscale's. A public
    name fails, as its owner can point it at the desk (DNS rebinding): then the browser's Origin and Host both say
    that name, and they match."""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return "." not in name or name.endswith((".local", ".ts.net"))


def same_site(origin: str | None, *hosts: str | None) -> bool:
    """Did this come from the desk's own page, or from something that isn't a web page? The app, the widget and the
    tools send no Origin. A browser always does, and any site open on any device at home could otherwise reach the
    desk: the desk has no login, and browsers don't stop a page opening a WebSocket to another address. hosts: the
    Host header and, through Tailscale's proxy, X-Forwarded-Host."""
    if not origin:
        return True
    try:
        name = urlsplit(origin).hostname
        return name is not None and _home_name(name) and (
            name in ("localhost", "127.0.0.1", "::1")                               # (a page being worked on)
            or name in {urlsplit("//" + h).hostname for h in hosts if h})
    except ValueError:
        return False


def _request_same_site(request) -> bool:
    h = request.headers
    return same_site(h.get("origin"), h.get("host"), h.get("x-forwarded-host"))


@app.middleware("http")
async def no_stale_pages(request, call_next):
    if request.method not in ("GET", "HEAD") and not _request_same_site(request):
        return JSONResponse({"error": "not from the desk's own page"}, status_code=403)
    # Phones cache aggressively; always check for a newer page so updates show up straight away.
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def power_on(d: Desk) -> bool:
    """Is anything lit? As the app's power button sees it (Desk.power_on)."""
    return d.power_on()


def set_power(d: Desk, on: bool | None) -> bool:
    """The app's power button: All off switches every light off, All on asks the desk (the house decides, or the
    mode comes back). None: the opposite of what the room is now. Returns whether anything is lit afterwards."""
    if on is None:
        on = not power_on(d)
    if on:
        d.all_on()
    else:
        d.set(list(d.lights), on=False)
    return power_on(d)


@app.get("/api/record-tonight")
async def record_tonight_get() -> dict:
    """Whether "record tonight" is on (the line input and the desk's output, for scoring the night afterwards)."""
    return recording.status()


@app.post("/api/record-tonight")
async def record_tonight_post(body: dict = Body(default={})) -> dict:
    """{"on": true} records until the next morning; {"on": false} stops now. Nothing the lights do changes."""
    on = body.get("on") if isinstance(body, dict) else None
    if not isinstance(on, bool):
        return JSONResponse({"error": 'send {"on": true} or {"on": false}'}, status_code=400)
    st = recording.tonight(on)
    return JSONResponse(st, status_code=507) if st.get("error") else st


@app.post("/api/bad-bit")
async def bad_bit(body: dict = Body(default={})) -> dict:
    """"That bit was bad": notes the moment for the replay (recording.stamp). {"from": "app"} says who pressed it.
    `recording` says whether record tonight is on (without it there's no sound to go back to)."""
    src = body.get("from", "") if isinstance(body, dict) else ""
    st = recording.stamp(src if isinstance(src, str) else "")
    return JSONResponse(st, status_code=507) if st.get("error") else st


def sun_test_status(d: Desk) -> dict:
    """The Follows-the-sun test run (clock.py): where its clock is, and what each light is really sent now
    (Desk.sun_test_lights: the outputs' own numbers, not a description of the look). Running until the mode the
    run found is back too (Desk._sun_test_tick, the next house tick after the clock is), so "back" is true."""
    st = clock.CLOCK.describe()
    st["running"] = st["running"] or d.sun_test is not None
    st["lights"] = d.sun_test_lights()
    st["photoSteps"] = [{"hour": round(h, 4), "clock": clock.clock_text(h)}
                        for h in clock.photo_hours(sun.sun_times()[1])]
    return st


def _asked_hour(h) -> float | None:
    """An hour asked for (a hold's, a run's start): a number, 0 to under 24, or "HH:MM" (clock.parse_clock), else
    None."""
    if isinstance(h, str):
        return clock.parse_clock(h)
    if isinstance(h, bool) or not isinstance(h, (int, float)) or not math.isfinite(h) or not 0 <= h < 24:
        return None
    return float(h)


def sun_test(d: Desk, body: dict) -> tuple[dict, int]:
    """Start or stop the test run. It speeds up the clock the lights read, in Living, and ends back on the real time
    by itself with the mode it found put back (Desk.start_sun_test). Start needs Follows the sun showing and the
    lights on (else nothing to see), and no music playing. "from" ("15:00", or a number of hours) plays the run from
    that hour instead of the real time, whatever the time is (Clock.start_run). Hold ({"action": "hold", "hour": 20.5},
    or "20:30") holds the clock
    at that hour instead, the same way (the photo run, scripts/sun-photo-test.ps1); back to the real time by itself
    after clock.HOLD_S unless held again. "dry_run": true only checks: nothing changes."""
    action = body.get("action")
    dry_run = body.get("dry_run") is True
    if action in ("start", "hold"):
        hour = start = None
        if action == "hold":
            hour = _asked_hour(body.get("hour"))
            if hour is None:
                return {"error": 'send {"action": "hold", "hour": "HH:MM" or <0 to under 24>}'}, 400
            if "from" in body:
                return {"error": '"from" is for a start; a hold goes to its "hour"'}, 400
        else:
            if "hour" in body:
                return {"error": 'a start plays from "from" ("HH:MM"); "hour" is for a hold'}, 400
            if "from" in body:
                start = _asked_hour(body["from"])
                if start is None:
                    return {"error": 'send {"action": "start", "from": "HH:MM" or <0 to under 24>} (or leave '
                                     '"from" out: from the real time)'}, 400
        if not WHITE_LOOKS.get(d.palette, {}).get("sun"):
            return {"error": "pick Follows the sun first (the run only speeds up its clock)"}, 409
        if not power_on(d):
            return {"error": "the lights are off: switch them on first"}, 409
        why = d.start_sun_test(sun.sun_times()[1], hold=hour, dry_run=dry_run, start=start)
        if why:
            return {"error": why}, 409
        if dry_run:
            return {**sun_test_status(d), "dryRun": True,
                    **({} if hour is None else {"holdClock": clock.clock_text(hour)}),
                    **({} if start is None else {"fromClock": clock.clock_text(start)})}, 200
    elif action == "stop":
        if dry_run:
            return {**sun_test_status(d), "dryRun": True}, 200
        clock.CLOCK.stop_run()
    else:
        return {"error": 'send {"action": "start"}, {"action": "hold", "hour": <0 to under 24>} '
                         'or {"action": "stop"}'}, 400
    return sun_test_status(d), 200


# Follows the sun, sped up: up to about 5 minutes from the real time (or a chosen hour) through sunset and firelight to late night, then
# back to the real time (lightdesk/clock.py; scripts/follow-sun-test.ps1 runs it from the laptop).
@app.get("/api/follow-sun-test")
async def follow_sun_test_get() -> dict:
    return sun_test_status(desk)


@app.post("/api/follow-sun-test")
async def follow_sun_test_post(body: dict = Body(default={})) -> dict:
    st, code = sun_test(desk, body if isinstance(body, dict) else {})
    return JSONResponse(st, status_code=code) if code != 200 else st


def colour_test_status(d: Desk) -> dict:
    """The colour-match test (colourtest.py): whether it holds the room, how long until it lets go by itself, what
    would stop it starting (music, the sun test) and what each held light was last really sent, in words and wire
    numbers (Desk.colour_test_lights)."""
    ct = d.colour_test
    return {"running": ct.running(), "secondsLeft": round(ct.seconds_left(), 1),
            "music": d.house.hearing.situation == "music",
            "sunTest": d.sun_test is not None or clock.CLOCK.running(),
            "refusal": d.colour_test_refusal(), "lights": d.colour_test_lights() if ct.running() else []}


def colour_test(d: Desk, body) -> tuple[dict, int]:
    """{"action": "show", "lights": {...}, "others": "off", "seconds": 60, "dry_run": false} holds those lights
    (Desk.show_colour_test; shown again, it changes them and restarts the timeout). A dry run checks it all and says
    what would be sent, changing no light. {"action": "stop"} lets go: the room glides back to the show."""
    body = body if isinstance(body, dict) else {}
    action = body.get("action")
    if action == "show":
        dry = body.get("dry_run") is True
        lights, why = d.show_colour_test(body, dry_run=dry)
        if why:
            return {"error": why}, 409
        st = colour_test_status(d)
        st.update(lights=lights)        # what this hold sends (no light has been sent it yet); a GET: what was sent
        if dry:
            st.update(dryRun=True)
        return st, 200
    if action == "stop":
        if body.get("dry_run") is not True:
            d.colour_test.stop()
        return colour_test_status(d), 200
    return {"error": 'send {"action": "show", "lights": {...}} or {"action": "stop"}'}, 400


# The colour-match test: a sconce stepped through candidate colours beside the bar, every other light off, so Peter
# can pick the match by eye (scripts/colour-match-test.ps1 runs it from the laptop).
@app.get("/api/colour-test")
async def colour_test_get() -> dict:
    return colour_test_status(desk)


@app.post("/api/colour-test")
async def colour_test_post(body: dict = Body(default={})) -> dict:
    st, code = colour_test(desk, body)
    return JSONResponse(st, status_code=code) if code != 200 else st


# The phone's home-screen widget: one quick request, no page to keep open.
@app.get("/api/power")
async def power_get() -> dict:
    return {"on": power_on(desk)}


@app.post("/api/power")
async def power_post(body: dict = Body(default={})) -> dict:
    on = body.get("on") if isinstance(body, dict) else None
    return {"on": set_power(desk, on if isinstance(on, bool) else None)}


# Each light's health (lightdesk/health.py) and how the output tick keeps up (outputs.TickStats: frames/s, tick ms,
# late and dropped), for a quick check from anywhere: curl http://<pi>:8000/api/health
@app.get("/api/health")
async def health_get() -> dict:
    return desk.health_report()


# Which commit the desk is running, so the deploy and pi-deploy.ps1 -Check see it rather than trust a record:
# {"commit": "<full sha>"}, or {"commit": null} when it runs from a checkout (docs/reference/safe-deploys.md).
@app.get("/api/version")
async def version_get() -> dict:
    return {"commit": COMMIT}


# The phones' FCM addresses: the app sends its own on start and whenever FCM changes it (lightdesk/push.py).
@app.post("/api/push/register")
async def push_register(body: dict = Body(default={})) -> dict:
    return {"ok": push.register(body.get("token") if isinstance(body, dict) else None)}


# The music library (lightdesk/library.py). The laptop's sync (laptop/rekordbox_sync.py) is what posts here. All the work
# runs off the event loop, so a big batch on the Pi 3 never holds up the lights.
@app.get("/api/library")
async def library_summary() -> dict:
    return await asyncio.to_thread(music_library.summary)


@app.get("/api/library/manifest")
async def library_manifest() -> dict:
    return await asyncio.to_thread(music_library.manifest)


class _TooBig(Exception):
    pass


async def _library_body(request: Request) -> dict | None:
    """The posted JSON object, gzipped or not, unpacked off the event loop; None if it isn't one. Raises _TooBig past
    LIBRARY_POST_LIMIT, before reading it if it says its size, else as soon as it passes it."""
    try:
        if int(request.headers.get("content-length", 0)) > LIBRARY_POST_LIMIT:
            raise _TooBig
    except ValueError:
        return None
    parts, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > LIBRARY_POST_LIMIT:
            raise _TooBig
        parts.append(chunk)
    raw = b"".join(parts)
    zipped = request.headers.get("content-encoding", "").lower() == "gzip"

    def unpack():
        data = raw
        if zipped:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                data = f.read(LIBRARY_POST_LIMIT + 1)
            if len(data) > LIBRARY_POST_LIMIT:
                raise _TooBig
        return json.loads(data)
    try:
        body = await asyncio.to_thread(unpack)
    except (OSError, EOFError, ValueError):
        return None
    return body if isinstance(body, dict) else None


_TOO_BIG = {"error": "too big: send the tracks in smaller batches (under 4 MB unpacked)"}


@app.post("/api/library/tracks")
async def library_tracks(request: Request):
    try:
        body = await _library_body(request)
    except _TooBig:
        return JSONResponse(_TOO_BIG, status_code=413)
    if body is None:
        return JSONResponse({"error": "expected a JSON object of tracks"}, status_code=400)
    try:
        return await asyncio.to_thread(music_library.put_tracks, body.get("tracks"))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/library/finish")
async def library_finish(request: Request):
    try:
        body = await _library_body(request)
    except _TooBig:
        return JSONResponse(_TOO_BIG, status_code=413)
    if body is None:
        return JSONResponse({"error": "expected a JSON object"}, status_code=400)
    try:
        return await asyncio.to_thread(music_library.finish, body.get("keep"), body.get("stats", {}))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    if not _request_same_site(ws):
        log.warning("Refused a connection from another site's page: %.100s", ws.headers.get("origin"))
        await ws.close(code=1008)
        return
    await ws.accept()
    clients.add(ws)
    await ws.send_text(json.dumps({"type": "library", **library()}))
    await ws.send_text(json.dumps(desk.snapshot()))
    try:
        while True:
            raw = await ws.receive_text()
            try:
                await handle(ws, json.loads(raw))
            except Exception:  # noqa: BLE001 — one bad message mustn't drop the connection
                log.exception("Couldn't handle a message from a phone: %.200s", raw)
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)
        desk.page_closed(ws)        # a vibe it was shaping stops showing


def _light(position):
    """A fader position from the phone as light, through the dimmer curve (lightdesk/dimmer.py); anything that isn't
    a number goes on as it is, for the desk to turn down."""
    if isinstance(position, bool) or not isinstance(position, (int, float)) or position != position:
        return position
    return dimmer.light(position) if position <= 100 else position    # (above 100: a tool's lift, as it was)


async def handle(ws: WebSocket, msg: dict) -> None:
    """Carry out one message from a phone. Every level a phone sends or is shown is a fader position on the dimmer
    curve; the desk works in light (lightdesk/dimmer.py)."""
    kind = msg.get("type")
    if kind == "set":
        desk.set(msg.get("ids", []), on=msg.get("on"), brightness=_light(msg.get("brightness")),
                 hue=msg.get("hue"), sat=msg.get("sat"), kelvin=msg.get("kelvin"))
    elif kind == "master":
        desk.set_master(_light(msg.get("value", 100)), by="test" if msg.get("by") == "test" else "you")   # tools say by "test": never learned
    elif kind == "room_level":
        desk.set_room_level(_light(msg.get("value")), by="test" if msg.get("by") == "test" else "you")   # the real level (Follows the sun)
    elif kind == "look_save":
        desk.save_look(msg.get("name", ""), msg.get("fade", 3), msg.get("ids", []))
    elif kind == "look_recall":
        desk.recall_look(msg.get("id", ""), msg.get("fade"))
    elif kind == "look_update":
        desk.update_look(msg.get("id", ""))
    elif kind == "look_edit":
        desk.edit_look(msg.get("id", ""), name=msg.get("name"), fade=msg.get("fade"))
    elif kind == "look_delete":
        desk.delete_look(msg.get("id", ""))
    elif kind == "look_move":
        desk.move_look(msg.get("id", ""), msg.get("delta", 0))
    elif kind == "mode_set":
        desk.set_mode(msg.get("mode", ""), msg.get("scene"))
    elif kind == "mode_tune":
        desk.tune_mode(msg.get("mode", ""), palette=msg.get("palette"), excitement=msg.get("excitement"),
                       background=msg.get("background"), vibe=msg.get("vibe"), lean=msg.get("lean", ""),
                       freedom=msg.get("freedom"), flow=msg.get("flow"), scene=msg.get("scene"),
                       night_deep=msg.get("night_deep"))
    elif kind == "role_settings":
        desk.tune_role_settings(nudge=msg.get("nudge"), pin=msg.get("pin"), lean=msg.get("lean"), fluidity=msg.get("fluidity", ""))
    elif kind == "show_stop":
        desk.stop_show()
    elif kind == "pattern_vote":
        desk.vote_pattern(msg.get("kind", ""), msg.get("key", ""), int(msg.get("vote", 0)))
    elif kind == "palette_save":
        desk.save_palette(msg.get("name", ""), msg.get("colours", []), msg.get("id"))
    elif kind == "palette_suggest":
        # Suggest order in the palette maker: worked out off the event loop, as a long palette takes a moment on the Pi
        out = await asyncio.to_thread(desk.palettes.suggest, msg.get("colours", []))
        await ws.send_text(json.dumps({"type": "palette_suggested", **out}))
    elif kind == "palette_delete":
        desk.delete_palette(msg.get("id", ""))
    elif kind == "colour_save":
        name = desk.save_colour(msg.get("name", ""), msg.get("rgb"), msg.get("old"))
        await ws.send_text(json.dumps({"type": "colour_saved", "name": name, "old": msg.get("old")}))
    elif kind == "colour_delete":
        used = desk.delete_colour(msg.get("name", ""))
        await ws.send_text(json.dumps({"type": "colour_deleted", "name": msg.get("name", ""), "usedIn": used}))
    elif kind == "room_set":
        desk.set_room(msg.get("room") or {})
    elif kind == "house_auto":
        desk.house_auto(bool(msg.get("on", True)))
    elif kind == "all_on":
        desk.all_on()
    elif kind == "reset_all":
        desk.reset_all()
    elif kind == "house_release":
        desk.house_release(msg.get("what"))
    elif kind == "place_set":
        desk.set_place(msg.get("place"))
    elif kind == "firelight_burn":
        desk.set_firelight_burn(msg.get("on"))
    elif kind == "hall_dimmer":
        desk.set_hall_dimmer(on=msg.get("on"), full=msg.get("full"), low=msg.get("low"))
    elif kind == "habit_forget":
        desk.habit_forget(msg.get("id", ""))
    elif kind == "vibe_try":
        desk.try_vibe(msg.get("vibe"), msg.get("settings"), msg.get("from"), by=ws)
    elif kind == "vibe_save":
        vid = desk.save_vibe(msg.get("vibe"), msg.get("settings") or {}, msg.get("name"), msg.get("from"))
        await ws.send_text(json.dumps({"type": "vibe_saved", "vibe": vid}))
    elif kind == "vibe_reset":
        desk.reset_vibe(msg.get("vibe", ""))
    elif kind == "vibe_delete":
        desk.delete_vibe(msg.get("vibe", ""))
    elif kind == "day_set":
        desk.set_day(**from_faders({k: msg.get(k) for k in ("day", "evening", "night", "warmth", "overhead")}, DAY_LEVELS))
    elif kind == "theatre_levels":
        desk.set_theatre_levels(**from_faders({k: msg.get(k) for k in ("bias", "casual", "bright", "music")}, THEATRE_FADERS))
    elif kind == "debug":
        await ws.send_text(json.dumps({"type": "debug", **desk.debug()}))


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
