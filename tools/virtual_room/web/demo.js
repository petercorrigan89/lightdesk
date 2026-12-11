// The Demo button: a short guided reel of what the desk can do, from tools/virtual_room/demo.json.
// One stretch of one song plays straight through (the desk keeps its beat); each scene's caption shows as the song
// reaches it, in words, and its cue (a movement mode, or a drop) is sent to the desk half a bar early so the desk's
// quantiser lands it on the bar line. New features add scenes to demo.json; nothing here changes.

const HALF_BAR = 0.5;      // bars ahead a cue is sent, so it lands on the bar line at its scene's start

export class DemoPlayer {
  // h: the page's own handles: openSong(id, opts), play(pos), pause(), songPos(), playing(), control(msg),
  //    (control's optional second argument names one pane), status(text), lead (seconds the desks run ahead of the speakers), caption and button elements.
  constructor(h) {
    this.h = h;
    this.reel = null;
    this.raf = null;
  }

  get on() { return this.reel !== null; }

  async toggle() {
    if (this.on) { this.stop('Demo stopped.'); return; }
    const { h } = this;
    h.button.disabled = true;
    try {
      const list = await (await fetch('/api/demo')).json();
      const reel = list.reels && list.reels[0];
      if (!reel) { h.status('No demo reel to play.'); return; }
      this.show(`Getting the demo ready: ${reel.title}...`);
      const r = await fetch(`/api/demo/${encodeURIComponent(reel.id)}/song`, { method: 'POST' });
      const song = await r.json();
      if (!r.ok) { this.hide(); h.status(`The demo needs its song: ${song.error || r.status}`); return; }
      await h.openSong(song.id, { tell: false });
      for (const { to, ...msg } of reel.setup || []) h.control(msg, to);   // to: 'A' or 'B' for one pane only
      this.reel = reel;
      this.shown = -1;
      this.sent = -1;
      this.started = false;
      this.lastPos = undefined;
      h.button.textContent = 'Stop demo';
      h.button.setAttribute('aria-pressed', 'true');
      h.play(reel.from);
      this.raf = setInterval(() => this.loop(), 50);   // (a timer, not animation frames: it keeps time when the tab is hidden)
    } catch (e) {
      this.hide();
      h.status(`The demo couldn't start: ${e.message || e}`);
    } finally {
      h.button.disabled = false;
    }
  }

  loop() {
    const { h, reel } = this;
    if (!reel) return;
    if (!h.playing()) {
      if (this.started) this.stop('Demo stopped.');   // paused or the song ended under it
      return;
    }
    this.started = true;
    const pos = h.songPos();
    const bar = 4 * 60 / (reel.bpm || 120);
    const scenes = reel.scenes || [];
    if (this.lastPos !== undefined && (pos < this.lastPos - 0.5 || pos > this.lastPos + 2)) {
      // A seek: find the scene from where the song is now (no old cues replayed; captions follow the new place)
      let i = -1;
      while (i + 1 < scenes.length && pos >= scenes[i + 1].at) i++;
      this.sent = i;
      this.shown = i - 1;
    }
    this.lastPos = pos;
    // Cues go out ahead of the speakers (the desks run `lead` ahead) and half a bar before the line they land on.
    while (this.sent + 1 < scenes.length && pos >= scenes[this.sent + 1].at - h.lead - HALF_BAR * bar) {
      const s = scenes[++this.sent];
      if (s.cue) h.control({ type: 'demo_cue', ...s.cue });
    }
    while (this.shown + 1 < scenes.length && pos >= scenes[this.shown + 1].at) {
      const s = scenes[++this.shown];
      this.show(`${this.shown + 1} of ${scenes.length}. ${s.caption}`);
    }
    if (pos >= reel.to) {
      h.pause();
      this.stop('End of the demo.');
    }
  }

  stop(text) {
    const { h } = this;
    if (this.raf) clearInterval(this.raf);
    this.raf = null;
    const was = this.reel;
    this.reel = null;
    h.button.textContent = 'Demo';
    h.button.setAttribute('aria-pressed', 'false');
    this.hide();
    if (was) {
      h.control({ type: 'demo_cue', hold_bars: 0 });  // (drops any cue still waiting: the desk has the room back)
      h.status(text);
    }
  }

  show(text) { this.h.caption.textContent = text; this.h.caption.hidden = false; }
  hide() { this.h.caption.textContent = ''; this.h.caption.hidden = true; }
}
