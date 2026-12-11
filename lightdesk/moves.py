"""The room's moves, chosen by the director (rebuild step 3, chunk B, 24 Nov 2026).

A move is everything about how the room moves this bar, as one decision: how the beat lights share the beat (the
motion mode), the room's pattern and how fast it chases on the grid, the pixel bar's pattern, the bar's look (step
1c's blocks and wobble, kept on the director itself) and how fast the fixtures' bulbs turn. They used to be picked in
five places in the engine with its own dice; now the director picks them all, with memory: the move running now and
the last few are less likely to come round again (within a song and across the night), and a section that comes back
moves the way it did. The renderer (engine, motion, pixels) only plays the move it's given.

Cued from the music only: bar lines, phrase starts, sections and drops. A mode change waits for a bar line (a
section change), or a phrase start (its phrase is up, or a returning section's); a drop lands at once.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass, replace

from .blocks import Look
from .motion import MODES

log = logging.getLogger(__name__)

# The movement modes (motion.MODES) a section allows, and how they're weighted.
RECENT_WEIGHT = 0.35                # how likely the move running now is to be picked again (the others: 1)
NIGHT_WEIGHT = 0.75                 # ... and a move the last few songs used, once per song that used it (a night
                                    # doesn't repeat itself; within a song the seed keeps the same moves)
NIGHT_SONGS = 3                     # songs remembered
FITS = {
    "peak": ("mirror", "together", "chase", "call"),
    "groove": ("own", "call", "mirror"),
    "build": ("together",), "breakdown": ("wash",), "reset": ("solo",), "silence": ("wash",),
    "quiet": ("solo", "wash"),
}
CHASE_FROM = 0.45                   # motion from which the room chases on the grid (Groove's middle and up)
CHASE_BEATS = ((0.8, 1), (0.6, 2), (0.0, 4))     # (motion at least, beats per step) at a peak
CALM_BARS = ("pacifica", "embers", "twinkle", "phaser", "shimmer", "field")   # the bar's patterns for a still vibe
STILL_BARS = CALM_BARS + ("edge",)  # the patterns that barely move (the busier_peak trial swaps them mid-peak)
ROOM_RECENT = 2                     # room patterns just used: steered away from (never banned)
BAR_RECENT = 2                      # ... and the bar's


@dataclass(frozen=True)
class Move:
    """How the room moves now. serial counts mode picks (a new pick, even of the same mode, has fresh details: vary
    seeds them; None keeps the ones running, as a demo cue does)."""
    mode: str = "own"
    why: str = ""
    serial: int = 0
    vary: int | None = None
    room: str | None = None         # the room pattern (None: no pattern in this part, the room holds still)
    room_seed: int = 0              # where a sparkle's steps jump (the renderer steps through it, no dice of its own)
    chase: int | None = None        # beats between the room pattern's steps on the grid (None: on the loud hits)
    bars: tuple = ()                # ((pixel light, its pattern), ...): each pixel light's own pattern
    look: Look = Look()             # the bar's look: blocks or shapes, its wobble (director._new_look)
    drift: float = 0.0              # how far the fixtures' bulbs turn per beat (turns)

    def describe(self) -> dict:
        return {"mode": self.mode, "why": self.why, "room": self.room, "chase": self.chase, "bars": dict(self.bars),
                "look": self.look.describe()}

    def pattern(self, light_id: str) -> str | None:
        """The pattern this pixel light plays (None: not picked yet)."""
        return dict(self.bars).get(light_id)


@dataclass(frozen=True)
class Scene:
    """What the moves are picked from, read from the engine once a frame (its dials, its vibe's sets, the room)."""
    music: bool                     # Music, not over a white look
    mode: str                       # the engine's mode (music, theatre, living)
    motion: float
    pulse: float
    energy: float                   # the phrase's energy (f.phrase)
    big: bool                       # a big peak
    seed: int                       # the section's seed: the same part of the same song, the same moves
    room_set: tuple                 # the vibe's own room patterns
    bar_set: tuple                  # ... and bar patterns
    patterns: tuple                 # the room patterns the room plan has
    by_vibe: dict                   # the bar's patterns by section for this vibe's style (pixels.BY_VIBE)
    by_section: dict                # ... and the defaults (pixels.BY_SECTION)
    key_confidence: float
    mood: float
    beat_confidence: float
    colour: float                   # the colour dial
    pixel_lights: tuple = ()        # the lights with their own pixels (each gets its own pattern)


def fits(mode: str, section: str, motion: float, pulse: float) -> bool:
    """Whether the mode running still suits this section, so a section that flips back and forth (groove and peak)
    doesn't change the movement each time: the mode carries on until its phrase is up."""
    if pulse < 0.1:
        return mode == "wash"
    allowed = FITS.get(section, ())
    if section == "groove" and motion >= 0.7:
        allowed = allowed + ("chase",)
    return mode in allowed


def phrases_held(motion: float) -> int:
    """Phrases a mode runs before the next is chosen: one in a lively vibe, two in a calmer one."""
    return 1 if motion >= 0.7 else 2


def chase_beats(sc: Scene, section: str) -> int | None:
    """Beats between the room pattern's steps when it chases on the grid, or None: on the loud hits (a calm vibe, no
    steady beat, not Music, or Music over a white look, which keeps its gentle moves)."""
    if (not sc.music or sc.motion < CHASE_FROM or sc.pulse < 0.2 or sc.beat_confidence < 0.5
            or section not in ("groove", "peak")):
        return None
    every = next(n for at, n in CHASE_BEATS if sc.motion >= at)
    return every if section == "peak" else 2 * every


def drift(sc: Scene, section: str, build_bars: int) -> float:
    """How far the fixtures' bulbs turn a beat: with the vibe's motion, slower in quiet parts, winding up through a
    build. Kept slow enough for bulbs to fade through."""
    per_beat = (1 / 48) + ((1 / 7) - (1 / 48)) * sc.motion
    if section == "build":
        per_beat *= 1 + 0.15 * build_bars                  # tension winds up
    elif section in ("quiet", "silence", "breakdown"):
        per_beat *= 0.5
    return per_beat


class Moves:
    """The director's memory of moves and its picks. step() once a frame; the move is self.move."""

    def __init__(self, seed: int | None, weighted):
        self.rng = random.Random(None if seed is None else seed + 2)   # (its own draws: the lead's stay as they were)
        self.weighted = weighted        # Peter's votes (director.weighted)
        self.move = Move()
        self.serial = 0
        self.history: list[str] = []    # the last few modes, so a phrase rarely repeats the one before
        self.song_modes: set[str] = set()
        self.night: list[set[str]] = []
        self.rooms: list[str] = []      # the room patterns used lately
        self.bars: dict = {}            # ... and each pixel light's: {light: its last few patterns}
        self.trials: set[str] = set()   # the look calls on trial (director.TRIALS; the director's own set)
        self.song = None
        self.q_bar: int | None = None
        self.mode_bar: int | None = None
        self.mode_section: str | None = None
        self.drops = 0
        self.drop_at: int | None = None     # the bar a drop was heard on (the room opens out the bar after)
        self.hold: int | None = None        # a demo's cue holds the mode to this bar
        self.cue: tuple | None = None       # (mode, why, drop, hold_bars): a demo's, landing on the next bar line
        self.waiting: tuple[str, str] | None = None   # a returning section's mode, for the next phrase start
        self.room_section: str | None = None
        self.last_room: str | None = None
        self.bar_keys: dict = {}            # pixel light -> the part (section, changed_at) its pattern was picked for
        self.sections: dict = {}            # section id -> the moves it had (mode, room, bar, variation)
        self.section_for = None

    # --- the night ---------------------------------------------------------------------------------------------------

    def new_song(self, song_no) -> None:
        """A new song: remember this one's moves so the next few steer away from them."""
        self.song = song_no
        if self.song_modes:
            self.night = (self.night + [self.song_modes])[-NIGHT_SONGS:]
        self.song_modes = set()
        self.sections, self.section_for = {}, None
        self.drop_at = None

    def choose(self, section: str, energy: float, motion: float, pulse: float, drop: bool, big: bool,
               first_phrase: bool, rand) -> tuple[str, str]:
        """The mode for this part of the song, and why (the readout), like an operator: a drop hits all together; a
        build pulls everything together as it climbs; a peak moves the room (mirrored pairs, a chase in a lively
        vibe, all together when it's huge); a groove trades (call and response, mirrored pairs) or lets each light
        go its own way in a calm vibe; a quiet part is one light alone; a breakdown washes. The vibe's motion says how
        busy (Chill rarely chases, Hype does), its pulse how hard. rand is seeded from the song's part (the section's
        seed), so the same song gets the same moves each time it plays; the details vary (vary)."""
        if section in ("silence",) or pulse < 0.1:
            return "wash", "No beat to show" if section == "silence" else "Calm vibe"
        if drop:
            return "together", "Drop"
        if section == "breakdown":
            return "wash", "Breakdown"
        if section == "build":
            return "together", "Building"
        if section == "reset":
            return "solo", "After the peak"
        if section == "quiet":
            return ("solo", "Quiet part") if motion >= 0.25 else ("wash", "Quiet part")
        if section == "peak":
            if big and first_phrase:               # the room opens out of a drop: a different way each song
                options = [("together", 2.0), ("mirror", 1.0)]
                if motion >= 0.55:
                    options.append(("chase", 1.0))
            else:
                options = [("mirror", 1.0), ("together", 0.5 + energy)]
                if motion >= 0.55:
                    options.append(("chase", 0.5 + 1.5 * motion))
                if motion >= 0.35:
                    options.append(("call", 0.6))
            why = "Big peak" if big else "Peak"
        else:                                          # groove
            options = [("own", 1.5 - motion)]
            if motion >= 0.25:
                options += [("call", 0.6 + motion), ("mirror", 0.4 + motion)]
            if motion >= 0.7:
                options.append(("chase", motion))
            why = "Groove"
        # Soft, never a ban (Peter, 17 Nov: no hard "never" rules): the move running now and the last few are less
        # likely, so it doesn't feel the same all the time, but the music can still call for the same move again.
        options = [(m, w * (RECENT_WEIGHT if m == self.move.mode else 0.75 if m in self.history[-3:] else 1.0)
                    * NIGHT_WEIGHT ** sum(m in song for song in self.night))
                   for m, w in options]
        total = sum(w for _, w in options)
        r = rand() * total
        for m, w in options:
            r -= w
            if r <= 0:
                return m, why
        return options[-1][0], why

    def _set_mode(self, mode: str, why: str, bar: int | None, vary: bool = True) -> None:
        self.serial += 1
        if mode != self.move.mode:
            self.history = (self.history + [mode])[-4:]
            log.info("Movement: %s: %s", why, MODES[mode][0])
        if mode != "wash":
            self.song_modes.add(mode)
        self.mode_bar = bar
        self.move = replace(self.move, mode=mode, why=why, serial=self.serial,
                            vary=self.rng.randrange(1 << 30) if vary else None)

    # --- the demo reel -------------------------------------------------------------------------------------------------

    def ask(self, mode: str | None, why: str, drop: bool, hold_bars: int) -> None:
        """The virtual room's demo reel: on the next bar line, a mode or the drop, held for hold_bars unless a drop
        comes. hold_bars 0 (the demo stopped): any cue still waiting is dropped and the desk has the room back now."""
        if hold_bars <= 0:
            self.cue, self.hold = None, None
            return
        self.cue = (mode, why, drop, int(hold_bars))

    def _land(self, now: float, song, bar: int | None) -> None:
        mode, why, drop, hold = self.cue
        self.cue = None
        if drop:
            song._drop(now)
            self.drop_at = bar
        if mode in MODES:
            self._set_mode(mode, why or "Demo", bar, vary=False)
            self.mode_section, self.drops = song.section, song.drops    # (the cue's own mode, not the drop's)
        self.hold = (bar or 0) + max(1, hold)

    # --- once a frame --------------------------------------------------------------------------------------------------

    def step(self, now: float, mn, song, sc: Scene, build_bars: int) -> tuple[bool, bool]:
        """Pick what's due. Returns (a new bar, a drop this frame) for the director's own bookkeeping."""
        bar = mn.bar
        new_bar = bar is not None and bar != self.q_bar
        if new_bar and self.q_bar is not None and bar < self.q_bar:
            # The beat grid was found again and its bar count restarted: count the running mode and a demo's hold
            # from here, or they would wait until the count climbed back (hundreds of bars).
            if self.mode_bar is not None:
                self.mode_bar = bar
            if self.hold is not None:
                self.hold = bar + max(0, self.hold - self.q_bar)
        self.q_bar = bar
        if song.song_no != self.song:
            self.new_song(song.song_no)
        phrase_start = new_bar and mn.phrase_pos == 0
        if new_bar and self.cue is not None:
            self._land(now, song, bar)
        drop = False
        if not sc.music:
            self.waiting, self.mode_section = None, None   # a returning section's mode is for Music only
        else:
            drop = song.drops != self.drops
            self.drops = song.drops
            if drop:
                self.waiting, self.drop_at = None, bar     # the drop's own mode wins over a queued returning one
            if self.waiting is not None and phrase_start:
                self._set_mode(*self.waiting, bar)
                self.waiting = None
            self._mode(mn, song, sc, bar, new_bar, phrase_start, drop)
        self._remember(song, sc)
        self._room(song, sc)
        if sc.music:
            self._bar(mn, song, sc, new_bar, phrase_start, drop)
        self.move = replace(self.move, chase=chase_beats(sc, song.section), drift=drift(sc, song.section, build_bars))
        return new_bar, drop

    def _mode(self, mn, song, sc: Scene, bar, new_bar: bool, phrase_start: bool, drop: bool) -> None:
        """A new mode on a drop, when the section no longer suits the one running (into a build, a breakdown...), or
        at a phrase start once it has had its phrase (or two, in a calmer vibe); otherwise it carries on."""
        held = self.hold is not None and bar is not None and bar < self.hold
        if not held:
            self.hold = None
        due = (phrase_start and bar is not None and self.mode_bar is not None
               and bar - self.mode_bar >= mn.phrase_len * phrases_held(sc.motion) - 1)
        turned = song.section != self.mode_section
        if turned and fits(self.move.mode, song.section, sc.motion, sc.pulse):
            self.mode_section, turned = song.section, False
        # A section change that isn't a drop moves the room on the next bar line (a build heard mid-bar waits for it).
        turned = turned and (new_bar or bar is None)
        # The bar after a drop's downbeat (all together), the room opens out into the drop's own mode.
        opening = (new_bar and self.drop_at is not None and bar is not None and bar == self.drop_at + 1
                   and song.section == "peak")
        if (drop or turned or due or opening or self.mode_bar is None) and not (held and not drop):
            self.mode_section = song.section
            mode, why = self.choose(song.section, max(0.0, min(1.0, sc.energy)), sc.motion, sc.pulse, drop, sc.big,
                                    mn.first_phrase, random.Random(sc.seed).random)
            self._set_mode(mode, why, bar)
            if song.section_id is not None and song.section_id in self.sections:
                self.sections[song.section_id]["mode"] = (mode, why)

    def _remember(self, song, sc: Scene) -> None:
        """A section has been recognised (two bars in). If it's one that came before, it moves the way it did: the
        same room pattern and bar pattern from the next bar, its mode from the next phrase (with fresh details).
        Otherwise its moves are remembered for when it returns."""
        sid = song.section_id
        if sid is None or sid == self.section_for:
            return
        self.section_for = sid
        came = self.sections.get(sid) if song.recognised else None
        if came:
            if came["mode"] and sc.music and self.hold is None:
                self.waiting = came["mode"]
            if came["room"] in sc.patterns:
                self.room_section = song.section
                self._take_room(came["room"])
            for lid, name in came["bars"]:
                self._take_bar(lid, name, (song.section, song.changed_at))
            return
        mv = self.move
        self.sections[sid] = {"mode": (mv.mode, mv.why) if mv.why else None, "room": mv.room, "bars": mv.bars}
        kept = {m["id"] for m in song.memory}            # only for the sections still remembered
        self.sections = {k: v for k, v in self.sections.items() if k in kept}

    # --- the room's pattern --------------------------------------------------------------------------------------------

    def allowed(self, section: str, sc: Scene) -> list[str]:
        m = sc.motion
        if m < 0.12:
            return []
        if sc.mode == "theatre":
            section = "groove" if section == "peak" else section     # theatre keeps to the gentle patterns
        options = {
            "groove": (["ping-pong", "mirror", "call-response"] if m >= 0.3 else ["call-response", "mirror"])
                      + (["sweep"] if m >= 0.6 else []),
            "build": (["rising", "outside-in"] if m >= 0.25 else ["rising"]),
            "peak": ["mirror", "centre-out"] + (["sweep"] if m >= 0.55 else []) + (["sparkle"] if m >= 0.6 else []),
        }.get(section, [])
        if sc.mode == "music":
            options = [p for p in options if p in sc.room_set]     # the vibe's own room patterns
        return self.weighted([p for p in options if p in sc.patterns], "room")

    def _take_room(self, room: str) -> None:
        if room != self.last_room:
            self.rooms = (self.rooms + [room])[-4:]
        self.last_room = room
        self.move = replace(self.move, room=room, room_seed=self.rng.randrange(1 << 16))

    def _room(self, song, sc: Scene) -> None:
        """A new pattern as each section starts (never the one just running, and the last few less often), or when the
        one running no longer suits; none in a part that has none (the room holds still)."""
        allowed = self.allowed(song.section, sc)
        if not allowed:
            if self.move.room is not None:
                self.move = replace(self.move, room=None)
            return
        if song.section != self.room_section or self.last_room not in allowed:
            self.room_section = song.section
            fresh = [p for p in allowed if p != self.last_room] or allowed
            fresher = [p for p in fresh if p not in self.rooms[-ROOM_RECENT:]] or fresh
            self._take_room(self.rng.choice(fresher))
        elif self.move.room is None:
            self.move = replace(self.move, room=self.last_room)

    # --- the pixel bar's pattern ---------------------------------------------------------------------------------------

    def bar_options(self, section: str, sc: Scene) -> list[str]:
        """A pattern from the vibe's own set for this part, leaning on the mood and the votes."""
        options = list(sc.by_vibe.get(section) or sc.by_section.get(section, ["phaser"]))
        if sc.motion < 0.15:
            options = [o for o in options if o in CALM_BARS] or ["field"]
        if section in ("quiet", "silence") and sc.key_confidence > 0.3 and len(options) > 1:
            options.append("embers" if sc.mood > 0.2 else "pacifica")
        if sc.bar_set:
            # The vibe's own set. If none of this part's patterns are in it, any of the set will do.
            options = [o for o in options if o in sc.bar_set] or list(sc.bar_set)
        return self.weighted(options, "bar")

    def _take_bar(self, light_id: str, name: str, key) -> None:
        if name != self.move.pattern(light_id):
            self.bars[light_id] = (self.bars.get(light_id, []) + [name])[-4:]
        self.bar_keys[light_id] = key
        self.move = replace(self.move, bars=tuple({**dict(self.move.bars), light_id: name}.items()))

    def _bar(self, mn, song, sc: Scene, new_bar: bool, phrase_start: bool, drop: bool) -> None:
        """Each pixel light's own pattern (as step 1c's were), with its own history. A light re-picks when the music
        changes character (on the next bar line), on a drop (every light at once) and every second phrase in a long
        part, never the one it just used (and its last few less often). A new part its pattern still suits carries it
        on. Lights picking together are coordinated: each takes one the others aren't playing, where the part has
        enough patterns."""
        key = (song.section, song.changed_at)
        second = (phrase_start and not mn.first_phrase and song.section in ("quiet", "groove", "peak")
                  and mn.phrase_size >= 16)
        # The busier_peak trial: on the bar halfway through a peak's 8, a light whose pattern barely moves takes a
        # busier one of the part's own (none when the vibe is still: its patterns are all still ones).
        half = min(8, mn.phrase_size or 8) // 2        # (a 4-bar phrase's halfway is its 3rd bar)
        halfway = ("busier_peak" in self.trials and new_bar and not drop and song.section == "peak"
                   and mn.phrase_pos is not None and mn.phrase_pos % (2 * half) == half)
        options = None
        for lid in sc.pixel_lights:
            prev = self.move.pattern(lid)
            changed = key != self.bar_keys.get(lid)
            if halfway and prev in STILL_BARS:
                busy = [o for o in self.bar_options(song.section, sc) if o not in STILL_BARS]
                others = {n for other, n in self.move.bars if other != lid}
                if busy:
                    self._take_bar(lid, self.rng.choice([o for o in busy if o not in others] or busy), key)
                    continue
            if not (drop or second or prev is None or (changed and (new_bar or mn.bar is None))):
                continue
            options = options or self.bar_options(song.section, sc)
            if changed and prev in options and not drop and not second:
                self.bar_keys[lid] = key                   # a new part the pattern still suits: it carries on
                continue
            others = {n for other, n in self.move.bars if other != lid}
            fresh = [o for o in options if o != prev] or options
            fresh = [o for o in fresh if o not in others] or fresh
            fresher = [o for o in fresh if o not in self.bars.get(lid, [])[-BAR_RECENT:]] or fresh
            self._take_bar(lid, self.rng.choice(fresher), key)
