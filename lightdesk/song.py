"""Reading the shape of a song: quiet parts, grooves, builds, drops, breakdowns and peaks, and its structure.

Used by the engine (engine.py). It only reads the music; deciding what the lights do with it is
the engine's job. Judged bar by bar against the song itself (about 3 minutes of memory), so a long quiet
intro reads quiet and the drop that follows reads big, whatever the volume.
"""
import math


def clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x

from .audio import Features

SONG_MEMORY = 180.0        # seconds: the song's average energy is judged over about this long
SECTION_NAMES = {"silence": "No music", "quiet": "Quiet", "groove": "Groove", "build": "Building",
                 "peak": "Peak", "breakdown": "Breakdown", "reset": "Reset"}
RESET_AFTER_BARS = 16      # a peak this long earns a short reset look when it ends
RESET_BARS = 2
TYPICAL_BARS = 96          # the song's level is judged against its last 96 bars (about 3 minutes at 128 bpm)
PEAK_IN, PEAK_STAY = 0.75, 0.6    # a peak: a bar this far up the song's own range (its 25th to 90th percentile bar),
                                  # and it stays one down to here (no flip-flopping at the edge)
MEMORY_SECTIONS = 64       # sections remembered per song; a non-stop mix (no silent gap between songs) is one long
                           # "song", so only the latest are kept
# Hearing the drop coming, live (17 Nov 2026). The kick and bass right now (Features.low_now) is near on/off: about 0 in
# a build or a breakdown, 0.6-1 in the groove. A drop is the kick slamming back after it has been gone a while.
KICK_ON, KICK_OFF = 0.45, 0.25   # low_now above KICK_ON: the kick is there; below KICK_OFF: it's gone
DROP_LEVEL = 0.55                # the kick is back once low_now crosses this...
DROP_RISE = 0.3                  # ...from below KICK_OFF within this many seconds (a slam, not a slow fade-in)
DROP_GAP_SHORT = 1.5             # beats the kick must have been gone first: under a strong riser
DROP_GAP_BUILD = 3.5             # ...in a build, a breakdown or under some rising air
DROP_GAP_QUIET = 7.5             # ...and otherwise (a one-bar fill without the kick is not a drop)
AIR_RISE = 4.0                   # dB the air band (risers, noise sweeps) climbs over a few bars in a build
AIR_STRONG = 8.0                 # ...and a strong riser, the surest sign of a drop coming
DROP_LOUD = -30.0                # dB: a drop is loud (an end-of-song thump into silence is not one)
TENSION_BUILD = 0.5             # tension that calls a build...
TENSION_HOLD = 0.25              # ...and keeps it going (a riser dips between bars)
LINE_WAIT = 4                    # bars a change that isn't heard as a hit waits, at most, for the next 4-bar line
DROP_REST = 8                    # bars: at most one drop this often (and no build this soon after one)
SLAM_LOUD = 4.0                  # dB louder than the gap: the kick slamming back with the room behind it
HATS_CLIMB = 4.0                 # hits a second the hats have added over 4 bars: the drums piling in


class SongReader:
    def __init__(self):
        self.section = "groove"
        self.prev_section = "groove"
        self.changed_at = 0.0             # when the section last changed
        self.change_dur = 0.0             # how long the change glides (seconds)
        self.pending = None
        self.pending_bars = 0
        self.bar_no = None
        self.bars: list[dict] = []
        self.acc = {"energy": 0.0, "bass": 0.0, "highs": 0.0, "n": 0}
        self.build_bars = 0
        # Bars the build will run, when something knows the track; else None and the engine guesses from the riser.
        # A planned hook for "knows the drop": nothing sets it yet. The phrases rekordbox found reach the desk
        # (lightdesk/library.py, Library.track), but the desk doesn't yet know which track is playing; once it
        # does (part 2), the build phrase's length in bars goes here when a build starts.
        self.build_known = None
        self.breakdown_bars = 0
        self.peak_bars = 0
        self.reset_bars = 0
        self.e_mean = None
        self.e_var = 0.01
        self.levels: list[float] = []     # each bar's energy (phrase), the last TYPICAL_BARS, for tier()
        self.e_heard = 0.0                # seconds of music the song's average has heard (a new song starts it again)
        self.drop_env = 0.0               # 1 at a drop, then settles
        self.on_line = None               # set by the engine: on_line(now), is the bar starting now on a 4-bar line
                                          # (the director's count, the only one)? None: no line to wait for
        self.drops = 0                    # how many drops so far (the engine swaps colours on each)
        self.drop_time = -99.0            # when the last drop landed
        self.event = ""
        self.tension = 0.0                # 0-1, how hard the music is winding up (risers, the kick thinning, climbing)
        self.last = 0.0
        self.f = Features()
        # Structure: each section's harmonic fingerprint (the notes sounding over its first four bars), so a
        # section that comes back (the chorus again) is recognised and can get its look back.
        self.song_no = None
        self.memory: list[dict] = []      # {"id", "kind": section, "print": 12 note weights, "energy": 0-1}
        self.next_id = 0                  # each remembered section's own id (kept when older ones are dropped)
        self.section_id = None            # which remembered section this is (its id), once known (after 4 bars)
        self.recognised = False           # True when the current section is a return of an earlier one
        self.section_bars = 0             # bars into the current section
        self.sections_in_song = 0         # how many sections this song has had (its arc)
        self.song_top = 0.0               # the loudest bar so far in this song (0-1)
        self.song_bars = 0                # bars heard of this song
        self.print_acc = [0.0] * 12
        self.print_energy = 0.0
        # The drop finder: when the kick was last there, the last moments of low_now, the gap's quietest air.
        self.kick_seen = None             # set on the first block heard (the clock is monotonic, not 0)
        self.gap_loud = None              # the quietest the room got while the kick was gone
        self.last_build = -99.0           # when the song was last in a build
        self.thin_from = None             # when the kick was last there, while it's gone (None: it's there)
        self.thin_last = 0.0              # the last moment it was gone
        self.gap_air = None               # [lowest air while it's been gone, how far the air has climbed since]
        self.kick_song, self.kick_beats = None, 0.0   # beats of kick heard in this song (an intro's first kick isn't a drop)
        # Beat 1 from where the last drop landed: (the drop's beat number on the listener's grid, how many beats it
        # sat after the listener's own beat 1 then). None: the listener's beat 1 as it is.
        self.slot_fix = None

    # --- reading --------------------------------------------------------------------------------------

    def beat_position(self, t: float) -> float:
        f = self.f
        if f.beat_anchor is None or f.beat_confidence < 0.25:
            return t / 0.5
        return (t - f.beat_anchor) / f.beat_period

    def slot(self) -> int:
        """Which beat on the beat grid is beat 1 (the listener's downbeat finder, moved to where the last drop
        landed: a drop is the surest beat 1 there is)."""
        f = self.f
        fix = self.slot_fix
        if fix is not None and f.beat_anchor is None:
            # The grid was rebuilt (the listener restarted): the drop's beat number names no beat on the new one.
            fix = self.slot_fix = None
        if fix is None:
            return f.downbeat_slot
        # The grid keeps its count through a new tempo or a re-found phase (beats.BeatTracker), so the drop's beat
        # number still names the same beat. If its distance from the listener's beat 1 changed, the listener has
        # changed its mind about beat 1 (it heard the true one): it wins, and the drop's fix is let go.
        k, after = fix
        if (k - f.downbeat_slot) % 4 != after:
            self.slot_fix = None
            return f.downbeat_slot
        return k % 4

    def beat_period(self) -> float:
        return self.f.beat_period if self.f.beat_confidence >= 0.25 else 0.5

    def update(self, now: float, f: Features) -> None:
        dt = now - self.last if self.last else 0.02
        self.last = now
        self.f = f
        self.drop_env *= math.exp(-dt / 0.6)
        if not f.silent:
            if self.e_mean is None:
                self.e_mean = f.phrase
            # The song's average energy: an even average of everything heard until SONG_MEMORY has passed, then a
            # running one. (A running one alone starts at the intro and needs minutes to catch up, so every bar
            # after the first drop read as well above average: "peak" for most of the song, 16 Nov 2026.)
            self.e_heard += dt
            k = max(1 - math.exp(-dt / SONG_MEMORY), min(1.0, dt / max(self.e_heard, dt)))
            self.e_mean += k * (f.phrase - self.e_mean)
            self.e_var += k * ((f.phrase - self.e_mean) ** 2 - self.e_var)
        if f.song != self.song_no:                      # a new song: a fresh memory of its structure
            self.song_no = f.song
            self.memory, self.section_id, self.recognised = [], None, False
            self.sections_in_song, self.song_top, self.song_bars = 0, 0.0, 0
            self.e_heard = min(self.e_heard, 20.0)   # the last song's average counts for 20 s, then this one's
            self.levels = []                        # peaks are judged by this song's own range, not the last one's
        a = self.acc
        if "chroma" not in a:
            a["chroma"] = [0.0] * 12
        for i, c in enumerate(f.chroma):
            a["chroma"][i] += c
        a["energy"] += f.energy
        a["bass"] += f.bass
        a["highs"] += f.highs
        a["ln"] = a.get("ln", 0.0) + f.low_now
        a["air"] = a.get("air", 0.0) + f.air_db
        a["loud"] = a.get("loud", 0.0) + f.loud_db
        a["hats"] = a.get("hats", 0.0) + getattr(f, "hat_rate", 0.0)
        a["n"] += 1
        if f.silent:
            self._set("silence", now, immediate=True)
            self.kick_seen, self.thin_from, self.gap_air = now, None, None
            return
        if f.song != getattr(self, "_fix_song", f.song):
            self.slot_fix = None
        self._fix_song = f.song
        if self._kick_drop(now, f):
            self._drop(now)
            return
        bar = math.floor((self.beat_position(now) - self.slot()) / 4)
        if self.bar_no is None:
            self.bar_no = bar
        if bar != self.bar_no:
            self.bar_no = bar
            n = max(1, a["n"])
            self.bars = (self.bars + [{"energy": a["energy"] / n, "bass": a["bass"] / n,
                                       "highs": a["highs"] / n, "ln": a.get("ln", 0.0) / n,
                                       "air": a.get("air", -40.0) / n, "loud": a.get("loud", -60.0) / n,
                                       "hats": a.get("hats", 0.0) / n,
                                       "chroma": [c / n for c in a.get("chroma", [0.0] * 12)]}])[-16:]
            self.acc = {"energy": 0.0, "bass": 0.0, "highs": 0.0, "n": 0}
            self.song_top = max(self.song_top, self.bars[-1]["energy"])
            self.levels = (self.levels + [f.phrase])[-TYPICAL_BARS:]
            self.song_bars += 1
            self._on_bar(now)
            self._remember(self.bars[-1])

    def typical(self) -> tuple[float, float, float, float]:
        """The song's middle energy, its spread, and its usual range (its 25th to 90th percentile bars: intros and breakdowns, a small part of a song, below it), from its recent bars,
        so a long intro or a breakdown doesn't drag the middle down and make everything after it read as a peak
        (16 Nov 2026: with a running average, most of every song was "peak"). Before 8 bars, the running average."""
        if len(self.levels) < 8:
            mean = self.e_mean if self.e_mean is not None else self.f.phrase
            spread = max(0.06, math.sqrt(max(self.e_var, 0.0)))
            return mean, spread, mean - 1.3 * spread, mean + 1.3 * spread
        v = sorted(self.levels)
        n = len(v)
        mid = v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])
        return mid, max(0.06, (v[(3 * n) // 4] - v[n // 4]) / 1.35), v[n // 4], v[(9 * n) // 10]

    def tier(self) -> str:
        e = self.f.phrase
        if e < 0.06:
            return "quiet"
        mid, spread, lo, hi = self.typical()
        if e < 0.45 or ((e - mid) / spread < -0.9 and e < 0.6):
            return "quiet"
        # How far up the song's own range this is. A narrow range (a song that hardly changes) is widened round its
        # top, so small wobbles in a steady track don't make peaks.
        span = max(0.15, hi - lo)
        up = (e - (hi - span)) / span
        if e > 0.7 and up >= (PEAK_STAY if self.section == "peak" else PEAK_IN):
            return "peak"
        return "groove"

    def _on_bar(self, now: float) -> None:
        bars, cur = self.bars, self.bars[-1]
        prev = bars[-9:-1]
        prev_bass = sum(b["bass"] for b in prev) / len(prev) if prev else cur["bass"]
        energies = [b["energy"] for b in bars[-4:]]
        slope = (energies[-1] - energies[0]) / (len(energies) - 1) if len(energies) > 1 else 0.0
        bar_len = self.beat_period() * 4
        self.peak_bars = self.peak_bars + 1 if self.section == "peak" else 0

        if self.section == "reset":
            self.reset_bars += 1
            if self.reset_bars >= RESET_BARS:
                self._set(self.tier(), now, immediate=True, glide=bar_len)
            return
        self.tension = self._tension()
        # Just after a drop the air and the loudness climb again (the drop itself): that is not the next build.
        rested = now - self.drop_time >= DROP_REST * bar_len
        held = self.section == "build" and self.tension >= TENSION_HOLD
        if rested and (held or self.tension >= TENSION_BUILD) and self.section in ("groove", "peak", "quiet", "breakdown", "build"):
            self.build_bars = self.build_bars + 1 if self.section == "build" else 1
            self._set("build", now, immediate=self.section != "build", glide=bar_len)
            self.event = "Building"
            return
        rising = len(energies) >= 3 and all(b > a for a, b in zip(energies[-3:], energies[-2:])) and slope > 0.015
        bass_thinned = prev_bass > 0.1 and cur["bass"] < 0.6 * prev_bass
        # Bass falls away while the energy keeps climbing: that's a build (a riser), not a breakdown.
        if rested and bass_thinned and slope > 0.01 and self.section in ("groove", "peak", "quiet", "build"):
            self.build_bars = self.build_bars + 1 if self.section == "build" else 1
            self._set("build", now, immediate=self.section != "build", glide=bar_len)
            self.event = "Building"
            return
        if prev_bass > 0.35 and cur["bass"] < 0.45 * prev_bass and slope <= 0.01 and self.section in ("groove", "peak", "build"):
            self._set("breakdown", now, immediate=True, glide=bar_len)
            self.breakdown_bars = 0
            self.event = "Breakdown"
            return
        if self.section == "breakdown":
            self.breakdown_bars += 1
            if cur["bass"] > 0.7 * prev_bass or self.breakdown_bars >= 8:
                tier = self.tier()
                self._set("groove" if tier == "peak" else tier, now, immediate=True, glide=bar_len)
            return
        if rested and (slope > 0.035 or rising) and cur["energy"] < 0.85 and self.section in ("quiet", "groove", "breakdown", "build"):
            self.build_bars = self.build_bars + 1 if self.section == "build" else 1
            self._set("build", now, immediate=self.section != "build", glide=bar_len)
            self.event = "Building"
            return
        tier = self.tier()
        # After a long peak, a short reset look rests the eye so the next peak feels fresh.
        if self.section == "peak" and tier != "peak" and self.peak_bars >= RESET_AFTER_BARS:
            self.reset_bars = 0
            self._set("reset", now, immediate=True, glide=bar_len)
            self.event = "Reset"
            return
        # A build only ends by a drop or after two bars of agreement.
        self._set(tier, now, glide=bar_len)

    def _remember(self, bar: dict) -> None:
        """Four bars into a section (long enough to hear its chord progression), recognise it as a return
        of an earlier one (the same kind of section, the same notes, a similar level), or remember it."""
        self.section_bars += 1
        if self.section_bars > 4 or self.section in ("silence", "build", "reset"):
            return
        self.print_acc = [a + c for a, c in zip(self.print_acc, bar["chroma"])]
        self.print_energy = bar["energy"] if self.section_bars == 1 else self.print_energy + bar["energy"]
        if self.section_bars < 4:
            return
        energy = self.print_energy / 4
        norm = math.sqrt(sum(c * c for c in self.print_acc)) or 1.0
        fp = [c / norm for c in self.print_acc]
        best, score = None, 0.0
        for m in self.memory:
            if m["kind"] != self.section or abs(m["energy"] - energy) > 0.25:
                continue
            s = sum(a * b for a, b in zip(fp, m["print"]))
            if s > score:
                best, score = m["id"], s
        if best is not None and score >= 0.95:
            self.section_id, self.recognised = best, True
            self.event = "Section returns"
        else:
            self.memory = (self.memory + [{"id": self.next_id, "kind": self.section, "print": fp, "energy": energy}])[
                -MEMORY_SECTIONS:]
            self.section_id, self.recognised = self.next_id, False
            self.next_id += 1

    def bar_air_rise(self) -> float:
        """How far the air band (risers, noise sweeps, cymbals) has climbed: the last two bars' air over the quietest
        of the eight before them, in dB. A build's riser climbs 5-35 dB; a groove wobbles 0-3."""
        bars = self.bars
        if len(bars) < 4:
            return 0.0
        recent = sum(b["air"] for b in bars[-2:]) / 2
        return recent - min(b["air"] for b in bars[-10:-2])

    def _tension(self) -> float:
        """How hard the music is winding up, 0-1, from the last bars: a riser climbing in the air band, the kick and bass
        thinning out under it, the loudness climbing. Any one alone is common in a groove (a cymbal swell, a fill); the
        riser with either of the others is a build."""
        bars = self.bars
        if len(bars) < 6:
            return 0.0
        cur = bars[-1]
        air = clamp01((self.bar_air_rise() - 2.0) / 10.0)
        before = sorted(b["ln"] for b in bars[-10:-2])
        kick = before[len(before) // 2]
        thin = clamp01(1 - cur["ln"] / max(0.15, kick)) if kick > 0.3 else 0.0
        climb = clamp01((cur["loud"] - sum(b["loud"] for b in bars[-5:-1]) / 4) / 4.0)
        # The drums piling in: the hats (and other bright ticks) a second, up on the last four bars' fewest.
        drums = clamp01((cur.get("hats", 0.0) - min(b.get("hats", 0.0) for b in bars[-5:-1])) / HATS_CLIMB)
        return clamp01(air * (0.45 + 0.4 * thin + 0.3 * climb + 0.3 * drums) + 0.2 * thin * climb
                       + 0.25 * drums * max(thin, climb))

    def _kick_drop(self, now: float, f: Features) -> bool:
        """The drop, as it lands: the kick and bass slam back (low_now from under KICK_OFF to over DROP_LEVEL within
        DROP_RISE seconds) after a gap, in a loud moment, with a build behind it. The longer the gap, the less build it
        needs: DROP_GAP_SHORT beats under a strong riser, DROP_GAP_BUILD in a build or under some rising air,
        DROP_GAP_QUIET with none. The first kick of a song (after a kickless intro) needs a strong riser: an intro's
        kick coming in is not a drop. One drop per DROP_REST bars at most."""
        ln = f.low_now
        if self.kick_seen is None:
            self.kick_seen = now
        if self.section == "build":
            self.last_build = now
        if ln < KICK_OFF:
            if self.thin_from is None:
                self.thin_from, self.gap_air, self.gap_loud = self.kick_seen, [f.air_db, 0.0], f.loud_db
            self.gap_loud = min(self.gap_loud, f.loud_db) if self.gap_loud is not None else f.loud_db
            self.thin_last = now
            g = self.gap_air
            g[0] = min(g[0], f.air_db)
            g[1] = max(g[1], f.air_db - g[0])
            return False
        if self.kick_song != self.song_no:
            self.kick_song, self.kick_beats = self.song_no, 0.0
            if self.thin_from is None:
                self.kick_seen = now
        first = self.kick_beats < 8
        if ln >= KICK_ON:
            if self.thin_from is None:
                self.kick_beats += (now - self.kick_seen) / self.beat_period()
            self.kick_seen = now
        if self.thin_from is None or now - self.thin_last <= DROP_RISE and ln < DROP_LEVEL:
            return False
        gap = (self.thin_last - self.thin_from) / self.beat_period()
        rise = self.bar_air_rise()
        gap_air = self.gap_air[1] if self.gap_air is not None else 0.0
        climb = max(rise, gap_air)
        fast = now - self.thin_last <= DROP_RISE and ln >= DROP_LEVEL
        gap_loud = self.gap_loud if self.gap_loud is not None else f.loud_db
        self.thin_from, self.gap_air, self.gap_loud = None, None, None
        if not fast or f.loud_db < DROP_LOUD or self.song_bars < 2:
            return False
        if now - self.drop_time < DROP_REST * 4 * self.beat_period():
            return False
        # The slam: out of a build (or just after one), the kick and the whole room come back hard together. However
        # the air read, that is the drop.
        built = self.section == "build" or now - self.last_build <= 4 * self.beat_period()
        if built and gap >= DROP_GAP_SHORT and f.loud_db - gap_loud >= SLAM_LOUD:
            return True
        if first:
            return climb >= AIR_STRONG
        if min(rise, gap_air) >= AIR_STRONG:          # a riser through the gap and over the bars before it
            need = DROP_GAP_SHORT
        elif self.section == "build" or climb >= AIR_RISE:
            need = DROP_GAP_BUILD
        else:                                          # a breakdown with no riser is not a build
            need = DROP_GAP_QUIET
        return gap >= need

    def _drop(self, now: float, kick: bool = True) -> None:
        # The drop starts a phrase on its own beat 1. When the kick's return was heard, that beat is beat 1 from now
        # on (the listener's own beat-1 finder is right in about 60% of songs; a drop is the surest sign there is).
        pos = self.beat_position(now)
        if kick and self.f.beat_anchor is not None and self.f.beat_confidence >= 0.25:
            k = round(pos)
            self.slot_fix = (k, (k - self.f.downbeat_slot) % 4)
            self.bar_no = math.floor((pos - self.slot()) / 4)
        self.drops += 1
        self.drop_time = now
        self.drop_env = 1.0
        self._set("peak", now, immediate=True, glide=0.3)
        self.event = "Drop"

    def _set(self, name: str, now: float, immediate: bool = False, glide: float | None = None) -> None:
        if name == self.section:
            self.pending, self.pending_bars = None, 0
            return
        if not immediate:
            if self.pending == name:
                self.pending_bars += 1
            else:
                self.pending, self.pending_bars = name, 1
            if self.pending_bars < 2:
                return
            # A change in level lands on the phrase's 4-bar line (songs change on 4/8/16-bar lines), waiting for it
            # at most LINE_WAIT bars. The line is the director's phrase count (on_line), the only count there is.
            on_line = self.on_line is None or self.on_line(now)
            if self.bar_no is not None and self.section != "silence" and not on_line and self.pending_bars < 2 + LINE_WAIT:
                return
        self.prev_section, self.section = self.section, name
        self.pending, self.pending_bars = None, 0
        self.section_bars, self.print_acc = 0, [0.0] * 12
        self.section_id, self.recognised = None, False
        self.sections_in_song += 1
        self.changed_at = now
        self.change_dur = glide if glide is not None else self.beat_period() * 4

    def blend(self, now: float, value_of) -> float:
        """A value that glides from the previous section's to the current section's over the change."""
        k = 1.0 if self.change_dur <= 0 else min(1.0, (now - self.changed_at) / self.change_dur)
        k = k * k * (3 - 2 * k)
        return value_of(self.prev_section) + (value_of(self.section) - value_of(self.prev_section)) * k

    def describe(self) -> str:
        return SECTION_NAMES.get(self.section, self.section)
