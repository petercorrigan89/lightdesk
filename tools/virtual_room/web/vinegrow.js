// Suggest: a new vine at every press, grown the way a real one wanders, and designed as a light fixture.
//
// Pure functions on the walls unrolled flat (s along the walls, h up), like vinekit.js; nothing here draws.
//
// How one grows. A seed (a number) picks everything, so the same seed always gives the same vine and a new seed a new
// one. First a plan: two to four ideas (motifs) placed along the walls, each chosen for what the desk's effects do on
// that shape (see MOTIFS). Then the vine grows from one end like a climbing tip: it steers towards a height that
// drifts up and down (layered noise: long slow swells with shorter ripples on top, never a regular sine), its heading
// meanders on its own noise, and it can only turn as tightly as the LED type bends (a neon tube less than a pixel
// strip). It goes round the art rather than through it (unless a motif says to go behind a piece), over the furniture
// against the wall, under the ceiling, and loops softly round a frame where the plan says so. A dozen tips are grown
// from the seed and the tidiest kept (fewest unplanned crossings of art, no straight vertical runs). The result is
// fitted with the same points-at-the-bends fit as a freehand stroke, so he can reshape it by hand.

import { fitPoints, curve, tightest, smoothLine, resample } from './vinekit.js';

// What each motif is for: the pattern that shows it off (vine.js plays it on Play it), and the words on the page.
export const MOTIFS = {
  climb: { pattern: 'rise', label: 'climb' },
  calm: { pattern: 'sweep', label: 'long calm run' },
  orbit: { pattern: 'chase', label: 'loop round a frame' },
  halo: { pattern: 'pulse', label: 'behind a frame (dark there)' },
  tangle: { pattern: 'sparkle', label: 'tangle' },
  corner: { pattern: 'centre-out', label: 'from the corner' },
};
export const PATTERN_WORDS = {
  chase: 'a chase running along the strip', rise: 'a rise (the room\'s light climbing by height)',
  sweep: 'a sweep across the walls', pulse: 'a pulse (the whole vine on the beat)', sparkle: 'sparkle',
  'centre-out': 'centre-out from the corner', 'centre-out-mid': 'centre-out from the middle',
};
export const WHERE = { dj: 'DJ wall', dining: 'Dining wall', gallery: 'DJ and dining walls, round the corner' };

// --- randomness that can be repeated ---------------------------------------------------------------------------------

export function rng(seed) {
  let a = (Math.floor(seed) >>> 0) || 1;
  return () => {                                   // mulberry32
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
export function newSeed() { return 1 + Math.floor(Math.random() * 999999); }

function noise(r) {                                // smooth value noise, one wobble per unit
  const N = 512, v = Float32Array.from({ length: N }, () => r() * 2 - 1);
  return (x) => {
    const i = Math.floor(x), f = x - i, u = f * f * (3 - 2 * f);
    const a = v[((i % N) + N) % N], b = v[(((i + 1) % N) + N) % N];
    return a + (b - a) * u;
  };
}
// Several octaves, each with its own wavelength (metres, nudged by the seed) and weight.
function layered(r, octaves) {
  const parts = octaves.map(([wave, amp]) => ({ n: noise(r), w: wave * (0.8 + r() * 0.45), a: amp, ph: r() * 97 }));
  return (x) => parts.reduce((acc, p) => acc + p.a * p.n(x / p.w + p.ph), 0);
}

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, f) => a + (b - a) * f;
const smooth = (f) => { f = clamp(f, 0, 1); return f * f * (3 - 2 * f); };
function angDiff(a, b) { let d = a - b; while (d > Math.PI) d -= 2 * Math.PI; while (d < -Math.PI) d += 2 * Math.PI; return d; }

// --- the stretch of wall it grows on ---------------------------------------------------------------------------------

// From the walls (vine.js wallRun) and the room's things (room_model.json extras): the stretch `where` covers, the
// art on it, the furniture standing against it (the vine stays above that), the corners. `pick`: [[s, h], [s, h]] to
// grow between two places instead (the two clicks).
export function growRoom(run, where, extras = [], pick = null) {
  const ids = where === 'gallery' ? ['dj', 'dining'] : [where];
  const segs = ids.map(id => run.byId[id]).filter(Boolean);
  if (!segs.length && !pick) return null;
  const H = run.H, hi = H - 0.07, lo = 0.5;
  let from, to, startH = null, endH = null, flip = false;
  if (pick) {
    let [a, b] = pick;
    if (a[0] > b[0]) { [a, b] = [b, a]; flip = true; }
    from = a[0]; to = b[0]; startH = a[1]; endH = b[1];
  } else {
    from = segs[0].s0 + 0.06; to = segs[segs.length - 1].s0 + segs[segs.length - 1].len - 0.06;
  }
  const floors = [];
  for (const b of extras || []) {
    if (Math.min(b.w, b.d) <= 0.05 || (b.from || 0) > 0.3 || b.h < 0.3) continue;      // furniture on the floor
    for (const g of run.segs) {
      const deep = (Math.abs(g.n[0]) > 0.5 ? b.w : b.d) / 2, wide = (Math.abs(g.dir[0]) > 0.5 ? b.w : b.d) / 2;
      const dist = (b.x - g.a[0]) * g.n[0] + (b.y - g.a[1]) * g.n[1];
      if (dist < 0 || dist - deep > 0.12) continue;
      const u = (b.x - g.a[0]) * g.dir[0] + (b.y - g.a[1]) * g.dir[1];
      if (u + wide < 0 || u - wide > g.len) continue;
      floors.push({ s0: g.s0 + u - wide, s1: g.s0 + u + wide, h: (b.from || 0) + b.h });
    }
  }
  const art = (run.art || []).filter(a => a.s1 > from - 0.05 && a.s0 < to + 0.05);
  const corners = run.segs.map(g => g.s0).filter(c => c > from + 0.3 && c < to - 0.3);
  const names = run.segs.map(g => ({ s0: g.s0, s1: g.s0 + g.len, name: g.name }));
  return { where: pick ? 'pick' : where, from, to, H, lo, hi, floors, art, corners, names, startH, endH, flip };
}

function floorAt(room, s) {
  let f = room.lo;
  for (const x of room.floors) if (s >= x.s0 - 0.1 && s <= x.s1 + 0.1) f = Math.max(f, x.h + 0.1);
  return Math.min(f, room.hi - 0.2);
}
function wallName(room, s) { const g = room.names.find(n => s >= n.s0 && s < n.s1); return g ? g.name : 'wall'; }
function nearestArt(room, s, h = 1.3) {
  let best = null, bd = Infinity;
  for (const a of room.art) {
    const ds = s < a.s0 ? a.s0 - s : s > a.s1 ? s - a.s1 : 0, dh = h < a.h0 ? a.h0 - h : h > a.h1 ? h - a.h1 : 0;
    const d = Math.hypot(ds, dh * 0.5);
    if (d < bd) { bd = d; best = a; }
  }
  return bd < 0.6 ? best : null;
}

// The art in groups the vine passes as one: pieces side by side along the wall with less than a hand's gap between
// them up or down (a column of small frames), except those a motif means to go behind or loop round.
function groups(art, skip) {
  const list = art.filter(a => !skip.has(a.id)).map(a => ({ s0: a.s0, s1: a.s1, h0: a.h0, h1: a.h1, ids: [a.id] }));
  let merged = true;
  while (merged) {
    merged = false;
    outer: for (let i = 0; i < list.length; i++) for (let j = i + 1; j < list.length; j++) {
      const a = list[i], b = list[j];
      if (a.s0 < b.s1 + 0.03 && b.s0 < a.s1 + 0.03 && a.h0 < b.h1 + 0.12 && b.h0 < a.h1 + 0.12) {
        list[i] = { s0: Math.min(a.s0, b.s0), s1: Math.max(a.s1, b.s1), h0: Math.min(a.h0, b.h0), h1: Math.max(a.h1, b.h1), ids: [...a.ids, ...b.ids] };
        list.splice(j, 1); merged = true; break outer;
      }
    }
  }
  for (const g of list) g.small = (g.s1 - g.s0) * (g.h1 - g.h0) < 0.03;
  return list;
}

// --- the plan: the ideas this vine is built round --------------------------------------------------------------------

function planMotifs(room, r, wild, bend) {
  const span = room.to - room.from;
  const big = room.art.filter(a => (a.s1 - a.s0) * (a.h1 - a.h0) >= 0.035 && a.s0 > room.from + 0.2 && a.s1 < room.to - 0.25);
  // A loop needs room round the frame: under the ceiling and above the furniture.
  const loops = big.filter(a => a.h1 + 0.06 <= room.hi && a.h0 - 0.06 >= floorAt(room, a.s0) && a.h0 - 0.06 >= floorAt(room, a.s1));
  const used = new Set(), out = [];
  const free = (m) => m.s0 >= room.from + 0.1 && m.s1 <= room.to - 0.15 && !out.some(o => m.s0 < o.s1 + 0.15 && m.s1 > o.s0 - 0.15);
  const pickArt = (from = big) => {
    const list = from.filter(a => !used.has(a.id));
    if (!list.length) return null;
    let w = list.reduce((acc, a) => acc + Math.sqrt((a.s1 - a.s0) * (a.h1 - a.h0)), 0) * r();
    for (const a of list) { w -= Math.sqrt((a.s1 - a.s0) * (a.h1 - a.h0)); if (w <= 0) return a; }
    return list[list.length - 1];
  };
  const make = (kind) => {
    if (kind === 'corner') {
      const c = room.corners[0];
      if (c === undefined) return null;
      const half = 0.5 + r() * 0.25;
      return { kind, s0: c - half, s1: c + half, c, peak: r() < 0.7,
               words: r() < 0.5 ? 'spreads both ways from the corner: centre-out bursts along both walls'
                                : 'meets the corner at its peak and runs out along both walls: centre-out from the corner' };
    }
    if (kind === 'orbit' || kind === 'halo') {
      const a = pickArt(kind === 'orbit' ? loops : big);
      if (!a) return null;
      const gap = 0.045 + r() * 0.05;
      const m = kind === 'orbit'
        ? { kind, art: a, gap, s0: a.s0 - gap - 0.35, s1: a.s1 + gap + 0.2, turns: 0.9 + r() * 0.25,
            words: `loops round the ${a.what}: chases swirl round it` }
        : { kind, art: a, s0: a.s0 - 0.3, s1: a.s1 + 0.3, at: lerp(a.h0, a.h1, 0.3 + r() * 0.4),
            words: `slips behind the ${a.what} and goes dark there: pulses stop at the frame and carry on past it` };
      return m;
    }
    if (kind === 'climb') {
      const len = 0.6 + r() * 0.35, c = lerp(room.from + len / 2 + 0.1, room.to - len / 2 - 0.15, r());
      const a = nearestArt(room, c);
      const near = a ? `beside the ${a.what}` : `on the ${wallName(room, c)}`;
      const up = r() < 0.6;
      return { kind, s0: c - len / 2, s1: c + len / 2, up,
               words: up ? `climbs from low to the ceiling line ${near}, dark behind the frames in its way: rises light it bottom to top`
                         : `falls from the ceiling line to low ${near}, dark behind the frames in its way: rises and falls run down it` };
    }
    if (kind === 'calm') {
      const len = Math.min(1.0 + r() * 0.7, span * 0.42), s0 = lerp(room.from + 0.1, room.to - len - 0.15, r());
      const high = r() < 0.65;
      const where = wallName(room, s0 + len / 2);
      return { kind, s0, s1: s0 + len, high,
               words: high ? `runs long and calm along the ceiling line on the ${where}: sweeps travel cleanly and slow waves breathe`
                           : `runs long and calm low along the ${where}: sweeps and slow waves breathe there` };
    }
    if (kind === 'tangle') {
      const curl = Math.max(bend * 1.6, 0.065);
      const len = 0.45 + r() * 0.25 + curl * 2, c = lerp(room.from + len / 2 + 0.1, room.to - len / 2 - 0.15, r());
      const a = nearestArt(room, c);
      return { kind, s0: c - len / 2, s1: c + len / 2, curl, curls: 1 + (r() < 0.3 + wild * 0.5 ? 1 : 0), up: r() < 0.5,
               words: `curls into a tangle ${a ? `near the ${a.what}` : `on the ${wallName(room, c)}`}: sparkle clusters there` };
    }
    return null;
  };
  const want = clamp(Math.round(span / 1.6) + (r() < 0.25 + wild * 0.5 ? 1 : 0), 2, 4);
  if (room.corners.length && r() < 0.55) { const m = make('corner'); if (m && free(m)) out.push(m); }
  const pool = ['climb', 'calm', 'orbit', 'halo', 'tangle', 'orbit', 'halo', 'climb'];
  const kinds = new Set(out.map(m => m.kind));
  for (let tries = 0; out.length < want && tries < 80; tries++) {
    const kind = pool[Math.floor(r() * pool.length)];
    if (kinds.has(kind) && !(span > 5 && kind === 'orbit' && out.filter(m => m.kind === 'orbit').length < 2)) continue;
    const m = make(kind);
    if (!m || !free(m)) continue;
    if (m.art) used.add(m.art.id);
    out.push(m); kinds.add(kind);
  }
  return out.sort((a, b) => a.s0 - b.s0);
}

// --- one growing tip -------------------------------------------------------------------------------------------------

function walk(room, plan, r, wild, bend) {
  // The physical limit (the LED type's bend, with a margin) for curls and loops; everywhere else gentler, so it reads
  // as a vine and not a kinked cable.
  const step = 0.01, kmax = 1 / (bend * 1.3), kcalm = 1 / Math.max(bend * 1.3, 0.15);
  const meander = layered(r, [[0.85, 1], [0.36, 0.55], [0.16, 0.25]]);
  const drift = layered(r, [[2.6, 0.75], [1.25, 0.45], [0.6, 0.22]]);
  const skip = new Set(plan.filter(m => m.kind === 'halo').map(m => m.art.id));
  const avoid = groups(room.art, skip);
  const window = (s) => plan.find(m => s >= m.s0 && s <= m.s1);
  const top = room.hi;
  // The height it steers for at s: the drift, bent by the motif there.
  const goal = (s, h) => {
    const fl = floorAt(room, s);
    let g = lerp(fl + 0.06, top - 0.02, clamp(0.5 + 0.42 * drift(s), 0, 1));
    if (room.startH != null) g = lerp(room.startH, g, smooth((s - room.from) / 0.5));
    for (const m of plan) {
      if (done.has(m) || m.kind === 'orbit') continue;
      const w = smooth((s - (m.s0 - 0.25)) / 0.25) * (1 - smooth((s - m.s1) / 0.25));
      if (w <= 0) continue;
      let mg = g;
      const f = (s - m.s0) / (m.s1 - m.s0);
      if (m.kind === 'climb') mg = m.up ? lerp(fl + 0.06, top, smooth(f * 1.15)) : lerp(top, fl + 0.06, smooth(f * 1.15));
      else if (m.kind === 'calm') mg = m.high ? top - 0.03 : fl + 0.05;
      else if (m.kind === 'halo') mg = m.at;
      else if (m.kind === 'corner') {
        const d = Math.abs(s - m.c) / Math.max(0.1, (m.s1 - m.s0) / 2);
        mg = m.peak ? lerp(top - 0.01, fl + 0.25, Math.pow(clamp(d, 0, 1), 1.4)) : lerp(fl + 0.1, top - 0.05, Math.pow(clamp(d, 0, 1), 1.2));
      }
      g = lerp(g, mg, w);
    }
    // Round the art in the way: over it or under it, whichever is nearer and has room (climbs go behind instead).
    const m = window(s);
    if (!(m && m.kind === 'climb')) {
      for (let pass = 0; pass < 3; pass++) {
        let moved = false;
        for (const a of avoid) {
          // small frames may be brushed at an edge, as a real vine drapes over a corner (an 'over' crossing)
          const pad = a.small ? -0.02 : 0.045;
          if (s < a.s0 - 0.06 || s > a.s1 + 0.06 || g < a.h0 - pad || g > a.h1 + pad) continue;
          const up = a.h1 + pad + 0.005, down = a.h0 - pad - 0.005;
          const canUp = up <= top, canDown = down >= fl;
          if (!canUp && !canDown) continue;
          g = !canDown || (canUp && Math.abs(up - h) <= Math.abs(down - h)) ? up : down;
          moved = true;
        }
        if (!moved) break;
      }
    }
    if (room.endH != null) g = lerp(g, room.endH, smooth((s - (room.to - 0.5)) / 0.45));   // ends where clicked
    return clamp(g, fl + 0.02, top);
  };

  const done = new Set();
  let s = room.from, th = (r() - 0.5) * 0.5, t = 0;
  let h = room.startH != null ? room.startH : goal(s, (room.lo + top) / 2);
  h = clamp(h, floorAt(room, s), top);
  const line = [[s, h]];
  let orbit = null, curlsLeft = new Map(), clamped = 0;
  const maxLen = (room.to - room.from) * 4 + 4;
  while (s < room.to && t < maxLen) {
    const m = window(s);
    if (!orbit && m && !done.has(m)) {
      if (m.kind === 'orbit') {
        // An ellipse a little wider than the frame: its corners may poke through (woven over and behind).
        const a = m.art, A = ((a.s1 - a.s0) / 2 + m.gap) * 1.1, cs = (a.s0 + a.s1) / 2;
        if (s >= cs - A - 0.03) {
          const ch = (a.h0 + a.h1) / 2;
          const B = Math.max(bend * 1.5, Math.min(((a.h1 - a.h0) / 2 + m.gap) * 1.1, top - ch - 0.005, ch - floorAt(room, cs) - 0.005));
          // Round the way it comes in: arriving above the middle it goes over the top first (clockwise), below it under
          // first, so it joins the loop without a hook.
          orbit = { m, cs, ch, A: Math.max(A, bend * 1.5), B, dir: h > ch ? -1 : 1, swept: 0, last: null, turns: m.turns, t0: t };
        }
      } else if (m.kind === 'tangle') {
        const left = curlsLeft.has(m) ? curlsLeft.get(m) : m.curls;
        const mid = (m.s0 + m.s1) / 2, at = left === m.curls ? mid - (m.curls - 1) * m.curl * 1.4 : mid + m.curl * 1.4;
        if (left > 0 && s >= at) {
          let dir = m.up ? 1 : -1;
          if (h + 2 * m.curl > top) dir = -1; else if (h - 2 * m.curl < floorAt(room, s)) dir = 1;
          const nx = -Math.sin(th) * dir, ny = Math.cos(th) * dir;       // the centre, to the side it turns towards
          orbit = { m, cs: s + nx * m.curl, ch: h + ny * m.curl, A: m.curl, B: m.curl, dir, swept: 0, last: null, turns: 0.92, t0: t };
          curlsLeft.set(m, left - 1);
        }
      }
    }
    let want;
    if (orbit) {
      const o = orbit, x = (s - o.cs) / o.A, y = (h - o.ch) / o.B, n = 2;     // an ellipse: no straight sides
      const gx = Math.sign(x) * Math.abs(x) ** (n - 1) / o.A, gy = Math.sign(y) * Math.abs(y) ** (n - 1) / o.B;
      const tan = o.dir > 0 ? Math.atan2(gx, -gy) : Math.atan2(-gx, gy);
      const e = clamp(1 - (Math.abs(x) ** n + Math.abs(y) ** n) ** (1 / n), -0.6, 0.6);
      want = tan - o.dir * e * 3;
      const ang = Math.atan2(y, x);
      if (o.last != null) o.swept += angDiff(ang, o.last) * o.dir;
      o.last = ang;
      // Out where the loop heads on along the wall (the top going clockwise, the bottom anticlockwise), never past a
      // turn and a half.
      const onward = Math.abs(angDiff(ang, o.dir < 0 ? Math.PI / 2 : -Math.PI / 2)) < 0.6;
      if ((o.swept >= o.turns * 2 * Math.PI - Math.PI / 2 && onward && Math.cos(th) > 0.2) || o.swept > 3 * Math.PI) {
        if (o.m.kind === 'orbit' || !curlsLeft.get(o.m)) done.add(o.m);
        orbit = null;
      }
      // Squeezed (the ceiling or the furniture in the way): give up the loop rather than go round for ever.
      if (orbit && t - o.t0 > 2.2 * Math.PI * Math.max(o.A, o.B) * 1.6) { done.add(o.m); orbit = null; }
    } else {
      const L = 0.28, g = goal(s + L, h);
      const steep = m && m.kind === 'climb' ? 1.05 : m && m.kind === 'corner' ? 0.9 : 0.75;
      want = clamp(Math.atan2(g - h, L), -steep, steep);
    }
    const calm = m && m.kind === 'calm' ? 0.2 : m && m.kind === 'tangle' ? 1.6 : 1;
    const lim = orbit || (m && m.kind === 'tangle') ? kmax : kcalm;
    let k = 5.5 * angDiff(want, th) + (orbit ? 0.15 : 1) * (0.25 + wild) * calm * lim * 0.45 * meander(t);
    // Look ahead at the ceiling and the furniture: bend away in time, never into them.
    const ahead = h + Math.sin(th) * 0.12;
    if (ahead > top && Math.sin(th) > 0) k = Math.min(k, -kmax * 0.9);
    if (ahead < floorAt(room, s + 0.1) && Math.sin(th) < 0) k = Math.max(k, kmax * 0.9);
    k = clamp(k, -lim, lim);
    th += k * step;
    s += Math.cos(th) * step; h += Math.sin(th) * step; t += step;
    const fl = floorAt(room, s);
    if (h > top || h < fl) { clamped += step; h = clamp(h, fl, top); }
    line.push([s, h]);
  }
  return { line, ok: s >= room.to, length: t, clamped };
}

// How tidy a grown tip is (lower is better): art crossed that the plan didn't mean to, scraping the ceiling or the
// furniture, straight vertical runs, too straight or too long overall.
function score(room, plan, w) {
  if (!w.ok) return Infinity;
  const planned = new Set(plan.filter(m => m.art).map(m => m.art.id));
  let over = 0, vertical = 0, run = 0;
  const ln = w.line;
  for (let i = 1; i < ln.length; i++) {
    const [s, h] = ln[i];
    const m = plan.find(x => s >= x.s0 && s <= x.s1);
    if (!(m && (m.kind === 'climb' || m.kind === 'orbit'))) {
      for (const a of room.art) if (!planned.has(a.id) && s > a.s0 && s < a.s1 && h > a.h0 && h < a.h1) { over += 0.01; break; }
    }
    const ds = ln[i][0] - ln[i - 1][0], dh = ln[i][1] - ln[i - 1][1];
    const steep = Math.abs(dh) > 0.94 * Math.hypot(ds, dh);
    run = steep ? run + 0.01 : 0;
    if (run > 0.1) vertical += 0.01;
  }
  const ratio = w.length / (room.to - room.from);
  return over * 3 + vertical * 20 + w.clamped * 1.5 + Math.max(0, 1.15 - ratio) * 3 + Math.max(0, ratio - 2.6);
}

// --- a suggestion ------------------------------------------------------------------------------------------------------

// {points, line, plan, words, patterns, windows, behind, seed, wild, bend}. `wild` 0 (calm) to 1 (lush); `bend` the
// LED type's tightest bend (metres).
export function grow(room, { seed = 1, wild = 0.5, bend = 0.05, tries = 10 } = {}) {
  const r = rng(seed);
  const plan = planMotifs(room, r, wild, bend);
  const grown = [];
  for (let k = 0; k < tries || (!grown.some(g => isFinite(g.score)) && k < tries * 4); k++) {
    const w = walk(room, plan, rng(seed * 7919 + k * 104729 + 13), wild, bend);
    grown.push({ w, score: score(room, plan, w) });
  }
  grown.sort((x, y) => x.score - y.score);
  // The tidiest that bends no tighter than the strip can (where the tip scraped the ceiling or the furniture its line
  // has small corners: smoothed out, only as much as needed); failing that, the gentlest of the best few.
  let pick = null;
  for (const [k, g] of grown.entries()) {
    if (k >= 3 && pick && pick.r >= bend) break;          // the best few; further only while none bends gently enough
    let line = room.flip ? g.w.line.slice().reverse() : g.w.line;
    let points = fitPoints(line, { tol: 0.005, maxPoints: 380 });
    for (let pass = 0; pass < 5 && bendOfPoints(points) < bend * 1.05; pass++) {
      line = smoothLine(resample(line, 0.01), 3 + pass * 2);
      points = fitPoints(line, { tol: 0.005, maxPoints: 380 });
    }
    const r = bendOfPoints(points);
    if (!pick || (r >= bend && pick.r < bend) || (pick.r < bend && r > pick.r)) pick = { line, points, r, score: g.score };
    if (r >= bend) break;
  }
  const { line, points } = pick, bestScore = pick.score;
  if (room.where === 'pick') {                            // ends exactly where he clicked
    const [a, b] = room.flip ? [[room.to, room.endH], [room.from, room.startH]] : [[room.from, room.startH], [room.to, room.endH]];
    points[0] = [Math.round(a[0] * 1000) / 1000, Math.round(a[1] * 1000) / 1000];
    points[points.length - 1] = [Math.round(b[0] * 1000) / 1000, Math.round(b[1] * 1000) / 1000];
  }
  const behind = plan.filter(m => m.kind === 'halo').map(m => m.art.id);
  const windows = plan.filter(m => m.kind === 'climb' || m.kind === 'orbit').map(m => ({ s0: m.s0, s1: m.s1, mode: m.kind === 'climb' ? 'behind' : 'weave' }));
  const patterns = [...new Set(plan.map(m => m.kind === 'corner' ? 'centre-out' : MOTIFS[m.kind].pattern))];
  const centre = (plan.find(m => m.kind === 'corner') || {}).c;
  return { points, line, plan, words: describe(plan), patterns, windows, behind, seed, wild, bend,
           centre: centre ?? (room.from + room.to) / 2, score: bestScore };
}

export function describe(plan) {
  if (!plan.length) return 'A gentle wander along the wall: slow waves and chases read evenly along it.';
  const parts = plan.map(m => m.words);
  const text = parts.join('; ');
  return text.charAt(0).toUpperCase() + text.slice(1) + '.';
}

// Over or behind for each crossing of art on a suggestion, from where the plan put it: behind (off) the pieces it
// slips behind and those a climb passes, woven (over and lit, behind and off...) round a loop, and behind elsewhere
// too, since behind is the default (no entry). `cross`: vine.js layout's crossings, `c`: its curve.
export function suggestedArt(sug, cross, c) {
  const art = {};
  let k = 0;
  for (const x of cross) {
    const mid = c[Math.floor((x.i0 + x.i1) / 2)] || [0, 0];
    const win = sug.windows.find(w => mid[0] >= w.s0 && mid[0] <= w.s1);
    if (sug.behind.includes(x.art.id) || (win && win.mode === 'behind')) art[x.key] = 'behind';
    else if (win && win.mode === 'weave') art[x.key] = (k++ % 2) ? 'behind' : 'over';
  }
  return art;
}

// --- tendrils: the fake vine's unlit decoration -------------------------------------------------------------------------
//
// Short curling side shoots and the odd leaf along a curve (samples from vinekit curve()), drawn faintly in the room
// to show the look of a fake vine with the strip running through it. The LED run itself stays one line: a strip can't
// branch. Follows the curve, so they move with it when he reshapes it. Each: a list of [s, h].
export function tendrils(c, seed = 1, { H = 2, every = 0.32 } = {}) {
  if (c.length < 10) return [];
  const r = rng(seed), out = [];
  let along = 0, next = every * (0.4 + r() * 0.8), side = r() < 0.5 ? 1 : -1;
  for (let j = 1; j < c.length - 3; j++) {
    along += Math.hypot(c[j][0] - c[j - 1][0], c[j][1] - c[j - 1][1]);
    if (along < next) continue;
    next = along + every * (0.55 + r() * 0.9);
    side = r() < 0.75 ? -side : side;
    const a = c[Math.max(0, j - 2)], b = c[Math.min(c.length - 1, j + 2)];
    const th0 = Math.atan2(b[1] - a[1], b[0] - a[0]);
    if (r() < 0.35) {                                   // a leaf: a pointed oval off the vine
      const th = th0 + side * (0.6 + r() * 0.5), len = 0.035 + r() * 0.035, wdt = len * 0.32;
      const leaf = [];
      for (let q = 0; q <= 16; q++) {
        const f = q <= 8 ? q / 8 : (16 - q) / 8, sgn = q <= 8 ? 1 : -1;
        const x = f * len, y = sgn * Math.sin(Math.PI * f) * wdt;
        leaf.push([c[j][0] + x * Math.cos(th) - y * Math.sin(th), c[j][1] + x * Math.sin(th) + y * Math.cos(th)]);
      }
      out.push(leaf);
      continue;
    }
    let th = th0 + side * (0.45 + r() * 0.5), s = c[j][0], h = c[j][1];
    const len = 0.06 + r() * 0.13, k0 = side * (6 + r() * 8), line = [[s, h]];
    for (let d = 0; d < len; d += 0.005) {
      const f = d / len;
      th += k0 * (1 + 3.5 * f * f) * 0.005;
      s += Math.cos(th) * 0.005; h += Math.sin(th) * 0.005;
      if (h > H - 0.02 || h < 0.05) break;
      line.push([s, h]);
    }
    if (line.length > 3) out.push(line);
  }
  return out;
}

// For the tests and the page: the tightest bend of a suggestion as the room would draw it.
export function bendOfPoints(points) { return tightest(curve(points, true)).r; }
