"""The director: who leads the room this phrase, and what each light does with it in each bar (music plan, section 7).

A map of its parts. In this module, all fed once a frame from the Listener's Features and the SongReader:

  BarSummary     what each bar held: how many kicks, snares, hats and stabs were heard, its band levels (low end,
                 highs, air, loudness), how tense it was, and whether a wobble ran through it.
  PhraseCounter  where the phrase lines are (every 8 bars; 16 and 32 for the bigger ones). It corrects itself: a
                 strong change in the music (the kick dropping out or coming back, hats coming in, the sub cut, a
                 drop) is where a phrase starts, so each one votes for its bar as a line. The first strong change of
                 a song sets the count; a drop is the surest and outvotes the rest; a wrong bar 1 is put right as soon
                 as a stronger change disagrees, well within a phrase.
  Director       one lead and at most one support per phrase, changed only on a phrase line or a section change:
                   groove     the kick leads, or the backbeat (snares) when the kick is a plain four-to-the-floor;
                              in a long groove the lead moves on every 16 bars (32 in a calm vibe), never back to the
                              one just used, picked at random from what is playing (never predictable)
                   hats in    hats arriving take the lead for that phrase
                   wobble     a wobble track: the wobble carves the bar (it leads), the kick supports in a big vibe
                   build      the build fill leads, a snare roll supports; sparse: nothing else plays, and the last
                              half bar before the drop is a breath (near dark, a faint ember)
                   drop       the impact, then the kick leads with the sub (the wobble carve, or wide kicks) in
                              support; the lift eases off over 8 bars. The next drop keeps the lead and changes the
                              shape (kicks in from both ends instead of out from the middle, snares split).
                   breakdown  a slow breathing glow along the bar, no hits at all
                 The vibe sets the budget: a calm vibe (Chill) gets one soft lead and no support; a big one (Hype)
                 gets a lead and a support, played bigger. A pick of Peter's (pick_lead) wins at once and holds to
                 the next phrase line; then the director carries on.

Played through the parts it owns, each in its own module:
  Moves          the room's moves (moves.py): picked by the director, played by the renderer
  Cues           builds, blackouts, the breath, accents and bursts (cues.py)
  Club           the club moves: the drop kit, strobes, the blinder, the build ramp (club.py)
The plan it hands the engine, here: BarPlan (one per bar) of LightPlan and Entry (each light's or zone's role: lead,
support, bed, rest, dark or keeper), and colour_slot (each light's colour slot, key, fill, accent or shadow, from the
moment map MOMENT_JOBS). How even the room's colour is comes from the engine's colour plan (colourplan.py).

Room roles: the bar plays the lead; the lights quick enough to show a hit in time (the sconces and the island)
tick the support round them; the dome's bulbs change on sections and the drop only (engine)."""
from __future__ import annotations

import logging
import math
import random
from dataclasses import dataclass, field, replace

from .blocks import AIMS, COUNTS, LAYOUTS, LEAD_WOBBLES, ORDERS, STEP_RATE, SUPPORT_WOBBLES, Look, moving
from .club import Club
from .cues import Cues
from .moves import Move, Moves, Scene
from .safety import FlashLimit

# Look calls on trial (director plan, 26 Nov): each an option Peter judges in the demo reel's B pane before it is a
# shipped look. All off unless the virtual room turns one on (Desk.set_trials), so the shipped looks are unchanged.
#   drop_hold    the drop's lift held at full for its first DROP_HOLD_BEATS before easing back (cues.drop_lift)
#   build_under  a build climbs to BUILD_UNDER, not BUILD_TOP, so the drop has headroom (engine._build_top)
#   busier_peak  halfway through a peak's 8 bars, a pixel pattern that barely moves is swapped for a busier one
#                (moves._bar)
TRIALS = ("drop_hold", "build_under", "busier_peak")

log = logging.getLogger("lightdesk.director")

KINDS = ("kick", "snare", "hat", "stab")
PHRASE = 8                  # bars in a phrase
LEADS = ("kick", "snare", "hat", "stab", "wobble")   # what can lead in a groove
# Strong changes and how surely each one marks a phrase start (votes for its bar as a line)
WEIGHT = {"drop": 4.0, "kick out": 2.0, "kick in": 2.0, "hats in": 1.0, "sub cut": 1.5}
VOTE_KEEP = 0.85            # each phrase line, older votes fade to this share (the song may shift)
EASE_BARS = 8               # the lift after a drop eases off over this many bars
BLOCK_CHANCE = 0.45         # the odds a look is blocks when it may be (and none of the last BLOCK_GAP looks were)
BLOCK_GAP = 3               # looks after a blocks look before another: at most one in four
COLOUR_FALLBACK = 16        # bars: no colour move in this long (a groove or a peak), the colours move anyway
UNDER = 0.12                # the rest of the kit, under the lead: small travelling sparks (Chill's level, Music only)
FILL_CHANCE = 0.4           # before a phrase line the director doesn't change on, the odds of a fill anyway
ON_LINE = 1.0               # a drop commits when it lands within this many beats of a bar line; off it, a soft bump
GAP_LOW, GAP_DB = 0.25, 9.0  # the producer's gap before a drop: kick and bass gone, the room this far under the build


@dataclass
class Bar:
    """One bar's worth of what was heard."""
    no: int
    hits: dict = field(default_factory=lambda: {k: 0 for k in KINDS})
    low: float = 0.0        # sub and bass (0-1, mean over the bar)
    highs: float = 0.0
    air: float = 0.0        # the air band (dB, mean)
    loud: float = 0.0       # loudness (dB, mean)
    tension: float = 0.0
    wobble: float = 0.0     # share of the bar a wobble was running
    section: str = "groove"
    frames: int = 0

    def add(self, f, tension: float, section: str) -> None:
        n = self.frames
        k = 1.0 / (n + 1)
        self.low += (getattr(f, "bass", 0.0) - self.low) * k
        self.highs += (getattr(f, "highs", 0.0) - self.highs) * k
        self.air += (getattr(f, "air_db", 0.0) - self.air) * k
        self.loud += (getattr(f, "loud_db", 0.0) - self.loud) * k
        self.wobble += ((1.0 if getattr(f, "wobble_on", 0.0) > 0.5 else 0.0) - self.wobble) * k
        self.tension, self.section, self.frames = tension, section, n + 1


class BarSummary:
    """Counts each kind of hit as the Listener fires it and closes a Bar on every bar line the SongReader counts."""

    def __init__(self, keep: int = 64):
        self.keep = keep
        self.bars: list[Bar] = []
        self.now: Bar | None = None
        self.seen = {k: 0.0 for k in KINDS}

    def feed(self, f, bar_no: int | None, tension: float, section: str) -> Bar | None:
        """One frame. Returns the bar that just ended, if this frame started a new one."""
        done = None
        if bar_no is not None and (self.now is None or bar_no != self.now.no):
            if self.now is not None and self.now.frames:
                done = self.now
                self.bars = (self.bars + [done])[-self.keep:]
            self.now = Bar(bar_no)
        for k in KINDS:
            t = getattr(f, f"{k}_t", 0.0) or 0.0
            if t > self.seen[k]:
                if self.seen[k] > 0 and self.now is not None:
                    self.now.hits[k] += 1
                self.seen[k] = t
        if self.now is not None:
            self.now.add(f, tension, section)
        return done

    def reset(self) -> None:
        self.bars, self.now = [], None

    def recent(self, n: int) -> list[Bar]:
        return self.bars[-n:]


def strong_changes(bars: list[Bar]) -> list[str]:
    """What changed strongly at the last bar against the two before it (a phrase line, most likely)."""
    if len(bars) < 3:
        return []
    b, prev = bars[-1], bars[-3:-1]
    kicks = sum(p.hits["kick"] for p in prev) / 2
    hats = sum(p.hits["hat"] for p in prev) / 2
    low = sum(p.low for p in prev) / 2
    out = []
    if kicks >= 2 and b.hits["kick"] == 0:
        out.append("kick out")
    if kicks < 0.5 and b.hits["kick"] >= 3:
        out.append("kick in")
    if hats < 1 and b.hits["hat"] >= 4:
        out.append("hats in")
    if low > 0.25 and b.low < 0.45 * low:
        out.append("sub cut")
    return out


class PhraseCounter:
    """Where the phrase lines are. Each strong change votes for its bar (mod 8) as a line; the count follows the
    strongest vote, the first change of a song sets it, and a drop outvotes the rest."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.votes = [0.0] * PHRASE
        self.anchor: int | None = None       # a bar that starts a phrase
        self.guessed = False                 # the anchor is only the fallback count (no change heard yet)
        self.why = ""
        self.moved = 0                       # times the count was put right this song

    def guess(self, bar: int) -> None:
        """Before any strong change: count phrases from the reader's bar 1 (bar 0, 8, 16 ...), so the lines run from
        the start. The first strong change replaces it."""
        if self.anchor is None:
            self.anchor, self.guessed, self.why = bar - bar % PHRASE, True, "counted from the first bar"

    def hear(self, bar: int, changes: list[str], drop: bool = False) -> bool:
        """The changes heard as `bar` began. True if the count moved (or was first set)."""
        if drop:
            changes = ["drop"] + list(changes)
        if not changes:
            return False
        w = max(WEIGHT[c] for c in changes)
        slot = bar % PHRASE
        if self.anchor is None or self.guessed:
            moved = self.anchor is None or (bar - self.anchor) % PHRASE != 0
            self.anchor, self.guessed, self.why = bar, False, " + ".join(changes)
            self.votes[slot] += w
            return moved
        self.votes[slot] += w
        if drop:                             # the surest anchor: the drop is bar 1
            self.votes[slot] = max(self.votes[slot], max(self.votes) + 1.0)
        best = max(range(PHRASE), key=lambda s: (self.votes[s], s == self.anchor % PHRASE))
        if best != self.anchor % PHRASE:
            self.anchor, self.why = bar if best == slot else bar - ((bar - best) % PHRASE), " + ".join(changes)
            self.moved += 1
            return True
        return False

    def fade(self) -> None:
        self.votes = [v * VOTE_KEEP for v in self.votes]

    def pos(self, bar: int | None) -> int | None:
        """Bars into the phrase (0 = a phrase line), or None until the count is set."""
        if bar is None or self.anchor is None:
            return None
        return (bar - self.anchor) % PHRASE

    def index(self, bar: int) -> int:
        return (bar - (self.anchor or 0)) // PHRASE

    def size(self, bar: int) -> int:
        """8, 16 or 32: the biggest phrase this line starts (0 if it isn't a line)."""
        if self.pos(bar) != 0:
            return 0
        i = self.index(bar)
        return 32 if i % 4 == 0 else 16 if i % 2 == 0 else 8

    def half_line(self, bar: int) -> bool:
        """Is this bar on a 4-bar line (a phrase line or its middle)? True while the count isn't set."""
        p = self.pos(bar)
        return p is None or p % (PHRASE // 2) == 0


class Director:
    """One lead and at most one support per phrase (see the module notes)."""

    def __init__(self, seed: int | None = None, votes: dict | None = None, flash: FlashLimit | None = None):
        self.flash = flash if flash is not None else FlashLimit()   # the one flash limit: the shows book retriggers in it
        self.rng = random.Random(seed)
        # The arrangement (the bar plan): its own draws, so the lead's picks are the same as they were without it.
        self.arrange_rng = random.Random(None if seed is None else seed + 1)
        self.votes: dict = votes if votes is not None else {}   # Peter's More/Less votes: "bar:ripples" -> +2 .. -1
        self.presence = {p: 0.2 for p in ORCH_PARTS}   # how much each part is playing (slow)
        self.variation: dict = {}            # light -> {part: multiplier}, reshaped at phrase lines
        self.leans = {k: dict(v) for k, v in LEANS.items()}
        self.nudges: dict = {}               # light -> {part: -1..1}, Peter's leanings
        self.pins: dict = {}                 # light -> part, for special cases
        self.fluidity: float | None = None   # how freely the blend reshapes (None: the vibe's motion decides)
        self.slots: dict = {}                # light -> colour slot, from the last colour turn
        self.bar_plan: BarPlan | None = None
        self.stale = True
        self.summary = BarSummary()
        self.counter = PhraseCounter()
        self.lead = "kick"
        self.support: str | None = None
        self.why = "start"
        self.rotated = False                 # the lead came from a long-groove hand-over, not the groove rule
        self.lead_since = 0                  # bar the lead took over
        self.last_lead: str | None = None    # the one before (never straight back to it)
        self.manual: str | None = None       # Peter's pick, held to the next phrase line
        self.song_no = None
        self.tracks = 0                      # tracks started (each track's looks are seeded from its number)
        self.song = None                     # the SongReader last seen (to choose again when he hands back)
        self.section = None
        self.drops = 0                       # the reader's drop count last seen
        self.track_drops = 0                 # drops confirmed this track
        self.pending: tuple[int, float, float, float] | None = None   # (bar, time, kicks, low before) of a drop heard
        self.drop_bar: int | None = None
        self.second = False                  # a drop after the first this track: same lead, another shape
        self.fill_bar: int | None = None     # the bar a fill plays in (the one before a phrase line)
        self.bar_no: int | None = None       # the director's own bar count (steady through the reader's re-counts)
        self.reader_bar: int | None = None
        self.bar_t = 0.0
        self.lines: list[tuple[float, int, int, str]] = []   # (time, bar, size, why) for the log and checks
        self.budget = 1.0                    # the vibe's: 0 = Chill (one soft lead) ... 1 = Hype (lead + support)
        self.changed = 0.0
        self.look = Look()                   # how the bar draws this phrase (blocks.py)
        self.looks: list[tuple[Look, bool]] = []   # this track's looks so far, each with whether it moved
        self.look_rng = random.Random(101 if seed is None else seed)   # never unseeded (re-seeded per track)
        self.trials: set[str] = set()        # the look calls on trial (TRIALS): none unless the virtual room asks
        self.moves = Moves(seed, self.weighted)    # the room's moves (moves.py): picked here, played by the renderer
        self.moves.trials = self.trials      # (the same set: one switch)
        self.colour_bar: int | None = None   # the bar the colours last moved (COLOUR_FALLBACK counts from it)
        self.arranged: dict = {}             # section id -> the arrangement (variation) it had, for when it returns
        # The drop on beat one (step 1c): the show commits the moment the drop lands, the count waits for _confirm
        self.now, self.beat = 0.0, 0.5
        self.slot_was: int | None = None     # beat 1 on the reader's grid last frame (the drop itself moves it)
        self.armed: float | None = None      # the downbeat a build's drop is due on (a time), while the build plays
        self.arm_long = False                # the build ran past its phrase line: due on each bar line from there
        self.build_loud = -120.0             # the build's loudest so far (dB), to hear the producer's gap against
        self.commit: tuple[int, int | None, bool] | None = None   # (bar, drop_bar and second before) shown, unconfirmed
        self.commit_t: float | None = None   # when the show last committed to a drop: the white hit
        self.fade: tuple[float, float] | None = None   # (time, lift then): a fake drop's lift easing off over a beat
        self.bump_t: float | None = None     # a kick back off the grid: a soft bump only
        self.cues = Cues(self)               # the room's cues: builds, blackouts, the breath, accents, bursts (cues.py)
        self.club = Club()                   # the club moves: drop kit, strobes, blinder, the build ramp (club.py)

    # --- feeding ---------------------------------------------------------------------------------------------------

    def on_half_line(self, now: float, song) -> bool:
        """For the song reader, before this frame's update: is the bar it has just started on a 4-bar line of the
        count? The bar is the one this frame's update will count (_next_bar: the same rule, so they can't disagree).
        True when there's nothing to wait for (no count yet, or a new song that starts its count from scratch)."""
        if song.song_no != self.song_no:
            return True
        bar = self._next_bar(now, song)
        return bar is None or self.counter.half_line(bar)

    def _next_bar(self, now: float, song) -> int | None:
        """The director's bar once this frame's reader bar is counted. The director counts its own bars, one per bar
        the reader starts: the reader's number jumps when it lines its count up again on a drop, and a phrase count
        keyed on it would jump with it. A bar counts only once at least ~half a bar has gone by, so a reader that
        flickers between counts while it finds the grid again can't race the phrase lines along."""
        if song.bar_no is None or song.bar_no == self.reader_bar:
            return self.bar_no
        if self.bar_no is None:
            return max(0, song.bar_no)
        beat = song.beat_period() if hasattr(song, "beat_period") else 0.0
        return self.bar_no + 1 if now - self.bar_t >= 2.4 * beat else self.bar_no

    def update(self, now: float, f, song, budget: float) -> bool:
        """One frame. True when the lead or support changed this frame."""
        self.budget, self.song = budget, song
        if song.song_no != self.song_no:      # a new track starts from scratch
            self.song_no = song.song_no
            self.summary.reset()
            self.counter.reset()
            self.drops, self.track_drops, self.pending = song.drops, 0, None
            self.drop_bar, self.second, self.last_lead = None, False, None
            self.lead, self.support, self.why, self.lead_since, self.rotated = "kick", None, "new track", 0, False
            self.manual, self.fill_bar = None, None
            self.lines = [] if self.song_no is None else self.lines[-200:]
            self.bar_no, self.reader_bar = None, None
            self.look, self.looks, self.arranged, self.colour_bar = Look(), [], {}, None
            self.tracks += 1
            self.look_rng = random.Random(self.tracks * 7919 + 101)
            self.commit, self.commit_t, self.fade, self.bump_t = None, None, None, None
            self.armed, self.arm_long, self.build_loud = None, False, -120.0
        beat = song.beat_period() if hasattr(song, "beat_period") else 0.0
        self.now, self.beat = now, beat if beat > 0 else 0.5
        changed = False
        if song.bar_no is not None and song.bar_no != self.reader_bar:
            bar = self._next_bar(now, song)
            if bar != self.bar_no:
                self.bar_no, self.bar_t = bar, now
            self.reader_bar = song.bar_no
        if song.drops != self.drops:
            self.drops = song.drops
            if self.bar_no is not None:      # only a candidate: real once kick and sub hold for a bar (_confirm)
                before = self.summary.recent(2)
                kicks = sum(b.hits["kick"] for b in before) / len(before) if before else 0.0
                low = sum(b.low for b in before) / len(before) if before else 0.0
                self.pending = (self.bar_no, now, kicks, low)
                changed = self._land(now, song)
        if self.pending is not None and song.section in ("breakdown", "quiet", "silence"):
            log.info("Drop at bar %d not confirmed (the music fell away again)", self.pending[0])
            self.pending = None              # a drop that falls straight into a breakdown was a lull, not the drop
            changed = self._fake(now, song) or changed
        self._arm(now, f, song)
        done = self.summary.feed(f, self.bar_no, song.tension, song.section)
        if done is not None:
            changed = self._bar(now, song) or changed
        # A confirmed section change into or out of a build, breakdown, quiet or silence doesn't wait for a line,
        # and doesn't miss out when it lands on the same frame as a bar line.
        quiet = ("build", "breakdown", "quiet", "silence")
        if song.section != self.section and self.section is not None and (song.section in quiet
                                                                           or self.section in quiet):
            if self.changed != now:          # (not picked already this frame)
                changed = self._pick(now, song, "section: " + song.section) or changed
        self.section = song.section
        self.slot_was = song.slot() if self._grid(song) else None
        return changed

    # --- the drop on beat one --------------------------------------------------------------------------------------

    @staticmethod
    def _grid(song) -> bool:
        """The reader has a beat grid it trusts."""
        f = getattr(song, "f", None)
        return (hasattr(song, "slot") and f is not None and getattr(f, "beat_anchor", None) is not None
                and getattr(f, "beat_confidence", 0.0) >= 0.25)

    def _off_line(self, now: float, song) -> float | None:
        """Beats from the nearest bar line, on the grid as it stood before this drop moved beat 1 (the build's predicted
        downbeat counts as one). None: nothing to judge by yet, as on a late start, when the drop sets the grid."""
        if self.slot_was is not None and self._grid(song):
            in_bar = (song.beat_position(now) - self.slot_was) % 4
        elif self.summary.bars:              # no trusted grid: the director's own bar clock
            in_bar = ((now - self.bar_t) / self.beat) % 4
        else:
            return None
        off = min(in_bar, 4 - in_bar)
        if self.armed is not None:
            off = min(off, abs(now - self.armed) / self.beat)
        return off

    def _land(self, now: float, song) -> bool:
        """The drop the reader just heard. On (or within a beat of) a bar line the show commits at once: the white hit,
        the burst, the room's accent and the drop's lead, with no wait for a bar of confirmation. Off the grid: a soft
        bump only."""
        if song.section in ("breakdown", "quiet", "silence"):
            return False
        off = self._off_line(now, song)
        if off is not None and off > ON_LINE:
            self.bump_t = now
            log.info("Kick back off the grid (%.1f beats from a bar line): a soft bump, no drop", off)
            return False
        bar = self.pending[0]
        if self.commit is None:              # (a second landing before the first was confirmed keeps the first's undo)
            self.commit = (bar, self.drop_bar, self.second)
        self.commit_t, self.fade, self.armed, self.arm_long = now, None, None, False
        self.drop_bar, self.second = bar, self.track_drops >= 1
        self.cues.accent(now)                # the room's accent lands with the white hit
        log.info("Drop on beat one at bar %d%s", bar, "" if off is not None else " (late start: the drop sets the grid)")
        return self._pick(now, song, "drop")

    def _fake(self, now: float, song) -> bool:
        """A drop the show committed to that didn't hold: the lift eases off over about a beat into a groove look
        (the bar's new look glides in over a beat), never a snap back. The count never moved."""
        if self.commit is None:
            return False
        level = self.lift(self.bar_no)
        _, self.drop_bar, self.second = self.commit
        self.commit, self.fade = None, (now, level)
        log.info("Fake drop: easing back to the groove")
        return self._pick(now, song, "fake drop: back to the groove")

    def _arm(self, now: float, f, song) -> None:
        """A build arms a drop for the downbeat it predicts: the phrase line, or each bar line once it runs long."""
        if song.section != "build" or self.bar_no is None:
            self.armed, self.arm_long, self.build_loud = None, False, -120.0
            return
        self.build_loud = max(self.build_loud, getattr(f, "loud_db", -120.0))
        if self.armed is not None and not self.arm_long and now > self.armed + self.beat:
            self.arm_long = True             # the build ran past its line: the drop is due on each bar line now
        if self.armed is None or self.arm_long:
            pos = self.counter.pos(self.bar_no)
            bars = 1 if pos is None or self.arm_long else PHRASE - pos
            self.armed = self.bar_t + bars * 4 * self.beat

    def breath_due(self, now: float, f) -> bool:
        """The producer's gap before an armed drop: in the last beat before the downbeat it's due on, the kick and bass
        gone and the room well under the build's loudest (the breath then sinks the room to an ember)."""
        if self.armed is None:
            return False
        return (0 < self.armed - now <= self.beat and getattr(f, "low_now", 1.0) < GAP_LOW
                and getattr(f, "loud_db", 0.0) <= self.build_loud - GAP_DB)

    def set_trials(self, names) -> None:
        """The look calls on trial (TRIALS): exactly these on, the rest off."""
        self.trials.clear()
        self.trials.update(n for n in names if n in TRIALS)

    def drop_since(self, now: float, beats: float = 4) -> float | None:
        """Seconds since the show committed to a drop (the white hit), for its first `beats` beats; else None."""
        if self.commit_t is None or not 0 <= now - self.commit_t < beats * self.beat:
            return None
        return now - self.commit_t

    def drop_gain(self, now: float) -> float:
        """The drop's hit at full (1), or easing off over a beat when it turned out fake."""
        if self.fade is None or self.commit_t is None or self.fade[0] < self.commit_t:
            return 1.0
        return max(0.0, min(1.0, 1.0 - (now - self.fade[0]) / self.beat))

    @staticmethod
    def dome_join(section: str, pulse: float, big: bool) -> float:
        """How far the dome joins the hits (the renderer's join target, 0-1): only at a peak, with the vibe's pulse; half
        in (beats 1 and 3) at an ordinary lively peak, all the way (every beat) at a drop or a big peak; a breakdown
        lets it go."""
        if section != "peak":
            return 0.0
        return (1.0 if big else 0.7) * _clamp01((pulse - 0.5) / 0.4)

    def bump_since(self, now: float) -> float | None:
        """Seconds since a kick came back off the grid (a soft bump, for its first beat); else None."""
        if self.bump_t is None or not 0 <= now - self.bump_t < self.beat:
            return None
        return now - self.bump_t

    def _confirm(self) -> bool:
        """A drop the reader heard is real once the bar it starts holds the kick and the sub (and there was less of
        either before it): a lull in the bass that the reader takes for a drop doesn't move the count."""
        if self.pending is None:
            return False
        bar, _, kicks, low = self.pending
        after = [b for b in self.summary.bars if b.no >= bar]
        if not after:
            return False
        held = [b for b in after if b.hits["kick"] >= 3 and b.low >= 0.3]
        if held and (kicks < 2 or low < 0.7 * held[0].low):
            return True
        if len(after) >= 2:                  # two bars and nothing held: not a drop
            log.info("Drop at bar %d not confirmed (no kick and sub held after it)", bar)
            self.pending = None
        return False

    def _bar(self, now: float, song) -> bool:
        bar = self.bar_no
        if bar is None:
            return False
        bars = self.summary.bars
        # the changes are judged on the bar just finished: the line is the bar where it began
        changes = strong_changes(bars)
        line_at = bars[-1].no if bars else bar
        drop = self._confirm()
        faked = False
        if drop:
            at, when = self.pending[0], self.pending[1]
            self.pending = None
            self.track_drops += 1
            self.drop_bar, self.second = at, self.track_drops >= 2
            if self.commit is not None:      # the show committed on beat one already: only the count moves now
                self.commit, drop = None, False
            else:                            # off the grid, but it held all the same: shown now, a bar late
                self.commit_t = now
                self.cues.accent(now)
            if self.counter.hear(at, [], drop=True):
                log.info("Phrase count put right at bar %d (drop)", at)
            self.lines.append((when, at, self.counter.size(at) or 8, "drop"))
        elif self.commit is not None and any(b.no >= self.commit[0] for b in bars):
            faked = self._fake(now, song)    # the drop's bar closed without kick and sub held: a fake
        if changes:
            if self.counter.hear(line_at, changes):
                log.info("Phrase count %s at bar %d (%s)", "set" if self.counter.moved == 0 else "put right",
                         line_at, self.counter.why)
        self.counter.guess(bar)              # no change heard yet: count from the reader's bar 1
        size = self.counter.size(bar)
        # A fill in the bar before a line the director will change on (or now and then before any line)
        nxt = self.counter.pos(bar)
        self.fill_bar = None
        if nxt == PHRASE - 1 and song.section in ("groove", "peak") and self.budget > 0.2:
            if self._will_rotate(bar + 1, song) or self.rng.random() < FILL_CHANCE:
                self.fill_bar = bar
        if size or drop:
            self.counter.fade()
            if size:
                self.lines.append((now, bar, size, ""))
            self.manual = None if size else self.manual
            return self._pick(now, song, "drop" if drop else f"phrase line ({size} bars)") or faked
        return faked

    # --- choosing --------------------------------------------------------------------------------------------------

    def heard(self, n: int = 8) -> dict:
        """Hits per bar of each kind over the last n bars."""
        bars = self.summary.recent(n)
        if not bars:
            return {k: 0.0 for k in KINDS}
        return {k: sum(b.hits[k] for b in bars) / len(bars) for k in KINDS}

    def four_floor(self) -> bool:
        """A plain kick: four a bar, every bar, for the last 8 bars."""
        bars = self.summary.recent(8)
        return len(bars) >= 4 and all(3 <= b.hits["kick"] <= 5 for b in bars)

    def wobbly(self) -> bool:
        bars = self.summary.recent(4)
        return bool(bars) and sum(b.wobble for b in bars) / len(bars) > 0.5

    def _rotate_every(self) -> int:
        return 16 if self.budget >= 0.5 else 32

    def _will_rotate(self, bar: int, song) -> bool:
        return (song.section in ("groove", "peak") and self.counter.pos(bar) == 0
                and bar - self.lead_since >= self._rotate_every())

    def _pick(self, now: float, song, why: str) -> bool:
        bar = self.bar_no or 0
        old = (self.lead, self.support)
        if self.manual is not None:
            lead, support, why = self.manual, None, "his pick"
        else:
            lead, support, why = self._choose(song, bar, why)
        if lead != self.lead:
            self.last_lead, self.lead_since = self.lead, bar
        self.lead, self.why = lead, why
        self.support = support if self.budget >= 0.5 and support != lead else None
        self.changed = now
        self._new_look(song, bar)
        if (self.lead, self.support) != old:
            log.info("Director: %s leads%s, bar %s (%s)", self.lead,
                     f", {self.support} supports" if self.support else "", bar, why)
            return True
        return False

    def _choose(self, song, bar: int, why: str) -> tuple[str, str | None, str]:
        sec = song.section
        h = self.heard()
        if sec in ("breakdown", "quiet", "silence"):
            return "pad", None, f"{sec}: a slow glow, no hits"
        if sec == "build":
            roll = self.heard(2)["snare"] >= 4
            return "fill", ("snare" if roll else None), "build: the fill" + (" and the snare roll" if roll else "")
        since = None if self.drop_bar is None else bar - self.drop_bar
        if since is not None and since < 2 * PHRASE:
            sub = "wobble" if self.wobbly() else "sub"
            return "kick", sub, ("second drop: kick, another shape" if self.second else "drop: kick and sub")
        if self.wobbly():
            return "wobble", "kick", "a wobble track: the wobble carves the bar"
        prev = self.summary.recent(16)[:-8]
        if prev and h["hat"] >= 4 and sum(b.hits["hat"] for b in prev) / len(prev) < 1:
            return "hat", "kick", "hats arriving"
        playing = [k for k in KINDS if h[k] >= (1.5 if k != "hat" else 3)]
        base = "snare" if self.four_floor() and "snare" in playing else "kick"
        settled = not self.rotated and self.lead in ("kick", "snare") and base != self.lead \
            and base in playing                    # the groove rule's pick, made before the kick had settled
        if bar - self.lead_since < self._rotate_every() and self.lead in playing + ["wobble"] \
                and not why.startswith("section") and not settled:
            lead = self.lead
            why = f"groove: {lead} holds"
        elif self.lead in ("pad", "fill") or self.lead not in playing or settled:
            lead = base if base in playing else (playing or ["kick"])[0]
            why = "groove: " + ("the backbeat (the kick is plain four-to-the-floor)" if lead == "snare" and base == "snare"
                                else "the kick" if lead == "kick" else f"the {lead} (no steady kick)")
        else:
            options = [k for k in playing if k not in (self.lead, self.last_lead)] or \
                      [k for k in playing if k != self.lead] or [self.lead]
            lead = self.rng.choice(options)
            why = f"long groove: {self.lead} hands over to {lead}"
        self.rotated = why.startswith("long groove") or (self.rotated and why.endswith("holds"))
        others = [k for k in playing if k != lead]
        support = self.rng.choice(others) if others else None
        return lead, support, why

    # --- Peter's pick ----------------------------------------------------------------------------------------------

    def pick_lead(self, kind: str | None, now: float = 0.0) -> None:
        """His pick wins now and holds to the next phrase line (None hands back at once)."""
        if kind is not None and kind not in LEADS + ("pad",):
            raise ValueError(kind)
        self.manual = kind
        if kind is None:                     # handed back: the director chooses again now
            if self.song is not None:
                if self.why == "his pick" and self.last_lead is not None:
                    self.lead = self.last_lead       # back to what it had before his pick, unless that has stopped
                self._pick(now, self.song, "handed back")
            return
        if kind != self.lead:
            self.last_lead, self.lead_since = self.lead, self.bar_no or 0
        self.lead, self.support, self.why, self.changed = kind, None, "his pick", now
        if self.song is not None:
            self._new_look(self.song, self.bar_no or 0)
        log.info("Director: %s leads (his pick, to the next phrase line)", kind)

    # --- what the bar plays ----------------------------------------------------------------------------------------

    def gains(self) -> dict:
        """How each kind of hit plays on the bar now (0 = not at all): the lead full, the support softer, the rest
        small (UNDER)."""
        g = {k: 0.0 for k in KINDS}
        if self.lead in KINDS:
            g[self.lead] = 1.0
        if self.support in KINDS:
            g[self.support] = 0.6
        # The rest of the kit under the lead, as small travelling sparks: in a groove (not a breakdown or build, not
        # the drop's lift), in Music mode only (outside Music the budget is 0)
        if (self.lead in KINDS or self.lead == "wobble") and self.budget >= 0.2 and self.lift(self.bar_no) <= 0:
            for k in KINDS:
                g[k] = max(g[k], UNDER)
        return g

    def lift(self, bar: int | None) -> float:
        """After a drop: 1 on its bar, easing to 0 over EASE_BARS bars (a fake drop's eases off over a beat)."""
        fade = 0.0
        if self.fade is not None:
            fade = self.fade[1] * max(0.0, 1.0 - (self.now - self.fade[0]) / self.beat)
        if self.drop_bar is None or bar is None:
            return fade
        k = bar - self.drop_bar
        return max(fade, max(0.0, 1.0 - k / EASE_BARS) if k >= 0 else 0.0)

    def way(self) -> int:
        """The shape variant: flips with each drop after the first, and each phrase (so a pair of phrases differ)."""
        i = self.counter.index(self.bar_no or 0) if self.counter.anchor is not None else (self.bar_no or 0) // 8
        return i + (1 if self.second else 0)

    def state(self) -> dict:
        return {"lead": self.lead, "support": self.support, "why": self.why,
                "phrase_pos": self.counter.pos(self.bar_no), "manual": self.manual is not None,
                "look": self.look.describe(), "moving": moving(self.look, self.lead)}

    def _new_look(self, song, bar: int) -> None:
        """A look for the phrase: step 1's shapes most of the time, blocks at most one phrase in four; never two
        in-place looks in a row, and never one in a build."""
        rng, lead = self.look_rng, self.lead
        recent = self.looks[-BLOCK_GAP:]
        may_block = (song.section in ("groove", "peak") and lead in KINDS and self.lift(bar) <= 0
                     and not any(lk.family == "blocks" for lk, _ in recent))
        wobble = rng.choice(LEAD_WOBBLES if lead == "wobble" else SUPPORT_WOBBLES)
        seed = rng.randrange(1 << 16)
        if may_block and rng.random() < BLOCK_CHANCE:
            look = Look("blocks", True, rng.choice(tuple(LAYOUTS)), rng.choice(ORDERS), rng.choice((1, -1)),
                        rng.choice(tuple(STEP_RATE)), wobble, seed, True)
        else:
            # a build always travels: its light runs on toward the drop. Otherwise the kick keeps step 1's
            # out-from-the-middle / in-from-both-ends alternation; hats and stabs toss for it
            toss = rng.random() < 0.5
            travel = song.section == "build" or (bool(self.way() % 2) if lead == "kick" else toss)
            look = Look("shapes", travel, wobble=wobble, seed=seed, picked=True)
        if self.looks and not self.looks[-1][1] and not moving(look, lead):
            look = Look(look.family, True, look.layout, look.order, look.way, look.step,
                        "carve" if lead == "wobble" else look.wobble, look.seed, True)
        last = self.looks[-1][0] if self.looks else Look()  # the wave never runs the same way, or as many, twice
        look = replace(look, aim=rng.choice([a for a in AIMS if a != last.aim]),
                       count=rng.choice([n for n in COUNTS if n != last.count]))
        self.look = look
        self.looks = (self.looks + [(look, moving(look, lead))])[-16:]

    # --- the room's moves (moves.py) ------------------------------------------------------------------------------

    @property
    def move(self) -> Move:
        """How the room moves now: the mode, the room's pattern and chase, the bar's pattern and look, the drift."""
        return self.moves.move

    def step_moves(self, now: float, mn, song, scene: Scene, build_bars: int) -> tuple[bool, bool]:
        """Once a frame, after update(): pick the moves that are due (on bar lines, phrase starts, sections, drops).
        A section that comes back gets its arrangement back too. Returns (a new bar, a drop this frame)."""
        before = self.moves.section_for
        new_bar, drop = self.moves.step(now, mn, song, scene, build_bars)
        sid = song.section_id
        if sid is not None and sid != before:
            if song.recognised and sid in self.arranged:
                self.variation = {lid: dict(v) for lid, v in self.arranged[sid].items()}
                self.stale = True
            else:
                self.arranged[sid] = {lid: dict(v) for lid, v in self.variation.items()}
                kept = {m["id"] for m in song.memory}       # only for the sections still remembered
                self.arranged = {k: v for k, v in self.arranged.items() if k in kept}
        if self.moves.move.look != self.look:
            self.moves.move = replace(self.moves.move, look=self.look)
        return new_bar, drop

    def cue(self, mode: str | None = None, why: str = "", drop: bool = False, hold_bars: int = 16) -> None:
        """The virtual room's demo reel (tools/virtual_room/demo.json): on the next bar line a movement mode, or the
        drop (as if the song had been read as one), held for hold_bars unless a drop comes. hold_bars 0 (the demo
        stopped): any cue still waiting is dropped and the director has the room back now. Not on the phone."""
        self.moves.ask(mode, why, drop, hold_bars)

    def colours_moved(self, bar: int | None) -> None:
        """Key and fill traded places (a returning chorus, or the fallback): COLOUR_FALLBACK counts from here."""
        self.colour_bar = bar

    # --- the arrangement: every light's plan, once a bar ---------------------------------------------------------

    def weighted(self, options: list[str], kind: str) -> list[str]:
        """Peter's votes: patterns voted down are left out; liked ones come round more often."""
        votes = self.votes
        kept = [o for o in options if votes.get(f"{kind}:{o}", 0) >= 0] or options
        out = []
        for o in kept:
            out += [o] * (1 + max(0, min(2, votes.get(f"{kind}:{o}", 0))))
        return out

    def configure(self, nudges: dict | None = None, pins: dict | None = None, leans: dict | None = None,
                  fluidity="") -> None:
        """Peter's arrangement settings (already checked by the engine); the next frame plans again."""
        if nudges is not None:
            self.nudges = nudges
        if pins is not None:
            self.pins = pins
        if leans is not None:
            for kind, lean in leans.items():
                self.leans[kind].update(lean)
        if fluidity != "":
            self.fluidity = fluidity
        self.stale = True

    def hear_parts(self, dt: float, f) -> None:
        """Each frame: how much each part of the music is playing (slow, about 2 s)."""
        has_split = f.perc > 0 or f.harm > 0
        want = {
            "kick_bass": _clamp01(0.5 * f.drive + 0.5 * _clamp01(f.perc * 1.6)) if has_split else f.bass,
            "snare_hats": _clamp01(f.perc * 1.4) * _clamp01(0.4 + f.highs) if has_split else f.highs,
            "held": _clamp01(f.harm * 1.3) if has_split else f.mids,
            "voice": _clamp01(f.lead * 1.6),
            "mix": 0.35,
        }
        for part in ORCH_PARTS:
            self.presence[part] = _approach(self.presence[part], max(0.02, want[part]), dt, 2.0)

    def lean_of(self, light_id: str, room: Room) -> dict:
        """Where a light sits gives it a lean: well away from the heart of the room (the room plan's centre across,
        between the speakers, halfway front to back: the middle the centre-out pattern spreads from) the far lean,
        else its mount's; Peter's nudges on top."""
        mount = room.mounts.get(light_id, "ceiling")
        x, y = room.layout.get(light_id, (room.centre, 0.5))
        far = math.hypot(x - room.centre, y - 0.5) > 0.55
        lean = dict(self.leans["far" if far else mount if mount in self.leans else "ceiling"])
        for part, v in self.nudges.get(light_id, {}).items():
            lean[part] = max(0.0, lean[part] + 0.5 * v)
        return lean

    def due(self, mn, section: str, lights) -> bool:
        """A new plan is due: a new bar on the music's count, a section change, a change of lights or settings."""
        p = self.bar_plan
        return (p is None or self.stale or mn.bar is None or p.bar != mn.bar or p.section != section
                or set(p.light_ids()) != set(lights) or p.move.serial != self.move.serial)

    def plan_bar(self, mn, song, room: Room, pulse: float, motion: float, colour: float = 0.0) -> BarPlan:
        """Write the bar's plan for every light. The blend of parts each light follows comes from what's playing, the
        song's shape and where it sits; at phrase lines it's reshaped as freely as the vibe's motion allows (or Peter's
        fluidity). Roles change only on a phrase line or a fill (the bar before a line); between those they hold.
        The colours move on phrase lines: every phrase in a colourful vibe (colour), every second in a middling one,
        every fourth in a calm one; with none for COLOUR_FALLBACK bars in a groove or a peak, they move anyway. Which
        colour comes in is the colour plan's pick, not the director's."""
        prev, bar, section = self.bar_plan, mn.bar, song.section
        new_bar = prev is None or bar != prev.bar
        line = prev is None or (new_bar and bar is not None and (mn.phrase_pos == 0 or bar == self.fill_bar))
        self.stale = False
        phrase = (new_bar and bar is not None and mn.phrase_pos == 0 and not mn.first_phrase
                  and section in ("quiet", "groove", "peak"))
        every = 1 if colour >= 0.55 else 2 if colour >= 0.35 else 4
        colour_turn = phrase and mn.phrase_index % every == 0
        fallback = False
        if phrase:
            if self.colour_bar is None or self.colour_bar > bar:
                self.colour_bar = bar                       # (counting from here)
            else:
                fallback = bar - self.colour_bar >= COLOUR_FALLBACK and section in ("groove", "peak")
        tilt = SECTION_TILT.get(section, SECTION_TILT["groove"])
        beat_share = _clamp01(pulse * 2)                    # Ambient: everything follows the mix and harmony
        fluid = self.fluidity if self.fluidity is not None else motion
        fixtures = room.fixtures()
        if new_bar and bar is not None and mn.phrase_pos == 0 and fluid > 0.05:
            for lid in room.positions:
                if lid not in self.pins and self.arrange_rng.random() < fluid:
                    self.variation[lid] = {p: math.exp(self.arrange_rng.uniform(-1, 1) * 0.9 * fluid)
                                           for p in ORCH_PARTS}
            for bulbs in fixtures.values():                 # a fixture plays one part, as one instrument
                if bulbs[0] in self.variation:
                    for b in bulbs:
                        self.variation[b] = self.variation[bulbs[0]]
        targets = {}
        for lid in room.positions:
            if lid in self.pins:
                target = {p: (1.0 if p == self.pins[lid] else 0.0) for p in ORCH_PARTS}
            else:
                lean, var = self.lean_of(lid, room), self.variation.get(lid, {})
                x = room.layout.get(lid, (room.centre, 0.5))[0]
                centre = 1 - min(1.0, abs(x - room.centre) * 2)   # the voice gathers between the speakers
                target = {}
                for part in ORCH_PARTS:
                    w = lean[part] * self.presence[part] * tilt[part] * var.get(part, 1.0)
                    if part == "voice":
                        w *= 1 + 0.8 * centre
                    if part in ("kick_bass", "snare_hats"):
                        w *= beat_share
                    target[part] = w
                total = sum(target.values()) or 1.0
                target = {p: v / total for p, v in target.items()}
            targets[lid] = target
        for bulbs in fixtures.values():                     # (its bulbs share one blend, the fixture's)
            members = [targets[b] for b in bulbs if b in targets]
            if members:
                shared = {p: sum(m[p] for m in members) / len(members) for p in ORCH_PARTS}
                targets.update({b: dict(shared) for b in bulbs if b in targets})
        levels = {s: _levels(s) for s in {section, song.prev_section or section}}
        lead_part, support_part = LEAD_PART.get(self.lead), LEAD_PART.get(self.support or "")
        lights = {}
        for lid, target in targets.items():
            main = max(target, key=target.get)
            was = prev.of(lid) if prev is not None else None
            if line or was is None:
                part = ("kick" if main == "kick_bass" else
                        ("hat" if "hat" in (self.lead, self.support) else "snare") if main == "snare_hats" else "none")
                role = ("keeper" if lid in room.keepers else "bed" if part == "none" else
                        "lead" if part == lead_part else "support" if part == support_part else "rest")
            else:
                part, role = was.part, was.role
            level = sum(share * levels[section][p] for p, share in target.items())
            lights[lid] = LightPlan({ZONE: Entry(role=role, move=self.move.mode, part=part, main=main, parts=target,
                                                 band=band_of(level), levels=levels,
                                                 colour_slot=self.slots.get(lid, "key"), pinned=self.pins.get(lid),
                                                 pattern=self.move.pattern(lid))})
        owners = {}
        for owner, zs in room.zones.items():            # a light with zones: one entry per zone, in the flow's order
            if owner in fixtures:                       # (a fixture's zones are its bulbs, each planned as a light)
                bulbs = [b for b in zs.order() if b in lights]
                if bulbs:
                    lights[owner] = LightPlan({b: lights.pop(b).of() for b in bulbs})
                    owners.update({b: owner for b in bulbs})
            elif owner in lights:                       # (a strip's zones play its plan, each along its own stretch)
                e = lights[owner].of()
                lights[owner] = LightPlan({z: e for z in zs.order()})
        self.bar_plan = BarPlan(bar, section, self.lead, self.support, self.why, line, lights, self.move, phrase,
                                colour_turn, fallback, owners)
        return self.bar_plan

    def turn_colours(self, moment: dict, lights: dict) -> dict:
        """A colour turn (a section change, a drop, a new look): every light's colour slot from the moment.
        lights: {light: (group, parity)}. Returns {light: slot}; the bar's plan carries them, marked as a turn."""
        self.slots = {lid: colour_slot(moment, group, parity) for lid, (group, parity) in lights.items()}
        p = self.bar_plan
        if p is not None:
            for lid, lp in p.lights.items():
                for z, e in lp.zones.items():
                    who = z if lid in p.fixtures else lid    # (a fixture's bulbs each have their own slot)
                    if who in self.slots:
                        lp.zones[z] = replace(e, colour_slot=self.slots[who], colour_turn=True)
        return self.slots


# --- the bar plan (rebuild step 3, chunk A) ---------------------------------------------------------------------------
# Once a bar, on the music's count (MusicNow), the director writes one plan for every light: its role, what it moves
# with, which drum part it answers, how high it sits, its colour slot. The renderer only plays what the plan says.
# Each light's plan is shaped per zone (zones.py): a light with zones (the vine's runs, a fixture's bulbs) has one
# entry per zone, in the flow's order; a light without zones is one zone, ZONE.

ROLES = ("lead", "support", "bed", "rest", "dark", "keeper")    # every role a plan can give (the tests hold plans to it)
BANDS = ("low", "mid", "high")
ZONE = "all"
# The music's parts shared out across the room. Each light follows a blend of parts that slides with the music: parts
# that are playing get more of the room, parts that aren't get none. Where a light sits gives it a lean, not a lock
# (eye-level lamps lean to the beat, ceilings to harmony and voice, strips to the detail, far-off lights to the whole
# mix). Every lean can be changed, every light nudged towards any part, or pinned to one for a special case.
ORCH_PARTS = ("kick_bass", "snare_hats", "held", "voice", "mix")
ORCH_NAMES = {"kick_bass": "Kick and bass", "snare_hats": "Snare and hats", "held": "Held notes", "voice": "Voice",
              "mix": "Whole mix"}
ORCH_KIND = {"kick_bass": "bass", "snare_hats": "snare", "held": "wash", "voice": "wash", "mix": "wash"}
# Each kind of light's starting lean, which the roles dials on the phone change (desk.role_settings["leans"]). It stays: the
# step 3 plan's "retire the leans" meant the old _orchestrate path, which went; these are the live defaults.
LEANS = {
    "wall":    {"kick_bass": 0.55, "snare_hats": 0.10, "held": 0.15, "voice": 0.05, "mix": 0.15},
    "table":   {"kick_bass": 0.50, "snare_hats": 0.10, "held": 0.20, "voice": 0.05, "mix": 0.15},
    "ceiling": {"kick_bass": 0.05, "snare_hats": 0.05, "held": 0.45, "voice": 0.30, "mix": 0.15},
    "floor":   {"kick_bass": 0.10, "snare_hats": 0.45, "held": 0.20, "voice": 0.05, "mix": 0.20},
    "far":     {"kick_bass": 0.15, "snare_hats": 0.00, "held": 0.30, "voice": 0.00, "mix": 0.55},
}
# How the song's shape tilts the room: quiet parts and breakdowns gather round the harmony and the whole mix, builds
# lean to the rising detail, peaks spread the beat everywhere.
SECTION_TILT = {
    "silence":   {"kick_bass": 0.2, "snare_hats": 0.2, "held": 1.2, "voice": 1.0, "mix": 1.4},
    "quiet":     {"kick_bass": 0.4, "snare_hats": 0.4, "held": 1.2, "voice": 1.2, "mix": 1.2},
    "breakdown": {"kick_bass": 0.3, "snare_hats": 0.3, "held": 1.3, "voice": 1.1, "mix": 1.3},
    "reset":     {"kick_bass": 0.6, "snare_hats": 0.6, "held": 1.2, "voice": 1.0, "mix": 1.2},
    "groove":    {"kick_bass": 1.0, "snare_hats": 1.0, "held": 1.0, "voice": 1.0, "mix": 1.0},
    "build":     {"kick_bass": 0.8, "snare_hats": 1.4, "held": 0.9, "voice": 0.9, "mix": 1.0},
    "peak":      {"kick_bass": 1.4, "snare_hats": 1.2, "held": 0.8, "voice": 0.9, "mix": 0.9},
}
# How much each kind of light is "in" for each part of the song (0 out .. 1 full): a light's level is its blend of these.
LEVELS = {
    "silence":   {"bass": 0.35, "snare": 0.25, "wash": 0.55},
    "quiet":     {"bass": 0.55, "snare": 0.30, "wash": 0.70},
    "groove":    {"bass": 0.90, "snare": 0.75, "wash": 0.75},
    "build":     {"bass": 0.80, "snare": 0.70, "wash": 0.70},
    "peak":      {"bass": 1.00, "snare": 1.00, "wash": 1.00},
    "breakdown": {"bass": 0.25, "snare": 0.10, "wash": 0.55},
    "reset":     {"bass": 0.55, "snare": 0.30, "wash": 0.80},
}
# Distribution first (60/30/10, C1d): in his room the key takes 3-5 of the 8 lights, fill or shadow the rest, the
# accent the drop's bar and, sparingly, a big peak's dome: the peak a drop launched (counted by fixture: walls 2 + bar
# key, the island pair fill, the dome accent: 60/20/20); any other peak keeps the dome in shadow (Peter, 11 Nov).
# The lamps are with the walls (key at eye level), so they take the accent on the drop's bar only.
MOMENT_JOBS = {
    #            walls     ring       back      bar
    "silence":   ("key",   "shadow",  "fill",   "fill"),
    "quiet":     ("key",   "shadow",  "fill",   "fill"),
    "groove":    ("key",   "shadow",  "fill",   "key"),
    "build":     ("key",   "key",     "key",    "key"),       # converging; the last 4 bars the ring sinks to shadow
    "peak":      ("key",   "accent",  "fill",   "key"),       # the lift: his accent arrives on the dome
    "breakdown": ("shadow", "fill",   "shadow", "fill"),      # (mostly black anyway: the accents and keeper wear these)
    "reset":     ("fill",  "fill",    "fill",   "fill"),
}
GROUPS = ("walls", "ring", "back", "bar")
# The drum part a lead or support plays on the room's lights (a pad leads nothing a light can hit with).
LEAD_PART = {"kick": "kick", "wobble": "kick", "sub": "kick", "snare": "snare", "fill": "snare", "stab": "snare",
             "hat": "hat"}


def _clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _approach(x: float, target: float, dt: float, tau: float) -> float:
    return target if tau <= 0 else x + (1 - math.exp(-dt / tau)) * (target - x)


def band_of(level: float) -> str:
    """A light's level band (its share of the section's level): low, mid or high."""
    return "low" if level < 0.4 else "mid" if level < 0.8 else "high"


def colour_slot(m: dict, group: str, parity: int) -> str:
    """A light's colour slot now (key, fill, accent, shadow): the moment map (MOMENT_JOBS) by the part of the song and
    the light's place, the drop's bar all accent; one slot only when the colour dial or the song's arc allow one colour.
    m: the moment, as the engine reads it (section, drop_bar, build_left, big_peak, swap, quiet_key, ambient, shown)."""
    section = m["section"]
    if m["drop_bar"]:
        return "accent"
    job = MOMENT_JOBS.get(section, MOMENT_JOBS["groove"])[GROUPS.index(group)]
    if section == "build" and group == "ring" and m["build_left"] <= 4:
        job = "shadow"                                     # the last 4 bars of a build: the ceiling sinks
    if job == "accent" and not m["big_peak"]:
        job = "fill"                                       # his accent sparingly: only a peak a drop launched
    if m["swap"] and section in ("groove", "peak") and group in ("walls", "back") and job in ("key", "fill"):
        job = "fill" if job == "key" else "key"            # a returning chorus: key and fill trade places
    if section in ("quiet", "silence") and job == "key":
        # Colour follows energy, in a vibe with contrast: the quiet room is in the darker slots (design 5), so the
        # walls take the darker of key and fill; the lift brings the brighter ones back.
        job = m["quiet_key"]
    if m["ambient"] and section not in ("build", "breakdown"):
        job = ("key", "fill")[(parity + int(m["swap"])) % 2]
    if m["shown"] < 2 and section not in ("breakdown", "build"):
        job = "key"                                        # one colour in the room (an intro, the colour dial)
    return job


@dataclass(frozen=True)
class Entry:
    """One light's (or one zone's) plan for a bar."""
    role: str                     # lead, support, bed, rest, dark or keeper
    move: str                     # the movement mode it moves with (the bar's move)
    part: str                     # the drum part it answers: kick, snare, hat or none
    main: str                     # the music part it mostly follows (ORCH_PARTS)
    parts: dict                   # {music part: share} it follows, summing to 1 (the renderer glides to these)
    band: str                     # level band: low, mid or high
    levels: dict                  # {section: {music part: level}} for this section and the one gliding out
    colour_slot: str              # key, fill, accent or shadow
    colour_turn: bool = False     # a colour turn lands this bar
    accents: tuple = ()           # (chunk C)
    flash_share: float = 0.0      # its share of the bar's flash booking (chunk C)
    pinned: str | None = None     # Peter's pin (a music part), if any
    pattern: str | None = None    # a pixel light's own pattern (the director's pick, moves.py)

    def level(self, section: str, shares: dict | None = None) -> float:
        """The light's level for a section: its blend of the section's levels (shares: its parts now, gliding)."""
        lv = self.levels.get(section) or _levels(section)
        return sum(share * lv[p] for p, share in (shares or self.parts).items())

    def to_dict(self) -> dict:
        return {"role": self.role, "move": self.move, "part": self.part, "main": self.main,
                "shares": {p: round(v, 2) for p, v in self.parts.items()}, "band": self.band,
                "colour_slot": self.colour_slot, "colour_turn": self.colour_turn, "accents": list(self.accents),
                "flash_share": round(self.flash_share, 2), "pattern": self.pattern}


def _levels(section: str) -> dict:
    lv = LEVELS.get(section, LEVELS["groove"])
    return {p: lv[ORCH_KIND[p]] for p in ORCH_PARTS}


@dataclass(frozen=True)
class LightPlan:
    zones: dict                   # {zone: Entry}; a light without zones has one, ZONE

    def of(self, zone: str = ZONE) -> Entry:
        """A zone's entry; the light's own (ZONE, or its first zone's) for a zone it doesn't have."""
        return self.zones.get(zone) or self.zones.get(ZONE) or next(iter(self.zones.values()))


@dataclass(frozen=True)
class BarPlan:
    bar: int | None
    section: str
    lead: str
    support: str | None
    why: str
    line: bool                    # a phrase line or a fill: roles may change on this bar
    lights: dict                  # {light: LightPlan}
    move: Move = Move()           # how the room moves (moves.py)
    phrase: bool = False          # a new phrase in a quiet part, a groove or a peak (not the song's first)
    colour_turn: bool = False     # the colours move with this phrase (the timing; the colour plan picks which)
    colour_fallback: bool = False  # key and fill haven't traded for COLOUR_FALLBACK bars: if no turn moves them, they do
    owners: dict = field(default_factory=dict)   # {bulb: fixture}: a fixture's bulbs are its zones
    fixtures: frozenset = field(init=False, repr=False, compare=False)   # the fixtures (from owners, once)

    def __post_init__(self):
        object.__setattr__(self, "fixtures", frozenset(self.owners.values()))

    def of(self, light_id: str, zone: str = ZONE) -> Entry | None:
        """A light's entry (a fixture's bulb: its zone of the fixture; a zone of a light with zones: that zone's)."""
        if light_id in self.owners:
            return self.lights[self.owners[light_id]].of(light_id)
        lp = self.lights.get(light_id)
        return lp.of(zone) if lp else None

    def entries(self):
        """(light, entry) for every light the desk drives: a fixture's bulbs one by one, any other light once."""
        fixtures = self.fixtures
        for lid, lp in self.lights.items():
            if lid in fixtures:
                yield from lp.zones.items()
            else:
                yield lid, lp.of()

    def light_ids(self) -> list[str]:
        return [lid for lid, _ in self.entries()]

    def to_dict(self) -> dict:
        """For the desk's status: per light its two main parts (named, as the phone shows them), its pin and its
        plan per zone; the bar's own facts under "_bar"."""
        out: dict = {"_bar": {"bar": self.bar, "section": self.section, "lead": self.lead, "support": self.support,
                              "why": self.why, "line": self.line, "move": self.move.describe(),
                              "colour_turn": self.colour_turn or self.colour_fallback}}
        for lid, e in self.entries():
            top = sorted(e.parts.items(), key=lambda kv: -kv[1])[:2]
            zones = {lid: e} if lid in self.owners else self.lights[lid].zones
            out[lid] = {"parts": [[ORCH_NAMES[p], round(v, 2)] for p, v in top if v > 0.08],
                        "pinned": ORCH_NAMES.get(e.pinned or "", None),
                        "zones": {z: en.to_dict() for z, en in zones.items()}}
            if lid in self.owners:
                out[lid]["fixture"] = self.owners[lid]
        return out


@dataclass
class Room:
    """What the director needs to know about the room (from the engine, which holds the room plan)."""
    positions: dict               # light -> order
    layout: dict                  # light -> (x, y), 0-1
    centre: float                 # the room's centre across (between the speakers)
    mounts: dict                  # light -> mount
    zones: dict                   # light or fixture -> its Zones (zones.py); a fixture's zones are its bulbs
    keepers: frozenset = frozenset()   # lights that hold the room's glow (role keeper)

    def fixtures(self) -> dict:
        """{fixture: its bulbs}: lights made of other lights (a fixture isn't a light of its own)."""
        return {o: list(zs.names) for o, zs in self.zones.items() if o not in self.positions}
