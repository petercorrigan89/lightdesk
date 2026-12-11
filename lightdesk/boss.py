"""The boss: the one place that decides what each light shows, on every tick (plan, Phase 1 section 1). The output
tick (outputs.py) asks it for each light whose slot has come and only sends the answer.

Every source suggests; the boss decides, by layer, highest first:

1. Safety: the one flash limit (safety.FlashLimit: never more than 3 flashes a second on any light or LED, or of
   the whole room), over every source below. Applied last, to whatever the layers below decided, on what each light
   really shows (output_stage.FlashGuard, by each driver's own measure).
2. Manual: a light set by hand (it has left the show: Desk._leave_effect) shows its own setting; the colour-match
   test (colourtest.py) holding a light is mixed over whatever the show gives it.
3. Scenes and music: the Theatre or Music show, with its glides and the lamps' palette.
4. Default: the Living show (the day model: the engine's home output) when nothing above has the light.

With no show running, every light is manual (layer 2). Sources suggest in two shapes: one Output for a light (a
bulb, or a strip's base colour, made into a frame here by the show's pixels), or a palette (the lamps). The hall
bulbs are kept a little below the room (output_stage.Hall), whichever layer has them.

A light of many (a strip's LEDs, the lamps' palette) gets one frame of desk colour (n rows of XYZ, at final
brightness): every source's colour becomes desk colour here, every crossfade mixes light, and only the light's
translator (translate.py) turns it into its channels.

The scene source's own state (which show runs, which lights follow it, where a glide started) stays on the desk,
which makes those changes; the boss reads it, and keeps only what it last worked out (show_out, prev_out).
"""
from __future__ import annotations

import time

import numpy as np

from . import fire
from .colour import hs_to_rgb, from_kelvin, rgb_many, xyz_many
from .drivers import Output
from .engine import Show
from .looks import blend
from .translate import dark_behind_art, desk_colour, desk_rows
from .output_stage import FlashGuard, Hall
from .safety import FlashLimit

# The lamps' fire flicker, by how bright they are (as light, 0-255, the trim in: translate.LampTranslator). The lamps
# show whole steps of their gamma table, so one step is about 1/(0.85 x the light) of it (0.85: their own brightness
# setting): 12% at 10, 6% at 20, 4% at 30. The mesh fades between palettes (two a second), so steps of 6% or less
# melt into the slow flicker; at 12% they'd read as the lamps ticking between levels. Steady below LAMP_STEADY,
# the full flicker from LAMP_FLICKER: the embers (about 24 at the master's 80%) flicker like the rest of the room.
LAMP_STEADY, LAMP_FLICKER = 10.0, 20.0




class Boss:
    """The per-light decision for one desk. limit: the one flash limit (every source's flashes count against it,
    the show's own retriggers too: the desk hands it to the engine)."""

    def __init__(self, desk, limit: FlashLimit | None = None):
        self.desk = desk
        self.limit = limit if limit is not None else FlashLimit()
        self.guard = FlashGuard(self.limit)      # the limit on what each light really shows, last (output_stage)
        self.show_out: dict[str, Output] = {}   # each light's show output as last worked out, before the glide
        self.prev_out: dict[str, Output] = {}   # each light's output from the show a glide leaves, as last worked out
        self._lamp_held: tuple | None = None    # (show, palette): the lamps keep the last palette that landed

    # --- the decision --------------------------------------------------------------------------

    def layer(self, light, now: float) -> str:
        """Which layer has this light now, below safety (which is over all of them). Only reads (the flash log asks
        it from a send): the colour test's look is holds, not output, which lets the test go."""
        d = self.desk
        if d.colour_test.holds(light.id, now) is not None or d.run is None or light.id not in d.run_lights:
            return "manual"
        return "default" if d.run.engine.mode == "living" else "scenes"

    def decide(self, light, now: float) -> tuple[Output, np.ndarray | None, bool]:
        """What this light is sent now: (out, frame, raw), the layers' answer through the flash guard
        (output_stage.FlashGuard: the limit on what the light really shows, by its own driver's measure). frame is
        None for a light of one colour (out is what it shows), else desk colour (n x 3 XYZ), always: what the light
        shows, for the next fade. raw: out.raw's LED levels go to the wire past the profile (translate.wire_rows, on
        the send path alone); the guard sends a raw hold it holds back as desk colour."""
        out, frame, raw = self.frame(light, now)
        return self.guard.apply(light, now, out, frame, raw)

    # --- the layers below safety: manual, scenes and music, default ---------------------------

    def output(self, light, now: float | None = None) -> Output:
        """What the light really shows: the room's output, with the hall bulbs kept a little below the room. now:
        the moment it's for (decide's; the clock's when not given), the same for every part of one light's frame."""
        return self.hall_dim(light, self.room(light, now))

    def hall_dim(self, light, out: Output) -> Output:
        """A room's output as this light shows it: a hall bulb through the hall dimmer (output_stage.Hall.dim)."""
        return Hall.dim(out, self.desk.hall_dimmer) if light.id in self.desk.hall_ids else out

    def room(self, light, now: float | None = None) -> Output:
        """What the room would show here, before the hall dimmer."""
        if self.desk.run is not None and light.id in self.desk.run_lights:
            return self.effect_output(light, now)
        target = self.target(light)
        if light.fade is not None:
            t = light.fade.progress()
            if t >= 1:
                light.fade = None
            else:
                return blend(light.fade.frm, target, t)
        return target

    def frame(self, light, now: float) -> tuple[Output, np.ndarray | None, bool]:
        """What this light shows now, before the flash limit: (out, frame, raw), from the layers below safety
        (decide puts it through the limit), whatever kind of light. A light of one colour has no frame (None: out is
        what it shows); a strip has one row per LED, the lamps their palette, both desk colour. raw: out's LED levels
        (Output.raw) go to the wire past the profile (the calibration hold, settled, on a strip); the frame stays its
        desk colour. The colour-match test (colourtest.py) holding the
        light is mixed over what the show gives it, which keeps running underneath, so letting go glides back to
        where the show is by then."""
        out = self.output(light, now)
        hold = self.desk.colour_test.output(light.id, now)
        if hold is not None:
            shown = blend(out, hold[1], hold[0])
        if light.profile.frame:
            frame = self._strip(light, out, now)
            if hold is None:
                return out, frame, False
            settled = hold[0] >= 1 and hold[1].raw is not None   # raw levels go out on their own, never mixed
            held = dark_behind_art(light.profile, desk_rows(hold[1], len(frame)))
            return shown, (held if settled else self.mix_frames(frame, held, hold[0])), settled
        if light.profile.palette:
            palette = self.lamp_palette(light, out, now)
            if palette is None:
                palette = self.faded_frame(light)     # leaving the show: the palette fades, not one colour
            if palette is None:
                palette = desk_rows(out, 1)
            if hold is None:
                return out, palette, False
            return shown, self.mix_palettes(palette, desk_rows(hold[1], 1), hold[0]), False
        return (out if hold is None else shown), None, False

    def _strip(self, light, out: Output, now: float) -> np.ndarray:
        """The frame a strip is sent now: the show's pattern, outside a show a fade's, or its own one colour. While the
        show glides in (a new mode, All on, a changed look), or the light is switched on or off by hand inside it, the
        pattern that was on the strip crossfades into the new one (it used to drop to one flat colour first)."""
        d = self.desk
        if d.run is None or light.id not in d.run_lights:
            frame = self.faded_frame(light)
        else:
            t = d.run_glide(now)
            held = light.fade_frame
            switching = light.fade is not None and held is not None and held[0] is light.fade
            if not switching and (t >= 1 or light.id not in d.run_from):
                frame = self._pattern(light, out, d.run, now)
            else:
                target = self.hall_dim(light, self.show_out.get(light.id) or self.effect_output(light, now))
                to = self._drawn(light, target, d.run, now)
                if switching:                         # switched on or off by hand: from the pattern it showed then
                    frame = self.mix_frames(held[1], to, light.fade.progress())
                else:
                    frame = self.mix_frames(self.from_frame(light, now), to, t)
        if frame is None:
            frame = desk_rows(out, light.profile.pixels)
        return dark_behind_art(light.profile, frame)

    def _pattern(self, light, out: Output, show: Show, now: float) -> np.ndarray | None:
        """A show's pattern on a strip, at the output's level, as desk colour (None when it's off or the show draws
        none). The show draws in the bar's red, green and blue. (Every LED goes through the flash limit: decide.)"""
        if not out.on:
            return None
        base = desk_colour(out.rgb, out.kelvin).to_rgb()
        shape = show.pixels(light.id, light.profile.pixels, now, base)
        if shape is None:
            return None
        rgb, lit = shape
        bright = out.exact if out.exact is not None else out.brightness
        xyz = xyz_many(np.nan_to_num(np.asarray(rgb, dtype=float).reshape(-1, 3), nan=0.0))
        return xyz * (bright * np.asarray(lit, dtype=float))[:, None] / 100

    def _drawn(self, light, out: Output, show: Show, now: float) -> np.ndarray:
        """A show's pattern for this output, or the output's one colour where it draws none."""
        frame = self._pattern(light, out, show, now)
        return desk_rows(out, light.profile.pixels) if frame is None else frame

    def show_output(self, show: Show, light, now: float) -> Output:
        """What a show gives this light, at the master fader."""
        gain = self.desk.gain()
        show.engine.out_scale[light.id] = light.trim * gain   # (its real top, for the beat's headroom)
        rgb, level = show.output(light.id, now, light.profile.latency)
        kelvin = show.engine.white(light.id)
        level *= light.trim                           # set by hand: its share of the look (above 1: brighter)
        exact = min(100.0, level * gain)              # the bar can go finer than whole percent and below 1
        out = self.look_output(rgb, kelvin, show.engine.flame(light.id), exact, show.engine.white_under(light.id))
        if self.desk.master == 0 or level <= 0 or not light.state.on:   # master at zero, a show blackout, or switched off
            out = Output(False, 1, rgb=rgb)
        return out

    @staticmethod
    def look_output(rgb, kelvin: int | None, flame: float, exact: float,
                     under: tuple[float, float] | None = None) -> Output:
        """A show's frame for one light as an Output: true white LEDs at a kelvin, or mixed colour (a flame: RGB
        only, the white LEDs at 0), with under the white LEDs' share while it hands over to firelight
        (Engine.white_under). For the live show (Boss.show_output) and a held step of it (Desk._sun_step)."""
        if kelvin is not None:
            return Output(True, max(1, round(exact)), kelvin=kelvin, exact=exact)
        return Output(True, max(1, round(exact)), rgb=rgb, exact=exact, flame=flame, under=under)

    def effect_output(self, light, now: float | None = None) -> Output:
        now = time.monotonic() if now is None else now
        out = self.show_output(self.desk.run, light, now)
        self.show_out[light.id] = out                # (the bar crossfades its pattern to this)
        t = self.desk.run_glide(now)
        if t < 1 and light.id in self.desk.run_from:
            out = blend(self.from_output(light, now), out, t)
        if light.fade is not None:                    # switched on or off by hand inside the show: fading there
            k = light.fade.progress()
            if k >= 1:
                light.fade = None
            else:
                out = blend(light.fade.frm, out, k)
        return out

    def from_output(self, light, now: float) -> Output:
        """Where this light's glide starts from: the show the house is leaving, still playing, or what it showed."""
        frm = self.desk.run_from[light.id]
        if self.desk.run_prev is not None and light.id in self.desk.run_prev_lights:
            live = self.prev_out[light.id] = self.show_output(self.desk.run_prev, light, now)
            return blend(frm, live, self.desk.run_prev_t)
        return frm

    def from_frame(self, light, now: float) -> np.ndarray:
        """The same for the bar's pattern (the lamps' palette sits still: it starts from what was sent)."""
        frm = self.desk.run_from_frames.get(light.id)
        if frm is None:
            frm = desk_rows(self.desk.run_from[light.id], light.profile.pixels)
        if self.desk.run_prev is None or light.id not in self.desk.run_prev_lights or not light.profile.frame:
            return frm
        out = self.prev_out.get(light.id) or self.show_output(self.desk.run_prev, light, now)   # (as this frame's colour)
        live = self._drawn(light, self.hall_dim(light, out), self.desk.run_prev, now)
        return live if self.desk.run_prev_t >= 1 else self.mix_frames(frm, live, self.desk.run_prev_t)

    @staticmethod
    def mix_frames(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
        """t of the way (0-1, eased) from one frame to another (a single row stands for every row)."""
        ease = t * t * (3 - 2 * t)
        return a * (1 - ease) + b * ease

    def lamp_palette(self, light, out: Output, now: float | None = None) -> np.ndarray | None:
        """For the lamps, during a show: the whole palette in play (desk colour, a row a colour), at the master
        fader's level. Not the beat: the lamps are meant to sit still and only move with the colours. Whites show as
        one white. Only the big moves reach them: while the room walks to a new palette one colour per chord, the
        lamps keep the last one, and take the new one whole when it has landed (on the drop, the turn in the song or
        the last chord of the walk). With Follows the sun on they burn: the show's fire (Engine.lamp_fire), with its
        flicker. None outside a show."""
        d = self.desk
        if d.run is None or light.id not in d.run_lights:
            return None
        now = time.monotonic() if now is None else now
        if d.master == 0 or not light.state.on:
            palette = np.zeros((1, 3))
        else:
            palette = self._lamp_show(light, out, now)
            t = d.run_glide(now)
            if t < 1 and light.id in d.run_from:          # a new mode gliding in: the palette crossfades (it jumped)
                palette = self.mix_palettes(self.from_frame(light, now), palette, t)
        held = light.fade_frame
        if light.fade is not None and held is not None and held[0] is light.fade:   # switched on or off by hand
            return self.mix_palettes(held[1], palette, light.fade.progress())
        return palette

    def _lamp_show(self, light, out: Output, now: float) -> np.ndarray:
        """The show's own palette for the lamps, before a glide."""
        eng = self.desk.run.engine
        # The show's own output, not the glide's: a glide crossfades the palette (lamp_palette), from what the lamps
        # showed. (Taken from the glide's, a change to a white drew the lamps in the colours held under it until the
        # glide ended, then jumped to the white.)
        own = self.show_out.get(light.id) or out
        burning = eng.lamp_fire(light.id, now)
        if burning is not None:
            # Follows the sun: the lamps at their level in the curve (the master is in it), firelit after sunset,
            # with a slow flicker, faded out where the lamps' steps get too coarse (LAMP_STEADY, LAMP_FLICKER).
            kelvins, flick = burning
            level = (own.exact if own.exact is not None else own.brightness) if own.on else 0.0
            light_top = 255 * level / 100 * getattr(light.driver, "level", 1.0)
            gate = max(0.0, min(1.0, (light_top - LAMP_STEADY) / (LAMP_FLICKER - LAMP_STEADY)))
            return xyz_many([fire.fire_rgb(k) for k in kelvins]) * (level / 100 * (1 + flick * gate))
        if own.kelvin is not None:
            colours = np.asarray([from_kelvin(own.kelvin).xyz], dtype=float)
        else:
            held = self._lamp_held
            if held is None or held[0] is not self.desk.run or getattr(eng, "target", None) is None:
                held = self._lamp_held = (self.desk.run, xyz_many(np.asarray(eng.colours, dtype=float).reshape(-1, 3)))
            colours = held[1]
        # At the master and the lamps' trim; above full a colour stops where its brightest bar channel reaches 255,
        # so the colour stays the colour.
        k = self.desk.gain() * light.trim
        top = rgb_many(colours).max(axis=1)
        return colours * np.where(top > 0, np.minimum(k, 255 / np.where(top > 0, top, 1.0)), k)[:, None]

    @classmethod
    def mix_palettes(cls, a, b, t: float) -> np.ndarray:
        """t of the way (eased) from one palette to another, each spread end to end over the longer one's length,
        as the lamps spread a palette over their LEDs."""
        a, b = np.asarray(a, dtype=float).reshape(-1, 3), np.asarray(b, dtype=float).reshape(-1, 3)
        n = max(len(a), len(b))
        a, b = (p[np.arange(n) * len(p) // n] for p in (a, b))
        return cls.mix_frames(a, b, t)

    def target(self, light) -> Output:
        s = light.state
        level = round(min(100.0, s.brightness * self.desk.gain()))
        on = s.on and level > 0
        if s.mode == "colour":
            return Output(on, max(1, level), rgb=hs_to_rgb(s.hue, s.sat))
        return Output(on, max(1, level), kelvin=s.kelvin)

    def faded_frame(self, light) -> np.ndarray | None:
        """Outside a show, while a fade that began from a pattern runs: the pattern crossfading to the light's own
        setting (one colour). None once it's done, or for a fade that didn't begin from a pattern."""
        held = light.fade_frame
        if held is None or light.fade is None or held[0] is not light.fade:
            light.fade_frame = None
            return None
        target = self.hall_dim(light, self.target(light))
        return self.mix_frames(held[1], desk_rows(target, light.profile.pixels), light.fade.progress())
