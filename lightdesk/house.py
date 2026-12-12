"""The house runs itself: it chooses the mode, vibe and brightness from what it hears,
the time of day and Peter's habits. He can take over at any moment.

  Hearing   what's on: music (a steady beat and a clear key), the TV or talk (sound that isn't music), or
            quiet. Every wait is counted in bars of the music just heard, never on a clock. Silence has no
            bars of its own, so it is counted in bars of the last song's tempo.
  Choices   made only when the situation changes, and when the lights are switched back on. Never while the
            lights are on just because the time of day moved on (Peter, 18 Oct: the lights shouldn't change by
            themselves while they're on).
  Holds     anything Peter changes by hand is his ("You chose it") until the situation changes. Then the
            house decides again (and if it would choose the same, it simply carries on), except the brightness,
            which stays where it is across every switch the house makes by itself (Peter, 9 Nov 2026, a trial: "I
            think just leaves brightness and I can change them"). If he switches the lights off, they stay off until
            he turns something on.
  Habits    every hand choice is noted with the situation and the time of day. Three times the same (and at
            least two of every three) makes a habit, shown as a plain sentence and used from then on. Any
            habit can be forgotten.
  Home      Follows the sun is the house's home look (Peter, 9 Nov 2026: "I want the follow the sun to be the
            default and then it shifts either when I change it on the app, or it notices any shifts that we've
            already discussed"). A palette he picks holds, through every mode and every change of what's on,
            until the next time the room comes on after being off (All on, the power button, the widget), the
            first switch-on of the morning, or "Let the house decide again"; then it's Follows the sun again.
            Never while the lights are on: up all night, his palette stays until they next come on. The house's
            own shifts stay as they were: the modes (Music, Music over the look), the music's colours,
            and waking up.
  Waking    the first time the room comes back on in the morning, after the lights were off through the
            night: a soft morning white (Follows the sun: warm before sunrise, easing to daylight as the sun comes
            up, or the palette he usually wakes up to) and the brightness rising gently. What Peter changes while
            waking up (a palette, the brightness) is noted as his wake-up habit and used next time. Nothing here
            changes the lights while they're on: only off, then on.
  The sun   Follows the sun sets the brightness itself (Peter, 24 Oct 2026: "the brightness should also follow the
            time of day"): while it's the look, the house puts no master of its own on top (full, SUN_LEVEL), so
            the room is dim with the morning fire, brighter with the sun, lower again at sunset and dimmest in the
            embers. His own brightness is learned as a habit, never a change to the curve. It stays across the house's
            own switches (into Music, out of it: Peter, 24 Oct and 9 Nov 2026), unless he usually has
            that mode at another level; the sun's curve comes back only at a hand-back (All on, "Let the house decide
            again", the house switched on). Other looks keep the brightness as it was, or as he usually has it.
  Levels    a brightness habit is the number he saw and set: the master with Music's colours, or with any other look
            the lights' real level (Peter, 25 Oct and 8 Nov 2026: the app shows that now), Follows the sun and
            Firelight each in a slot of their own (level_slot). Put back, it becomes the master (above 100, his
            lift) that gives the room that level at that moment (desk.master_for_level), so the room looks as it
            did when he set it; from there the master holds and the room moves with the look's curve until the
            next hand-back. Habits from before, in the plain slots, are masters and still count as masters until
            new ones form (House._usual_brightness).
"""
import asyncio
import json
import logging
import math
import time
from pathlib import Path

from . import dimmer
from .beats import DEFAULT_BEAT
from .files import load_json, save_json
from .scenes import level_look, saved_look, sets_brightness

log = logging.getLogger("lightdesk")

SITUATIONS = {"music": "Music playing", "screen": "TV or talk", "quiet": "Quiet"}
HEARD = {"music": "A steady beat and a clear key.", "screen": "Talking or a film, not music.",
         "quiet": "Nothing playing."}
WHY = {"music": "Music is playing", "screen": "The TV or talk is on", "quiet": "It's quiet"}
UNTIL = {"music": "until the music stops", "screen": "until the TV goes quiet",
         "quiet": "until something starts playing", None: "until the house hears what's on"}
MODE_FOR = {"music": "music", "screen": "living", "quiet": "living"}
MODE_NAMES = {"living": "Living", "music": "Music", None: "your own lights"}
WHAT = ("mode", "palette", "vibe", "brightness")
HOME_PALETTE = "white-sun"     # Follows the sun: the look the house comes back to (Peter, 9 Nov 2026)
HOME_WHY = "Follows the sun, the house's own look"
PALETTE_UNTIL = "until the lights next come on"

# Waits, in bars.
ENTER = 8                 # music, or talk, for 8 bars (two phrases) before the house believes it
SCREEN_TO_MUSIC = 32      # from the TV to Music (never while the TV says a video is playing): a film's song stays
                          # the TV's ...
AFTER_SILENCE = 8         # ... unless the music came after a silence (the video ended, a record went on)
MUSIC_TO_SCREEN = 16      # from Music to the TV: longer, so a spoken intro doesn't end the music
VIDEO_TO_SCREEN = 4       # ... but when the TV says a video is playing, a video takes the room out of Music sooner
# A DJ set played as a video holds the look like any video (Peter, 1 Dec: the 32-bar club exception is retired; set
# detection is Phase 3 work).
MODE_GLIDE_BARS = 8       # when the house changes the mode itself, the room glides there over two phrases
QUIET = 64                # silence before Music gives way to Living: time to flip a record
START_QUIET = 8           # just after a restart, quiet is believed sooner

# Parts of the day, for habits: (from hour, name, how a sentence says it).
BANDS = [(2, "night", "after 2 am"), (5, "morning", "in the morning"), (12, "afternoon", "in the afternoon"),
         (17, "evening", "in the evening"), (22, "late", "after 10 pm")]
SITUATION_PHRASE = {"music": "music plays", "screen": "the TV is on", "quiet": "it's quiet"}
HABIT_MIN = 3             # this many choices the same ...
HABIT_SHARE = 2 / 3       # ... and at least this share of the slot's recent choices
HABIT_RECENT = 10         # the slot's last ten choices count (so habits follow him as he changes)
BRIGHTNESS_NEAR = 10      # brightness choices within 10 steps of the fader of each other count as the same
MERGE_SECONDS = 20        # a slider dragged about is one choice, not twenty
RECORD_KEYS = {"what", "ctx", "band", "value", "t"}
GLIDE_BARS = 2            # brightness the house chooses moves there over about two bars

# Waking up. The room switching back on counts as waking when it's the first switch-on of the morning: the
# lights were off since before 5 am (the start of the "morning" band) and for at least an hour, and it's
# between 5 am and 3 pm (a lie-in still wakes to the morning). Time of day is the house's input, as for habits.
WAKE_FROM, WAKE_UNTIL = 5, 15
WAKE_MIN_OFF = 3600       # seconds off, at least
# Research (docs/research/lighting-knowledge.md section 5, light-and-colour-research.html part 4): warm when dim (Kruithof),
# bright and daylight-white by day (Brown et al. 2022). Follows the sun gives both: warm before sunrise, easing
# to daylight as the sun comes up, and the brightness follows the sun (low early, fuller as it climbs).
WAKE_PALETTE = HOME_PALETTE
WAKE_LEVEL = 80           # the master it rises to for a look that doesn't set its own brightness (the room's
                          # level, fire.room_level, keeps it gentle early on)
SUN_LEVEL = 100           # Follows the sun: the master the house leaves on, so the sun's curve is the brightness (dim
                          # at dawn with the morning fire, brighter with the sun); waking rises to it
KEPT_LEVEL = "The level you had, kept when what's on changed"   # a house switch kept the brightness
SUN_WHY = "Follows the sun sets it: low by firelight, brighter with the sun"
WAKE_START = 15           # ... from here
WAKE_BARS = 16            # over 16 bars of the last tempo (about half a minute at 120 bpm), not snapping


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def approach(x: float, target: float, dt: float, tau: float) -> float:
    return target if tau <= 0 else x + (1 - math.exp(-dt / tau)) * (target - x)


def music_evidence(f) -> float:
    """0-1 right now: music (a steady beat with a key, or held sung notes in a key) rather than talk or a
    film's sound. The engine and the house both use it."""
    if f.silent:
        return 0.0
    tonal = clamp01((f.key_confidence - 0.25) / 0.35)
    beat = clamp01((f.beat_confidence - 0.35) / 0.35)
    sung = tonal * clamp01((f.harm - 0.5) / 0.3)
    return max(beat * max(tonal, 0.5), 0.7 * sung)


def band_of(hour: float) -> tuple[str, str]:
    """The part of the day: (name, how a sentence says it)."""
    hour %= 24
    name, text = BANDS[-1][1], BANDS[-1][2]          # before 2 am it's still "late"
    for start, n, t in BANDS:
        if hour >= start:
            name, text = n, t
    return name, text


BAND_TEXT = {n: t for _, n, t in BANDS}


MUSIC_OFF = 0.35                       # is_music turns on at a score of 0.5 and stays on until below this


class Hearing:
    """What's on, from the listener's features: "music", "screen", "quiet", or None until it knows."""

    def __init__(self):
        self.situation: str | None = None
        self.score = 0.0                   # music evidence, steadied over a few seconds
        self.is_music = False              # the one "is it music" every part of the desk reads (house, Living, Music)
        self.bars = {"music": 0.0, "talk": 0.0, "quiet": 0.0}   # unbroken bars of each
        self.free_music = 0.0              # unbroken bars of music with no video playing on the TV (Music counts these)
        self.video_bars = 0.0              # unbroken bars the TV has said a video is playing
        self.quiet_since_talk = 0.0        # the longest silence (bars) since talk was last heard
        self.period = DEFAULT_BEAT         # the last steady beat heard
        self.last: float | None = None
        self.source = ""
        self.settled = False               # has it heard what's on since the desk started? (the first is set quietly)
        self.tv: dict = {}                 # the TV's own word, when it can be asked (tv.py)

    def update(self, now: float, f, tv: dict | None = None) -> str | None:
        """Returns the new situation when it changes, else None. tv: the TV's state, if it was found."""
        self.tv = tv or {}
        watching = self._tv("video", True)
        dt = 0.0 if self.last is None else max(0.0, min(1.0, now - self.last))
        self.last = now
        if f.active and f.beat_confidence > 0.3 and f.beat_period > 0:
            self.period = f.beat_period
        self.source = f.source if f.active else ""
        silent = not f.active or f.silent
        raw = 0.0 if silent else music_evidence(f)
        self.score = approach(self.score, raw, dt, 3.0 if raw > self.score else 2.0)
        if silent:
            kind = "quiet"
        elif self.score >= 0.5:
            kind = "music"
        elif self.score < 0.25 and raw < 0.25:
            kind = "talk"                  # (music just starting isn't talk while the score catches up)
        elif watching and self.score < 0.5 and raw < 0.5:
            kind = "talk"                  # the TV says a video is playing: half-musical sound is the film
        else:
            kind = None                    # not sure yet: nothing builds up, nothing is forgotten
        if kind == "music":
            self.is_music = True
        elif kind is not None or self.score < MUSIC_OFF:
            self.is_music = False          # (in the not-sure band it holds: a dip in a breakdown doesn't flicker it off)
        self.video_bars = self.video_bars + dt / (4 * self.period) if watching else 0.0
        if watching:
            self.free_music = 0.0          # (music in a video never counts towards Music)
        if kind is not None:
            steps = dt / (4 * self.period)
            for k in self.bars:
                self.bars[k] = self.bars[k] + steps if k == kind else 0.0
            self.free_music = self.free_music + steps if kind == "music" and not watching else 0.0
            if kind == "talk":
                self.quiet_since_talk = 0.0
            elif kind == "quiet":
                self.quiet_since_talk = max(self.quiet_since_talk, self.bars["quiet"])
        new = self._judge()
        if new is not None and not self.settled:
            # The first thing heard after the desk starts is not a change: a restart (deploy, power cut) must be
            # invisible, so it only says what's on and changes nothing in the room.
            self.settled, self.situation = True, new
            return None
        if new is not None and new != self.situation:
            self.situation = new
            return new
        return None

    def _tv(self, kind: str, playing: bool | None = None) -> bool:
        """Does the TV say this? kind "video", "music", or "gone" (switched off, or nothing open)."""
        t = self.tv
        if not t.get("found") or t.get("kind") is None:
            return False
        if kind == "gone":
            return t["kind"] in ("idle", "off")
        if t["kind"] != kind:
            return False
        if playing is None:                # playing or paused (an app open but saying neither doesn't count)
            return t.get("playing") is not None
        return t.get("playing") is playing

    def _sound_may_pick_music(self) -> bool:
        """May sound alone pick Music? Only when the TV can't be asked, is off or idle, says music itself, or says
        its video is paused (Phase 1, 1 Dec). With the TV on with a video playing, anything else open, or on and not
        saying what, the room holds its look: a film's score never pulls the room into Music. A paused video with a
        record on the speakers still goes to Music (Peter, 1 Dec: the old exception stays). Picking Music by hand
        always works."""
        t = self.tv
        if not t.get("found"):
            return True                    # no TV to ask: sound decides, as it always has
        if t.get("kind") in ("off", "idle", "music") or t.get("on") is False:
            return True
        if t.get("kind") == "video" and t.get("playing") is False:
            return True                    # paused: the record on the speakers, not the film
        return t.get("kind") is None and t.get("on") is None   # found a moment ago, not asked yet: sound's call

    def _judge(self) -> str | None:
        b, cur = self.bars, self.situation
        video = self._tv("video", True)
        if cur in (None, "quiet") and video and (b["quiet"] >= ENTER or b["music"] >= ENTER):
            return "screen"                # a video playing with no sound reaching the desk (TV speakers), or
                                           # opening with music: the TV's, so the room holds Living
        # Music counts only music heard with no video playing on the TV: while one plays, never Music. A song in it
        # is the video's, not a record (Peter, 19 Oct: "not hard shift into a different palette"). A YouTube video
        # opening with music used to go to Music after 8 bars, then back out when the talking started. (Counted afresh once the video stops,
        # so a moment's gap in what the TV says can't switch to Music on the bars heard in the video.)
        music = self.free_music
        if not self._sound_may_pick_music():
            pass                           # the TV is on with something else open: the room holds its look
        elif cur == "screen":
            # From the TV: a film's song stays the TV's for 32 bars, unless the music came after a
            # silence (the video ended or paused, a record went on).
            if music >= SCREEN_TO_MUSIC or (music >= ENTER and self.quiet_since_talk >= AFTER_SILENCE):
                return "music"
        elif music >= ENTER:
            return "music"
        if cur == "music" and self.video_bars >= VIDEO_TO_SCREEN:
            return "screen"                # the TV says a video is playing: Music gives way to Living
        if b["talk"] >= (MUSIC_TO_SCREEN if cur == "music" else ENTER):
            return "screen"
        if cur == "screen" and self._tv("video"):
            return None                    # a paused film is still the TV, however long the pause
        if cur == "music" and self._tv("music", True):
            return None                    # Spotify on the TV still playing: a quiet passage, not the end
        if cur == "screen" and self._tv("gone"):
            return "quiet" if b["quiet"] >= START_QUIET else None   # the TV went off: back to Living sooner
        if b["quiet"] >= (START_QUIET if cur is None else QUIET):
            return "quiet"
        return None


def _known(r: dict) -> bool:
    """Is a saved habit about a choice and a mode the desk still has? One about a mode or choice since retired is
    dropped when habits.json loads, and gone from the file at the next save."""
    if r["what"] not in WHAT:
        return False
    if r["what"] == "mode":
        return r["value"] in MODE_NAMES
    ctx = r["ctx"] if isinstance(r["ctx"], str) else ""
    base = next((ctx[:-len(x)] for x in LOOK_SLOT.values() if ctx.endswith(x)), ctx)
    return base in MODE_NAMES or base == "wake"


class Habits:
    """Peter's hand choices, kept in habits.json: what, the slot it belongs to (the situation for the mode;
    the mode for palette, vibe and brightness), the part of the day, and the value."""

    def __init__(self, path: Path | None):
        self.path = path
        self.records: list[dict] = []
        self._save_pending = False
        data = load_json(path, "habits.json") if path is not None else None
        if data is not None:
            self.records = [r for r in data.get("choices", []) if isinstance(r, dict) and RECORD_KEYS <= r.keys()
                            and isinstance(r["t"], (int, float))
                            and (r["what"] != "brightness" or (isinstance(r["value"], (int, float))
                                                               and math.isfinite(r["value"])))
                            and _known(r)]
        for r in self.records:
            if r["what"] == "palette":
                r["value"] = saved_look(r["value"])     # a folded white look as the look it became

    def note(self, what: str, ctx: str, band: str, value, when: float | None = None) -> None:
        when = time.time() if when is None else when
        for r in reversed(self.records[-5:]):
            if (r["what"], r["ctx"], r["band"]) == (what, ctx, band) and when - r["t"] < MERGE_SECONDS:
                r["value"], r["t"] = value, when       # still the same choice being made
                break
        else:
            self.records.append({"what": what, "ctx": ctx, "band": band, "value": value, "t": when})
            self.records = self.records[-500:]
        self._schedule_save()

    def _schedule_save(self) -> None:
        """Save a second after choices settle: a dragged brightness slider is many choices a second, and each
        used to rewrite the whole file (hard on a Raspberry Pi's SD card)."""
        if self._save_pending:
            return
        self._save_pending = True
        try:
            asyncio.get_running_loop().call_later(1.0, self.save)
        except RuntimeError:
            self.save()

    def save(self) -> None:
        self._save_pending = False
        if self.path is None:
            return
        save_json(self.path, {"choices": self.records})

    def _slot(self, what: str, ctx: str, band: str) -> list:
        return [r["value"] for r in self.records
                if (r["what"], r["ctx"], r["band"]) == (what, ctx, band)][-HABIT_RECENT:]

    def usual(self, what: str, ctx: str, band: str):
        """The value he usually picks here, or None if there's no habit (yet)."""
        values = self._slot(what, ctx, band)
        if len(values) < HABIT_MIN:
            return None
        if what == "brightness":
            # Levels are kept as light and put back exactly; "the same" is judged on the fader he sees (dimmer.py),
            # so 2% and 8% of light (fader 5 and 30) are different choices, and 85% and 95% the same one.
            nums = sorted(float(v) for v in values)
            mid = dimmer.position(nums[len(nums) // 2])
            near = [v for v in nums if abs(dimmer.position(v) - mid) <= BRIGHTNESS_NEAR]
            if len(near) >= HABIT_MIN and len(near) >= HABIT_SHARE * len(nums):
                return near[len(near) // 2]
            return None
        best = max(set(map(json.dumps, values)), key=lambda v: sum(json.dumps(x) == v for x in values))
        count = sum(json.dumps(x) == best for x in values)
        return json.loads(best) if count >= HABIT_MIN and count >= HABIT_SHARE * len(values) else None

    def all(self) -> list[tuple[str, str, str, object]]:
        """Every habit: (what, ctx, band, value)."""
        slots = dict.fromkeys((r["what"], r["ctx"], r["band"]) for r in self.records)
        out = []
        for what, ctx, band in slots:
            v = self.usual(what, ctx, band)
            if v is not None:
                out.append((what, ctx, band, v))
        return out

    def forget(self, habit_id: str) -> None:
        self.records = [r for r in self.records if habit_key(r["what"], r["ctx"], r["band"]) != habit_id]
        self.save()


SUN_SLOT = "-sun"
FIRE_SLOT = "-fire"
LEVEL_SLOT = "-level"
LOOK_SLOT = {"sun": SUN_SLOT, "fire": FIRE_SLOT, "level": LEVEL_SLOT}
LOOK_SLOT_NAME = {SUN_SLOT: "Follows the sun", FIRE_SLOT: "Firelight"}


def level_slot(ctx: str, look: str | None) -> str:
    """The habit slot for a brightness. look: how the phone showed it (scenes.level_look): "sun" (Follows the sun),
    "fire" (Firelight) or "level" (any other look with its levels fixed per light), when it's the room's real level he
    saw, kept apart from the master he sees with Music's colours; Follows the sun and Firelight each apart from the
    rest ("living-sun", "music-fire", "living-level", "wake-sun"). None: the master, in the plain slot ("music").
    Habits from before the app showed the real level are in the plain slots, where a master is what they mean (with
    Follows the sun before 25 Oct 2026, with every other look before 8 Nov 2026: old_master_habit)."""
    return ctx + LOOK_SLOT[look] if look in LOOK_SLOT else ctx


def habit_key(what: str, ctx: str, band: str) -> str:
    return f"{what}:{ctx}:{band}"


class House:
    """Ticks from the desk; makes its choices through the desk's own controls, marked as the house's."""

    def __init__(self, habits_path: Path | None, hour_fn, clock=time.time):
        self.on = True
        self.off = False                   # Peter switched the lights off: wait until he turns something on
        self.off_since: float | None = None   # when (clock time) the lights went off, kept across restarts
        self.clock = clock
        self.waking: str | None = None     # the part of the day he woke up in, while the morning look is on
        self.wake_why = ""
        self.glide_bars = GLIDE_BARS
        self.hearing = Hearing()
        self.habits = Habits(habits_path)
        self.hour_fn = hour_fn
        self.choices: dict[str, dict] = {}  # what -> {"by": "house" | "you", "why", "until"}
        self.held: set[str] = set()         # what Peter has chosen by hand, until the situation changes
        # A decision held off by a Follows-the-sun test run (Desk.start_sun_test), made when it is over
        # (Desk._sun_test_tick): None, or its take_back (a situation change heard: False).
        self.missed: bool | None = None
        self.master_goal: float | None = None
        self.master_now: float | None = None
        self.master_from: float = 0.0
        self.glide_done = 0.0              # how far (0-1) through the house's brightness glide
        self.last_tick: float | None = None
        self.tv_seen: tuple = ()

    # --- remembering across restarts --------------------------------------------------------------

    def to_dict(self) -> dict:
        """What the house needs to carry on unseen after a restart (saved in state.json with the desk's)."""
        return {"waking": self.waking, "wake_why": self.wake_why, "held": sorted(self.held),
                "choices": self.choices, "master_goal": self.master_goal, "master_now": self.master_now,
                "master_from": self.master_from, "glide_done": self.glide_done, "glide_bars": self.glide_bars}

    def load(self, d) -> None:
        if not isinstance(d, dict):
            return

        def num(k, lo, hi):
            v = d.get(k)
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
        self.waking = d["waking"] if isinstance(d.get("waking"), str) else None
        self.wake_why = d["wake_why"] if isinstance(d.get("wake_why"), str) else ""
        self.held = {w for w in d.get("held", []) if w in WHAT} if isinstance(d.get("held"), list) else set()
        if isinstance(d.get("choices"), dict):
            self.choices = {w: dict(c) for w, c in d["choices"].items()
                            if w in WHAT and isinstance(c, dict) and isinstance(c.get("why"), str)
                            and c.get("by") in ("house", "you")}
        goal, now, frm = num("master_goal", 0, 100), num("master_now", 0, 100), num("master_from", 0, 100)
        if goal is not None and now is not None and frm is not None:
            self.master_goal, self.master_now, self.master_from = goal, now, frm
            self.glide_done = num("glide_done", 0, 1) or 0.0
            self.glide_bars = num("glide_bars", 0.5, 64) or GLIDE_BARS

    # --- listening --------------------------------------------------------------------------------

    def tick(self, now: float, f, desk, tv: dict | None = None) -> bool:
        """Called several times a second. Returns True when something visible changed."""
        dt = 0.0 if self.last_tick is None else max(0.0, min(1.0, now - self.last_tick))
        self.last_tick = now
        seen = tuple((tv or {}).get(k) for k in ("found", "kind", "app", "playing"))
        tv_moved, self.tv_seen = seen != self.tv_seen, seen
        before = self.hearing.situation
        changed = self.hearing.update(now, f, tv)
        heard = changed is not None or self.hearing.situation != before   # (the first, quiet one is news too)
        if not self.on or desk.sun_test is not None:   # (a Follows-the-sun test run has the room: Desk.start_sun_test)
            if self.on and changed is not None:
                # ... and a change heard during it counts now (his earlier choices are over, any he makes after
                # it stand), its decision made once the run is over (decide notes it)
                self.held.clear()
                self.waking = None
                self.decide(desk, bars=MODE_GLIDE_BARS)
            return heard or tv_moved
        if changed is not None:
            self.held.clear()              # the situation changed: everything is the house's again
            self.waking = None             # ... and waking up is over (the music went on, the TV)
            self.decide(desk, bars=MODE_GLIDE_BARS)   # the house's own change: a slow glide, two phrases
        self._glide(dt, desk)
        return heard or tv_moved

    def _glide(self, dt: float, desk) -> None:
        """Brightness the house chose moves there over about two bars (waking up: 16), not in a jump. Eased, so it
        sets off and settles gently instead of starting and stopping at full speed; counted in bars of the music's
        tempo as it goes, so a change of tempo on the way carries on from where it is."""
        if self.master_goal is None:
            return
        if self.master_now is None:
            self.master_now, self.glide_done = float(desk.full_master), 0.0
        self.glide_done = min(1.0, self.glide_done + dt / (4 * self.glide_bars * self.hearing.period))
        k = self.glide_done * self.glide_done * (3 - 2 * self.glide_done)
        self.master_now = self.master_goal if k >= 1 else self.master_from + (self.master_goal - self.master_from) * k
        if k >= 1 or _glide_step(self.master_now) != _glide_step(desk.full_master):   # (and lands on the goal itself)
            desk.set_master(self.master_now, by="house")
        if self.master_now == self.master_goal:
            self.master_goal = self.master_now = None
            self.glide_bars = GLIDE_BARS

    # --- deciding ---------------------------------------------------------------------------------

    def decide(self, desk, take_back: bool = False, bars: float | None = None) -> None:
        """Choose everything Peter isn't holding, for the situation and the part of the day. The mode runs on the
        lights in the show: a light he switched off, or set to a colour of his own, stays his until a hand-back
        (take_back: All on, letting the house decide again, turning the house on), and one he switched off stays
        off even then (All on switches it on itself). bars: when the house changes the mode by itself (what's on
        changed), the room glides there over this many bars of the music, the brightness with it; None for a
        change Peter asked for (All on, letting the house decide again), which keeps the desk's quicker glide."""
        sit = self.hearing.situation
        if sit is None or self.off or not self.on:
            return
        if desk.sun_test is not None:      # a test run has the room: decided when it is over (Desk._sun_test_tick)
            self.missed = bool(self.missed) or take_back
            return
        band, _ = band_of(self.hour_fn())
        if self.waking is not None and not WAKE_FROM <= self.hour_fn() % 24 < WAKE_UNTIL:
            self.waking = None             # no longer counts as waking up (the look stays as it is)

        def pick(what: str, ctx: str, default, default_why: str):
            usual = self.habits.usual(what, ctx, band)
            if usual is not None:
                return usual, habit_text(what, ctx, band, usual, desk.house_name)
            return default, default_why

        if "mode" in self.held:
            mode = desk.mode
        else:
            mode, why = pick("mode", sit, MODE_FOR[sit], f"{WHY[sit]}, so {MODE_NAMES[MODE_FOR[sit]]}")
            if mode != desk.mode and self.choices.get("mode", {}).get("why") != why:
                log.info("House: mode %s. %s", mode, why)
            self.choices["mode"] = {"by": "house", "why": why}
        if mode is None:
            return
        settings = desk.mode_settings[mode]
        tune = {}
        # The palette isn't the house's to choose: it stays until Peter picks another.
        if mode == "music" and "vibe" not in self.held:
            vibe, why = pick("vibe", "music", settings["vibe"], "Kept as it was")
            if vibe != settings["vibe"]:
                tune["vibe"] = vibe
                log.info("House: vibe %s. %s", vibe, why)
            self.choices["vibe"] = {"by": "house", "why": why}
        if tune:
            desk.tune_mode(mode, by="house", **tune)
        if "brightness" not in self.held and self.waking is None:   # (waking up chose its own brightness)
            # When the house changes by itself (what's on changed: bars given), the room's brightness stays where it
            # is, into Music, out of it, with every look, Follows the sun too: no climb back to the
            # sun's curve (Peter, 24 Oct and 9 Nov 2026: "If I have things set to a certain brightness, it should
            # probably stay"; on leaving Music, "I think just leaves brightness and I can change them. I'll see how
            # that feels", a trial). His habits still apply. Only a hand-back (All on, "Let the house decide again",
            # the house switched on: take_back, or no bars) puts the sun's curve back.
            keep = bars is not None and not take_back
            own = SUN_LEVEL if sets_brightness(settings["palette"]) and not keep else None
            usual = self._usual_brightness(desk, mode, level_look(mode, settings["palette"]), mode, band)
            if usual is not None:          # the level he saw, as the master that gives it now (after the vibe)
                level, why = usual
            else:
                level, why = own, SUN_WHY if own is not None else KEPT_LEVEL if keep else "Kept as it was"
            if level is not None and int(level) != round(desk.full_master):   # (above 100: his lift, desk.full_master)
                self.master_goal, self.master_from, self.master_now = float(level), float(desk.full_master), None
                self.glide_bars = bars if bars and desk.mode != mode and "mode" not in self.held else GLIDE_BARS
            self.choices["brightness"] = {"by": "house", "why": why}
        if "mode" not in self.held and take_back and (desk.mode != mode or not desk.mode_whole()):
            desk.give_back(mode=mode)      # the room is the house's again: every light set by hand back in the show
        elif "mode" not in self.held and desk.mode != mode:
            if bars:
                desk.set_mode(mode, by="house", bars=bars)
            else:
                desk.set_mode(mode, by="house")

    def _usual_brightness(self, desk, ctx: str, look: str | None, mode: str, band: str) -> tuple[float, str] | None:
        """His usual brightness here (ctx: the mode, or "wake"; look: scenes.level_look), as the master that gives it
        in this mode now (full_master's scale), and the sentence for it; None if he has none. A habit of the level he
        saw comes back as that level (desk.master_for_level). With no such habit yet, one from before the bar showed
        the real level with this look (the plain slot) still counts, as the master it always was, so nothing changes
        until he has new ones; except with Follows the sun, whose plain habits were masters on top of the curve and
        were left behind on 25 Oct 2026."""
        slot = level_slot(ctx, look)
        usual = self.habits.usual("brightness", slot, band)
        if usual is not None:
            return desk.master_for_level(usual, mode), habit_text("brightness", slot, band, usual, desk.house_name)
        if look in ("fire", "level"):
            old = self.habits.usual("brightness", ctx, band)
            if old is not None:
                return old, habit_text("brightness", ctx, band, old, desk.house_name)
        return None

    def kept_level(self) -> bool:
        """Is the brightness the level the room had before the house's last switch (not his hand, not a habit)?"""
        return "brightness" not in self.held and self.choices.get("brightness", {}).get("why") == KEPT_LEVEL

    # --- Peter's hand -----------------------------------------------------------------------------

    def chose(self, what: str, value, ctx: str | None, look: str | None = None) -> None:
        """Peter changed something by hand: it's his until the situation changes, and it's noted. ctx is the
        slot it belongs to: the situation for the mode, the mode for the rest (None: not a choice worth
        learning, e.g. a look or a single light). look: a brightness set while the bar was the room's real level
        (scenes.level_look; kept apart from masters: level_slot)."""
        if what not in WHAT:
            return
        sit = self.hearing.situation
        self.held.add(what)
        self.choices[what] = {"by": "you", "why": "You chose it", "until": UNTIL.get(sit, UNTIL[None])}
        if what == "brightness":
            self.master_goal = self.master_now = None
            if self.waking is not None:
                ctx = "wake"               # the brightness he likes to wake up to
                self.choices[what]["why"] = "You chose it: noted for waking up"
            if ctx is not None:
                ctx = level_slot(ctx, look)
        if ctx is not None:
            self.habits.note(what, ctx, band_of(self.hour_fn())[0], value, self.clock())

    def chose_palette(self, pid: str | None = None) -> None:
        """Peter picked a palette. It's his, for every mode, until the room next comes on after being off or he lets
        the house decide again (home). While he's waking up, it's also noted as his wake-up palette."""
        why = "You chose it"
        if self.waking is not None and pid is not None:
            self.habits.note("palette", "wake", self.waking, pid, self.clock())
            why = "You chose it: noted for waking up"
        self.choices["palette"] = {"by": "you", "why": why, "until": PALETTE_UNTIL}

    def home(self, desk, why: str) -> None:
        """Back to the house's own look, Follows the sun (only ever at a switch-on or a hand-back, never while the
        lights are simply on)."""
        if getattr(desk, "palette", None) != HOME_PALETTE and desk.palette_exists(HOME_PALETTE):
            log.info("House: palette back to its own look. %s", why)
            desk.tune_mode(desk.mode or "living", palette=HOME_PALETTE, by="house")
        self.choices["palette"] = {"by": "house", "why": why}

    def switched_off(self) -> None:
        if self.off_since is None:
            self.off_since = self.clock()
        self.off = True
        self.waking = None
        self.master_goal = self.master_now = None

    def switched_on(self, desk=None) -> None:
        """The lights came back on. desk: the whole room came back (a mode, All on, the brightness), so this may
        be waking up; None for a single light set by hand."""
        was_off, since = self.off, self.off_since
        self.off, self.off_since = False, None
        if desk is None or not was_off or not self.on:
            return
        if self.morning_after(since):
            self.wake(desk)
        else:
            self.home(desk, f"Switched on: {HOME_WHY}")

    # --- waking up --------------------------------------------------------------------------------

    def morning_after(self, since: float | None) -> bool:
        """Is switching on now the first time this morning, after the lights were off through the night?"""
        hour = self.hour_fn() % 24
        if since is None or not WAKE_FROM <= hour < WAKE_UNTIL:
            return False
        off = self.clock() - since
        return off >= WAKE_MIN_OFF and off >= (hour - WAKE_FROM) * 3600   # off since before 5 am today

    def wake(self, desk) -> None:
        """Good morning: a soft morning white (or the one he usually wakes up to) and the brightness rising gently."""
        band = band_of(self.hour_fn())[0]
        self.waking = band
        current = getattr(desk, "palette", None)
        usual = self.habits.usual("palette", "wake", band)
        if usual is not None and desk.palette_exists(usual):
            pid, how = usual, "as you usually wake up"
        else:
            pid, how = WAKE_PALETTE, "soft and warm to wake up to"
        self.wake_why = f"Morning: {desk.house_name('palette', pid)}, {how}"
        if pid != current:
            log.info("House: %s", self.wake_why)
            desk.tune_mode(desk.mode or "living", palette=pid, by="house")
        self.choices["palette"] = {"by": "house", "why": self.wake_why}
        if "brightness" in self.held:
            return
        mode = desk.mode or "living"
        usual = self._usual_brightness(desk, "wake", level_look(mode, pid), mode, band)
        if usual is not None:
            level, why = usual                 # the level he saw, in the morning look
        elif sets_brightness(pid):         # the sun's own curve: dim with the morning fire, brighter with the sun
            level, why = SUN_LEVEL, "Morning: Follows the sun sets it, low by the morning fire, brighter with the sun"
        else:
            level, why = WAKE_LEVEL, f"Morning: rising gently to {dimmer.shown(WAKE_LEVEL)}%"
        level = int(level)
        start = min(WAKE_START, level)
        desk.set_master(start, by="house")
        self.master_goal, self.master_from, self.master_now = float(level), float(start), None
        self.glide_bars = WAKE_BARS
        self.choices["brightness"] = {"by": "house", "why": why}

    def all_on(self, desk) -> None:
        """All on: the room is the house's again, and it decides (waking up, if it's the morning after)."""
        self.held.clear()
        self.switched_on(desk)
        self.decide(desk, take_back=True)

    def release(self, desk, what: str | None = None) -> None:
        """Let the house decide again: everything, or one thing."""
        if what is None:
            self.held.clear()              # (not a switch-on: lights that are off stay off)
        else:
            self.held.discard(what)
        if what in (None, "palette") and self.choices.get("palette", {}).get("by") == "you":
            if self.waking is not None:
                self.wake(desk)            # back to the morning look (his pick is still noted)
            else:
                self.home(desk, f"The house decides again: {HOME_WHY}")
        self.decide(desk, take_back=what in (None, "mode"))

    def set_on(self, on: bool, desk) -> None:
        self.on = bool(on)
        if self.on:
            self.held.clear()
            if self.choices.get("palette", {}).get("by") == "you":
                self.home(desk, f"The house is on again: {HOME_WHY}")
            self.decide(desk, take_back=True)
        else:
            self.waking = None
            self.master_goal = self.master_now = None

    def forget(self, habit_id: str) -> None:
        self.habits.forget(habit_id)

    # --- for the phone ----------------------------------------------------------------------------

    def describe(self, desk, shown: float | None = None) -> dict:
        """shown: the brightness as the phone shows it (as light: the fader is dimmer.shown of it), when the desk has
        already worked it out. Every brightness here goes to the phone as its fader position."""
        sit = self.hearing.situation
        band = band_of(self.hour_fn())[0]
        mode = desk.mode
        values = {
            "mode": mode,
            "palette": desk.mode_settings[mode]["palette"] if mode else getattr(desk, "palette", None),
            "vibe": desk.mode_settings["music"]["vibe"],
            "brightness": desk.shown_level() if shown is None else shown,
        }
        look = level_look(mode, values["palette"])
        choices = {}
        for what in WHAT:
            c = self.choices.get(what) or (
                {"by": "house", "why": HOME_WHY if values["palette"] == HOME_PALETTE else "Kept as it was"}
                if what == "palette" else
                {"by": "house", "why": "Waiting to hear what's on" if sit is None else "Kept as it was"})
            why = c["why"]
            choices[what] = {"value": dimmer.shown(values[what]) if what == "brightness" else values[what],
                             "name": desk.house_name(what, values[what]),
                             "by": c["by"], "why": why, "until": c.get("until") if c["by"] == "you" else None}
        habits = []
        for what, ctx, hband, value in self.habits.all():
            if what == "palette" and ctx != "wake":
                continue                   # palettes are learned only for waking up
            slot_now = "wake" if self.waking is not None and what in ("palette", "brightness") else (
                sit if what == "mode" else mode)
            now = ctx == slot_now
            if what == "brightness" and slot_now is not None:
                level = level_slot(slot_now, look)        # (an old master counts while there's no level: as decide)
                now = ctx == level or (ctx == slot_now != level and look in ("fire", "level")
                                       and self.habits.usual("brightness", level, hband) is None)
            habits.append({"id": habit_key(what, ctx, hband), "what": what,
                           "value": dimmer.shown(value) if what == "brightness" else value,
                           "text": habit_text(what, ctx, hband, value, desk.house_name),
                           "now": now and hband == band})
        return {
            "on": self.on,
            "off": self.off,
            "situation": sit,
            "situationName": SITUATIONS.get(sit, "Listening"),
            "heard": HEARD.get(sit, "Listening to what's on.") + tv_sentence(self.hearing.tv),
            "tv": {k: self.hearing.tv.get(k) for k in ("found", "name", "on", "kind", "app", "playing")},
            "musicScore": round(self.hearing.score, 2),
            "choices": choices,
            "held": sorted(self.held),
            "summary": self._summary(desk),
            "habits": habits,
            "waking": self.waking is not None,
        }

    def _summary(self, desk) -> str:
        s = self._situation_summary(desk)
        if self.on and not self.off and self.waking is not None and self.choices.get("palette", {}).get("by") == "house":
            return f"{self.wake_why}. {s}"
        return s

    def _situation_summary(self, desk) -> str:
        sit = self.hearing.situation
        name = MODE_NAMES.get(desk.mode, "your own lights")
        if not self.on:
            return "The house is off. You're in charge."
        if self.off:
            return "You switched the lights off. The house waits until you turn something on."
        if sit is None:
            return "Listening to what's on."
        if "mode" in self.held:
            return f"You chose {name}. The house takes over again {UNTIL[sit]}."
        c = self.choices.get("mode")
        if c and not c["why"].startswith(WHY[sit]):
            return f"{WHY[sit]}. {c['why']}"
        return f"{WHY[sit]}, so the house chose {name}."


def tv_sentence(tv: dict) -> str:
    """What the TV says, for the phone (empty if it wasn't found)."""
    if not tv.get("found"):
        return ""
    if tv.get("kind") == "off":
        return " The TV is off."
    if tv.get("kind") == "idle":
        return " Nothing is open on the TV."
    if tv.get("kind") in ("music", "video") and tv.get("app"):
        state = {True: "playing", False: "paused"}.get(tv.get("playing"), "open")
        return f" The TV has {tv['app']} {state}."
    return ""


def _glide_step(master: float) -> int:
    """The house's glides move the master in quarter steps of the fader (dimmer.py), even at the bottom of the curve,
    where a whole percent of light is several fader steps; above 100 (a lift) in whole steps."""
    return round(dimmer.position(master) * 4) if master <= 100 else 400 + round(master)


def habit_text(what: str, ctx: str, band: str, value, name_fn) -> str:
    when = BAND_TEXT.get(band, "")
    name = name_fn(what, value)
    suffix = next((x for x in LOOK_SLOT.values() if what == "brightness" and ctx.endswith(x)), None)
    look = LOOK_SLOT_NAME.get(suffix)       # (Follows the sun or Firelight, named: the room's real level, not a master)
    if suffix:
        ctx = ctx[:-len(suffix)]
    if ctx == "wake":
        if what == "palette":
            return f"When you wake up {when}, you usually pick {name}."
        return f"When you wake up {when}, you usually have the lights at about {dimmer.shown(value)}%" + (
            f" with {look}." if look else ".")
    if look:
        return f"With {look}, you usually have {MODE_NAMES.get(ctx, ctx)} at about {dimmer.shown(value)}% {when}."
    if what == "mode":
        return f"When {SITUATION_PHRASE.get(ctx, ctx)} {when}, you usually pick {name}."
    if what == "palette":
        return f"You usually pick {name} for {MODE_NAMES.get(ctx, ctx)} {when}."
    if what == "vibe":
        return f"You usually pick {name} {when}."
    return f"You usually have {MODE_NAMES.get(ctx, ctx)} at about {dimmer.shown(value)}% {when}."
