// The stage plot: Peter's room from above, as a lighting console draws its plot. Every bulb, each pixel of the light
// bar and each lamp is its own shape in its place on Peter's plan (room.json), filled with what it is showing, and
// its level and colour are written beside it (Peter is colour blind: never colour alone; the fill's lightness follows
// the level too, and a bar under each label shows the level as a length).
//
// Places are the plan's, to scale. Like a real plot, a fitting holding several bulbs (the sofa light, the island
// lantern) is drawn larger than life round its real centre, its bulbs in the plan's own arrangement inside it, so each
// bulb can be seen and read. The bar's 108 pixels are drawn again larger along the top, in order, left to right as you
// face the TV. The hallway is off the plan: it's drawn as a strip past the kitchen, its bulbs and lamp in a row across it.

const FG = '#ececec', DIM = '#8d8d94', FAINT = '#3a3a42', OUTLINE = '#b9b9c0', BG = '#0b0b0d';
const BULB_R = 10;              // px: a bulb's symbol
const FIT_R = 36;               // px: a several-bulb fitting's symbol, round its real centre
const TOP = 74;                 // px: the bar's strip and its words, above the room
const PAD = 14;

// What a light shows, 0-1 per channel, as a colour on screen. The level is in it: a dim light is a dark fill.
function fill(rgb) {
  const c = rgb.map(v => Math.round(255 * Math.pow(Math.max(0, Math.min(1, v)), 1 / 2.2)));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
const level = (rgb) => Math.max(rgb[0], rgb[1], rgb[2]);

export class StagePlot {
  constructor(canvas, info) {
    this.canvas = canvas;
    this.g = canvas.getContext('2d');
    this.info = info;
    const plan = info.plan, model = info.model;
    this.names = Object.fromEntries(info.lights.map(l => [l.id, l.name]));
    this.has = new Set(info.lights.map(l => l.id));
    // The room's outline (room_model.json) from the kitchen's far wall to the DJ wall, and from just into the hallway
    // to the back wall: the hallway runs on off the top; its bulbs are drawn in its first stretch.
    this.ring = model.outline.walls.map(([, p]) => p);
    this.mouth = model.outline.hallway;
    this.hallIds = info.lights.filter(l => l.room === 'Hallway').map(l => l.id)
      .filter(id => (model.lights[id] || {}).y !== undefined);
    this.x0 = Math.min(...this.ring.map(p => p[0]));
    this.x1 = Math.max(...this.ring.map(p => p[0]));
    this.y0 = this.mouth.y - 0.75;
    this.D = Math.max(...this.ring.map(p => p[1]));
    this.fixtures = (info.fixtures || []).map(f => ({ ...f, bulbs: f.bulbs.filter(id => plan.lights[id] && this.has.has(id)) }))
      .filter(f => f.bulbs.length > 1);
    this.inFixture = new Set(this.fixtures.flatMap(f => f.bulbs));
    this.bar = info.lights.find(l => l.driver === 'wled' && l.pixels && !l.runs_along && plan.lights[l.id]);
    this.lampsId = (info.lights.find(l => l.driver === 'wisp') || {}).id;
    this.lamps = this.lampsId ? (model.lamps.list || []).map((lp, i) => ({ ...lp, i })).filter(lp => lp.x !== undefined) : [];
    // A lamp in the hallway (Striated) is past the plot's top: it's drawn in the hallway's strip with its bulbs.
    this.hallLamps = this.lamps.filter(lp => lp.y < this.mouth.y);
    this.lamps = this.lamps.filter(lp => lp.y >= this.mouth.y);
    this.last = 0;
  }

  resize() {
    const r = window.devicePixelRatio || 1, w = this.canvas.clientWidth || 480, h = this.canvas.clientHeight || 320;
    if (this.canvas.width !== Math.round(w * r) || this.canvas.height !== Math.round(h * r)) {
      this.canvas.width = Math.round(w * r);
      this.canvas.height = Math.round(h * r);
    }
    this.w = w; this.h = h; this.ratio = r;
    this.k = Math.min((w - 2 * PAD) / (this.x1 - this.x0), (h - TOP - 46) / (this.D - this.y0));
    this.ox = (w - this.k * (this.x1 - this.x0)) / 2 - this.x0 * this.k;
    this.oy = TOP + 8;
  }

  P(x, y) { return [this.ox + x * this.k, this.oy + (y - this.y0) * this.k]; }

  // cur: what each light shows now (as the 3D room has it); words: the desk's words for each light, as told.
  draw(cur, words) {
    this.resize();
    const g = this.g;
    g.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    g.fillStyle = BG;
    g.fillRect(0, 0, this.w, this.h);
    this.labels = [];
    this.names_ = [];
    this.room();
    this.drawBar(cur, words);
    for (const id of Object.keys(this.info.plan.lights)) {
      if (!this.has.has(id) || this.inFixture.has(id) || (this.bar && id === this.bar.id)) continue;
      const p = this.info.plan.lights[id];
      const [x, y] = this.P(p.x, p.y);
      const mount = p.mount === 'wall' ? BULB_R + 4 : 0;
      this.bulb(x, y + mount, cur, words, id, [0, 1]);
    }
    for (const f of this.fixtures) this.fixture(f, cur, words);
    const m = this.mouth, n = this.hallIds.length + this.hallLamps.length;
    const strip = (i) => this.P(m.from + (m.to - m.from) * (i + 0.5) / n, this.y0 + 0.3);
    this.hallIds.forEach((id, i) => { const [x, y] = strip(i); this.bulb(x, y, cur, words, id, [0, 1]); });
    this.hallLamps.forEach((lp, i) => this.lamp(lp, cur, words, strip(this.hallIds.length + i)));
    this.lamps.forEach(lp => this.lamp(lp, cur, words));
    this.placeLabels();
    for (const l of this.labels) this.label(l);
    this.legend();
  }

  // --- the room, as on the plan ---
  room() {
    const g = this.g, k = this.k, plan = this.info.plan;
    g.lineWidth = 1.5;
    g.strokeStyle = '#5a5a63';
    // The walls, cut off where the hallway leaves the top.
    g.save();
    const [cx, cy] = this.P(this.x0 - 1, this.y0);
    g.beginPath(); g.rect(cx, cy, (this.x1 - this.x0 + 2) * k, (this.D - this.y0 + 1) * k); g.clip();
    g.beginPath();
    this.ring.forEach((p, i) => { const [x, y] = this.P(p[0], p[1]); if (i) g.lineTo(x, y); else g.moveTo(x, y); });
    g.closePath(); g.stroke();
    g.restore();
    const [ax, ay] = this.P(0, 0);
    g.fillStyle = DIM;
    g.font = '600 11px system-ui, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'bottom';
    g.fillText('TV wall', ax + plan.width * k / 2, ay - 2);
    g.textBaseline = 'top';
    const [kx, ky] = this.P(this.x0 / 2, plan.depth - 0.9);
    g.fillText('Kitchen', kx, ky);
    if (this.hallIds.length || this.hallLamps.length) {
      const [hx, hy] = this.P((this.mouth.from + this.mouth.to) / 2, this.y0);
      g.font = '10.5px system-ui, sans-serif';
      g.fillText('Hallway', hx, hy + 2);
    }
    g.setLineDash([]);
    // The furniture on the plan, faint, named.
    g.font = '10.5px system-ui, sans-serif';
    g.textBaseline = 'middle';
    for (const it of plan.items || []) {
      if (it.kind === 'lamp') continue;
      const [x, y] = this.P(it.x - it.w / 2, it.y - it.h / 2);
      g.strokeStyle = '#4a4a52';
      g.lineWidth = 1;
      g.strokeRect(x, y, it.w * k, Math.max(it.h * k, 3));
      g.fillStyle = '#6e6e76';
      const name = { tv: 'TV', island: 'Island', sofa: 'Sofa', speaker: 'Spkr' }[it.kind] || it.kind;
      if (it.kind === 'tv') continue;                   // the bar's strip says where the TV is
      if (it.kind === 'island') { g.textBaseline = 'bottom'; g.fillText(name, x + it.w * k / 2, y + it.h * k - 4); g.textBaseline = 'middle'; }
      else g.fillText(name, x + it.w * k / 2, y + it.h * k / 2);
    }
  }

  // --- one bulb: its symbol, filled with what it shows, and its words ---
  bulb(x, y, cur, words, id, dir, leaderFrom) {
    const g = this.g, s = cur.bulbs[id], rgb = s ? s.d.map((v, i) => Math.min(1, v + (s.wd ? s.wd[i] : 0))) : [0, 0, 0];
    g.beginPath();
    g.arc(x, y, BULB_R, 0, Math.PI * 2);
    g.fillStyle = level(rgb) > 0.004 ? fill(rgb) : BG;
    g.fill();
    g.lineWidth = 1.6;
    g.strokeStyle = OUTLINE;
    g.stroke();
    const w = words[id];
    this.labels.push({ x, y, dir, title: this.names[id] || id, text: w ? w.n : 'Not told yet', pc: w && w.k !== 'l' ? w.pc : null, r: BULB_R, leaderFrom });
  }

  // A fitting with several bulbs: an outline round its real centre, each bulb in the plan's arrangement inside it,
  // spread out to fill it, and each bulb's words outside it, away from the middle.
  fixture(f, cur, words) {
    const plan = this.info.plan, pts = f.bulbs.map(id => plan.lights[id]);
    const cx = pts.reduce((s, p) => s + p.x, 0) / pts.length, cy = pts.reduce((s, p) => s + p.y, 0) / pts.length;
    const far = Math.max(...pts.map(p => Math.hypot(p.x - cx, p.y - cy)), 1e-3);
    const spread = (FIT_R - BULB_R - 4) / far;
    const [X, Y] = this.P(cx, cy);
    const g = this.g;
    g.setLineDash([3, 3]);
    g.strokeStyle = DIM;
    g.lineWidth = 1.2;
    g.beginPath();
    if (f.shape === 'line') g.rect(X - FIT_R, Y - FIT_R, 2 * FIT_R, 2 * FIT_R);
    else g.arc(X, Y, FIT_R, 0, Math.PI * 2);
    g.stroke();
    g.setLineDash([]);
    this.names_.push({ text: f.name, x: X, y: Y + FIT_R + 3 });   // the fitting's name, under it (placed first)
    f.bulbs.forEach((id, i) => {
      const p = pts[i], dx = (p.x - cx) * spread, dy = (p.y - cy) * spread;
      const d = Math.hypot(dx, dy) || 1;
      this.bulb(X + dx, Y + dy, cur, words, id, [dx / d, dy / d], [X, Y]);
    });
  }

  // at: where it's drawn, if not at its own place (a lamp in the hallway's strip).
  lamp(lp, cur, words, at) {
    const g = this.g, [x, y] = at || this.P(lp.x, lp.y), rgb = (cur.lamps && cur.lamps[lp.i]) || [0, 0, 0];
    const r = 11;
    g.beginPath();                                       // a lamp shade, from above: a ring round its bulb
    g.moveTo(x - r * 0.6, y - r); g.lineTo(x + r * 0.6, y - r); g.lineTo(x + r, y + r * 0.8); g.lineTo(x - r, y + r * 0.8);
    g.closePath();
    g.fillStyle = level(rgb) > 0.004 ? fill(rgb) : BG;
    g.fill();
    g.lineWidth = 1.6;
    g.strokeStyle = OUTLINE;
    g.stroke();
    const w = words[this.lampsId], each = w && w.each && w.each[lp.i];
    this.labels.push({ x, y, dir: [0, 1], r, title: lp.name, text: each ? each[0] : (w ? w.n : 'Not told yet'), pc: each ? each[1] : null });
  }

  // The bar: where it lies (under the TV, to scale) and its pixels, larger, along the top, left to right as you
  // face the TV; its words for each third underneath.
  drawBar(cur, words) {
    if (!this.bar) return;
    const g = this.g, id = this.bar.id, p = this.info.plan.lights[id];
    const n = this.bar.pixels || 108, L = p.length;
    const [bx, by] = this.P(p.x - L / 2, p.y);
    g.strokeStyle = OUTLINE;
    g.lineWidth = 1;
    g.strokeRect(bx, by - 2, L * this.k, 4);
    const x0 = PAD, x1 = this.w - PAD, cell = (x1 - x0) / n, y0 = 22, hh = 16;
    const px = cur.bar;
    for (let i = 0; i < n; i++) {
      const k = this.bar.reverse ? n - 1 - i : i;        // drawn left to right as you face the TV
      const rgb = px ? [px[i * 3], px[i * 3 + 1], px[i * 3 + 2]] : [0, 0, 0];
      g.fillStyle = level(rgb) > 0.004 ? fill(rgb) : '#141417';
      g.fillRect(x0 + k * cell + 0.5, y0, Math.max(1, cell - 1), hh);
    }
    g.strokeStyle = '#5a5a63';
    g.strokeRect(x0 - 0.5, y0 - 0.5, x1 - x0 + 1, hh + 1);
    // From the strip to where the bar lies.
    g.strokeStyle = FAINT;
    g.beginPath();
    g.moveTo(x0, y0 + hh + 1); g.lineTo(bx, by - 3);
    g.moveTo(x1, y0 + hh + 1); g.lineTo(bx + L * this.k, by - 3);
    g.stroke();
    g.font = '600 11.5px system-ui, sans-serif';
    g.fillStyle = FG;
    g.textAlign = 'left';
    g.textBaseline = 'bottom';
    const w = words[id];
    g.fillText(`${this.names[id] || id}: ${n} pixels${w ? `, ${Math.round(w.pc)}% overall` : ''}`, x0, y0 - 4);
    if (w && w.n) {                                      // "left Amber, middle Red, right off": under each third
      g.font = '11px system-ui, sans-serif';
      g.fillStyle = '#d6d6da';
      g.textBaseline = 'top';
      const parts = String(w.n).split(', ');
      parts.forEach((t, i) => {
        g.textAlign = ['left', 'center', 'right'][i] || 'center';
        const x = [x0, (x0 + x1) / 2, x1][i] ?? (x0 + x1) / 2;
        const sp = t.indexOf(' ');                       // "left Soft amber" -> "Left: Soft amber"
        g.fillText(sp > 0 ? `${t.charAt(0).toUpperCase()}${t.slice(1, sp)}: ${t.slice(sp + 1)}` : t, x, y0 + hh + 3);
      });
    }
  }

  // --- words ---
  // Each label's box: first where it naturally goes (out from its light, or its fitting), then, if that covers
  // another label or a light, stepped further out, or to either side, until it's clear. A label that had to move
  // keeps a line back to its light.
  placeLabels() {
    const g = this.g, taken = [];
    g.font = '600 10.5px system-ui, sans-serif';
    g.fillStyle = DIM;
    g.textAlign = 'center';
    g.textBaseline = 'top';
    for (const n of this.names_) {
      const w = g.measureText(n.text).width;
      g.fillText(n.text, n.x, n.y);
      taken.push({ x: n.x - w / 2, y: n.y, w, h: 13 });
    }
    const hit = (a, b) => a.x < b.x + b.w + 3 && b.x < a.x + a.w + 3 && a.y < b.y + b.h + 3 && b.y < a.y + a.h + 3;
    const marks = this.labels.map(l => ({ x: l.x - l.r - 2, y: l.y - l.r - 2, w: 2 * l.r + 4, h: 2 * l.r + 4 }));
    for (const l of this.labels) {
      g.font = '600 11.5px system-ui, sans-serif';
      const t1 = g.measureText(l.title).width;
      g.font = '11px system-ui, sans-serif';
      const bw = Math.max(t1, g.measureText(this.wordsLine(l)).width) + 10, bh = 37;
      const [dx, dy] = l.dir;
      const from = l.leaderFrom || [l.x, l.y], gap = l.leaderFrom ? FIT_R + 6 : l.r + 5;
      const at = (out, side) => {
        const ax = from[0] + dx * (gap + out) - dy * side, ay = from[1] + dy * (gap + out) + dx * side;
        let x = ax - bw / 2 + dx * bw / 2, y = ay - bh / 2 + dy * bh / 2;
        x = Math.max(2, Math.min(this.w - bw - 2, x));
        y = Math.max(TOP - 6, Math.min(this.h - bh - 20, y));
        return { x, y, w: bw, h: bh };
      };
      let best = null, bestHits = Infinity;
      search: for (let out = 0; out <= 120; out += 8) {
        for (const side of [0, 1, -1, 2, -2, 3, -3].map(k => k * 26)) {
          const b = at(out, side);
          const n = taken.filter(o => hit(b, o)).length + marks.filter(o => hit(b, o)).length;
          if (n < bestHits) { best = { ...b, out, side }; bestHits = n; }
          if (!n) break search;
        }
      }
      taken.push(best);
      l.box = best;
      l.leader = !!l.leaderFrom || best.out > 0 || best.side !== 0;
    }
  }

  label(l) {
    const g = this.g, { x, y, w: bw, h: bh } = l.box;
    if (l.leader) {                                      // from the light's edge to the nearest point of its box
      const tx = Math.max(x, Math.min(x + bw, l.x)), ty = Math.max(y, Math.min(y + bh, l.y));
      const d = Math.hypot(tx - l.x, ty - l.y);
      if (d > l.r + 3) {
        g.strokeStyle = DIM;
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(l.x + (tx - l.x) / d * (l.r + 1), l.y + (ty - l.y) / d * (l.r + 1));
        g.lineTo(tx, ty);
        g.stroke();
      }
    }
    g.fillStyle = 'rgba(8,8,10,0.88)';
    g.strokeStyle = '#33333b';
    g.lineWidth = 1;
    g.beginPath();
    g.roundRect(x, y, bw, bh, 5);
    g.fill();
    g.stroke();
    g.textAlign = 'left';
    g.textBaseline = 'top';
    g.font = '600 11.5px system-ui, sans-serif';
    g.fillStyle = '#ffffff';
    g.fillText(l.title, x + 5, y + 3);
    g.font = '11px system-ui, sans-serif';
    g.fillStyle = '#d6d6da';
    g.fillText(this.wordsLine(l), x + 5, y + 17);
    // The level as a length (0-100%), white on dark.
    const lw = bw - 10, pc = l.pc == null ? 0 : Math.max(0, Math.min(100, l.pc));
    g.fillStyle = '#26262c';
    g.fillRect(x + 5, y + bh - 5, lw, 3);
    g.fillStyle = '#e8e8ea';
    g.fillRect(x + 5, y + bh - 5, lw * pc / 100, 3);
  }

  wordsLine(l) {
    if (l.pc == null) return l.text;
    return /^off/i.test(l.text) ? l.text : `${Math.round(l.pc)}% ${l.text}`;
  }

  legend() {
    const g = this.g, y = this.h - 12;
    g.font = '10.5px system-ui, sans-serif';
    g.fillStyle = DIM;
    g.textAlign = 'left';
    g.textBaseline = 'middle';
    g.fillText('From above, TV wall at the top. Fill: what each light shows (darker = lower). Fittings with several bulbs drawn larger, bulbs as on the plan.',
      PAD, y, this.w - 2 * PAD);
  }
}
