"""The room's cues, the director's (step 3, chunk C): how a build climbs (its pace, lift, pulse rate and the ring's
sink), blackouts and the breakdown treatments, the held breath before a drop, the breakdown's accents, the support's
accents round the room, a dark room waking, the bar's bursts (booked with the one flash limit, safety.FlashLimit) and the
room's accent (a drop, a peak's hit).

The director decides all of these; the engine only reads the envelopes below when it renders a light. What the cues
need of the room (which lights, in which orders) comes in as a Geometry, worked out by the engine from the layout."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .beats import DEFAULT_BEAT
from .perception import clamp01, lerp
from .motion import smooth

HAT_GAP = 0.45                   # at most one support accent every this many beats
HAT_PER_LIGHT = 2.0              # ... and on any one light at most one every this many beats (spaced by the ring's size)
HAT_FADE = 0.1                   # a support accent's fade (s)
DARK_STILL_BEATS = 16            # a dark room with nothing played on it wakes back up to its glow after about a phrase
SILENT_LIFT_BARS = 10            # a silence: the blackout lifts to a glow after 10 bars of the last song's tempo
BREATH_SNAP = 0.92               # the breath goes no deeper than this on lights that snap off at the bottom (bulbs that
                                 # aren't WLED): they'd blink off and on; the WLED bulbs glide right down to black
ACCENT_FADE = 0.35               # seconds: the room's accent (a drop, a peak's hit) fades over this
ACCENT_GAP = 1.0                 # seconds: a peak's accents at most this often (a drop always lands)
DROP_HOLD_BEATS = 8              # the drop_hold look call on trial (director.TRIALS): the drop held at full for two bars


def approach(v: float, target: float, dt: float, tau: float) -> float:
    return target if tau <= 0 else v + (target - v) * (1 - math.exp(-dt / tau))


@dataclass(frozen=True)
class Geometry:
    """The room as the cues need it (the engine works it out from the layout)."""
    lights: tuple = ()                   # the room's lights (not the hallway)
    sweep: tuple = ()                    # ... in sweep order (a chase's way round)
    middle: tuple = ()                   # ... from the middle out
    fine: frozenset = frozenset()        # the pixel bar(s)
    ring: tuple = ()                     # the quick lights round the room, for the support's accents


class Cues:
    def __init__(self, director):
        self.director = director
        # the build
        self.build_now = 0.0             # the build's lift this frame (0-1)
        self.build_from = 0.0            # its lift at the start of this bar, and where it aims by the next (R4)
        self.build_to = 0.0
        self.build_end = 8               # how many bars this build is expected to run before the drop
        self.build_at = None             # the build bar these were worked out on
        self.build_fall = None           # a build that ended: (its lift then, the beat it ended on), gliding down a bar
        self.build_sink = False          # the ring sunk to shadow for the last 4 bars of this build
        self.build_rate = 0.0            # a build's pulse rate: hits a beat (0: not in a build)
        self.narrow = 0.0                # a build narrows the room towards the key (0-1)
        # blackouts and breakdowns
        self.black = 1.0                 # how far up the room is (1 = on, 0 = black)
        self.breakdown = None            # this breakdown's treatment, chosen when it starts (R2): see breakdown_pick
        self.breakdowns: list = []       # the treatments this song has had (no same one twice running)
        self.bd_song = None
        self.bd_bar = None               # the bar the breakdown started on
        self.bd_phrase = 0.0
        self.keeper = None               # the one light that stays on through a breakdown
        self.keep = 0.0                  # how far up the keeper is (0-1)
        self.breakdown_force = None      # show one treatment every time ("one light", "black, then one light", "glow")
        self.gap_for = 0.0
        self.silent_bars = 0.0           # bars of silence, at the last song's tempo (silence has none of its own)
        self.last_beat = DEFAULT_BEAT    # the last steady beat heard
        # the held breath before a drop
        self.breath = 0.0                # 0-1, 1 = dark
        self.breath_hold = None          # the bar a held breath carries into (to the drop's downbeat)
        self.breath_depth = 0.0
        self.breath_drops = 0
        # the breakdown's accents
        self.sparks: dict = {}           # light -> (start on the beat grid, peak, fade seconds)
        self.grid_beat = None
        self.accent_bar = None           # the director's bar at the last accent grid point
        self.hit_since = self.highs_since = 0.0
        self.accent_kind = None
        # the support's accents round the room
        from .director import KINDS     # (the director's hit kinds; it imports this module)
        self.kinds = KINDS
        self.hit_seen = {k: 0.0 for k in KINDS}
        self.hat_last = -99.0
        self.hat_next = 0                # where round the ring the next one goes
        self.hat_spark: dict = {}        # light -> (when, strength)
        # a dark, still room waking
        self.dark_beats = 0.0
        self.wake = 0.0
        # the bar's bursts, and the one flash budget
        self.bursts: list[float] = []
        self.burst_armed = True
        self.last_burst = 0.0
        self.flash = director.flash    # the one flash limit: quick retriggers (bursts, steps on the hits) in bar-long bursts, then rest
        # the room's accent
        self.accent_now = 0.0            # 1 on a big moment (a drop, a peak's hit), then fades
        self.accent_t = 0.0              # when it last fired
        self.peak_armed = True

    # --- the frame --------------------------------------------------------------------------------------------------

    def step(self, now: float, dt: float, f, d: dict, song, mn, geo: Geometry, music: bool,
             drop_bar: bool = False) -> tuple[str | None, bool]:
        """Once a frame, after the director's own update. Returns (an event to show, the ring's build sink changed)."""
        self.accent_now *= math.exp(-dt / ACCENT_FADE)
        event = None
        if music:
            event = self.blackout(now, dt, f, d, song, mn, geo)
            self.accents(now, f, song, mn, geo)
            self.hats(now, f, song, geo)
            self.wake_step(now, dt, f, song)
            self.peaks(now, d, song, mn)
        else:
            self.black, self.keep, self.breath, self.sparks = 1.0, 0.0, 0.0, {}
            self.hat_spark, self.wake, self.dark_beats = {}, 0.0, 0.0
        sunk = self.build_step(now, song)
        self.burst(now, d, song, mn, drop_bar)
        return event, sunk

    def accent(self, now: float) -> None:
        """The room's accent, now: a drop landing (the director's _land), always."""
        self.accent_now, self.accent_t = 1.0, now

    def peaks(self, now: float, d: dict, song, mn) -> None:
        """A peak's accents: on high contrast, one every 2 or 4 bars on the phrase count's lines; and on a hit near the
        top of the scale when the vibe has a pulse (re-armed once the hits fall back). At most one a second."""
        if song.section != "peak":
            self.peak_armed = True
            return
        every = 2 if d["contrast"] >= 0.9 else 4 if d["contrast"] >= 0.7 else 0
        line = every and mn.new_bar and (mn.phrase_pos if mn.phrase_pos is not None else mn.bar or 0) % every == 0
        hit = mn.new_hit > 0.97 and self.peak_armed and d["pulse"] >= 0.2
        if mn.new_hit > 0.97:
            self.peak_armed = False
        elif mn.new_hit < 0.4:              # (a frame with no new hit re-arms too)
            self.peak_armed = True
        if (line or hit) and now - self.accent_t >= ACCENT_GAP:
            self.accent(now)

    def burst(self, now: float, d: dict, song, mn, drop_bar: bool) -> None:
        """The bar's bursts on the strong hits (the drop's bar: its first hit bursts, whatever its level), booked
        with the one flash limit (FlashLimit.retrigger)."""
        hit = mn.new_hit
        line = 0.4 if drop_bar else 0.75
        if (d["pulse"] >= 0.2 and hit > line and self.burst_armed
                and self.flash.retrigger(now, self.last_burst, mn.bar, song.beat_period())):
            self.burst_armed, self.last_burst = False, now
            self.bursts = (self.bursts + [now])[-4:]
        elif hit < 0.4:
            self.burst_armed = True

    # --- the build --------------------------------------------------------------------------------------------------

    def build_pace(self, song) -> None:
        """Once a bar in a build (R4): how long it's likely to run, and how far the lift should have climbed by the
        next bar line, so it tops out (at BUILD_TOP, the rest saved for the drop) on the drop, not 8 bars early.
        The length: song.build_known when something knows the track (knows the drop), otherwise the riser's slope
        says 8 or 16 bars; a build that runs past its guess is given the next phrase (16, then 32) and climbs on
        slowly from where it is. Never steps back down."""
        n = song.build_bars
        if song.section != "build" or n == self.build_at:
            return
        if self.build_at is None or n < (self.build_at or 0) or n <= 1:
            self.build_from = self.build_to = self.build_now      # (0, or where a build that just ended had glided to)
            self.build_end = 8
        self.build_at = n
        known = song.build_known
        if known:
            self.build_end = max(n, int(known))
        else:
            es = [b["energy"] for b in song.bars[-4:]]
            slope = (es[-1] - es[0]) / (len(es) - 1) if len(es) > 1 else 0.0
            gap = max(0.0, 0.9 - (es[-1] if es else 0.5))
            guess = 8 if slope * 8 >= gap else 16
            if n <= 2:
                self.build_end = guess
            while n > self.build_end:
                self.build_end = min(64, self.build_end * 2)
        self.build_from = self.build_to
        left = max(1, self.build_end - n + 1)
        self.build_to = self.build_from + (1.0 - self.build_from) / left

    def build_sinks(self, song) -> bool:
        """The last 4 bars of a build: the ring (the dome) sinks to shadow, on the bar line that counts 4 to go (the
        engine glides its colour over that bar); a build that runs on past its guess brings it back up the same way.
        True when it changed."""
        sink = song.section == "build" and self.build_end - song.build_bars <= 4
        if sink == self.build_sink:
            return False
        self.build_sink = sink
        return True

    def build_step(self, now: float, song) -> bool:
        """The build's lift this frame (build_now), on the beat's clock: through a build, eased across the bar towards
        the next bar's aim (no steps on the bar line); once the build is over (the drop, or back to the groove
        without one), it glides down over one bar instead of dropping out in a frame. True when the ring's sink
        changed."""
        pos = song.beat_position(now) - song.slot()
        sunk = False
        if song.section == "build":
            self.build_pace(song)
            sunk = self.build_sinks(song)
            k = pos / 4
            self.build_now = lerp(self.build_from, self.build_to, smooth(k - math.floor(k)))
            self.build_fall = None
        elif self.build_now > 0:
            if self.build_fall is None:
                self.build_fall = (self.build_now, pos)
            top, at = self.build_fall
            self.build_now = top * (1 - smooth(clamp01((pos - at) / 4)))
            if self.build_now <= 0:
                self.build_now, self.build_fall, self.build_at = 0.0, None, None
        return sunk

    def build_tension(self, dt: float, d: dict, song, new_bar: bool, drop: bool) -> None:
        """A build climbs (17 Nov, Peter: "build more tension"): the beat's hits come faster through it, every 2 beats,
        then every beat, then half beats (changing on bar lines only, and never slowing inside one build); the room
        narrows towards its key colour; the drop lets it all go at once."""
        pulse = d.get("pulse", 0.0)
        if song.section == "build":
            if new_bar or self.build_rate == 0:
                p = song.build_bars / max(8, self.build_end)
                want = 0.5 if p < 0.375 else 1.0 if p < 0.75 else 2.0
                if pulse < 0.5:                            # a calm vibe climbs to every beat, no further
                    want = min(want, 1.0)
                self.build_rate = want if self.build_rate == 0 else max(self.build_rate, want)
            aim = 0.6 * clamp01(song.build_bars / max(8, self.build_end)) * lerp(0.5, 1.0, clamp01(pulse))
            self.narrow = approach(self.narrow, aim, dt, 4 * song.beat_period())
        else:
            self.build_rate = 0.0
            if drop or song.last - song.drop_time < 0.3:
                self.narrow = 0.0                          # the drop: the full palette back on the downbeat
            else:
                self.narrow = approach(self.narrow, 0.0, dt, 4 * song.beat_period())

    def new_song(self) -> None:
        self.build_rate, self.breath_hold = 0.0, None

    # --- blackouts, breakdowns, the breath --------------------------------------------------------------------------

    def blackout(self, now: float, dt: float, f, d: dict, song, mn, geo: Geometry) -> str | None:
        """The room's blackouts (a gap in the music, silence, a breakdown's treatment) and the held breath before a
        drop. Returns an event to show when a breakdown's treatment is picked."""
        dk = d["darkness"]
        event = None
        self.gap_for = self.gap_for + dt if (f.energy < 0.06 and not f.silent) else 0.0
        if not f.silent and f.beat_confidence > 0.3 and f.beat_period > 0:
            self.last_beat = f.beat_period
        self.silent_bars = self.silent_bars + dt / (4 * self.last_beat) if f.silent else 0.0
        beat = song.beat_period()
        target, tau = 1.0, 0.08
        keep = 0.0
        if song.section != "breakdown":
            self.breakdown = None
        if song.song_no != self.bd_song:
            self.bd_song, self.breakdowns = song.song_no, []
        if dk >= 0.55 and song.section == "breakdown" and not f.silent:
            # Not a whole breakdown of black (a room off, not a moment): the director picks a treatment for this one.
            # Picked ahead of the gap blackout below: a very quiet breakdown sits under the gap level the whole way,
            # and it still gets its treatment (accents, the keeper) instead of the gap's black. Real silence (f.silent)
            # still goes dark below.
            if self.breakdown is None:
                self.breakdown = self.breakdown_pick(f)
                self.keeper = self.keeper_pick(geo)
                self.bd_phrase = f.phrase
                self.bd_bar = mn.bar
                event = f"Breakdown: {self.breakdown}"
            into = (mn.bar - self.bd_bar) if mn.bar is not None and self.bd_bar is not None else 0
            if self.breakdown in ("black", "accents"):
                target, tau = 0.0, 2 * beat                        # black (the accents play on top of it)
            elif self.breakdown == "glow":
                target, tau = 0.5, 2 * beat                        # the whole room sinks to a low glow
            elif self.breakdown == "one light":
                target, tau, keep = 0.0, 2 * beat, 1.0             # everything falls away but one light
            else:                                                  # "black, then one light": two bars of black first
                target, tau, keep = 0.0, beat, 1.0 if into >= 2 else 0.0
        elif dk >= 0.3 and self.gap_for > 0.75 * self.last_beat:       # a gap in the music: three quarters of a beat
            target, tau = 0.0, 0.1
        elif dk >= 0.4 and f.silent and self.silent_bars < SILENT_LIFT_BARS:
            target, tau = 0.0, 0.8
        if song.section == "silence" and self.silent_bars >= SILENT_LIFT_BARS:
            target, tau = 1.0, 3.0
        self.black = approach(self.black, target, dt, tau)
        self.keep = approach(self.keep, keep, dt, 4 * beat if keep > self.keep else beat)
        self._breath(now, dt, f, d, song)
        return event

    def _breath(self, now: float, dt: float, f, d: dict, song) -> None:
        """The held breath (R2): the last beat of a build that's due to drop sinks the room to an ember (deeper the
        livelier the vibe: 0.7 of the way to all of it), back on the bar line with the drop, or without it. Due when
        the drop is known, the riser has topped out or the live tension says it's close; or (step 1c) in the
        producer's gap before the downbeat the director has armed. Held across the bar line until the drop lands or
        a beat's grace has passed."""
        breath = 0.0
        pulse = d.get("pulse", 0.0)
        k = (song.beat_position(now) - song.slot()) / 4
        bar_k, frac = math.floor(k), k - math.floor(k)
        depth = lerp(0.7, 1.0, clamp01((pulse - 0.3) / 0.7))
        if song.drops != self.breath_drops:                # the drop: let go at once
            self.breath_drops, self.breath_hold = song.drops, None
        elif pulse >= 0.3 and song.section == "build" and song.build_bars >= self.build_end and self.build_end >= 8:
            es = [b["energy"] for b in song.bars[-3:]]
            topped = len(es) == 3 and es[-1] >= 0.85 * song.song_top and es[-1] - es[0] < 0.02
            if (song.build_known or topped or song.tension >= 0.6) and frac >= 0.75:
                self.breath_depth, self.breath_hold = depth, bar_k + 1
                breath = depth
        if not breath and pulse >= 0.3 and song.drops == self.breath_drops and self.director.breath_due(now, f):
            self.breath_depth = depth
            self.breath_hold = bar_k + 1 if frac >= 0.5 else bar_k
            breath = depth
        if (not breath and self.breath_hold is not None and bar_k == self.breath_hold and frac < 0.08
                and song.section == "build"):
            breath = self.breath_depth                     # (the drop is heard a moment after its downbeat)
        elif not breath and self.breath_hold is not None and bar_k != self.breath_hold - 1:
            self.breath_hold = None
        self.breath = approach(self.breath, breath, dt, 0.06 if breath else 0.03)

    def breakdown_pick(self, f) -> str:
        """The treatment for this breakdown (R2), from what the music did (Peter, 10 Nov: "it really depends,
        sometimes 30s of darkness could be a vibe. But probably more often, at least little flickers..."):
          - a deep drop-out: black with sparse gentle accents on the music (flickers, twinkles, a chase, a soft
            flash, each back to black); the next deep one in the song may be the whole thing in black;
          - one that keeps some body: the bar alone, breathing (or accents);
          - one with plenty left in it (a vocal breakdown): the whole room sinks to a glow (or the bar alone).
        Never the same one twice running in a song."""
        if self.breakdown_force:
            return self.breakdown_force
        e = f.phrase
        group = (("accents", "black") if e < 0.25 else ("one light", "accents") if e < 0.45 else ("glow", "one light"))
        pick = group[1] if self.breakdowns and self.breakdowns[-1] == group[0] else group[0]
        self.breakdowns.append(pick)
        return pick

    @staticmethod
    def keeper_pick(geo: Geometry) -> str | None:
        """The light that holds a breakdown alone: the bar ("the bar takes over alone"), else the light nearest
        the middle of the room."""
        bar = sorted(lid for lid in geo.lights if lid in geo.fine)
        if bar:
            return bar[0]
        middle = [lid for lid in geo.middle if lid in geo.lights]
        return middle[0] if middle else (geo.lights[0] if geo.lights else None)

    # --- the breakdown's accents, the support's, a dark room waking ------------------------------------------------

    def accents(self, now: float, f, song, mn, geo: Geometry) -> None:
        """Black with accents (R2): on the 2-beat grid (quantised, Peter 10 Nov: no big change out of time), if the
        music gave something since the last grid point, one gentle accent starts on that beat: a hit sparks a flicker
        (drums) or a twinkle (hats); a 4-bar line runs a chase through the room; an 8-bar line, if the music is
        lifting, a soft flash of the palette's colours. At most one accent every two beats; each light pulses once,
        so well inside the 3-flashes-a-second limit (the flash guard still has the last word)."""
        self.hit_since = max(self.hit_since, mn.new_hit)
        self.highs_since = max(self.highs_since, mn.new_hat)
        if self.breakdown != "accents" or self.black > 0.2:
            self.sparks = {lid: s for lid, s in self.sparks.items() if now - s[0] < 3.0}
            self.accent_bar = mn.bar                       # (accents that start mid-bar wait for the next bar line)
            return
        pos = song.beat_position(now) - song.slot()
        beat_no = math.floor(pos)
        if beat_no == self.grid_beat or beat_no % 2:
            return
        self.grid_beat = beat_no
        beat = song.beat_period()
        now -= (pos - beat_no) * beat                      # exactly on the grid's beat, not the frame after it
        on_bar = mn.bar is not None and mn.bar != self.accent_bar   # the first grid point of the director's bar
        self.accent_bar = mn.bar
        line = mn.phrase_pos
        lights = list(geo.lights)
        order = [lid for lid in geo.sweep if lid in lights] or lights
        kind = None
        # A light whose last accent hasn't started yet (a chase still on its way to it) keeps it: a new accent never
        # overwrites a spark before it plays.
        free = [lid for lid in lights if self.sparks.get(lid, (-1e9,))[0] <= now]
        rng = self.director.rng
        if on_bar and line == 0 and f.phrase > self.bd_phrase + 0.05:
            kind = "flash"
            for lid in free:
                self.sparks[lid] = (now, 0.4, beat)
        elif on_bar and line is not None and mn.half_line:
            kind = "chase"
            step = min(0.25, 2.0 / max(1, len(order))) * beat     # the whole chase inside the two beats to the next grid point
            for k, lid in enumerate(order):
                self.sparks[lid] = (now + step * k, 0.6, 0.5 * beat)
        elif self.hit_since > 0.75 and free:
            if self.highs_since >= 0.75:
                kind = "twinkle"
                for k, lid in enumerate(rng.sample(free, min(3, len(free)))):
                    self.sparks[lid] = (now + 0.5 * beat * k, 0.45, 0.75 * beat)
            else:
                kind = "flicker"
                self.sparks[rng.choice(free)] = (now, 0.6, 0.5 * beat)
        if kind:
            self.accent_kind = kind
        self.hit_since = self.highs_since = 0.0

    def hats(self, now: float, f, song, geo: Geometry) -> None:
        """The support's hits as accents round the room (R2, Peter 17 Nov: "tasteful accents at different spots";
        the director, 18 Nov: the quick lights play the support): each one heard plays a short lift on the next
        light round the ring, at most one every half beat, so every light gets one well under the flash guard's 3
        a second. No support (a calm vibe, a breakdown), no accents. They play over a blackout too."""
        kind = self.director.support
        fresh = {k: getattr(f, f"{k}_t", 0.0) for k in self.kinds}
        new = {k for k in self.kinds if fresh[k] != self.hit_seen.get(k)}
        self.hit_seen = fresh
        if kind not in new or f.silent:
            return
        ring = geo.ring
        if not ring or now - self.hat_last < max(HAT_GAP, HAT_PER_LIGHT / len(ring)) * song.beat_period():
            return
        self.hat_last = now
        lid = ring[self.hat_next % len(ring)]
        self.hat_next += 1
        self.hat_spark[lid] = (now, max(0.5, min(1.0, getattr(f, kind, 0.5))))

    def wake_step(self, now: float, dt: float, f, song) -> None:
        """Dark is fine while it's being played (hats, accents) or for about a phrase; dark and still for longer
        reads as broken (Peter 17 Nov), so the room fades back up to its glow until something plays again."""
        beat = song.beat_period()
        dark = self.black < 0.3 and not f.silent
        played = now - self.hat_last < 2 * beat or any(0 <= now - s[0] < 2 * beat for s in self.sparks.values())
        self.dark_beats = self.dark_beats + dt / beat if dark and not played else 0.0
        self.wake = approach(self.wake, 1.0 if self.dark_beats > DARK_STILL_BEATS else 0.0, dt, 2 * beat)

    # --- the envelopes the renderer reads ---------------------------------------------------------------------------

    def hat(self, light_id: str, now: float) -> float:
        """This light's support accent now (0-1): a 20 ms rise into a 0.1 s fade."""
        s = self.hat_spark.get(light_id)
        if s is None or now < s[0]:
            return 0.0
        t = now - s[0]
        return s[1] * smooth(t / 0.02) * math.exp(-max(0.0, t - 0.02) / HAT_FADE) if t < 1.0 else 0.0

    def spark(self, light_id: str, now: float) -> float:
        """This light's breakdown accent now (0-1): a soft rise over 60 ms into a fade, from its start on the grid."""
        s = self.sparks.get(light_id)
        if s is None or now < s[0]:
            return 0.0
        t = now - s[0]
        return s[1] * smooth(t / 0.06) * math.exp(-max(0.0, t - 0.06) / s[2])

    def drop_lift(self, now: float, beat: float) -> float:
        """The drop arrives everywhere (0-1): full for its first half beat, then easing back over ~2 beats (a fake
        drop's eases off over a beat). With the drop_hold trial on, full for its first DROP_HOLD_BEATS."""
        hold = DROP_HOLD_BEATS if "drop_hold" in self.director.trials else 0.5
        since = self.director.drop_since(now, hold + 3.5)      # (3.5 beats of easing after the hold, as shipped)
        if since is None:
            return 0.0
        lift = 1.0 if since < hold * beat else math.exp(-(since - hold * beat) / (1.5 * beat))
        return lift * self.director.drop_gain(now)

    def blackout_for(self, light_id: str) -> float:
        """How far up a light is through the room's blackout and the keeper's own breakdown, without the breath.
        A breakdown accent is not in here: it is its own level, capped at ACCENT_LEVEL of the room (the renderer),
        so a gentle accent never opens a light up to the room's full look."""
        b = self.black
        if self.keep > 0 and light_id == self.keeper:
            b = max(b, self.keep)
        return b

    def breath_for(self, deep: bool) -> float:
        """How dark the held breath takes a light (0-1): all of it on the lights that glide out to black (deep), at
        most BREATH_SNAP on the rest (they'd snap off and on)."""
        return self.breath if deep else min(self.breath, BREATH_SNAP)

    def black_for(self, light_id: str, deep: bool) -> float:
        """How far up a light is through blackouts: the room's, the keeper's own through a breakdown, the breath."""
        return self.blackout_for(light_id) * (1 - self.breath_for(deep))
