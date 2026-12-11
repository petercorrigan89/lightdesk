// The vine: Peter's design for addressable LEDs winding across his walls, drawn in the virtual room before anything
// is bought, and played by the desk's light bar effects.
//
// Where things are: the room's walls are one strip round the room, `s` metres from the TV wall's left corner (TV wall,
// DJ wall, dining wall, the kitchen's walls, the left wall), with `h` the height. A path is a list of points (s, h);
// the curve between them is worked out on the walls unrolled flat, so a path carries round a corner the way a strip
// folds round it, and its length is the strip's real length. LEDs sit at even steps along that length.
//
// What it plays: what the desk sends the vine (the light in lights.json that "runs_along" the vine), each pixel where
// the vine's pixel map puts it (lightdesk/vinemap.json, made from this design by vinemap.py: which path each output
// runs along, from which end, at 16 pixels a metre). A drawn LED shows the desk pixel at its place along its path; a
// path no output runs along, or a desk without the vine, stays dark.
//
// Art: where a path crosses framed art it runs behind the frame by default (hidden, and those LEDs off, as if they
// weren't there: the strip is still whole and counted) or over it (lit, in front), chosen crossing by crossing
// (path.art). The LED type (vinekit.js LED_TYPES) sets the spacing, the look (dots, a continuous line, a neon tube, or
// the hidden strip: the LEDs in a slim dark stem facing the wall, so you see the stem and the wall lit either side of
// it, never the LEDs) and the power figures.
//
// Saved (server: design.py) to Documents\LightDesk\virtual-room\design\vine.json with every LED's place.

import * as THREE from 'three';
import { crossings, typeOf, curve, tightest, bendOf, fitStroke, cutRuns, wallRun, carryDesign, reflowDesign, LEGACY_PLACED } from './vinekit.js';
export { wallRun, WALL_NAMES, LEGACY_RUN, carryDesign } from './vinekit.js';
import { tendrils } from './vinegrow.js';

const OFF = 0.012;            // LEDs and the drawn line sit this far off the wall (metres)
const LED_MA = 20;            // WS2812: about 20 mA per colour at full, so 60 mA at full white, at 5 V
const IDLE_MA = 1;            // ... and about 1 mA each when dark
export const DENSITIES = [1, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30, 48, 60, 96, 144];   // LEDs per metre
const DEFAULTS = { by: 'spacing', per_metre: 10, count: 60, size_mm: 8, glow: 0.45, reverse: false, smooth: true };
const SAVE_AFTER = 500;       // ms after the last change
const PHOTO_MAX = 4096;       // a photo's longest side once uploaded (pixels): bigger is shrunk first
export const MIN_SIZE = 0.1;  // a photo's smallest width or height on its wall (metres)
export const MAX_PATHS = 50, MAX_POINTS = 400;   // what a saved design may hold (design.py): never more

// --- the walls as one strip round the room -------------------------------------------------------------------------

export function wrapS(run, s) { return wrap(run, s); }

function wrap(run, s) { return ((s % run.P) + run.P) % run.P; }
function segAt(run, s) {
  const w = wrap(run, s);
  for (const g of run.segs) if (w < g.s0 + g.len) return g;
  return run.segs[run.segs.length - 1];
}
// (s, h) on the walls to a place in the room (three.js: x, height, plan y), `off` out from the wall.
// `flat`: on the wall itself even where art is (an LED hidden behind a frame).
export function toRoom(run, s, h, off = OFF, flat = false) {
  const g = segAt(run, s), u = wrap(run, s) - g.s0;
  if (!flat) for (const b of g.bumps || []) if (u >= b.u0 && u <= b.u1 && h >= b.h0 && h <= b.h1) off = Math.max(off, b.out + off);
  return new THREE.Vector3(g.a[0] + g.dir[0] * u + g.n[0] * off, h, g.a[1] + g.dir[1] * u + g.n[1] * off);
}
// The wall a ray from the camera meets first: {seg, s, h, point}.
export function hitWall(run, ray) {
  let best = null;
  for (const g of run.segs) {
    const den = ray.direction.x * g.n[0] + ray.direction.z * g.n[1];
    if (den >= -1e-6) continue;                                  // facing away from it, or along it
    const t = ((g.a[0] - ray.origin.x) * g.n[0] + (g.a[1] - ray.origin.z) * g.n[1]) / den;
    if (t <= 0 || (best && t >= best.t)) continue;
    const p = ray.origin.clone().addScaledVector(ray.direction, t);
    const u = (p.x - g.a[0]) * g.dir[0] + (p.z - g.a[1]) * g.dir[1];
    if (u < -0.001 || u > g.len + 0.001 || p.y < 0 || p.y > run.H) continue;
    best = { t, seg: g, s: g.s0 + Math.min(g.len, Math.max(0, u)), h: p.y, point: p };
  }
  return best;
}
// The same place round the room nearest `near` (a path may run past the TV wall's left corner).
export function unwrapNear(run, s, near) {
  if (near === undefined) return s;
  return s + Math.round((near - s) / run.P) * run.P;
}

// --- a path's curve and its LEDs -----------------------------------------------------------------------------------

export function settingsOf(path) { return { ...DEFAULTS, ...(path.settings || {}) }; }

// Everything about a path's strip: its curve on the walls, length, each LED's place, the art it crosses (over or
// behind), and the points the view draws (one per LED for dots; many per LED for a continuous line or a neon tube).
export function layout(run, path) {
  const set = settingsOf(path), type = typeOf(set);
  const c = curve(path.wall_points || [], set.smooth);
  const acc = [0];
  for (let i = 1; i < c.length; i++) acc.push(acc[i - 1] + Math.hypot(c[i][0] - c[i - 1][0], c[i][1] - c[i - 1][1]));
  const length = acc[acc.length - 1] || 0;
  let n = 0;
  if (length > 0.005) n = set.by === 'count' ? Math.max(1, Math.round(set.count)) : Math.max(1, Math.round(length * set.per_metre));
  n = Math.min(n, 3000);
  // The art it crosses, each behind (the default: hidden and off, as if those LEDs weren't there) or over the frame
  // and lit, as chosen; a sample's crossing by its index on the curve.
  const cross = c.length > 1 ? crossings(c, run.art || [], (s) => wrap(run, s)) : [];
  const modes = path.art || {};
  for (const x of cross) x.mode = modes[x.key] === 'over' ? 'over' : 'behind';
  const behindAt = (j) => cross.some(x => x.mode === 'behind' && j >= x.i0 && j <= x.i1);
  // `count` places evenly along the length: [s, h, curve index].
  const place = (count) => {
    const out = [];
    let j = 0;
    for (let i = 0; i < count; i++) {
      const at = (i + 0.5) * length / count;
      while (j < acc.length - 2 && acc[j + 1] < at) j++;
      const f = (at - acc[j]) / Math.max(1e-9, acc[j + 1] - acc[j]);
      out.push([c[j][0] + (c[j + 1][0] - c[j][0]) * f, c[j][1] + (c[j + 1][1] - c[j][1]) * f, f < 0.5 ? j : j + 1]);
    }
    return out;
  };
  const at = place(n);
  const leds = [], wall = [], hidden = [];
  for (const [s, h, j] of at) {
    const hide = behindAt(j);
    wall.push([s, h]); hidden.push(hide);
    leds.push(toRoom(run, s, h, OFF, hide));
  }
  for (const x of cross) {            // which LEDs each crossing holds (before any reversal)
    x.leds = [];
    at.forEach(([, , j], k) => { if (j >= x.i0 && j <= x.i1) x.leds.push(k); });
  }
  // What the view draws: a continuous line or tube is many points along it, each showing its LED's colour (a COB
  // section is one colour; neon blends between its LEDs).
  const look = type.look || 'dots';
  let k = 1;
  if (look !== 'dots' && n > 0) k = Math.max(1, Math.min(12, Math.ceil((length / n) / 0.006), Math.floor(16000 / n)));
  const vis = [], src = [], visHidden = [];
  if (k === 1) at.forEach((_, i) => { vis.push(leds[i]); src.push(i); visHidden.push(hidden[i]); });
  else {
    place(n * k).forEach(([s, h, j], q) => {
      const hide = behindAt(j);
      vis.push(toRoom(run, s, h, OFF, hide)); visHidden.push(hide);
      src.push(look === 'neon' ? Math.max(0, Math.min(n - 1, (q + 0.5) / k - 0.5)) : Math.floor(q / k));
    });
  }
  if (set.reverse) {                                       // LED 0 is where the data goes in
    leds.reverse(); wall.reverse(); hidden.reverse();
    for (let q = 0; q < src.length; q++) src[q] = n - 1 - src[q];
    for (const x of cross) x.leds = x.leds.map(i => n - 1 - i);
  }
  const line = c.map(([s, h]) => toRoom(run, s, h, OFF * 0.6));
  // The tightest bend, against what the LED type takes (said in words beside the figures).
  const bend = c.length > 8 ? tightest(c) : { r: Infinity, at: -1 };
  bend.limit = bendOf(set);
  if (bend.at >= 0) bend.where = c[bend.at];
  // Tendrils and leaves (unlit decoration), when chosen: they follow the curve.
  const curls = set.tendrils ? tendrils(c, (set.seed || 7) + 17, { H: run.H }).map(tl => tl.map(([s, h]) => toRoom(run, s, h, OFF * 0.5, true))) : [];
  return { name: path.name, set, type, look, length, leds, wall, hidden, line, n, cross, vis, src, visHidden, k, curve: c, bend, curls };
}

export function figures(n, length) {
  const fullA = n * 3 * LED_MA / 1000;
  return { n, length, fullA, fullW: fullA * 5, idleA: n * IDLE_MA / 1000, spacing: n > 1 ? length / n : 0 };
}

// How wall photos show: 'lit' (the photo is the wall's colour, lit by the room like a plain wall), 'drawing' (as
// taken, bright whatever the lights do) or 'off'. Designs saved before photos were lit said 'bright': lit now.
export function photoLook(v) { return v === 'drawing' || v === 'off' ? v : 'lit'; }

// A photo carries the light it was taken in (its exposure and the bulbs' tint). Scaled per channel so its most
// common colour, the paint, comes out as the plain wall's colour: the art keeps its colours against the paint, and the
// room's lights do the rest.
function paintGain(img, wall) {
  const c = document.createElement('canvas'), w = 96, h = Math.max(1, Math.round(96 * img.height / img.width));
  c.width = w; c.height = h;
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(img, 0, 0, w, h);
  const px = g.getImageData(0, 0, w, h).data, lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const all = [];
  for (let i = 0; i < px.length; i += 4) all.push([lin(px[i]), lin(px[i + 1]), lin(px[i + 2])]);
  all.sort((a, b) => (a[0] + a[1] + a[2]) - (b[0] + b[1] + b[2]));
  const top = all.slice(Math.floor(all.length * 0.45), Math.floor(all.length * 0.9));   // the paint: the bright half, not the highlights
  const m = [0, 1, 2].map(k => top.reduce((a, p) => a + p[k], 0) / Math.max(1, top.length));
  return m.map((v, k) => Math.min(4, Math.max(0.25, wall[k] / Math.max(0.02, v))));
}

// --- the design: paths, undo, saving -------------------------------------------------------------------------------

export class VineStore {
  constructor(info) {
    this.info = info;
    this.run = wallRun(info);
    this.data = { paths: [], photos: {}, show_photos: 'lit' };
    this.photoFiles = {};
    this.sel = { path: -1, point: -1 };
    this.undoStack = []; this.redoStack = [];
    this.listeners = new Set();
    this.layouts = [];
    this.sides = {};               // each path's runs and their LED side, from make_pieces.py (fetchSides)
    this.sidesError = '';          // why make_pieces.py couldn't give them (shown in the vine panel), else ''
    this.saveState = '';
    this.liveA = 0;
    this.pencil = false;
    this.tool = 'draw';            // what the pencil does: 'draw' (freehand), 'shape' (move and add points), 'erase'
    this.preview = null;           // Play it: {path, t0, patterns, centre} while a suggestion is being shown off
  }
  async load() {
    let moved = false;
    try {
      const d = await (await fetch('/api/vine')).json();
      this.folder = d.folder;
      this.photoFiles = d.photoFiles || {};
      const raw = (d.paths || []).map(p => ({ name: p.name, wall_points: p.wall_points, settings: p.settings, ...(p.art ? { art: p.art } : {}), ...(p.picks ? { picks: p.picks } : {}) }));
      const carried = carryDesign(d.run, this.run, raw, MAX_PATHS);   // drawn round other walls: carried onto these
      this.data = { paths: carried.paths, photos: d.photos || {}, show_photos: photoLook(d.show_photos) };
      // A wall photo moved since the points were drawn over it (wallfit.py refitted it to the tape): the points move
      // with it, and the design is saved with the photos' new places.
      // Where each wall's photo was when the points were drawn: the saved `placed`; for a wall fitted since (no entry
      // there) or a design from before `placed`, where the page drew that photo then (before 27 Nov's fit, the
      // room model's old place; with no place, the whole wall from the floor), with the design's own setting on top.
      const before = w => {
        const set = this.data.photos[w] || {}, g = this.run.byId[w];
        if (d.placed && d.placed[w]) return d.placed[w];
        const was = (!d.placed && LEGACY_PLACED[w]) || { left: 0, width: g.len, bottom: 0, height: this.run.H };
        const p = { ...was, ...set };
        return { ...p, width: Math.max(MIN_SIZE, p.width), height: Math.max(MIN_SIZE, p.height) };
      };
      const now = this.placed();
      const from = Object.fromEntries(Object.keys(now).map(w => [w, before(w)]));
      const re = reflowDesign(this.run, this.data.paths, from, now, this.framesAt(from));
      this.data.paths = re.paths;
      // saved when a photo moved, and also when a fitted wall has no `placed` entry yet (else wallfit.stale() keeps
      // listing it even though nothing had to move)
      moved = re.moved.length > 0 || Object.keys(now).some(w => !(d.placed && d.placed[w]));
      const walls = re.moved.map(w => `the ${this.run.byId[w].name}`).join(', ');
      this.note = [...carried.notes, ...(moved ? [`The photos on ${walls} were refitted to the tape measurements, so the points drawn over them moved with them.`] : [])].join(' ');
      this.sel = { path: this.data.paths.length ? 0 : -1, point: -1 };
    } catch (e) { this.saveState = 'Could not load the vine: ' + e; }
    this.changed(moved);
    // Sides are read from the saved design, so after any save; when the load moved points, that save is on its way
    // (fetching now would read the not-yet-reflowed design and report it stale).
    if (!moved) this.fetchSides();
  }
  // Each measured wall's photo place now (room_model.json walls with a width: the fitted ones), saved as `placed`.
  placed() {
    return Object.fromEntries(Object.entries(this.info.model.walls || {})
      .filter(([w, m]) => m && m.width !== undefined && this.run.byId[w]).map(([w]) => [w, this.photoPlace(w)]));
  }
  // The frames on each photographed wall (room_model.json extras kept as boxes in a photo), [u0, u1] along the wall
  // with the photo at `place` (by wall).
  framesAt(place) {
    const out = {}, walls = this.info.model.walls || {};
    for (const b of ((this.info.model.extras || {}).list || [])) {
      const p = place[b.wall], size = (walls[b.wall] || {}).size_px;
      if (!b.px || !p || !size) continue;
      (out[b.wall] ||= []).push([p.left + b.px[0] / size[0] * p.width, p.left + b.px[2] / size[0] * p.width]);
    }
    return out;
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  // The LED side of each run of stem, as vine/housing/make_pieces.py builds it (its build_order() is the one rule;
  // this only reads the answer for the saved design): by path name, [s0, s1, side] with s0..s1 the run's span in
  // metres along the path as drawn and side +1 for the LEDs on the right of the drawn direction, -1 on its left.
  async fetchSides() {
    try {
      const r = await fetch('/api/vine/sides');
      const j = await r.json();
      this.sides = r.ok ? (j.sides || {}) : {};
      this.sidesError = !r.ok ? `the server answered ${r.status}` : (j.error || '');
    } catch (e) { this.sides = {}; this.sidesError = 'the server did not answer'; }
    for (const fn of this.listeners) fn('sides');
  }
  changed(save = true) {
    this.layouts = this.data.paths.map(p => layout(this.run, p));
    for (const fn of this.listeners) fn();
    if (save) this.saveSoon();
  }
  // Every change goes through here, so it can be undone.
  edit(fn, save = true) {
    this.note = '';                 // a message about the last big change (vinepanel.js) goes at the next one
    this.snapshot();
    fn(this.data);
    this.changed(save);
  }
  state() { return JSON.stringify({ d: this.data, s: this.sel }); }
  snapshot(before = this.state()) {
    this.undoStack.push(before);
    if (this.undoStack.length > 300) this.undoStack.shift();
    this.redoStack = [];
  }
  undo() { this._swap(this.undoStack, this.redoStack); }
  redo() { this._swap(this.redoStack, this.undoStack); }
  _swap(from, to) {
    if (!from.length) return;
    to.push(this.state());
    const { d, s } = JSON.parse(from.pop());
    this.data = d; this.sel = s;
    this.changed();
  }
  get path() { return this.data.paths[this.sel.path] || null; }
  newPath() {
    this.edit(d => {
      const used = new Set(d.paths.map(p => p.name));
      let k = d.paths.length + 1;
      while (used.has(`Vine ${k}`)) k++;
      const last = this.path ? settingsOf(this.path) : {};
      d.paths.push({ name: `Vine ${k}`, wall_points: [], settings: { ...DEFAULTS, ...last, reverse: false } });
      this.sel = { path: d.paths.length - 1, point: -1 };
    });
  }
  // A new path (one undo step), chosen; settings from the chosen path's unless given.
  addPath(points, { name, settings, art, picks } = {}) {
    if (this.data.paths.length >= MAX_PATHS) { this.note = `Not added: ${MAX_PATHS} paths is the most a design can have. Delete or join one first.`; this.changed(false); return false; }
    const last = this.path ? settingsOf(this.path) : {};
    this.edit(d => {
      d.paths.push({ name: name || this.freeName('Vine'), wall_points: points.slice(0, MAX_POINTS), settings: { ...DEFAULTS, ...last, reverse: false, ...(settings || {}) },
                     ...(art && Object.keys(art).length ? { art } : {}),
                     ...(picks && Object.keys(picks).length ? { picks } : {}) });
      this.sel = { path: d.paths.length - 1, point: -1 };
    });
    return true;
  }
  freeName(base) {
    const used = new Set(this.data.paths.map(p => p.name));
    let k = this.data.paths.length + 1;
    while (used.has(`${base} ${k}`)) k++;
    return `${base} ${k}`;
  }
  saveSoon() {
    clearTimeout(this.saveTimer);
    this.saveState = 'Saving...';
    this.saveTimer = setTimeout(() => this.save(), SAVE_AFTER);
  }
  async save() {
    const body = { ...this.data, paths: this.data.paths.map((p, i) => {
      const l = this.layouts[i] || layout(this.run, p);
      return { ...p, settings: l.set, length: l.length, leds: l.leds.map(v => [v.x, v.z, v.y]) };   // plan x, plan y, height
    }), run: this.run.segs.map(g => [g.id, Math.round(g.len * 10000) / 10000]), placed: this.placed() };
    try {
      const r = await fetch('/api/vine', { method: 'PUT', body: JSON.stringify(body) });
      const j = await r.json();
      this.saved = r.ok;
      this.saveState = r.ok ? `Saved ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}` : (j.error || 'Not saved');
    } catch (e) { this.saved = false; this.saveState = 'Not saved: is the server window still open?'; }
    for (const fn of this.listeners) fn('saved');
    if (this.saved) this.fetchSides();
    else {             // make_pieces.py reads the saved design, so its sides don't match what's drawn (or, after a load, were never read)
      this.sides = {};
      this.sidesError = 'the design is not saved, so make_pieces.py could not read it';
      for (const fn of this.listeners) fn('sides');
    }
    return this.saved;
  }
  // A photo's place on its wall: his own setting, else as fitted to the tape (room_model.json walls, wallfit.py), else
  // the wall as drawn.
  photoPlace(wall) {
    const g = this.run.byId[wall], m = (this.info.model.walls || {})[wall] || {};
    const set = this.data.photos[wall] || {};
    const width = set.width ?? m.width ?? g.len;
    const height = set.height ?? (m.height || this.run.H);
    return { left: set.left ?? m.photo_left ?? 0, width: Math.max(MIN_SIZE, width), bottom: set.bottom ?? m.bottom ?? 0, height: Math.max(MIN_SIZE, height) };
  }
  // One texture per wall photo for every pane (each pane's renderer uploads it from the same image); the old one is
  // freed when the photo changes or goes.
  photoTexture(wall) {
    const stamp = this.photoFiles[wall];
    this.textures ||= {};
    const have = this.textures[wall];
    if (have && have.stamp === stamp) return have.tex;
    if (have) have.tex.dispose();
    delete this.textures[wall];
    if (stamp === undefined) return null;
    const gain = { value: new THREE.Vector3(1, 1, 1) };
    const wallColour = (this.info.model.surfaces || {}).wall || [0.7, 0.68, 0.64];
    const tex = new THREE.TextureLoader().load(`/api/wall-photo/${wall}?t=${stamp}`, (t) => gain.value.fromArray(paintGain(t.image, wallColour)));
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    tex.userData.gain = gain;
    this.textures[wall] = { stamp, tex };
    return tex;
  }
  freeTextures() {
    for (const wall of Object.keys(this.textures || {})) if (!(wall in this.photoFiles)) this.photoTexture(wall);
  }
  async uploadPhoto(wall, file) {
    const r = await fetch(`/api/wall-photo/${wall}`, { method: 'PUT', body: await shrink(file) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || 'not saved');
    this.photoFiles = j.photoFiles;
    if (this.data.show_photos === 'off') this.data.show_photos = 'lit';
    this.changed();
  }
  async removePhoto(wall) {
    const j = await (await fetch(`/api/wall-photo/${wall}`, { method: 'DELETE' })).json();
    this.photoFiles = j.photoFiles;
    this.freeTextures();
    this.changed(false);
  }
}

// A phone photo can be 8000 px across: more than a graphics card takes as one texture, and far more than a wall on
// screen shows. Shrunk to PHOTO_MAX on its longest side (as a high-quality JPEG) before it is kept.
async function shrink(file) {
  let bm;
  try { bm = await createImageBitmap(file); } catch (e) { return file; }    // the server says what's wrong with it
  const k = PHOTO_MAX / Math.max(bm.width, bm.height);
  if (k >= 1) { bm.close(); return file; }
  const c = document.createElement('canvas');
  c.width = Math.round(bm.width * k); c.height = Math.round(bm.height * k);
  const g = c.getContext('2d');
  g.imageSmoothingQuality = 'high';
  g.drawImage(bm, 0, 0, c.width, c.height);
  bm.close();
  return await new Promise(res => c.toBlob(res, 'image/jpeg', 0.92));
}

// --- drawing it in a room ------------------------------------------------------------------------------------------

function spriteTexture(kind) {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  if (kind === 'led') {
    const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.45, 'rgba(255,255,255,0.9)'); r.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, 64, 64);
  } else if (kind === 'glow') {
    const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    r.addColorStop(0, 'rgba(255,255,255,0.9)'); r.addColorStop(0.25, 'rgba(255,255,255,0.35)');
    r.addColorStop(0.6, 'rgba(255,255,255,0.08)'); r.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, 64, 64);
  } else {                     // a handle: a ring (kind 'ring') or a filled dot with a dark edge (kind 'dot')
    g.beginPath(); g.arc(32, 32, 26, 0, Math.PI * 2);
    g.lineWidth = 9; g.strokeStyle = 'rgba(0,0,0,0.85)'; g.stroke();
    g.lineWidth = 5; g.strokeStyle = '#ffffff'; g.stroke();
    if (kind === 'dot') { g.fillStyle = '#ffffff'; g.fill(); }
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
// The hidden strip's housing (vine/housing/stem.scad): a dark half-round stem, about 20 mm across and 20.5 mm deep. The
// strip inside faces the wall, so its LEDs are never seen: the light lands on the wall either side of the stem.
const STEM = { W: 0.020, D: 0.0205, ARC: 8 };
const WALL_SHARE = 0.9;       // of each LED's light, the share that reaches the wall round it (the cap holds the rest)
const FAR_SIDE = 0.8;         // the stem's far side from its LEDs gets this much (the strip lies on one side of the stem)
const BOUNCE = 0.68;          // ... and the share of that the wall sends on into the room (its paint)
const MAP_CELL = 0.025;       // the light map's cells (metres)
const GLOW_REF = 0.5;          // the hidden strip's own Glow setting: at it the wall gets the light as worked out
const MAP_R = 50;             // how far an LED's light is worked out across the wall (cm): beyond it, the room's share
const CHUNK = 5;              // LEDs worked out together (3 cm of strip), each run broken where LEDs are hidden
let STEM_TEX = null;
function stemTex() {          // the housing's dark green PETG: a flat colour, lit by the room like the wall
  if (!STEM_TEX) { STEM_TEX = new THREE.DataTexture(new Uint8Array([8, 20, 10, 255]), 1, 1); STEM_TEX.colorSpace = THREE.SRGBColorSpace; STEM_TEX.needsUpdate = true; }
  return STEM_TEX;
}
// How one LED in the stem lights the wall round it, by distance from it (cm): little straight under the stem (the cap
// is in the way), most a few cm out either side, fading by about 25 cm, with a little of the wall's own bounce further
// out. Lux for one lumen, as a table every 0.5 mm.
const KERNEL = (() => {
  const H = 1.0, STEM_R = 1.25;
  const k = (r) => {
    if (r >= MAP_R) return 0;
    const d = Math.max(0, r - STEM_R) + 0.7, direct = d * H / Math.pow(d * d + H * H, 1.5);
    const bounce = 0.0012 / (1 + (r / 30) * (r / 30)), w = 1 - (r / MAP_R) * (r / MAP_R);
    return (direct + bounce) * w * w;
  };
  let z = 0;
  for (let r = 0.005; r < MAP_R; r += 0.01) z += k(r) * 2 * Math.PI * r * 0.01;   // cm²
  const t = new Float32Array(MAP_R * 20 + 2);
  for (let q = 0; q < t.length; q++) t[q] = k(q / 20) * 1e4 / z;
  return t;
})();
function along(run, W, i) {   // the path's direction at LED i, on the walls unrolled (s, h)
  const a = W[Math.max(0, i - 1)], b = W[Math.min(W.length - 1, i + 1)];
  let ds = b[0] - a[0];
  if (Math.abs(ds) > run.P / 2) ds -= Math.sign(ds) * run.P;
  const dh = b[1] - a[1], m = Math.hypot(ds, dh) || 1;
  return [ds / m, dh / m];
}
// Does the straight line between two points (x along from the art's left edge, y height) cross the art's rectangle?
function crosses(x0, y0, x1, y1, w, h0, h1) {
  if ((x0 < 0 && x1 < 0) || (x0 > w && x1 > w) || (y0 < h0 && y1 < h0) || (y0 > h1 && y1 > h1)) return false;
  let t0 = 0, t1 = 1;
  const dx = x1 - x0, dy = y1 - y0;
  if (dx !== 0) {
    let ra = -x0 / dx, rb = (w - x0) / dx;
    if (ra > rb) { const t = ra; ra = rb; rb = t; }
    if (ra > t0) t0 = ra; if (rb < t1) t1 = rb;
  } else if (x0 < 0 || x0 > w) return false;
  if (dy !== 0) {
    let ra = (h0 - y0) / dy, rb = (h1 - y0) / dy;
    if (ra > rb) { const t = ra; ra = rb; rb = t; }
    if (ra > t0) t0 = ra; if (rb < t1) t1 = rb;
  } else if (y0 < h0 || y0 > h1) return false;
  return t0 < t1;
}
const TEX = {};
const tex = (k) => (TEX[k] ||= spriteTexture(k));

// The vine in one room view: the LEDs (a bright core each and the glow round it), the drawn lines and points while the
// pencil is on, the wall photos, and its light on the room (a share of the shader's emitters).
export class VineLayer {
  constructor(view, store, editable) {
    this.view = view; this.store = store; this.editable = editable;
    this.group = new THREE.Group();
    view.scene.add(this.group);
    this.photoMeshes = {};
    const vineLight = (view.info.lights || []).find(lc => lc.runs_along === 'vine');
    this.pixelMap = vineLight && (view.info.maps || {})[vineLight.id];   // the vine map: which desk pixel each LED shows
    this.paths = [];
    this.off = store.on((why) => { if (why === 'sides') { if (this.paths.length) this.buildLightMap(true); } else if (why !== 'saved') this.rebuild(); });
    view.vine = this;
    this.rebuild();
  }
  dispose() {
    this.off(); this.view.scene.remove(this.group); clearTimeout(this.mapTimer);
    if (this.map) { this.map.tex.dispose(); this.map = null; }
    this.view.setVineMap(null);
  }

  rebuild() {
    for (const o of [...this.group.children]) {
      this.group.remove(o); o.geometry && o.geometry.dispose();
      if (o.userData.own) o.material.dispose();
    }
    const st = this.store, pencil = st.pencil && this.editable;
    this.paths = st.layouts.map((l, i) => {
      const n = l.vis.length;
      const pos = new Float32Array(n * 3);
      l.vis.forEach((v, k) => pos.set([v.x, v.y, v.z], k * 3));
      const mk = (kind, size, toneMapped) => {
        const g = new THREE.BufferGeometry();
        g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
        g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
        const p = new THREE.Points(g, new THREE.PointsMaterial({ size, map: tex(kind), vertexColors: true, transparent: true,
          depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: true, toneMapped }));
        p.renderOrder = 3;
        this.group.add(p);
        return p;
      };
      const size = l.set.size_mm / 1000;
      const glowSize = 0.03 + l.set.glow * 0.42 + size;
      const core = mk('led', size * 1.6, true), glow = mk('glow', glowSize, false);
      const out = { l, core, glow, size, glowSize, raw: new Float32Array(l.n * 3) };
      if (l.look === 'cove') { core.visible = glow.visible = false; out.hiddenStrip = true; this.buildStem(out); }
      if (pencil && l.line.length > 1) {
        const g = new THREE.BufferGeometry().setFromPoints(l.line);
        const selected = i === st.sel.path;
        const mat = selected ? new THREE.LineBasicMaterial({ color: 0xf2f2f2, depthTest: false, transparent: true, opacity: 0.95 })
                             : new THREE.LineDashedMaterial({ color: 0x9a9a9a, dashSize: 0.06, gapSize: 0.05, depthTest: false, transparent: true, opacity: 0.8 });
        const line = new THREE.Line(g, mat);
        if (!selected) line.computeLineDistances();
        line.renderOrder = 5;
        this.group.add(line);
      }
      return out;
    });
    this.paths.forEach((p) => {            // tendrils and leaves: faint, unlit, part of the fake vine's look
      for (const tl of p.l.curls) {
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(tl),
          new THREE.LineBasicMaterial({ color: 0x5c5c58, transparent: true, opacity: 0.55, depthWrite: false }));
        line.renderOrder = 1;
        this.group.add(line);
      }
    });
    if (pencil) this.buildHandles();
    this.strokeMesh = null;
    this.buildPhotos();
    this.buildEmitters();
    this.buildLightMap();
  }

  buildHandles() {
    const st = this.store;
    const add = (pts, kind, px, opacity = 1) => {
      if (!pts.length) return;
      const g = new THREE.BufferGeometry().setFromPoints(pts);
      const m = new THREE.Points(g, new THREE.PointsMaterial({ size: px, map: tex(kind), sizeAttenuation: false, transparent: true,
        depthTest: false, depthWrite: false, opacity, toneMapped: false }));
      m.renderOrder = 6;
      this.group.add(m);
    };
    const tool = st.tool || 'draw';
    st.data.paths.forEach((p, i) => {
      const pts = p.wall_points.map(([s, h]) => toRoom(st.run, s, h, OFF * 1.5));
      if (tool === 'erase') return;
      if (tool === 'draw') {               // drawing: only the ends, where a stroke carries a path on
        if (pts.length) add(pts.length > 1 ? [pts[0], pts[pts.length - 1]] : pts, 'ring', i === st.sel.path ? 11 : 8, i === st.sel.path ? 0.95 : 0.6);
        return;
      }
      if (i !== st.sel.path) { add(pts, 'ring', 6, 0.55); return; }      // small: the LEDs stay the thing you see
      add(pts.filter((_, k) => k !== st.sel.point), 'ring', 9, 0.9);
      if (pts[st.sel.point]) add([pts[st.sel.point]], 'dot', 12);
    });
    this.hover = null;
  }

  setHover(v, px = 9) {         // the spot a click would put a point on (or the eraser, bigger)
    if (this.hoverMesh) { this.group.remove(this.hoverMesh); this.hoverMesh.geometry.dispose(); this.hoverMesh = null; }
    if (!v) return;
    const g = new THREE.BufferGeometry().setFromPoints([v]);
    this.hoverMesh = new THREE.Points(g, new THREE.PointsMaterial({ size: px, map: tex('ring'), sizeAttenuation: false, transparent: true,
      opacity: px > 9 ? 0.8 : 0.55, depthTest: false, depthWrite: false, toneMapped: false }));
    this.hoverMesh.renderOrder = 7;
    this.group.add(this.hoverMesh);
  }

  // The stroke being drawn, as the hand goes (made into a smooth path when let go).
  setStroke(pts) {
    if (this.strokeMesh) { this.group.remove(this.strokeMesh); this.strokeMesh.geometry.dispose(); this.strokeMesh = null; }
    if (!pts || pts.length < 2) return;
    const g = new THREE.BufferGeometry().setFromPoints(pts.map(([s, h]) => toRoom(this.store.run, s, h, OFF * 1.5)));
    this.strokeMesh = new THREE.Line(g, new THREE.LineBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 0.95 }));
    this.strokeMesh.renderOrder = 7;
    this.group.add(this.strokeMesh);
  }

  // The hidden strip's stem: a dark half-round (about 20 mm across, 20.5 mm deep) along the path, its flat side on
  // the wall; it never goes over a frame. The LEDs inside face the wall, so only the stem is seen. Behind a frame the stem
  // simply isn't there.
  buildStem(p) {
    const l = p.l, run = this.store.run, n = l.n, W = l.wall, H = l.hidden;
    if (n < 2) return;
    const A = STEM.W / 2, B = STEM.D, K = STEM.ARC, pos = [], nor = [], idx = [];
    for (let i = 0; i < n;) {
      if (H[i]) { i++; continue; }
      let j = i;
      while (j + 1 < n && !H[j + 1]) j++;
      const base = pos.length / 3;
      for (let q = i; q <= j; q++) {
        const [ts, th] = along(run, W, q), g = segAt(run, W[q][0]);
        const px = -th * g.dir[0], pz = -th * g.dir[1];   // across the path, in the room
        for (let a = 0; a <= K; a++) {
          const t = Math.PI * a / K, c = Math.cos(t), sn = Math.sin(t), d = A * c;
          const v = toRoom(run, wrap(run, W[q][0] - th * d), W[q][1] + ts * d, Math.max(0.001, B * sn));
          const nx = c / A * px + sn / B * g.n[0], ny = c / A * ts, nz = c / A * pz + sn / B * g.n[1], m = Math.hypot(nx, ny, nz) || 1;
          pos.push(v.x, v.y, v.z); nor.push(nx / m, ny / m, nz / m);
        }
      }
      for (let q = 0; q < j - i; q++) for (let a = 0; a < K; a++) {
        const v0 = base + q * (K + 1) + a, v2 = v0 + K + 1;
        idx.push(v0, v2, v0 + 1, v0 + 1, v2, v2 + 1);
      }
      i = j + 1;
    }
    if (!idx.length) return;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(pos.length / 3 * 2).fill(0.5), 2));
    geo.setIndex(idx);
    const mat = this.view.photoMaterial(stemTex());
    mat.side = THREE.DoubleSide;
    const stem = new THREE.Mesh(geo, mat);
    stem.userData.own = true;
    this.group.add(stem);
  }

  // The wall's light from the hidden strips: a map over the walls (2.5 cm cells) of how much each run of 5 LEDs lights
  // each cell, worked out once when the design changes. Each LED lights the wall round it out to 50 cm (no hard edge),
  // in a straight line, so round a corner it reaches the next wall and never through one. A frame stands off the wall:
  // the wall behind it gets almost none, the wall it shades a tenth, and its edge catches a little extra. The shader
  // adds this light to the walls and photos as lux, so it lights the paint and the photo rather than sitting on top.
  buildLightMap(now = false) {
    const v = this.view, run = this.store.run, P = run.P;
    const ps = [];
    this.paths.forEach((p, pi) => { if (p.hiddenStrip && p.l.n) ps.push([p, pi]); });
    // Only when the hidden strips or the art actually moved: selecting or recolouring keeps the map.
    // (a number worked out from every lit LED's spot to 0.1 mm and the art boxes: no strings, so it stays cheap mid-drag)
    let sig = 0;
    const mix = x => { sig = Math.imul(sig ^ Math.round(x * 1e4), 16777619) >>> 0; };
    for (const [p, pi] of ps) {
      mix(pi); mix(p.l.n);
      for (let i = 0; i < p.l.n; i++) if (p.l.hidden[i]) mix(-1); else { mix(p.l.wall[i][0]); mix(p.l.wall[i][1]); }
      for (const [s0, s1, k] of this.store.sides[p.l.name] || []) { mix(s0); mix(s1); mix(k); }
    }
    for (const a of run.art || []) { mix(a.s0); mix(a.s1); mix(a.h0); mix(a.h1); }
    if (this.map && sig === this.mapSig) { v.setVineMap(this.mapArgs); return; }
    // While points are being dragged (same paths, same LED counts) the last map stays and the new one follows 250 ms
    // after the movement stops, so editing never stalls on the ~1 s build.
    const shape = ps.map(([p, pi]) => pi + ':' + p.l.n).join('|');
    clearTimeout(this.mapTimer);
    if (!now && this.map && shape === this.mapShape) {
      v.setVineMap(this.mapArgs);
      this.mapTimer = setTimeout(() => { if (this.group.parent) this.buildLightMap(true); }, 250);
      return;
    }
    this.mapSig = sig; this.mapShape = shape;
    if (this.map) { this.map.tex.dispose(); this.map = null; }
    const ss = [];
    let hMin = Infinity, hMax = -Infinity;
    for (const [p] of ps) for (let i = 0; i < p.l.n; i++) {
      if (p.l.hidden[i]) continue;
      const [s, h] = p.l.wall[i];
      ss.push(wrap(run, s)); hMin = Math.min(hMin, h); hMax = Math.max(hMax, h);
    }
    if (!ss.length) { v.setVineMap(null); return; }
    const t0 = performance.now();
    // The map covers the LEDs plus the light's reach: round the room the short way (all of it if they go most of the way).
    const R = MAP_R / 100, M = R + 0.1;
    ss.sort((a, b) => a - b);
    let gap = P - ss[ss.length - 1] + ss[0], after = ss[0];
    for (let k = 1; k < ss.length; k++) if (ss[k] - ss[k - 1] > gap) { gap = ss[k] - ss[k - 1]; after = ss[k]; }
    let len = P - gap + 2 * M, s0 = wrap(run, after - M);
    const full = len >= P;
    if (full) { s0 = 0; len = P; }
    const h0 = Math.max(0, hMin - M), h1 = Math.min(run.H, hMax + M);
    const w = Math.ceil(len / MAP_CELL), h = Math.max(1, Math.ceil((h1 - h0) / MAP_CELL)), cs = len / w, ch = (h1 - h0) / h;
    const sd = (a, b) => { let d = b - a; d -= Math.round(d / P) * P; return d; };   // from a to b, the short way
    const cS = new Float64Array(w), cx = new Float64Array(w), cz = new Float64Array(w), cnx = new Float64Array(w), cnz = new Float64Array(w);
    for (let x = 0; x < w; x++) {
      const s = wrap(run, s0 + (x + 0.5) * cs), q = toRoom(run, s, 0, 0, true), g = segAt(run, s);
      cS[x] = s; cx[x] = q.x; cz[x] = q.z; cnx[x] = g.n[0]; cnz[x] = g.n[1];
    }
    const arts = (run.art || []).map(a => ({ s0: a.s0, w: wrap(run, a.s1 - a.s0), h0: a.h0, h1: a.h1 }));
    const nX = new Float64Array(arts.length), nW = new Float64Array(arts.length), nH0 = new Float64Array(arts.length), nH1 = new Float64Array(arts.length);
    const RS = R * 1.42, acc = new Float32Array(w * h), mark = new Uint8Array(w * h), touched = [];
    const cells = [], wts = [], off = [0], chP = [], chA = [], chB = [];
    for (const [p, pi] of ps) {
      const l = p.l, n = l.n;
      // The LED side at each LED, from the run of stem it's in (store.sides: make_pieces.py decides it per run). An
      // LED with no stem there (a branch's bare start) or before the sides arrive has no far side.
      const side = new Array(n).fill(null), spans = this.store.sides[l.name] || [], rev = l.set.reverse ? -1 : 1;
      for (let q = 0; q < n; q++) {
        if (l.hidden[q]) continue;
        const at = ((rev < 0 ? n - 1 - q : q) + 0.5) * l.length / n;   // along the path as drawn (wall reverses with it)
        const span = spans.find(([s0, s1]) => at >= s0 && at <= s1);
        if (!span) continue;
        const [ds, dh] = along(run, l.wall, q), k = rev * span[2];       // [dh, -ds]: the right of the wall's order
        side[q] = [dh * k, -ds * k];
      }
      for (let i = 0; i < n;) {
        if (l.hidden[i]) { i++; continue; }
        let j = i;
        while (j + 1 < n && j + 1 - i < CHUNK && !l.hidden[j + 1]) j++;
        for (let q = i; q <= j; q++) {
          const sL = wrap(run, l.wall[q][0]), hL = l.wall[q][1], lp = toRoom(run, sL, 0, 0, true), gL = segAt(run, sL);
          let nn = 0;
          for (const a of arts) {
            const x0 = sd(a.s0, sL);
            if (x0 < -RS || x0 > a.w + RS || hL < a.h0 - RS || hL > a.h1 + RS) continue;
            if (x0 >= 0 && x0 <= a.w && hL >= a.h0 && hL <= a.h1) continue;   // the LED is on this art: it lights it
            const ex = x0 < 0 ? -x0 : (x0 > a.w ? x0 - a.w : 0), ey = hL < a.h0 ? a.h0 - hL : (hL > a.h1 ? hL - a.h1 : 0);
            if (ex * ex + ey * ey >= RS * RS) continue;                         // too far from it to matter
            nX[nn] = x0; nW[nn] = a.w; nH0[nn] = a.h0; nH1[nn] = a.h1; nn++;
          }
          const xL = wrap(run, sL - s0) / cs,   // ahead of s0 (never the short way back: a map can span over half the room)
                 xa = Math.floor(xL - RS / cs), xb = Math.ceil(xL + RS / cs);
          const ya = Math.max(0, Math.floor((hL - R - h0) / ch)), yb = Math.min(h - 1, Math.ceil((hL + R - h0) / ch));
          for (let xx = xa; xx <= xb; xx++) {
            let x = xx;
            if (full) x = ((x % w) + w) % w; else if (x < 0 || x >= w) continue;
            const dx = cx[x] - lp.x, dz = cz[x] - lp.z;
            if (dx * gL.n[0] + dz * gL.n[1] < -0.005 || -(dx * cnx[x] + dz * cnz[x]) < -0.005) continue;   // through a wall
            const dsc = sd(sL, cS[x]);
            for (let y = ya; y <= yb; y++) {
              const hc = h0 + (y + 0.5) * ch, dy = hc - hL, r = Math.sqrt(dx * dx + dy * dy + dz * dz);
              if (r >= R) continue;
              let f = 1;
              for (let k = 0; k < nn; k++) {
                const x0 = nX[k], aw = nW[k], a0 = nH0[k], a1 = nH1[k], x1 = x0 + dsc;
                if (x1 >= 0 && x1 <= aw && hc >= a0 && hc <= a1) {
                  f *= Math.min(x1, aw - x1, hc - a0, a1 - hc) < 0.02 ? 1.4 : 0.05;   // its edge, or behind it
                } else if (crosses(x0, hL, x1, hc, aw, a0, a1)) f *= 0.1;           // in its shadow
              }
              if (side[q] && dsc * side[q][0] + dy * side[q][1] < 0) f *= FAR_SIDE;                // the stem's far side
              const c = y * w + x, wt = WALL_SHARE * KERNEL[Math.round(r * 2000)] * f;
              if (!mark[c]) { mark[c] = 1; touched.push(c); }
              acc[c] += wt;
            }
          }
        }
        for (const c of touched) { if (acc[c] > 0) { cells.push(c); wts.push(acc[c]); } acc[c] = 0; mark[c] = 0; }
        touched.length = 0;
        off.push(cells.length); chP.push(pi); chA.push(i); chB.push(j + 1);
        i = j + 1;
      }
    }
    const data = new Float32Array(w * h * 4);
    const tex = new THREE.DataTexture(data, w, h, THREE.RGBAFormat, THREE.FloatType);
    tex.minFilter = tex.magFilter = THREE.NearestFilter;
    tex.needsUpdate = true;
    this.map = { tex, data, chP, chA, chB, off: Int32Array.from(off), cells: Int32Array.from(cells), wts: Float32Array.from(wts),
                 lit: false, size: [w, h], buildMs: Math.round(performance.now() - t0) };
    this.mapArgs = { tex, s0, h0, cs, ch, w, h, P };
    v.setVineMap(this.mapArgs);
  }

  // Each frame: the light map from the strips' colours (each run of 5 LEDs by its average), in lux.
  fillMap(lm) {
    const m = this.map, d = m.data;
    let any = false;
    if (m.lit) d.fill(0);
    for (let c = 0; c < m.chP.length; c++) {
      const raw = this.paths[m.chP[c]].raw, a = m.chA[c], b = m.chB[c];
      let r = 0, g = 0, bl = 0;
      for (let i = a; i < b; i++) { r += raw[i * 3]; g += raw[i * 3 + 1]; bl += raw[i * 3 + 2]; }
      if (r + g + bl <= 0) continue;
      const k = lm * this.paths[m.chP[c]].l.set.glow / GLOW_REF / (b - a);   // the Glow slider scales the wall light
      r *= k; g *= k; bl *= k; any = true;
      for (let e = m.off[c]; e < m.off[c + 1]; e++) {
        const q = m.cells[e] * 4, wt = m.wts[e];
        d[q] += wt * r; d[q + 1] += wt * g; d[q + 2] += wt * bl;
      }
    }
    if (any || m.lit) m.tex.needsUpdate = true;
    m.lit = any;
  }

  // Wall photos: a straight-on photo on its wall at the wall's real size, lit by the room's light or shown as taken.
  buildPhotos() {
    const st = this.store, v = this.view, look = photoLook(st.data.show_photos);
    for (const m of Object.values(this.photoMeshes)) { v.scene.remove(m); m.geometry.dispose(); m.material.dispose(); }
    this.photoMeshes = {};
    const covered = new Set();
    for (const wall of Object.keys(st.photoFiles)) {
      const g = st.run.byId[wall];
      if (!g || look === 'off') continue;
      const tex = st.photoTexture(wall);
      const pl = st.photoPlace(wall);
      const geo = new THREE.PlaneGeometry(pl.width, pl.height, Math.ceil(pl.width / 0.05), Math.ceil(pl.height / 0.05));
      geo.translate(pl.left + pl.width / 2, pl.bottom + pl.height / 2, 0.003);
      const m4 = new THREE.Matrix4().makeBasis(new THREE.Vector3(g.dir[0], 0, g.dir[1]), new THREE.Vector3(0, 1, 0),
                                               new THREE.Vector3(g.n[0], 0, g.n[1])).setPosition(g.a[0], 0, g.a[1]);
      geo.applyMatrix4(m4);
      const mat = look === 'lit' ? v.photoMaterial(tex, tex.userData.gain, g)
                                 : new THREE.MeshBasicMaterial({ map: tex, color: new THREE.Color(0.78, 0.78, 0.78) });
      const mesh = new THREE.Mesh(geo, mat);
      v.scene.add(mesh);
      this.photoMeshes[wall] = mesh;
      covered.add(wall);
    }
    // The boxes standing in for flat art (or a shelf built into the wall: in_photo) on a wall with a photo would hide
    // the photo's own: those against that wall and within the photo's stretch along it (walls in line, like the dining
    // and kitchen back walls, each hide only their own).
    for (const ex of v.extraMeshes || []) {
      const b = ex.b, flat = Math.min(b.w, b.d) <= 0.05 || b.in_photo;
      const on = flat && [...covered].some(w => {
        const g = st.run.byId[w], depth = Math.abs(g.n[0]) > 0.5 ? b.w : b.d, pl = st.photoPlace(w);
        const along = (b.x - g.a[0]) * g.dir[0] + (b.y - g.a[1]) * g.dir[1];
        const near = Math.abs((b.x - g.a[0]) * g.n[0] + (b.y - g.a[1]) * g.n[1] - (b.in_photo ? depth / 2 : 0)) < (b.in_photo ? 0.15 : 0.08);
        return near && along >= pl.left && along <= pl.left + pl.width;
      });
      ex.mesh.visible = !on;
    }
  }

  // The vine's light on the room: its LEDs in groups, as many groups as the shader has room for.
  buildEmitters() {
    const v = this.view, room = v.maxEmitters - v.baseEmitters;
    const total = this.paths.reduce((a, p) => a + p.l.length * (p.l.n ? 1 : 0), 0);
    const list = [];
    this.paths.forEach((p) => {
      if (!p.l.n || total <= 0) { p.groups = []; return; }
      const k = Math.max(1, Math.min(p.l.n, Math.floor(room * p.l.length / total)));
      p.groups = [];
      for (let gi = 0; gi < k; gi++) {
        const a = Math.floor(gi * p.l.n / k), b = Math.floor((gi + 1) * p.l.n / k);
        const mid = p.l.leds[Math.floor((a + b - 1) / 2)];
        const [s] = p.l.wall[Math.floor((a + b - 1) / 2)];
        const seg = segAt(this.store.run, s);
        const pos = [mid.x + seg.n[0] * 0.1, mid.y, mid.z + seg.n[1] * 0.1];
        // The hidden strip lights its own wall through the light map: its emitters are the light the wall sends on
        // into the room, so they don't light that wall again.
        const e = { id: 'vine', kind: 'vine', pos, mode: 0, iso: 1 };
        if (p.hiddenStrip) e.cut = [seg.n[0], 0, seg.n[1]];
        p.groups.push({ a, b, e });
        list.push(p.groups[p.groups.length - 1]);
      }
    });
    const used = v.setExtraEmitters(list.slice(0, room).map(g => g.e));
    list.forEach((g, i) => { g.slot = i < room ? used[i] : null; });
  }

  // Each frame: the desk's vine pixels at their places along the paths. Returns the vine's light (lumens, r g b) for
  // the room's bounce.
  update(state, kinds, eye) {
    const st = this.store, total = [0, 0, 0];
    const px = state.vine, pn = px ? px.length / 3 : 0;
    const lm = kinds.wled.lumens_per_led;
    const fov = Math.tan(THREE.MathUtils.degToRad(this.view.camera.fov) / 2);
    const allN = this.paths.reduce((a, p) => a + p.l.n, 0);
    let amps = 0;
    const pv = st.preview, now = performance.now();
    this.paths.forEach((p, pi) => {
      const n = p.l.n, raw = p.raw, cc = p.core.geometry.attributes.color.array, gc = p.glow.geometry.attributes.color.array;
      const look = p.l.look, nv = p.l.vis.length;
      p.core.material.size = p.size * (look === 'neon' ? 1.1 : 1.6) / fov;
      p.glow.material.size = p.glowSize / fov;
      const dens = nv / Math.max(0.05, p.l.length);
      // A glow wider than the LEDs' spacing overlaps its neighbours: each gives a share, so a solid line's glow is a
      // band of light rather than a white-out (the light per metre still grows with the LEDs per metre).
      const share = 1 / Math.max(1, Math.sqrt(dens * p.glowSize / 2));
      // A line or tube is drawn as k points for each LED: they share its light (the glow by k, the overlapping cores
      // by about the square root, so the line stays as bright as its LEDs and no brighter).
      const kk = p.l.k || 1;
      const gk = 0.32 * eye * (0.25 + p.l.set.glow) * share / kk;
      const ck = (look === 'neon' ? 2.2 : look === 'line' ? 4 : 6) * eye / Math.sqrt(kk);   // a diffused tube is softer than a bare LED
      const show = pv && pv.path === pi ? previewAt(pv, p.l, now) : null;
      if (!p.pix || p.pix.l !== p.l) p.pix = { l: p.l, at: deskPixels(p.l, this.pixelMap) };
      const at = p.pix.at;
      for (let i = 0; i < n; i++) {
        let r = 0, g = 0, b = 0;
        if (show) [r, g, b] = show(i);
        else if (at && at[i] < pn) { const j = at[i] * 3; r = px[j]; g = px[j + 1]; b = px[j + 2]; }
        if (p.l.hidden[i]) r = g = b = 0;           // behind a frame: off, as if it weren't there (the strip is whole)
        amps += (r + g + b) * LED_MA / 1000;
        raw[i * 3] = r; raw[i * 3 + 1] = g; raw[i * 3 + 2] = b;
      }
      const src = p.l.src, vh = p.l.visHidden;
      for (let q = 0; q < (p.hiddenStrip ? 0 : nv); q++) { // only lit LEDs show; those behind a frame not at all (hidden strip: none)
        let r = 0, g = 0, b = 0;
        if (!vh[q]) {
          const x = src[q], i0 = Math.floor(x), i1 = Math.min(n - 1, i0 + 1), t = x - i0;
          r = raw[i0 * 3] * (1 - t) + raw[i1 * 3] * t; g = raw[i0 * 3 + 1] * (1 - t) + raw[i1 * 3 + 1] * t; b = raw[i0 * 3 + 2] * (1 - t) + raw[i1 * 3 + 2] * t;
        }
        cc[q * 3] = r * ck; cc[q * 3 + 1] = g * ck; cc[q * 3 + 2] = b * ck;
        gc[q * 3] = r * gk; gc[q * 3 + 1] = g * gk; gc[q * 3 + 2] = b * gk;
      }
      if (!p.hiddenStrip) {
        p.core.geometry.attributes.color.needsUpdate = true;
        p.glow.geometry.attributes.color.needsUpdate = true;
      }
      const fk = p.hiddenStrip ? WALL_SHARE * BOUNCE * p.l.set.glow / GLOW_REF : 1;   // the hidden strip's: what its wall sends on (Glow scales it)
      for (const gr of p.groups || []) {
        if (gr.slot == null) continue;
        const f = [0, 0, 0];
        for (let k = gr.a; k < gr.b; k++) { f[0] += raw[k * 3] * lm; f[1] += raw[k * 3 + 1] * lm; f[2] += raw[k * 3 + 2] * lm; }
        for (let c = 0; c < 3; c++) f[c] = Math.max(0, f[c] * fk);
        this.view.setColour(this.view.emitters[gr.slot], f);
        total[0] += f[0]; total[1] += f[1]; total[2] += f[2];
      }
    });
    if (this.map) this.fillMap(lm);
    if (this.editable) st.liveA = amps + allN * IDLE_MA / 1000;
    return total;
  }
}

// --- The desk's pixels on the drawing ------------------------------------------------------------------------------

// Which desk pixel each drawn LED of a path shows: the vine map's output that runs along the path (by its name), the
// pixel at the LED's place measured from the output's feed end (the map's pixels sit at (k + 0.5) / per_metre along
// it). The layout's own LEDs are at (i + 0.5) x length / n from the drawn start, turned round by its Reverse setting.
// null: no output runs along this path (dark).
export function deskPixels(l, map) {
  const out = map && (map.outputs || []).find(o => o.path === l.name);
  if (!out || !l.n) return null;
  const at = new Int32Array(l.n);
  for (let i = 0; i < l.n; i++) {
    const drawn = ((l.set.reverse ? l.n - 1 - i : i) + 0.5) * l.length / l.n;
    const a = out.fed === 'end' ? l.length - drawn : drawn;
    at[i] = out.start + Math.max(0, Math.min(out.count - 1, Math.floor(a * map.per_metre)));
  }
  return at;
}

// --- Play it: a suggestion shown off --------------------------------------------------------------------------------
//
// A few seconds each of what the shape is good at: a chase running along the strip, then the room pattern its ideas
// were chosen for (a rise by height, a sweep across, centre-out from the corner, a pulse, sparkle), round and round.
// Warm amber, told apart by brightness and movement, not colour. Only on this one path; the desk's show goes on
// everywhere else. PREVIEW_SECONDS each, at 120 beats a minute.
export const PREVIEW_SECONDS = 6;
export function previewPattern(pv, now = performance.now()) {
  const k = Math.floor((now - pv.t0) / 1000 / PREVIEW_SECONDS);
  return pv.patterns[k % pv.patterns.length];
}
function previewAt(pv, l, now) {
  const T = (now - pv.t0) / 1000, beat = T * 2, kind = previewPattern(pv, now), n = l.n;
  const col = [1, 0.58, 0.2], dim = 0.035;
  const wall = l.wall;
  let h0 = Infinity, h1 = -Infinity, s0 = Infinity, s1 = -Infinity;
  for (const [s, h] of wall) { h0 = Math.min(h0, h); h1 = Math.max(h1, h); s0 = Math.min(s0, s); s1 = Math.max(s1, s); }
  const out = (v) => [col[0] * v, col[1] * v, col[2] * v];
  const band = (x, at, width) => { const d = Math.abs(x - at); return d > width ? 0 : (1 - d / width) ** 1.6; };
  return (i) => {
    const [s, h] = wall[i] || [0, 0];
    let v = 0;
    if (kind === 'chase') {                              // three heads with tails, a strip-length every two bars
      const f = i / Math.max(1, n - 1), pos = (T / 4) % 1;
      for (let q = 0; q < 3; q++) { const d = ((pos + q / 3 - f) % 1 + 1) % 1; v = Math.max(v, d < 0.12 ? (1 - d / 0.12) ** 2 : 0); }
    } else if (kind === 'rise') {                        // light climbing by height, a bar each
      const at = h0 + ((beat / 4) % 1) * (h1 - h0 + 0.4) - 0.2;
      v = band(h, at, 0.22);
    } else if (kind === 'sweep') {                       // across the walls and back, two bars each way
      const f = (beat / 8) % 2, at = s0 + (f < 1 ? f : 2 - f) * (s1 - s0);
      v = band(s, at, 0.45);
    } else if (kind === 'centre-out' || kind === 'centre-out-mid') {
      const c = pv.centre ?? (s0 + s1) / 2, at = ((beat / 2) % 1) * Math.max(c - s0, s1 - c);
      v = band(Math.abs(s - c), at, 0.3);
    } else if (kind === 'pulse') {                       // the whole vine on the beat, fading
      v = Math.exp(-((beat % 1) * 4));
    } else if (kind === 'sparkle') {                     // twinkles here and there
      const x = Math.sin(i * 12.9898 + Math.floor(T * 10) * 78.233) * 43758.5453;
      v = (x - Math.floor(x)) > 0.9 ? 1 : 0;
    }
    return out(dim + (1 - dim) * v);
  };
}

// --- the pencil ------------------------------------------------------------------------------------------------------

// What the pencil does depends on its tool (store.tool):
//   Draw:  press and drag to draw in one stroke (mouse or pen), across the walls and round a corner; let go and it
//          becomes a smooth path (vinekit.js fitStroke). Starting at a path's end carries that path on. A click
//          without a drag adds one point, as before.
//   Shape: drag a point to move it, click a line to put a point in it, click a wall to add a point after the chosen one.
//   Erase: drag over the vine to rub it out; through the middle it leaves two paths.
// Right-drag looks around, the wheel moves closer. Delete removes the chosen point; Ctrl+Z undoes (a whole stroke or a
// whole rub at once).
const END_REACH = 22;          // px: a stroke starting this near a path's end carries it on
const ERASE_PX = 16;           // px: the eraser's radius on screen
export class Pencil {
  constructor(view, store, hintEl) {
    this.view = view; this.store = store; this.hint = hintEl;
    this.ray = new THREE.Raycaster();
    this.drag = null;
    const c = view.canvas;
    this.handlers = {
      pointerdown: (e) => this.down(e), pointermove: (e) => this.move(e), pointerup: (e) => this.up(e),
      pointercancel: (e) => this.up(e),
      pointerleave: () => { if (!this.drag) { this.view.vine && this.view.vine.setHover(null); this.say(''); } },
      dragover: (e) => { if ([...(e.dataTransfer.items || [])].some(i => i.kind === 'file')) { e.preventDefault(); this.dropHint(e); } },
      drop: (e) => this.drop(e),
    };
    for (const [k, fn] of Object.entries(this.handlers)) c.addEventListener(k, fn);
    this.setOn(store.pencil);
  }
  dispose() { for (const [k, fn] of Object.entries(this.handlers)) this.view.canvas.removeEventListener(k, fn); }
  setOn(on) {
    const ctl = this.view.controls;
    ctl.mouseButtons = on ? { LEFT: null, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.ROTATE }
                          : { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
    this.view.canvas.style.cursor = on ? 'crosshair' : '';
    this.view.canvas.style.touchAction = on ? 'none' : '';      // a pen's drag draws, it doesn't scroll the page
    if (!on) { this.view.vine && this.view.vine.setHover(null); this.say(''); }
  }
  capture(e) { try { this.view.canvas.setPointerCapture(e.pointerId); } catch (err) { /* a pointer already gone */ } }
  say(t) { if (this.hint) { this.hint.textContent = t; this.hint.hidden = !t; } }
  xy(e) { const r = this.view.canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top, r]; }
  rayAt(e) {
    const [x, y, r] = this.xy(e);
    this.ray.setFromCamera(new THREE.Vector2(x / r.width * 2 - 1, -(y / r.height) * 2 + 1), this.view.camera);
    return hitWall(this.store.run, this.ray.ray);
  }
  screen(v) {
    const r = this.view.canvas.getBoundingClientRect(), p = v.clone().project(this.view.camera);
    if (p.z > 1) return null;
    return [(p.x + 1) / 2 * r.width, (1 - p.y) / 2 * r.height];
  }
  // The nearest drawn point on screen, within reach: {path, point}.
  nearPoint(x, y, reach = 14) {
    const st = this.store;
    let best = null;
    st.data.paths.forEach((p, i) => p.wall_points.forEach(([s, h], k) => {
      const q = this.screen(toRoom(st.run, s, h));
      if (!q) return;
      const d = Math.hypot(q[0] - x, q[1] - y) - (i === st.sel.path ? 3 : 0);
      if (d < reach && (!best || d < best.d)) best = { d, path: i, point: k };
    }));
    return best;
  }
  // The nearest end of a path on screen: {path, at: 'start' | 'end'}; the chosen path first.
  nearEnd(x, y) {
    const st = this.store;
    let best = null;
    st.data.paths.forEach((p, i) => {
      const pts = p.wall_points;
      if (!pts.length) return;
      for (const [at, q] of [['end', pts[pts.length - 1]], ['start', pts[0]]]) {
        if (at === 'start' && pts.length < 2) continue;
        const sc = this.screen(toRoom(st.run, q[0], q[1]));
        if (!sc) continue;
        const d = Math.hypot(sc[0] - x, sc[1] - y) - (i === st.sel.path ? 4 : 0);
        if (d < END_REACH && (!best || d < best.d)) best = { d, path: i, at };
      }
    });
    return best;
  }
  // The nearest stretch of a path's line on screen: {path, after} (the point it would go in after).
  nearLine(x, y, reach = 9) {
    const st = this.store;
    let best = null;
    st.layouts.forEach((l, i) => {
      const c = l.curve;
      if (c.length < 2) return;
      let prev = null;
      for (let k = 0; k < c.length; k += 2) {
        const q = this.screen(toRoom(st.run, c[k][0], c[k][1]));
        if (q && prev) {
          const d = segDist(x, y, prev, q);
          if (d < reach && (!best || d < best.d)) best = { d, path: i, s: c[k][0], h: c[k][1], ci: k };
        }
        prev = q;
      }
    });
    if (!best) return null;
    const pts = st.data.paths[best.path].wall_points, c = st.layouts[best.path].curve;
    best.after = Math.min(pts.length - 2, c.stretch[best.ci]);
    return best;
  }
  down(e) {
    if (this.store.picking && e.button === 0) {      // Suggest between two places: the clicks say where
      const hit = this.rayAt(e);
      if (hit) this.store.picking(hit);
      return;
    }
    if (!this.store.pencil || e.button !== 0) return;
    const tool = this.store.tool || 'draw';
    if (tool === 'shape') { this.shapeDown(e); return; }
    this.capture(e);
    if (tool === 'erase') { this.drag = { erase: true, before: this.store.state(), moved: false }; this.erase(e); return; }
    const hit = this.rayAt(e);
    if (!hit) return;
    const st = this.store, [x, y] = this.xy(e);
    const end = this.nearEnd(x, y);
    let first = [hit.s, hit.h];
    if (end) {                                       // carry that path on, from exactly its end
      const pts = st.data.paths[end.path].wall_points;
      first = (end.at === 'end' ? pts[pts.length - 1] : pts[0]).slice();
    }
    this.drag = { draw: true, raw: [first], end, hit };
  }
  move(e) {
    const st = this.store, v = this.view.vine;
    if (st.picking) {
      const hit = this.rayAt(e);
      v && v.setHover(hit ? toRoom(st.run, hit.s, hit.h, OFF * 1.5) : null);
      this.view.canvas.style.cursor = 'crosshair';
      this.say(hit ? `${where(hit)} · ${st.pickWords || 'click'}` : '');
      return;
    }
    if (!st.pencil) return;
    const tool = st.tool || 'draw';
    if (tool === 'shape') { this.shapeMove(e); return; }
    const [x, y] = this.xy(e);
    if (tool === 'erase') {
      const hit = this.rayAt(e);
      v && v.setHover(hit ? toRoom(st.run, hit.s, hit.h, OFF * 1.5) : null, ERASE_PX * 2);
      this.view.canvas.style.cursor = 'none';
      if (this.drag && this.drag.erase) this.erase(e);
      else this.say(hit ? 'Drag over the vine to rub it out · Ctrl+Z puts it back' : '');
      return;
    }
    if (this.drag && this.drag.draw) {
      const evs = e.getCoalescedEvents ? e.getCoalescedEvents() : [e];
      const raw = this.drag.raw;
      for (const ev of evs.length ? evs : [e]) {
        const hit = this.rayAt(ev);
        if (!hit) continue;
        const last = raw[raw.length - 1];
        const s = unwrapNear(st.run, hit.s, last[0]), h = Math.min(st.run.H - 0.01, Math.max(0.01, hit.h));
        if (Math.hypot(s - last[0], h - last[1]) >= 0.004) raw.push([s, h]);
        this.drag.hit = hit;
      }
      v && v.setStroke(raw);
      v && v.setHover(null);
      this.say(`${where(this.drag.hit)} · let go to make it a smooth path`);
      return;
    }
    this.view.canvas.style.cursor = 'crosshair';
    const end = this.nearEnd(x, y), hit = this.rayAt(e);
    if (!hit) { v && v.setHover(null); this.say(''); return; }
    v && v.setHover(toRoom(st.run, hit.s, hit.h, OFF * 1.5));
    this.say(end ? `${where(hit)} · drag from here to carry ${st.data.paths[end.path].name} on`
                 : `${where(hit)} · press and drag to draw a new path`);
  }
  up(e) {
    if (!this.drag) return;
    const st = this.store, d = this.drag, v = this.view.vine;
    this.drag = null;
    if (d.erase) { if (d.moved) st.changed(true); return; }
    if (d.draw) {
      v && v.setStroke(null);
      let len = 0;
      for (let i = 1; i < d.raw.length; i++) len += Math.hypot(d.raw[i][0] - d.raw[i - 1][0], d.raw[i][1] - d.raw[i - 1][1]);
      if (len < 0.015) {                             // a click, not a stroke: one point, as before
        if (d.end) { st.sel = { path: d.end.path, point: d.end.at === 'end' ? st.data.paths[d.end.path].wall_points.length - 1 : 0 }; st.changed(false); return; }
        this.addPoint(d.hit);
        return;
      }
      if (d.end) {
        const p = st.data.paths[d.end.path], room = MAX_POINTS - p.wall_points.length;
        if (room < 2) { this.say(`${p.name} has ${p.wall_points.length} points, the most a path can have: start a new path to go on.`); return; }
        const pts = fitStroke(d.raw, { maxPoints: room + 1 }).slice(1, room + 1);
        st.edit(() => {
          if (d.end.at === 'end') p.wall_points.push(...pts);
          else p.wall_points.unshift(...pts.reverse());
        });
        st.sel = { path: d.end.path, point: -1 };
        st.changed(false);
        this.say(`${p.name} carried on: ${len.toFixed(2)} m more. Ctrl+Z takes the stroke back.`);
      } else if (st.addPath(fitStroke(d.raw, { maxPoints: MAX_POINTS }))) {
        this.say(`New path, ${len.toFixed(2)} m. Ctrl+Z takes the stroke back.`);
      } else this.say(st.note);
    }
    if (d.shape && (d.moved || d.fresh)) st.changed(true);
  }
  // A click with the pencil: a point after the chosen one (the end if none), or a new path.
  addPoint(hit) {
    const st = this.store;
    if (!hit) return;
    if (!st.path) { st.addPath([[round(hit.s), round(hit.h)]]); return; }
    const pts = st.path.wall_points;
    const at = st.sel.point >= 0 ? st.sel.point + 1 : pts.length;
    const near = pts.length ? pts[Math.min(pts.length - 1, Math.max(0, at - 1))][0] : undefined;
    const s = unwrapNear(st.run, hit.s, near);
    st.edit(() => { pts.splice(at, 0, [round(s), round(hit.h)]); });
    st.sel = { path: st.sel.path, point: at };
    st.changed(false);
  }
  // Rub out whatever of the vine is under the eraser (one undo step for the whole drag).
  erase(e) {
    const st = this.store, [x, y] = this.xy(e);
    let any = false;
    for (let i = st.data.paths.length - 1; i >= 0; i--) {
      const p = st.data.paths[i], l = st.layouts[i];
      if (!l) continue;
      const c = l.curve;
      let gone;
      if (c.length < 2) {
        const q = p.wall_points[0] && this.screen(toRoom(st.run, p.wall_points[0][0], p.wall_points[0][1]));
        if (!q || Math.hypot(q[0] - x, q[1] - y) > ERASE_PX) continue;
        gone = null;
      } else {
        gone = c.map(([s, h]) => { const q = this.screen(toRoom(st.run, s, h)); return !!q && Math.hypot(q[0] - x, q[1] - y) <= ERASE_PX; });
        if (!gone.some(Boolean)) continue;
      }
      const runs = gone ? cutRuns(p.wall_points, c, gone) : [];
      if (st.data.paths.length - 1 + runs.length > MAX_PATHS) {          // a split past what a design may hold
        this.say(`Not rubbed out there: it would make more than ${MAX_PATHS} paths. Delete a path first.`);
        continue;
      }
      if (!this.drag.moved) { st.snapshot(this.drag.before); this.drag.moved = true; st.note = ''; }
      const pieces = runs.map((pts, k) => ({ ...JSON.parse(JSON.stringify(p)), wall_points: pts, name: k ? `${p.name} (${k + 1})` : p.name }));
      st.data.paths.splice(i, 1, ...pieces);
      any = true;
    }
    if (!any) return;
    if (st.sel.path >= st.data.paths.length) st.sel.path = st.data.paths.length - 1;
    st.sel.point = -1;
    st.changed(false);
    this.say('Rubbing out · let go to keep it · Ctrl+Z puts it back');
  }

  // --- Shape: points ---
  shapeDown(e) {
    const st = this.store, [x, y] = this.xy(e);
    const hp = this.nearPoint(x, y);
    if (hp) {
      // Only choosing a point changes nothing: the undo step is taken once it starts to move (keeps redo).
      const before = st.state();
      st.sel = { path: hp.path, point: hp.point };
      this.drag = { shape: true, moved: false, before };
      st.changed(false);
      this.capture(e);
      return;
    }
    const hl = this.nearLine(x, y);
    if (hl) {
      if (hl.path !== st.sel.path) { st.sel = { path: hl.path, point: -1 }; st.changed(false); return; }
      st.edit(d => { d.paths[hl.path].wall_points.splice(hl.after + 1, 0, [round(hl.s), round(hl.h)]); });
      st.sel = { path: hl.path, point: hl.after + 1 };
      st.changed(false);
      return;
    }
    const hit = this.rayAt(e);
    if (!hit) return;
    this.addPoint(hit);
    this.drag = { shape: true, moved: false, fresh: true };
    this.capture(e);
  }
  shapeMove(e) {
    const st = this.store, [x, y] = this.xy(e), v = this.view.vine;
    if (this.drag && this.drag.shape) {
      const hit = this.rayAt(e);
      if (!hit || !st.path) return;
      const pts = st.path.wall_points, k = st.sel.point;
      if (!pts[k]) return;
      if (!this.drag.moved && this.drag.before) st.snapshot(this.drag.before);
      pts[k] = [round(unwrapNear(st.run, hit.s, pts[k][0])), round(Math.min(st.run.H - 0.01, Math.max(0.01, hit.h)))];
      this.drag.moved = true;
      st.changed(false);
      this.say(where(hit) + ' · release to drop it here');
      return;
    }
    if (this.nearPoint(x, y)) { this.view.canvas.style.cursor = 'grab'; v && v.setHover(null); this.say('Drag to move this point · click to choose it'); return; }
    const hl = this.nearLine(x, y);
    if (hl) {
      this.view.canvas.style.cursor = 'copy'; v && v.setHover(null);
      this.say(hl.path === st.sel.path ? 'Click to add a point here, in the line' : `Click to choose ${st.data.paths[hl.path].name}`);
      return;
    }
    this.view.canvas.style.cursor = 'crosshair';
    const hit = this.rayAt(e);
    if (!hit) { v && v.setHover(null); this.say(''); return; }
    v && v.setHover(toRoom(st.run, hit.s, hit.h, OFF * 1.5));
    this.say(`${where(hit)} · click to add a point to ${st.path ? st.path.name : 'a new path'}`);
  }
  dropHint(e) {
    const hit = this.rayAt(e);
    this.say(hit ? `Drop to put this photo on the ${hit.seg.name}` : 'Drop the photo on a wall');
  }
  async drop(e) {
    e.preventDefault();
    const f = [...e.dataTransfer.files].find(x => /^image\//.test(x.type));
    const hit = this.rayAt(e);
    if (!f || !hit) { this.say('Drop a photo (JPEG, PNG or WebP) onto a wall'); return; }
    this.say(`Putting the photo on the ${hit.seg.name}...`);
    try { await this.store.uploadPhoto(hit.seg.id, f); this.say(`Photo on the ${hit.seg.name}`); }
    catch (err) { this.say(`Photo not saved: ${err.message}`); }
    setTimeout(() => this.say(''), 3000);
  }
}

function round(v) { return Math.round(v * 1000) / 1000; }
function where(hit) {
  const g = hit.seg;
  return `${g.name} · ${(hit.s - g.s0).toFixed(2)} m along · ${hit.h.toFixed(2)} m up`;
}
function segDist(x, y, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L)) : 0;
  return Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy);
}
