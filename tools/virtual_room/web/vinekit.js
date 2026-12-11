// The vine's planning kit: the kinds of LED it could be built from (spacing, look, voltage, power), where a path
// crosses framed art (over the frame or hidden behind it), the picks, the curve through a path's points, a freehand stroke
// made into points, and the eraser. Suggest (the vine grower) is vinegrow.js.
// Pure functions on the walls unrolled flat (s along the walls, h up): vine.js draws what these work out.

// --- LED types -------------------------------------------------------------------------------------------------------
//
// Typical figures for each kind (a strip's own sheet wins: they vary by maker). w_led: watts per LED (or per section)
// at full white; w_metre: watts per metre for strips sold that way. feed_every: the longest run between power feeds
// before the far end visibly dims (the usual advice for that voltage and density). look: how the 3D view draws it:
// 'dots' (separate points of light), 'line' (a continuous line changing colour in sections), 'neon' (a soft
// diffused tube). bend: the tightest bend along the wall it takes without creasing (metres, radius). On a wall a strip
// bends sideways: flat pixel and COB strips manage that in gentle curves (tighter needs an S-shape strip or a fold),
// side-bend neon flex only gently, pixels on wire almost anywhere.
export const LED_TYPES = {
  pixel30: { name: 'Pixel strip, 30 per metre (5 V)', chip: 'WS2812B', per_metre: 30, volts: 5, w_led: 0.3,
             look: 'dots', size_mm: 5, glow: 0.45, feed_every: 3, bend: 0.05, per_metres: [30] },
  pixel60: { name: 'Pixel strip, 60 per metre (5 V)', chip: 'WS2812B', per_metre: 60, volts: 5, w_led: 0.3,
             look: 'dots', size_mm: 5, glow: 0.4, feed_every: 2, bend: 0.05, per_metres: [60] },
  pixel144: { name: 'Pixel strip, 144 per metre (5 V)', chip: 'WS2812B', per_metre: 144, volts: 5, w_led: 0.25,
              look: 'dots', size_mm: 4, glow: 0.35, feed_every: 1, bend: 0.06, per_metres: [144],
              note: 'Too much current at full white for its thin copper: limit brightness in WLED.' },
  cob: { name: 'COB strip, addressable (24 V)', chip: 'FCOB WS2811', per_metre: 36, volts: 24, w_metre: 10,
         look: 'line', size_mm: 4, glow: 0.35, feed_every: 5, bend: 0.04, per_metres: [36],
         note: 'A seamless line with no dots; colour changes in sections of about 3 cm.' },
  cove: { name: 'Hidden strip: 5 mm COB in the dark stem (12 V)', chip: 'COB WS2812, 160 per metre', per_metre: 160,
          volts: 12, w_metre: 10, look: 'cove', size_mm: 5, glow: 0.2, feed_every: 5, bend: 0.06, per_metres: [160],
          note: 'In a slim dark stem facing the wall: you see soft light on the wall either side of it, never the LEDs.' },
  rgbw: { name: 'RGBW pixel strip, 60 per metre (5 V)', chip: 'SK6812 RGBW', per_metre: 60, volts: 5, w_led: 0.4,
          look: 'dots', size_mm: 5, glow: 0.4, feed_every: 2, bend: 0.05, per_metres: [30, 60, 144], white: true,
          note: 'A real white LED in each pixel: cleaner whites and pastels.' },
  rgbww: { name: 'RGB + warm and cool white (24 V)', chip: 'WS2805 RGBCCT', per_metre: 60, volts: 24, w_metre: 19,
           look: 'dots', size_mm: 5, glow: 0.4, feed_every: 5, bend: 0.06, per_metres: [60], white: true,
           note: 'Warm and cool white LEDs in each pixel: any white from candle to daylight.' },
  neon: { name: 'Neon flex, addressable (24 V)', chip: 'WS2811 in silicone', per_metre: 20, volts: 24, w_metre: 10,
          look: 'neon', size_mm: 12, glow: 0.6, feed_every: 5, bend: 0.1, per_metres: [10, 20],
          note: 'A soft glowing tube: side-bend neon bends gently only (about 10 cm round), cut only at its marks.' },
  fairy: { name: 'Fairy or bullet pixels on wire (5 V)', chip: 'WS2811 string', per_metre: 10, volts: 5, w_led: 0.25,
           look: 'dots', size_mm: 8, glow: 0.55, feed_every: 5, bend: 0.03, per_metres: [3, 4, 5, 6, 8, 10, 12, 15],
           note: 'Single pixels on thin wire, easy to hide in moss; set the spacing to the string\'s.' },
  custom: { name: 'Your own (set by hand)', chip: 'WS2812B-like', volts: 5, w_led: 0.3, look: 'dots', feed_every: 2, bend: 0.05 },
};
export const TYPE_ORDER = ['pixel30', 'pixel60', 'pixel144', 'cob', 'cove', 'rgbw', 'rgbww', 'neon', 'fairy', 'custom'];
export const SHOW_LEVEL = 0.3;          // a typical show: about a third of full white on average (most of it dimmer)

export function typeOf(set) { return LED_TYPES[set.type] || LED_TYPES.custom; }
export function bendOf(set) { return typeOf(set).bend || 0.05; }

// What a path's strip draws: watts and amps at full white and at a typical show, the supply, and where power goes in.
export function power(set, n, length) {
  const t = typeOf(set);
  const fullW = t.w_metre ? t.w_metre * length * (set.per_metre || t.per_metre) / t.per_metre : t.w_led * n;
  const feeds = length <= t.feed_every / 2 ? 1 : Math.ceil(length / t.feed_every) + 1;
  return {
    type: t, volts: t.volts, fullW, fullA: fullW / t.volts, showW: fullW * SHOW_LEVEL, showA: fullW * SHOW_LEVEL / t.volts,
    feeds, extraFeeds: Math.max(0, feeds - 2),
  };
}

export function feedWords(p, length) {
  if (p.feeds <= 1) return `Power in at one end is enough (${length.toFixed(1)} m of ${p.volts} V).`;
  const every = p.type.feed_every;
  if (p.extraFeeds === 0) return `Power in at both ends (runs over ${(every / 2).toFixed(1)} m of ${p.volts} V dim at the far end).`;
  return `Power in at both ends and ${p.extraFeeds} more along it, about every ${every} m (${p.volts} V).`;
}

// --- framed art the vine crosses -------------------------------------------------------------------------------------

// The flat art on the walls as rectangles on the unrolled walls, boxes that touch (a painting in two parts) as one.
// Each: {id (its name as a slug: 'murge-print'), what, s0, s1, h0, h1, seg}.
export function artOf(run, extras) {
  const boxes = [];
  (extras || []).forEach((b, k) => {
    if (Math.min(b.w, b.d) > 0.05) return;
    for (const g of run.segs) {
      const dist = (b.x - g.a[0]) * g.n[0] + (b.y - g.a[1]) * g.n[1];
      if (dist < -0.01 || dist > 0.08) continue;
      const u = (b.x - g.a[0]) * g.dir[0] + (b.y - g.a[1]) * g.dir[1], half = (Math.abs(g.dir[0]) > 0.5 ? b.w : b.d) / 2;
      boxes.push({ k, what: artName(b.what), s0: g.s0 + u - half, s1: g.s0 + u + half, h0: b.from || 0, h1: (b.from || 0) + b.h,
                   seg: g.id, out: dist + (Math.abs(g.n[0]) > 0.5 ? b.w : b.d) / 2 });
      break;
    }
  });
  const art = [];
  for (const b of boxes) {
    const touch = art.find(a => a.seg === b.seg && b.s0 <= a.s1 + 0.02 && b.s1 >= a.s0 - 0.02 && b.h0 <= a.h1 + 0.02 && b.h1 >= a.h0 - 0.02);
    if (touch) {
      Object.assign(touch, { s0: Math.min(touch.s0, b.s0), s1: Math.max(touch.s1, b.s1), h0: Math.min(touch.h0, b.h0),
                             h1: Math.max(touch.h1, b.h1), out: Math.max(touch.out, b.out) });
    } else {
      let id = slug(b.what), k = 2;              // its name, so editing room_model.json never moves a choice
      while (art.some(x => x.id === id)) id = `${slug(b.what).slice(0, 36)}-${k++}`;
      art.push({ id, ...b });
    }
  }
  return art;
}

function slug(t) { return t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'art'; }

function artName(what) {
  return String(what || 'art').replace(/\s*\(photo\)\s*$/, '').replace(/^(DJ|dining) wall:\s*/i, '')
    .replace(/,\s*(yellow top|black bottom)$/i, '');
}

function inside(a, s, h, pad = 0) { return s >= a.s0 - pad && s <= a.s1 + pad && h >= a.h0 - pad && h <= a.h1 + pad; }

// Where a curve (points on the unrolled walls, in order) crosses art: [{key, art, i0, i1}] by sample index. key is the
// art's id, with .2, .3 for a second or third crossing of the same piece. `wrapS` brings s into the room's range.
export function crossings(curvePts, art, wrapS) {
  const out = [], seen = {};
  let cur = null;
  curvePts.forEach(([s, h], i) => {
    const w = wrapS(s);
    const a = art.find(x => inside(x, w, h));
    if (cur && a === cur.art) { cur.i1 = i; return; }
    if (cur) { out.push(cur); cur = null; }
    if (a) {
      seen[a.id] = (seen[a.id] || 0) + 1;
      cur = { key: seen[a.id] > 1 ? `${a.id}.${seen[a.id]}` : a.id, art: a, i0: i, i1: i };
    }
  });
  if (cur) out.push(cur);
  return out;
}

// A path's chosen crossings (path.picks: {key: {mode, why}}, picked from the room photos) as its art map; behind is
// the default, so only the over ones need saying.
export function picksArt(path) {
  const art = {};
  for (const [k, v] of Object.entries((path && path.picks) || {})) if (v && v.mode === 'over') art[k] = 'over';
  return art;
}

// --- the curve through a path's points --------------------------------------------------------------------------------

// Centripetal Catmull-Rom through the points (no loops or overshoot at sharp turns), or straight lines. Samples about
// every centimetre; out.stretch[j] is the drawn point sample j's stretch starts at.
export function curve(pts, smooth = true) {
  if (pts.length < 2) { const o = pts.map(p => [p[0], p[1]]); o.stretch = o.map(() => 0); return o; }
  const out = [[pts[0][0], pts[0][1]]];
  out.stretch = [0];
  const P = (i) => {
    if (i < 0) return [2 * pts[0][0] - pts[1][0], 2 * pts[0][1] - pts[1][1]];
    if (i >= pts.length) { const a = pts[pts.length - 1], b = pts[pts.length - 2]; return [2 * a[0] - b[0], 2 * a[1] - b[1]]; }
    return pts[i];
  };
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = P(i - 1), p1 = P(i), p2 = P(i + 1), p3 = P(i + 2);
    const n = Math.max(2, Math.min(240, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 0.01)));
    const d = (p, q) => Math.max(1e-4, Math.sqrt(Math.hypot(q[0] - p[0], q[1] - p[1])));
    const t1 = d(p0, p1), t2 = t1 + d(p1, p2), t3 = t2 + d(p2, p3);
    const L = (p, q, ta, tb, t) => [((tb - t) * p[0] + (t - ta) * q[0]) / (tb - ta), ((tb - t) * p[1] + (t - ta) * q[1]) / (tb - ta)];
    for (let k = 1; k <= n; k++) {
      const f = k / n;
      out.stretch.push(i);
      if (!smooth) { out.push([p1[0] + (p2[0] - p1[0]) * f, p1[1] + (p2[1] - p1[1]) * f]); continue; }
      const t = t1 + (t2 - t1) * f;
      const A1 = L(p0, p1, 0, t1, t), A2 = L(p1, p2, t1, t2, t), A3 = L(p2, p3, t2, t3, t);
      const B1 = L(A1, A2, 0, t2, t), B2 = L(A2, A3, t1, t3, t);
      out.push(L(B1, B2, t1, t2, t));
    }
  }
  return out;
}

// --- a freehand stroke made into a path ------------------------------------------------------------------------------
//
// A stroke is the pointer's every place on the walls as it was dragged: hundreds of points with the hand's jitter in
// them. Made into a path in three steps: (1) resampled every centimetre along its length (a slow stretch and a fast
// one count the same), (2) lightly smoothed (a Gaussian about 3 cm wide; the ends stay where they were drawn), (3)
// the fewest points whose smooth curve stays within a centimetre or two of it (Ramer-Douglas-Peucker, checked against
// the Catmull-Rom curve the room draws). The points land at the bends, where he would grab them to reshape it.

export function resample(raw, step = 0.01) {
  const pts = raw.filter((p, i) => i === 0 || Math.hypot(p[0] - raw[i - 1][0], p[1] - raw[i - 1][1]) > 1e-6);
  if (pts.length < 2) return pts.map(p => [p[0], p[1]]);
  const out = [[pts[0][0], pts[0][1]]];
  let j = 0, along = 0;
  const total = pts.slice(1).reduce((a, p, i) => a + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0);
  const n = Math.max(1, Math.round(total / step)), each = total / n;
  for (let k = 1; k < n; k++) {
    const at = k * each;
    while (j < pts.length - 2 && along + Math.hypot(pts[j + 1][0] - pts[j][0], pts[j + 1][1] - pts[j][1]) < at) {
      along += Math.hypot(pts[j + 1][0] - pts[j][0], pts[j + 1][1] - pts[j][1]); j++;
    }
    const L = Math.hypot(pts[j + 1][0] - pts[j][0], pts[j + 1][1] - pts[j][1]) || 1e-9, f = Math.min(1, (at - along) / L);
    out.push([pts[j][0] + (pts[j + 1][0] - pts[j][0]) * f, pts[j][1] + (pts[j + 1][1] - pts[j][1]) * f]);
  }
  out.push([pts[pts.length - 1][0], pts[pts.length - 1][1]]);
  return out;
}

// A Gaussian of `sigma` samples, narrowed near the ends so they stay put (no shrinking back from where he lifted).
export function smoothLine(pts, sigma = 2.5) {
  const n = pts.length, R = Math.ceil(sigma * 3);
  if (n < 3 || sigma <= 0) return pts.map(p => [p[0], p[1]]);
  const out = [[pts[0][0], pts[0][1]]];
  for (let i = 1; i < n - 1; i++) {
    const r = Math.min(R, i, n - 1 - i);
    let s = 0, h = 0, w = 0;
    for (let k = -r; k <= r; k++) { const g = Math.exp(-(k * k) / (2 * sigma * sigma)); s += pts[i + k][0] * g; h += pts[i + k][1] * g; w += g; }
    out.push([s / w, h / w]);
  }
  out.push([pts[n - 1][0], pts[n - 1][1]]);
  return out;
}

function rdp(pts, tol) {
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let best = -1, bd = tol;
    for (let i = a + 1; i < b; i++) {
      const d = segDist(pts[i], pts[a], pts[b]);
      if (d > bd) { bd = d; best = i; }
    }
    if (best >= 0) { keep[best] = 1; stack.push([a, best], [best, b]); }
  }
  return pts.filter((_, i) => keep[i]);
}

function segDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}

// The furthest any of `line` lies from the curve through `pts` (both on the walls, metres).
export function deviation(line, pts) {
  const c = curve(pts, true);
  let worst = 0, j = 0;
  for (const p of line) {
    // the curve runs the same way as the line: search near the last match, then widen if needed
    let bd = Infinity, bj = j;
    for (let k = Math.max(0, j - 40); k < Math.min(c.length - 1, j + 400); k++) {
      const d = segDist(p, c[k], c[k + 1]);
      if (d < bd) { bd = d; bj = k; }
    }
    j = bj; worst = Math.max(worst, bd);
  }
  return worst;
}

// The points for a path from a dense line: within `tol` of it (metres), at most `maxPoints`.
export function fitPoints(line, { tol = 0.01, maxPoints = 400 } = {}) {
  if (line.length < 3) return line.map(([s, h]) => [round3(s), round3(h)]);
  let t = tol, pts = rdp(line, t);
  for (let tries = 0; tries < 6 && pts.length > 2 && deviation(line, pts) > tol * 1.5; tries++) { t *= 0.7; pts = rdp(line, t); }
  while (pts.length > maxPoints) { t *= 1.5; pts = rdp(line, t); }
  return pts.map(([s, h]) => [round3(s), round3(h)]);
}

// A freehand stroke as a path's points.
export function fitStroke(raw, { smooth = 3, tol = 0.012, maxPoints = 400 } = {}) {
  const even = resample(raw, 0.01);
  if (even.length < 2) return even.map(([s, h]) => [round3(s), round3(h)]);
  return fitPoints(smoothLine(even, smooth), { tol, maxPoints });
}

function round3(v) { return Math.round(v * 1000) / 1000; }

// --- the eraser ------------------------------------------------------------------------------------------------------
//
// What is left of a path once the samples marked `gone` along its curve (from curve()) are rubbed out: one list of
// points per piece left (none if it is all gone, two or more if the eraser went through the middle). Each piece keeps
// the path's own points that fall in it, and a new end point where it was cut, so the rest of it doesn't move.
export function cutRuns(pts, c, gone, minLen = 0.03) {
  if (!gone.some(Boolean)) return null;
  if (pts.length < 2) return [];
  const at = new Array(pts.length).fill(-1);
  at[0] = 0;
  for (let j = 1; j < c.length; j++) at[c.stretch[j] + 1] = j;     // point i+1 is the last sample of stretch i
  const runs = [];
  let a = -1;
  for (let j = 0; j <= c.length; j++) {
    const keep = j < c.length && !gone[j];
    if (keep && a < 0) a = j;
    if (!keep && a >= 0) { runs.push([a, j - 1]); a = -1; }
  }
  const out = [];
  for (const [a0, b0] of runs) {
    let len = 0;
    for (let j = a0 + 1; j <= b0; j++) len += Math.hypot(c[j][0] - c[j - 1][0], c[j][1] - c[j - 1][1]);
    if (len < minLen) continue;
    const list = [];
    const push = (p) => { const q = list[list.length - 1]; if (!q || Math.hypot(q[0] - p[0], q[1] - p[1]) > 0.005) list.push([round3(p[0]), round3(p[1])]); };
    if (!at.includes(a0)) push(c[a0]);
    pts.forEach((p, i) => { if (at[i] >= a0 && at[i] <= b0) push(p); });
    if (!at.includes(b0)) push(c[b0]);
    if (list.length >= 2) out.push(list);
  }
  return out;
}

// --- bends ------------------------------------------------------------------------------------------------------------

// The tightest bend along a curve (samples about a centimetre apart): its radius (metres) and where.
export function tightest(c, span = 3) {
  let best = { r: Infinity, at: -1 };
  for (let j = span; j < c.length - span; j++) {
    const a = c[j - span], b = c[j], d = c[j + span];
    const ab = Math.hypot(b[0] - a[0], b[1] - a[1]), bd = Math.hypot(d[0] - b[0], d[1] - b[1]), ad = Math.hypot(d[0] - a[0], d[1] - a[1]);
    const cross = Math.abs((b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]));
    if (ab < 0.005 || bd < 0.005) continue;
    const r = cross < 1e-12 ? Infinity : (ab * bd * ad) / (2 * cross);
    if (r < best.r) best = { r, at: j };
  }
  return best;
}

// --- the walls as one strip round the room -------------------------------------------------------------------------

// kitchenend: only in designs saved before the kitchen's far wall ran straight on into the hallway (17 Nov 2026).
export const WALL_NAMES = { tv: 'TV wall', dj: 'DJ wall', dining: 'Dining wall', kitchenback: 'Kitchen back wall',
  kitchen: 'Kitchen far wall', kitchenend: 'Kitchen end, by the hallway', hallfar: 'Hallway, kitchen side',
  hallend: 'Hallway end wall', hallnear: 'Hallway, panel-box side', tiger: 'Tiger wall', jog: 'Jog by the bookshelf' };

// The walls as one strip round the room (room_model.json outline): the TV wall from its left corner first, then on
// round the DJ wall, the back wall (the dining wall to the counter, then the kitchen's), the kitchen's far wall and on
// in the same line down the hallway's kitchen side, the hallway's end and panel-box side, and back by the tiger wall. A point is (s, h): how far along the strip, how high.
export function wallRun(info) {
  const H = info.model.ceiling.height, ring = info.model.outline.walls;
  const names = { ...WALL_NAMES };
  for (const [id, w] of Object.entries(info.model.walls || {})) if (w && w.name) names[id] = w.name;
  const corners = ring.map(([id, a], i) => [id, a, ring[(i + 1) % ring.length][1]]);
  let s0 = 0;
  const segs = corners.map(([id, a, b]) => {
    const dx = b[0] - a[0], dz = b[1] - a[1], len = Math.hypot(dx, dz);
    const seg = { id, name: names[id] || id, a, b, len, s0, dir: [dx / len, dz / len], n: [-dz / len, dx / len] };
    s0 += len;
    return seg;
  });
  // Flat art on each wall (frames, paintings: room_model.json extras): a vine crossing one lies on its front.
  for (const b of ((info.model.extras || {}).list || [])) {
    if (Math.min(b.w, b.d) > 0.05) continue;
    for (const g of segs) {
      const dist = (b.x - g.a[0]) * g.n[0] + (b.y - g.a[1]) * g.n[1];
      if (dist < -0.01 || dist > 0.08) continue;
      const u = (b.x - g.a[0]) * g.dir[0] + (b.y - g.a[1]) * g.dir[1], half = (Math.abs(g.dir[0]) > 0.5 ? b.w : b.d) / 2;
      (g.bumps ||= []).push({ u0: u - half, u1: u + half, h0: b.from || 0, h1: (b.from || 0) + b.h,
                               out: dist + (Math.abs(g.n[0]) > 0.5 ? b.w : b.d) / 2 });
    }
  }
  const run = { segs, P: s0, H, byId: Object.fromEntries(segs.map(g => [g.id, g])) };
  run.art = artOf(run, (info.model.extras || {}).list);
  return run;
}

// --- carrying a design onto redrawn walls ----------------------------------------------------------------------------

// The walls as they were drawn before 17 Nov 2026 (main's wallRun then: a 4.5 m TV wall, the 4.216 m DJ wall, the
// 2.946 m dining wall, the kitchen 1.15 deep from 0.9 m: its back wall 4.5 - 2.946 + 1.15, its far wall 4.216 - 0.9,
// its end wall, and the left wall 0.9 back to the TV wall): a design saved without its own run was drawn round these.
export const LEGACY_RUN = [['tv', 4.5], ['dj', 4.216], ['dining', 2.946], ['kitchenback', 2.704], ['kitchen', 3.316],
                           ['kitchenend', 1.15], ['left', 0.9]];
const GONE_TO = { left: 'tiger' };     // a wall that went, and the one that stands about where it was

// The design's walls the same as these? (ids and lengths, to the millimetre)
export function sameRun(from, run) {
  return from.length === run.segs.length && from.every(([id, len], i) => run.segs[i].id === id && Math.abs(run.segs[i].len - len) < 0.001);
}

// Where a point drawn round earlier walls (`from`: [[id, length]...]) lands on these: on the same wall, the same
// distance from its start (the photos and art are measured from there), kept on the wall. The old TV wall's points move
// as its photo did (its left corner was at 0.488 and the photo 6% long: room-json-corrections, 17 Nov); the old left
// wall lands on the tiger wall, stretched to fit. A wall these walls don't have at all (the old kitchen's end wall, and
// the step-in wall by the hallway that went on 17 Nov): the nearest one along the strip that they do (`lost` true).
// Returns {s, seg (index in run.segs), was (index in from), lost}.
export function carryPoint(from, run, s) {
  const P = from.reduce((t, [, len]) => t + len, 0);
  const turns = Math.floor(s / P), w = s - turns * P;
  let i = 0, s0 = 0;
  while (i < from.length - 1 && w >= s0 + from[i][1]) { s0 += from[i][1]; i++; }
  const [id, len] = from[i], u = w - s0;
  const at = (g, v) => ({ s: turns * run.P + g.s0 + Math.max(0, Math.min(g.len, v)), seg: run.segs.indexOf(g), was: i });
  const g = run.byId[id] || run.byId[GONE_TO[id]];
  if (g) {
    let v = u;
    if (!run.byId[id]) v = u * g.len / len;
    else if (id === 'tv' && from === LEGACY_RUN) v = (u - 0.488) * 0.939;
    return { ...at(g, v), lost: false };
  }
  // Not a wall here: the nearest wall along the old strip that is, at its near end.
  let back = u, fwd = len - u;
  for (let k = 1; k < from.length; k++) {
    const bi = (i - k + from.length) % from.length, fi = (i + k) % from.length;
    const gb = run.byId[from[bi][0]], gf = run.byId[from[fi][0]];
    if (gb && (!gf || back <= fwd)) return { ...at(gb, gb.len), lost: true };
    if (gf) return { ...at(gf, 0), lost: true };
    back += from[bi][1]; fwd += from[fi][1];
  }
  return { s, seg: 0, was: i, lost: true };
}

// Whether two walls of a run meet (the same wall, or one runs on from the other, round the corner at the end too).
function touching(n, a, b) { return a === b || (a + 1) % n === b || (b + 1) % n === a; }

// A whole design drawn round `saved` walls (undefined: before 17 Nov, LEGACY_RUN) carried onto `run`'s. Each point as
// carryPoint; where two neighbouring points were on walls that met and land on walls that don't (the old kitchen's end
// wall ran into the left wall; here the hallway lies between them), the path is cut there into two, so it never gains
// metres of LEDs along walls it was never drawn on. Said in words in `notes`. Nothing moves when the walls are the same.
export function carryDesign(saved, run, paths, maxPaths = 50) {
  const from = Array.isArray(saved) && saved.length ? saved : LEGACY_RUN;
  if (sameRun(from, run)) return { paths, notes: [] };
  const notes = [], out = [], lost = {}, n = run.segs.length, m = from.length;
  for (const p of paths) {
    const pts = (p.wall_points || []).map(([s, h]) => ({ ...carryPoint(from, run, s), h }));
    const pieces = [[]];
    pts.forEach((q, k) => {
      const prev = pts[k - 1];
      if (prev && touching(m, prev.was, q.was) && !touching(n, prev.seg, q.seg)) pieces.push([]);
      pieces.at(-1).push(q);
    });
    // A piece left with no length (all of it on a wall that's gone, squeezed onto one spot) is left out, said in words.
    const flat = (pc) => pc.every(q => q.lost && Math.abs(q.s - pc[0].s) < 0.001);
    const real = pieces.filter(pc => !flat(pc));
    const dropped = real.length ? pieces.filter(flat) : [];
    for (const pc of dropped) {
      const ids = [...new Set(pc.map(q => from[q.was][0]))].join(', ');
      notes.push(`${p.name}: ${pc.length} point${pc.length > 1 ? 's' : ''} on a wall the room no longer has (${ids}) had no wall to go to and ${pc.length > 1 ? 'are' : 'is'} left out.`);
    }
    for (const pc of real.length ? real : pieces) for (const q of pc) if (q.lost) lost[from[q.was][0]] = (lost[from[q.was][0]] || 0) + 1;
    const kept = (real.length ? real : pieces).map(pc => pc.map(q => [q.s, q.h]))
      .filter((pc, _, all) => pc.length > 1 || all.length === 1);
    if (kept.length > 1 && out.length + kept.length + (paths.length - paths.indexOf(p) - 1) > maxPaths) {
      notes.push(`${p.name} crosses where the walls have changed and would need cutting in two, but the design is full (${maxPaths} paths): check it.`);
      out.push({ ...p, wall_points: kept.flat() });
      continue;
    }
    kept.forEach((wp, k) => out.push({ ...p, name: k ? `${p.name} (${k + 1})` : p.name, wall_points: wp }));
    if (kept.length > 1) notes.push(`${p.name} crossed a corner that isn't there any more (the hallway is between those walls now), so it is cut into ${kept.length} paths.`);
  }
  for (const [id, k] of Object.entries(lost)) notes.push(`${k} point${k > 1 ? 's were' : ' was'} on a wall the room no longer has (${id}): moved to the nearest wall.`);
  return { paths: out, notes };
}

// --- moving a design with its wall photos -----------------------------------------------------------------------------

// Where the wall photos were when a design saved without `placed` was drawn (before 27 Nov 2026). Along the DJ and
// dining walls, its points sat where the 25 Nov taped fit (stretch and shift: 1.0127, -0.127 m and 0.9772, -0.002 m)
// put the frames they were drawn round; up every wall, where the photo was drawn from the floor to its height then.
export const LEGACY_PLACED = {
  tv: { left: 0, width: 3.445, bottom: 0, height: 2.108 },
  dj: { left: -0.127, width: 4.216 * 1.0127, bottom: 0, height: 2.139 },
  dining: { left: -0.002, width: 2.946 * 0.9772, bottom: 0, height: 2.108 },
  kitchenback: { left: 0, width: 2.973, bottom: -0.047, height: 2.155 },
};

const SAME_PLACE = 1e-4;       // m: places this close are the same (wallfit.py SAME)
const smoothstep = (t) => { t = Math.max(0, Math.min(1, t)); return t * t * (3 - 2 * t); };

// A design's points moved with the wall photos they were drawn over: each photographed wall whose photo has moved
// since (from: the places then, by wall; now: the places now; walls with no `from` keep their points). Up the wall a
// point moves as the photo did. Along it, the same, except towards a corner a path turns: the corner is the room's,
// not the photo's, so there the move fades to nothing over the stretch between the corner and the nearest frame on
// that wall (`frames`: by wall, [u0, u1] along the wall in the old place). Returns {paths, moved: [wall ids]}.
export function reflowDesign(run, paths, from, now, frames = {}) {
  const moved = run.segs.filter(g => from[g.id] && now[g.id] &&
    ['left', 'width', 'bottom', 'height'].some(k => Math.abs(from[g.id][k] - now[g.id][k]) > SAME_PLACE));
  if (!moved.length) return { paths, moved: [] };
  const segOf = (s) => { const w = ((s % run.P) + run.P) % run.P; return run.segs.find(g => w >= g.s0 - 1e-9 && w <= g.s0 + g.len + 1e-9); };
  // the corners a path turns: [wall index, 'start' | 'end']
  const turned = new Set();
  for (const p of paths) {
    const pts = p.wall_points || [];
    for (let k = 1; k < pts.length; k++) {
      const a = run.segs.indexOf(segOf(pts[k - 1][0])), b = run.segs.indexOf(segOf(pts[k][0])), n = run.segs.length;
      if (a === b || a < 0 || b < 0) continue;
      if ((a + 1) % n === b) { turned.add(`${a}:end`); turned.add(`${b}:start`); }
      else if ((b + 1) % n === a) { turned.add(`${b}:end`); turned.add(`${a}:start`); }
    }
  }
  const move = (s, h) => {
    const g = segOf(s);
    if (!g || !moved.includes(g)) return [s, h];
    const i = run.segs.indexOf(g), P0 = from[g.id], P1 = now[g.id];
    const u = s - Math.floor(s / run.P) * run.P - g.s0;
    let du = P1.left + (u - P0.left) / P0.width * P1.width - u;
    const fr = frames[g.id] || [];
    const lo = fr.length ? Math.min(...fr.map(f => f[0])) : g.len / 2, hi = fr.length ? Math.max(...fr.map(f => f[1])) : g.len / 2;
    if (turned.has(`${i}:start`) && u < lo) du *= lo > 0 ? smoothstep(u / lo) : 1;
    if (turned.has(`${i}:end`) && u > hi) du *= hi < g.len ? smoothstep((g.len - u) / (g.len - hi)) : 1;
    const u2 = Math.max(0, Math.min(g.len, u + du));
    const h2 = Math.max(0, Math.min(run.H, P1.bottom + (h - P0.bottom) / P0.height * P1.height));
    return [s - u + u2, h2];
  };
  return { paths: paths.map(p => ({ ...p, wall_points: (p.wall_points || []).map(([s, h]) => move(s, h)) })),
           moved: moved.map(g => g.id) };
}
