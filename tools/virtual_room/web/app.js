// The virtual room's page: music in, the desks' captured output drawn in time with it, the app's controls, recording.
//
// Timing: every captured message is stamped with the song position at which the desk sent it. A song is played here
// from the same decoded audio the desks hear; the desks run about LEAD seconds ahead (they start first), so each
// light's message for any moment has arrived before that moment plays. Each light is then shown its own delay after
// it was sent (the bulbs' network and reaction, the bar's Wi-Fi, the lamps' mesh), easing as the light itself does.
//
// Recording: the server keeps every message the desks send while recording. The clip is then made from those, a frame
// at a time at exactly 30 a second (not by filming the screen), so it is smooth and in sync on any computer, and the
// song's own audio goes in beside it.

import { RoomView } from './room3d.js';
import { VineStore, VineLayer, Pencil } from './vine.js';
import { wirePanel } from './vinepanel.js';
import { StagePlot } from './plot.js';
import { wireVibe } from './vibepanel.js';
import { DemoPlayer } from './demo.js';

const $ = (s) => document.querySelector(s);
const LEAD = 1.0;                 // seconds the desks run ahead of the speakers
const RATE = 48000;
const KEEP = 20;                  // seconds of captured messages kept behind the playhead
const FPS = 30;                   // a recording's frames a second
const MUXER = 'https://cdn.jsdelivr.net/npm/webm-muxer@5.0.3/+esm';

const app = {
  info: null, kinds: null, panes: {}, mode: 'idle',  // idle | waiting | playing | paused | live
  ctx: null, buffer: null, source: null, startCtx: 0, startPos: 0, pos: 0, song: null,
  words: false, view: 'sofa', target: 'both', leader: 'A', rec: null, ws: null, eye: 1, pendingPlay: null,
  rendering: false,
  // Silent: the song still drives the desks and the picture, nothing comes out of the speakers. The page always
  // starts silent; only the Sound switch turns it on.
  muted: true,
};

// --- the server link ---------------------------------------------------------------------------------------------

function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  app.ws = ws;
  ws.onmessage = (ev) => { for (const m of JSON.parse(ev.data)) onMessage(m); };
  ws.onclose = () => { status('Lost the server: is the window that started it still open? Retrying...'); setTimeout(connect, 2000); };
}
function send(m) { if (app.ws && app.ws.readyState === 1) app.ws.send(JSON.stringify(m)); }
function control(msg, to) { send({ op: 'app', to: to || app.target, msg }); }   // to: one pane (a demo's setup)

function onMessage(m) {
  if (m.k === 'hello') return hello(m);
  if (m.k === 'error') {
    status(m.msg);
    if (m.p === 'B' && app.panes.B && !app.panes.B.ready) { removePane('B'); $('#compare').value = ''; }
    return;
  }
  if (m.k === 'song') { app.song = m; return; }
  if (m.k === 'songs') { app.songList = m; drawSongs(); return; }
  const p = app.panes[m.p];
  if (m.k === 'pane') {
    if (m.gone) removePane(m.p);
    else { const pane = p || addPane(m.p); pane.label = m.label; pane.spec = m.spec; pane.head.textContent = paneTitle(pane); }
    return;
  }
  if (!p) return;
  switch (m.k) {
    case 'ready': p.ready = m; p.head.textContent = paneTitle(p); break;
    case 'snap': if (m.palettes) p.palettes = m.palettes; p.snap = m; if (m.p === controlPane()) fillControls(); break;
    case 'pos': p.pos = m; capture(p, m); checkStart(); break;
    case 'ack': onAck(p, m); break;
    case 'log': console.log(`desk ${m.p}:`, m.msg); break;
    case 'b': case 's': case 'l': capture(p, m); break;
  }
}

function hello(m) {
  app.info = m.room;
  window.virtualRoom = app;          // for checks from the browser console (read it, never needed by the page)
  const k = m.room.model.kinds;
  app.kinds = { ...k, byId: {} };
  for (const l of m.room.lights) app.kinds.byId[l.id] = l.driver === 'wled' && !l.pixels ? k.wled_bulb : (k[l.driver] || k.wled_bulb);
  // Each strip's own pixels: the light bar's, or a strip that runs along something drawn here (lights.json
  // "runs_along": the vine), so two strips never overwrite each other.
  app.stripOf = {};
  for (const l of m.room.lights) if (l.pixels) app.stripOf[l.id] = l.runs_along || 'bar';
  app.gamma = m.room.lampGamma;
  app.recordings = m.recordings;
  $('#state-from').textContent = `Settings: a copy from ${m.room.stateFrom}. Recordings go to ${m.recordings}.`;
  if (!app.vine) {                // the vine design (vine.js): one for the page, drawn in every pane, edited in A
    app.vine = new VineStore(app.info);
    wirePanel(app.vine, (on) => { const a = app.panes.A; if (a && a.pencil) a.pencil.setOn(on); });
    app.vine.load();
  }
  for (const n of Object.keys(app.panes)) removePane(n);
  for (const [n, pd] of Object.entries(m.panes)) {
    const p = addPane(n);
    Object.assign(p, { label: pd.label, spec: pd.spec, ready: pd.ready, snap: pd.snap, palettes: pd.palettes });
    p.head.textContent = paneTitle(p);
  }
  $('#house').checked = !!m.house;
  if (m.song) app.song = m.song;
  if (m.live) setMode('live');
  fillControls();
  loadVersions();
  app.songList = m.songs || { songs: [], current: null };
  drawSongs();
  // The song that was playing before a reload or restart: back in place, ready to play (its sound comes from the
  // server, no decoding).
  if (!app.buffer && app.songList.current && !app.songBusy) openSong(app.songList.current, { tell: false });
  if ((m.startupSongs || []).length && !app.loadingStartup) {
    app.loadingStartup = true;
    addSongs(m.startupSongs.map(s => ({ name: s.name, startup: s.i })));
  }
  const render = new URLSearchParams(location.search).get('render');
  if (render && !app.rendered) { app.rendered = true; setTimeout(() => renderRecording(render), 1500); }
}

// --- panes: one desk each -----------------------------------------------------------------------------------------

function paneTitle(p) {
  const state = p.ready ? '' : ' (starting...)';
  return `${Object.keys(app.panes).length > 1 ? p.name + ': ' : ''}${p.label || p.spec}${state}`;
}

function newTrack() { return { lines: {}, cur: { bulbs: {}, bar: null, vine: null, lamps: [] }, words: {}, show: '', heard: null }; }

function addPane(name) {
  const el = document.createElement('section');
  el.className = 'pane';
  el.innerHTML = `<div class="pane-head"></div>
    <div class="views"><div class="stage"><canvas></canvas><div class="labels"></div><div class="vine-hint" hidden></div></div>
      <div class="plot" title="The room from above: every light in its place on the plan"><canvas></canvas></div></div>
    <div class="move" title="How the lights are moving to the beat now, and why (the desk's movement mode)"></div>
    <div class="heard"></div><table class="words"></table>`;
  const host = $('#panes');
  if (name === 'A') host.prepend(el); else host.append(el);
  const p = {
    name, el, head: el.querySelector('.pane-head'), heardEl: el.querySelector('.heard'), moveEl: el.querySelector('.move'), wordsEl: el.querySelector('.words'),
    epoch: -1, accept: true, ...newTrack(),
  };
  app.panes[name] = p;
  host.classList.toggle('two', Object.keys(app.panes).length > 1);
  if (app.info) {
    p.view = new RoomView(el.querySelector('.stage canvas'), app.info, el.querySelector('.labels'));
    p.plot = new StagePlot(el.querySelector('.plot canvas'), app.info);
    p.view.setView(app.view);
    p.view.eye = app.eye;
    p.view.controls.addEventListener('start', () => { app.leader = name; });
    if (app.vine) {
      new VineLayer(p.view, app.vine, name === 'A');
      if (name === 'A') p.pencil = new Pencil(p.view, app.vine, el.querySelector('.vine-hint'));
    }
    for (const q of Object.values(app.panes)) q.view && q.view.resize();
  }
  return p;
}

function removePane(name) {
  const p = app.panes[name];
  if (!p) return;
  p.el.remove();
  if (p.view && p.view.vine) p.view.vine.dispose();
  if (p.pencil) p.pencil.dispose();
  delete app.panes[name];
  $('#panes').classList.toggle('two', Object.keys(app.panes).length > 1);
  for (const q of Object.values(app.panes)) q.view && q.view.resize();
  if (app.target === name) { app.target = 'both'; $('#target').value = 'both'; }
}

// --- captured messages: a timeline per light ---------------------------------------------------------------------

function b64(s) {
  const bin = atob(s), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function capture(p, m) {
  if (app.mode !== 'live' && (m.e < p.epoch || !p.accept)) return;   // from before the latest play, pause or seek
  file(p, m);
}

// Put a message on its light's timeline (what the desk hears goes on a timeline of its own).
function file(track, m) {
  if (m.k === 's' && typeof m.px === 'string') m.px = b64(m.px);
  else if (m.k === 'l' && typeof m.st === 'string') m.st = b64(m.st);
  const id = m.k === 'pos' ? '_heard' : m.id;
  const line = track.lines[id] || (track.lines[id] = { ev: [], i: 0 });
  line.ev.push(m);
}

function onAck(p, m) {
  if (m.cmd === 'play' || m.cmd === 'pause' || m.cmd === 'live') {
    p.epoch = m.e;
    p.accept = true;
    // Forget what was captured for the stretch that won't be heard (it ran ahead of the speakers).
    for (const line of Object.values(p.lines)) {
      line.ev = m.cmd === 'play' ? [] : line.ev.filter(e => e.t <= app.pos + 1e-6).slice(-1);
      line.i = 0;
    }
  }
}

// The latest message on a timeline at time T (moving the reading point along), or null.
function at(line, T) {
  const ev = line.ev;
  if (!ev.length) return null;
  if (line.i > ev.length || (line.i > 0 && ev[line.i - 1].t > T)) line.i = 0;
  while (line.i < ev.length && ev[line.i].t <= T) line.i++;
  if (line.i > 600) {                             // drop what's well behind
    let k = 0;
    while (k < line.i - 1 && ev[k].t < T - KEEP) k++;
    if (k > 0) { ev.splice(0, k); line.i -= k; }
  }
  return line.i ? ev[line.i - 1] : null;
}

// --- the music ---------------------------------------------------------------------------------------------------

function audioCtx() {
  if (!app.ctx) {
    app.ctx = new AudioContext({ sampleRate: RATE, latencyHint: 'playback' });
    app.gain = app.ctx.createGain();
    app.gain.gain.value = app.muted ? 0 : 1;
    app.gain.connect(app.ctx.destination);
  }
  return app.ctx;
}

// --- the song list ---------------------------------------------------------------------------------------------------
//
// Several songs are chosen at once. Each is decoded here (one at a time, so five long songs don't stall the page or
// take the laptop's memory all together) and sent to the server, which keeps it in the list (songs.py). Playing one
// from the list needs no decoding: the server sends its sound straight back, and the desks load it from its file. The
// song playing and its neighbours are kept ready here (SONG_CACHE), so Next and Previous start at once.

const SONG_CACHE = 3;             // decoded songs kept in memory: the one playing and the next and previous
const buffers = new Map();        // song id -> AudioBuffer, oldest first

async function addSongs(items) {
  const total = items.length, failed = [];
  let first = null, done = 0;
  for (const it of items) {
    done++;
    status(`Preparing ${it.name}${total > 1 ? ` (${done} of ${total})` : ''}...`);
    // The file goes to the server as it is and is decoded there (tools/listening_check/decode.py), as the
    // scorecard reads songs; a song named on the command line is read from its file there.
    let r, j;
    try {
      r = it.startup !== undefined
        ? await fetch(`/api/startup-song/${it.startup}`, { method: 'POST' })
        : await fetch(`/api/songs?name=${encodeURIComponent(it.name)}`, { method: 'POST', body: it.file });
      j = await r.json().catch(() => ({}));
    } catch (e) {
      failed.push(it.name);
      continue;
    }
    if (!r.ok) { failed.push(`${it.name} (${j.error || r.status})`); continue; }
    first ||= j.id;
  }
  const ok = total - failed.length;
  let msg = ok ? `${ok} song${ok === 1 ? '' : 's'} ready in the list.` : '';
  if (failed.length) msg += ` Couldn't read ${failed.join(', ')}: MP3, M4A, WAV, FLAC and OGG work.`;
  status(msg.trim());
  if (first && !app.buffer) openSong(first, { tell: false });    // nothing loaded yet: the first one, ready to play
}

// Keep a decoded song, dropping the longest-unused beyond SONG_CACHE (never the one loaded).
function keepBuffer(id, buf) {
  buffers.delete(id);
  buffers.set(id, buf);
  for (const old of [...buffers.keys()]) {
    if (buffers.size <= SONG_CACHE) break;
    if (!(app.song && old === app.song.id)) buffers.delete(old);
  }
}

// A song's sound from the server (as the desks hear it), made ready to play here.
async function bufferFor(id) {
  if (buffers.has(id)) { const b = buffers.get(id); keepBuffer(id, b); return b; }
  const r = await fetch(`/api/songs/${id}.pcm`);
  if (!r.ok) throw new Error(`the server has no sound for it (${r.status})`);
  const pcm = new Int16Array(await r.arrayBuffer());
  const n = pcm.length / 2, buf = audioCtx().createBuffer(2, n, RATE);
  const L = buf.getChannelData(0), R = buf.getChannelData(1);
  for (let i = 0; i < n; i++) { L[i] = pcm[2 * i] / 32768; R[i] = pcm[2 * i + 1] / 32768; }
  keepBuffer(id, buf);
  return buf;
}

// Make a song from the list the one loaded. `play`: start it straight away (Next, Previous, a click on the list).
async function openSong(id, { play: start = false, tell = true } = {}) {
  const find = () => ((app.songList && app.songList.songs) || []).find(s => s.id === id);
  if (!find()) {                  // just added: the server's word of the new list may not be here yet
    try { app.songList = await (await fetch('/api/songs')).json(); drawSongs(); } catch (e) { /* not there */ }
  }
  const entry = find();
  if (!entry) return;
  const ticket = app.songTicket = (app.songTicket || 0) + 1;     // a later choice wins over a slower earlier one
  app.songBusy = true;
  try {
    const buf = await bufferFor(id);
    if (ticket !== app.songTicket) return;
    stopAudio();
    app.pendingPlay = null;
    if (app.mode === 'live') send({ op: 'live', on: false });
    const r = await fetch(`/api/songs/${id}/play`, { method: 'POST' });
    if (!r.ok) { status(`The server didn't take the song (${r.status}).`); return; }
    const song = await r.json();
    if (ticket !== app.songTicket) return;
    app.song = song;
    app.songList.current = id;
    app.buffer = buf;
    app.pos = 0;
    setMode('paused');
    $('#seek').max = buf.duration.toFixed(2);
    $('#seek').value = 0;
    $('#song-name').textContent = entry.name;
    drawSongs();
    if (start) play(0);
    else if (tell) status(`${entry.name}: ${fmt(buf.duration)}. Press Play.`);
    readyNeighbours(id);
  } catch (e) {
    status(`Couldn't open ${entry.name}: ${e.message || e}`);
  } finally {
    if (ticket === app.songTicket) app.songBusy = false;
  }
}

// The songs either side of this one, made ready while it plays (one at a time, after a short wait).
function readyNeighbours(id) {
  clearTimeout(app.neighbourTimer);
  app.neighbourTimer = setTimeout(async () => {
    const list = app.songList.songs || [], i = list.findIndex(s => s.id === id);
    if (i < 0 || list.length < 2) return;
    for (const k of [i + 1, i - 1]) {
      const s = list[(k + list.length) % list.length];
      if (s.id !== id && !buffers.has(s.id)) { try { await bufferFor(s.id); } catch (e) { /* tried again when chosen */ } }
    }
  }, 1500);
}

function stepSong(by) {
  const list = (app.songList && app.songList.songs) || [];
  if (!list.length) { status('No songs in the list yet: Choose songs first.'); return; }
  const i = list.findIndex(s => s.id === app.songList.current);
  const next = list[((i < 0 ? (by > 0 ? -1 : 0) : i) + by + list.length) % list.length];
  openSong(next.id, { play: app.mode === 'playing' || app.mode === 'waiting' });
}

async function removeSong(id) {
  const r = await fetch(`/api/songs/${id}`, { method: 'DELETE' });
  if (!r.ok) return;
  buffers.delete(id);
  app.songList = await r.json();
  drawSongs();
}

function drawSongs() {
  const el = $('#song-list');
  if (!el) return;
  const list = (app.songList && app.songList.songs) || [];
  const cur = app.songList && app.songList.current;
  $('#song-count').textContent = list.length ? `Songs (${list.length})` : 'Songs: none yet. Choose songs picks several at once.';
  el.innerHTML = '';
  list.forEach((s, i) => {
    const li = document.createElement('li');
    const on = s.id === cur;
    if (on) { li.className = 'current'; li.setAttribute('aria-current', 'true'); }
    const b = document.createElement('button');
    b.className = 'song-pick';
    b.title = on ? 'Loaded: press to play it from the start' : 'Play this one';
    b.innerHTML = `<span class="mark" aria-hidden="true">${on ? '&#9654;' : ''}</span><span class="n">${i + 1}.</span>`
      + '<span class="t"></span><span class="len"></span>';
    b.querySelector('.t').textContent = s.name;
    b.querySelector('.len').textContent = fmt(s.seconds);
    b.onclick = () => openSong(s.id, { play: true });
    const x = document.createElement('button');
    x.className = 'song-x';
    x.title = `Take ${s.name} off the list`;
    x.setAttribute('aria-label', x.title);
    x.textContent = 'Remove';
    x.onclick = () => removeSong(s.id);
    li.append(b, x);
    el.append(li);
  });
  $('#prev').disabled = $('#next').disabled = list.length < 1;
}

function play(pos = app.pos) {
  if (!app.buffer) { status('Choose a song first (or switch on Live).'); return; }
  stopAudio();
  pos = Math.max(0, Math.min(pos, app.buffer.duration - 0.5));
  app.pos = pos;
  for (const p of Object.values(app.panes)) p.accept = false;     // until each desk says it has started
  send({ op: 'play', pos });
  app.pendingPlay = { pos, since: performance.now() };
  setMode('waiting');
}

// Start the music once every desk is LEAD ahead of where it will start (checked as their reports come in).
function checkStart() {
  if (app.mode !== 'waiting' || !app.pendingPlay) return;
  const P = app.pendingPlay.pos;
  const ready = Object.values(app.panes).every(p => p.accept && p.pos && p.pos.playing && p.pos.e === p.epoch && p.pos.t >= P + LEAD);
  if (ready) { app.pendingPlay = null; startAudio(P); }
  else if (performance.now() - app.pendingPlay.since > 8000) status('A desk is slow to start the song...');
}

function startAudio(pos) {
  const ctx = audioCtx();
  ctx.resume();
  const src = ctx.createBufferSource();
  src.buffer = app.buffer;
  src.connect(app.gain);
  app.startCtx = ctx.currentTime + 0.05;
  app.startPos = pos;
  src.start(app.startCtx, pos);
  src.onended = () => { if (app.source === src && app.mode === 'playing') pause(); };
  app.source = src;
  setMode('playing');
}

function stopAudio() {
  if (app.source) { const s = app.source; app.source = null; try { s.stop(); } catch (e) { /* already */ } }
}

function pause() {
  if (app.mode === 'playing') app.pos = songPos();
  stopAudio();
  app.pendingPlay = null;
  send({ op: 'pause', pos: app.pos });
  setMode('paused');
}

// Where the song is, as heard: the audio clock less what the sound system still holds.
function songPos() {
  const ctx = app.ctx;
  const latency = (ctx.outputLatency || 0) + (ctx.baseLatency || 0);
  return app.startPos + (ctx.currentTime - app.startCtx) - latency;
}

function setLive(on) {
  stopAudio();
  app.pendingPlay = null;
  send({ op: 'live', on });
  setMode(on ? 'live' : (app.buffer ? 'paused' : 'idle'));
}

function setMode(mode) {
  app.mode = mode;
  $('#play').textContent = mode === 'playing' || mode === 'waiting' ? 'Pause' : 'Play';
  $('#live').classList.toggle('on', mode === 'live');
  $('#live').textContent = mode === 'live' ? 'Live: on' : 'Live: off';
  document.body.dataset.mode = mode;
}

// --- each frame ---------------------------------------------------------------------------------------------------

let lastFrame = performance.now();

function frame(now) {
  requestAnimationFrame(frame);
  step(now);
}

// One frame: each desk's lights moved to now and drawn. Also for scripts: a page in the background gets no animation
// frames, so a session driving it unseen calls vr.step() before reading or saving the picture.
function step(now = performance.now()) {
  const dt = Math.min(0.1, (now - lastFrame) / 1000);
  lastFrame = now;
  if (!app.info || app.rendering) return;
  let T;
  if (app.mode === 'playing') { app.pos = songPos(); T = app.pos; }
  else if (app.mode === 'live') T = Date.now() / 1000;
  else if (app.mode === 'waiting') T = null;            // hold the picture until the music starts
  else T = Infinity;                                     // paused or idle: the room as the desk has it now

  for (const p of Object.values(app.panes)) {
    if (!p.view) continue;
    if (T !== null) advance(p, T, dt);
    p.view.update(p.cur, app.kinds);
    if (Object.keys(app.panes).length > 1 && app.leader !== p.name && app.panes[app.leader]) p.view.copyView(app.panes[app.leader].view);
    p.view.render();
    const texts = readout(p);
    p.view.placeLabels(texts, app.words);
    drawWords(p, texts);
    if (p.plot && app.showPlan && now - (p.plotAt || 0) >= 1000 / 30) { p.plotAt = now; p.plot.draw(p.cur, p.words); }
  }
  tick();
}

// The clock and the recording's end, also run on a timer: a page in the background gets few frames.
function tick() {
  if (app.mode === 'playing') app.pos = songPos();
  if (app.mode === 'playing' && !$('#seek').matches(':active')) $('#seek').value = app.pos.toFixed(2);
  $('#time').textContent = app.mode === 'live' ? 'live' : `${fmt(app.pos)} / ${fmt(app.buffer ? app.buffer.duration : 0)}`;
  if (app.rec && !app.rec.stopping) {
    const left = app.rec.seconds - (app.mode === 'live' ? (Date.now() / 1000 - app.rec.t0) : app.pos - app.rec.from);
    $('#record').textContent = `Stop recording (${Math.max(0, left).toFixed(0)} s)`;
    if (left <= 0 && app.mode !== 'waiting') { app.rec.stopping = true; stopRecording(); }
  }
}

// Move a pane (or a recording's track) to time T, each light its own delay behind, easing as the light does.
function advance(p, T, dt) {
  const k = app.kinds;
  for (const [id, line] of Object.entries(p.lines)) {
    if (id === '_heard') {
      const e = at(line, T);
      if (e) { if (e.show) p.show = e.show; if (e.f) p.heard = e.f; if (e.move !== undefined) p.move = e.move; }
      continue;
    }
    const kind = k.byId[id] || k.wled_bulb;
    const e = at(line, T - kind.delay);
    if (!e) continue;
    if (e.n !== undefined) p.words[id] = e;            // the words as the light shows it now
    const ease = kind.fade > 0 ? 1 - Math.exp(-dt / (kind.fade / 3)) : 1;
    if (e.k === 'b') {
      const c = p.cur.bulbs[id] || (p.cur.bulbs[id] = { d: [0, 0, 0], wd: [0, 0, 0], w: 0 });
      for (let i = 0; i < 3; i++) {
        c.d[i] += (e.d[i] - c.d[i]) * ease;
        c.wd[i] += ((e.wd ? e.wd[i] : 0) - c.wd[i]) * ease;   // the white LEDs (older recordings have none)
      }
      c.w = e.w;
    } else if (e.k === 's') {
      const s = app.stripOf[id] || 'bar';
      if (!p.cur[s] || p.cur[s].length !== e.px.length) p.cur[s] = new Float32Array(e.px.length);
      for (let i = 0; i < e.px.length; i++) p.cur[s][i] = e.px[i] / 255;
    } else if (e.k === 'l') {
      const n = e.st.length / 3;
      app.info.model.lamps.list.forEach((lp, i) => {
        // Each lamp's base point and its shade (a quarter of the way on), as Lamp OS spreads a palette.
        const pick = (u) => { const j = Math.min(n - 1, Math.floor((((u % 1) + 1) % 1) * n)) * 3; return [e.st[j], e.st[j + 1], e.st[j + 2]]; };
        const a = pick(lp.at), b = pick(lp.at + 0.25);
        const target = [0, 1, 2].map(c => (app.gamma[a[c]] * 0.7 + app.gamma[b[c]] * 0.3) / 255);
        const cur = p.cur.lamps[i] || (p.cur.lamps[i] = [0, 0, 0]);
        for (let c = 0; c < 3; c++) cur[c] += (target[c] - cur[c]) * ease;
      });
    }
  }
}

// Each light's level and colour, in words (Peter is colour blind: never colour alone).
function readout(p) {
  const out = {};
  for (const [id, e] of Object.entries(p.words)) {
    out[id] = e.k === 'l' ? e.n : `${Math.round(e.pc)}% ${e.n}`;
    // Each lamp on its own (its spot on the palette), as `lamps#0`, `lamps#1`...
    if (e.k === 'l' && e.each) e.each.forEach(([n, pc], i) => { out[`${id}#${i}`] = /^off/i.test(n) ? n : `${Math.round(pc)}% ${n}`; });
  }
  return out;
}

function heardLine(p) {
  const f = p.heard, bits = [];
  if (p.show) bits.push(p.show);
  if (f && app.mode !== 'idle') {
    bits.push(f.bpm ? `${f.bpm} bpm (sure ${Math.round((f.conf || 0) * 100)}%)` : 'no beat yet');
    bits.push(`energy ${Math.round(f.energy * 100)}%`, `drums ${Math.round(f.perc * 100)}%`, `voice ${Math.round(f.lead * 100)}%`);
    if (f.source) bits.push(`hearing: ${f.source}`);
  }
  return bits.join(' · ');
}

function drawWords(p, texts) {
  const move = p.move && app.mode !== 'idle' ? `Movement: ${p.move}` : '';
  if (p.moveEl.textContent !== move) p.moveEl.textContent = move;
  if (!app.words) { p.wordsEl.innerHTML = ''; p.heardEl.textContent = ''; return; }
  const rows = app.info.lights.filter(l => texts[l.id] !== undefined).map(l => {
    let row = `<tr><td>${l.name}</td><td>${texts[l.id]}</td></tr>`;
    if (l.driver === 'wisp') app.info.model.lamps.list.forEach((lp, i) => {
      if (texts[`${l.id}#${i}`] !== undefined) row += `<tr><td>${l.name}: ${lp.name}</td><td>${texts[`${l.id}#${i}`]}</td></tr>`;
    });
    return row;
  }).join('');
  if (p.wordsEl._rows !== rows) { p.wordsEl.innerHTML = rows; p.wordsEl._rows = rows; }
  p.heardEl.textContent = heardLine(p);
}

// --- the app's controls ------------------------------------------------------------------------------------------

function controlPane() { return app.target === 'B' && app.panes.B ? 'B' : 'A'; }

function fillControls() {
  const p = app.panes[controlPane()];
  const s = p && p.snap;
  if (!s || !s.mode) return;
  const mode = s.mode.name || 'living';
  document.querySelectorAll('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  const set = (s.mode.settings || {})[mode] || {};
  const music = (s.mode.settings || {}).music || {};
  const look = $('#look');
  if (document.activeElement !== look) {
    const whites = ((s.mode.whites || {})[mode] || (s.mode.whites || {}).music || []);
    const groups = {};
    for (const pl of p.palettes || []) (groups[pl.category] = groups[pl.category] || []).push(pl);
    let html = `<optgroup label="Whites">${whites.map(w => `<option value="${w.id}">${w.name}</option>`).join('')}</optgroup>`;
    for (const [g, list] of Object.entries(groups)) html += `<optgroup label="${g}">${list.map(pl => `<option value="${pl.id}">${pl.name}</option>`).join('')}</optgroup>`;
    if (look._html !== html) { look.innerHTML = html; look._html = html; }
    look.value = set.palette || music.palette;
  }
  const vibe = $('#vibe');
  if (document.activeElement !== vibe) {
    const html = Object.entries(s.mode.vibes || {}).map(([id, n]) => `<option value="${id}">${n}</option>`).join('');
    if (vibe._html !== html) { vibe.innerHTML = html; vibe._html = html; }
    vibe.value = music.vibe;
  }
  const scene = $('#scene');
  if (document.activeElement !== scene) {
    const html = Object.entries(s.mode.scenes || {}).map(([id, n]) => `<option value="${id}">${n}</option>`).join('');
    if (scene._html !== html) { scene.innerHTML = html; scene._html = html; }
    scene.value = s.mode.scene;
  }
  setDial('excitement', set.excitement);
  setDial('background', set.background);
  setDial('freedom', music.freedom);
  if (app.vibePanel) app.vibePanel.fill(s);
  if (document.activeElement !== $('#flow')) $('#flow').checked = !!music.flow;
  setDial('master', s.master !== undefined ? s.master / 100 : 1);
  if (document.activeElement !== $('#burn')) $('#burn').checked = !!s.mode.firelightBurn;
  $('#music-only').hidden = mode !== 'music';
  $('#theatre-only').hidden = mode !== 'theatre';
  $('#playing').textContent = s.running && s.running.show ? s.running.show : '';
  if (document.activeElement !== $('#hour') && s.hour === null && s.realHour !== null && s.realHour !== undefined) {
    $('#hour-now').checked = true;
    $('#hour').value = s.realHour;
    $('#hour-out').textContent = `now (${clock(s.realHour)})`;
  }
}

function setDial(name, v) {
  const el = $(`#${name}`);
  if (v === undefined || v === null || document.activeElement === el) return;
  el.value = v;
  $(`#${name}-out`).textContent = `${Math.round(v * 100)}%`;
}

function currentMode() {
  const s = app.panes[controlPane()] && app.panes[controlPane()].snap;
  return (s && s.mode && s.mode.name) || 'living';
}

function wireControls() {
  document.querySelectorAll('#modes button').forEach(b => b.onclick = () => {
    control({ type: 'mode_set', mode: b.dataset.mode, scene: b.dataset.mode === 'theatre' ? $('#scene').value : undefined });
  });
  $('#scene').onchange = (e) => control({ type: 'mode_set', mode: 'theatre', scene: e.target.value });
  $('#look').onchange = (e) => control({ type: 'mode_tune', mode: currentMode(), palette: e.target.value });
  $('#vibe').onchange = (e) => control({ type: 'mode_tune', mode: 'music', vibe: e.target.value });
  app.vibePanel = wireVibe(control);
  $('#flow').onchange = (e) => control({ type: 'mode_tune', mode: 'music', flow: e.target.checked });
  const dial = (name, msg) => {
    const el = $(`#${name}`);
    let t = 0;
    el.oninput = () => {
      $(`#${name}-out`).textContent = `${Math.round(el.value * 100)}%`;
      clearTimeout(t);
      t = setTimeout(() => control(msg(Number(el.value))), 120);
    };
  };
  dial('excitement', v => ({ type: 'mode_tune', mode: currentMode(), excitement: v }));
  dial('background', v => ({ type: 'mode_tune', mode: currentMode(), background: v }));
  dial('freedom', v => ({ type: 'mode_tune', mode: 'music', freedom: v }));
  dial('master', v => ({ type: 'master', value: Math.round(v * 100) }));
  $('#burn').onchange = (e) => control({ type: 'firelight_burn', on: e.target.checked });
  $('#house').onchange = (e) => send({ op: 'house', to: app.target, on: e.target.checked });
  const hourOut = () => { $('#hour-out').textContent = $('#hour-now').checked ? 'now' : clock(Number($('#hour').value)); };
  $('#hour').oninput = () => { $('#hour-now').checked = false; hourOut(); };
  $('#hour').onchange = () => send({ op: 'hour', to: app.target, value: Number($('#hour').value) });
  $('#hour-now').onchange = (e) => { hourOut(); send({ op: 'hour', to: app.target, value: e.target.checked ? null : Number($('#hour').value) }); };
  $('#target').onchange = (e) => { app.target = e.target.value; fillControls(); };
  $('#compare').onchange = (e) => {
    const v = e.target.value;
    send({ op: 'pane', pane: 'B', spec: v || null });
    if (v && !app.panes.B) addPane('B');
  };

  $('#file').onchange = (e) => {
    const files = [...e.target.files];
    e.target.value = '';
    if (files.length) addSongs(files.map(f => ({ name: f.name, file: f })));
  };
  $('#prev').onclick = () => stepSong(-1);
  $('#next').onclick = () => stepSong(1);
  $('#song-toggle').onclick = () => {
    const open = $('#songs').classList.toggle('open');
    $('#song-toggle').setAttribute('aria-expanded', open);
    $('#song-toggle').textContent = open ? 'Hide list' : 'Show list';
  };
  $('#play').onclick = () => {
    if (app.mode === 'playing' || app.mode === 'waiting') pause();
    else { if (app.mode === 'live') send({ op: 'live', on: false }); play(app.pos); }
  };
  $('#seek').onchange = (e) => {
    const v = Number(e.target.value);
    if (app.mode === 'playing' || app.mode === 'waiting') play(v);
    else { app.pos = v; if (app.buffer) send({ op: 'pause', pos: v }); }
  };
  $('#live').onclick = () => setLive(app.mode !== 'live');
  const demo = new DemoPlayer({
    openSong, play, pause, songPos, playing: () => app.mode === 'playing', control, status, lead: LEAD,
    caption: $('#demo-caption'), button: $('#demo'),
  });
  $('#demo').onclick = () => demo.toggle();
  $('#words').onchange = (e) => { app.words = e.target.checked; };
  // The plan (the room from above) beside the 3D room: hidden unless chosen, remembered in this browser; ?plan=1 shows
  // it for a run that needs it whatever was chosen.
  const planWanted = () => {
    if (new URLSearchParams(location.search).get('plan') === '1') return true;
    try { return localStorage.getItem('virtual-room.show-plan') === '1'; } catch (e) { return false; }
  };
  const setPlan = (on, keep) => {
    app.showPlan = on;
    document.body.classList.toggle('show-plan', on);
    $('#show-plan').textContent = on ? 'Hide plan' : 'Show plan';
    $('#show-plan').setAttribute('aria-pressed', on);
    if (keep) { try { localStorage.setItem('virtual-room.show-plan', on ? '1' : '0'); } catch (e) { /* private window: this time only */ } }
    for (const p of Object.values(app.panes)) p.view && p.view.resize();
  };
  $('#show-plan').onclick = () => setPlan(!app.showPlan, true);
  setPlan(planWanted(), false);
  $('#view').onchange = (e) => {
    app.view = e.target.value;
    for (const p of Object.values(app.panes)) p.view && p.view.setView(app.view);
  };
  $('#eye').oninput = (e) => {
    app.eye = Math.pow(2, Number(e.target.value));
    $('#eye-out').textContent = `${Number(e.target.value) >= 0 ? '+' : ''}${Number(e.target.value).toFixed(1)} stops`;
    for (const p of Object.values(app.panes)) if (p.view) p.view.eye = app.eye;
  };
  $('#sound').checked = !app.muted;
  $('#sound').onchange = (e) => { app.muted = !e.target.checked; if (app.gain) app.gain.gain.value = app.muted ? 0 : 1; };
  $('#record').onclick = () => (app.rec ? stopRecording() : startRecording());
  $('#bad-bit').onclick = async () => {
    const pos = app.mode === 'playing' ? songPos() : app.pos;
    const j = await fetch('/api/bad-bit', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pos }),
    }).then(r => r.json()).catch(() => ({ error: 'no answer' }));
    if (j.error) status(`Couldn't note it: ${j.error}`);
    else {
      const at = `${Math.floor(j.pos / 60)}:${String(Math.floor(j.pos % 60)).padStart(2, '0')}`;
      status(`Noted: ${j.song || 'the live input'} at ${at}, in ${j.file}`);
    }
  };
  window.addEventListener('resize', () => { for (const p of Object.values(app.panes)) p.view && p.view.resize(); });
  window.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    if (e.code === 'Space') { e.preventDefault(); $('#play').click(); }
  });
}

async function loadVersions() {
  try {
    const list = await (await fetch('/api/versions')).json();
    const sel = $('#compare');
    sel.innerHTML = '<option value="">Nothing (one desk)</option>' +
      list.map(v => `<option value="${v.spec}">${v.spec === 'here' ? 'This copy again (try other settings)' : v.label}</option>`).join('');
    sel.value = app.panes.B ? app.panes.B.spec : '';
  } catch (e) { /* the list is a convenience */ }
}

// --- recording: the desks' messages for a stretch, then a clip made from them ----------------------------------------

function settingsLine(p) {
  const s = p.snap;
  if (!s || !s.mode) return '';
  const m = s.mode.name, set = (s.mode.settings || {})[m] || {};
  const bits = [`mode ${m}`];
  const look = $('#look').querySelector(`option[value="${set.palette}"]`);
  if (set.palette) bits.push(`look ${look ? look.textContent : set.palette}`);
  if (m === 'music') bits.push(`vibe ${(s.mode.vibes || {})[(s.mode.settings.music || {}).vibe] || (s.mode.settings.music || {}).vibe}`);
  if (set.excitement !== undefined) bits.push(`excitement ${Math.round(set.excitement * 100)}%`);
  bits.push(`brightness ${s.master}%`);
  if (s.hour !== null && s.hour !== undefined) bits.push(`time of day ${clock(s.hour)}`);
  return bits.join(', ');
}

// Record: `seconds` of the song from where it is (or of live sound), then make the clip. Returns the folder.
async function startRecording(opts = {}) {
  const seconds = opts.seconds || Number($('#rec-len').value);
  const name = opts.name || $('#rec-name').value || 'demo';
  const panes = {};
  for (const p of Object.values(app.panes)) panes[p.name] = { settings: settingsLine(p) };
  const from = opts.from !== undefined ? opts.from : app.pos;
  const r = await (await fetch('/api/record/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, from, seconds, panes, view: app.view, stillEvery: Number($('#rec-every').value) }),
  })).json();
  app.rec = { id: r.id, folder: r.folder, seconds, from, t0: Date.now() / 1000 };
  $('#record').classList.add('on');
  status(`Recording to ${r.folder}`);
  // Already playing: it records from here on. Otherwise the song starts a little before the stretch, so the desk has
  // been listening for a while when it starts, as it would have in the room (it learns each song's levels as it goes).
  if (app.mode !== 'live' && app.mode !== 'playing') play(Math.max(0, from - (opts.warm !== undefined ? opts.warm : 8)));
  return new Promise(res => { app.rec.done = res; });
}

async function stopRecording() {
  const rec = app.rec;
  if (!rec) return;
  app.rec = null;
  if (app.mode === 'playing' || app.mode === 'waiting') pause();
  await new Promise(r => setTimeout(r, 300));     // the last messages reach the server
  const live = app.mode === 'live';
  const seconds = live ? Date.now() / 1000 - rec.t0 : Math.min(rec.seconds, Math.max(0, app.pos - rec.from));
  await fetch('/api/record/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                     body: JSON.stringify({ from: rec.from, seconds }) });
  $('#record').classList.remove('on');
  await renderRecording(rec.id);
  if (rec.done) rec.done(rec.folder);
}

// Make the clip, the stills and a contact sheet from a recording's messages: 30 frames a second, each light at its own
// delay as in the room, every light's level and colour in words under the picture.
async function renderRecording(id) {
  app.rendering = true;
  const btn = $('#record');
  try {
    const base = `/api/recording/${id}`;
    const meta = await (await fetch(`${base}/meta.json`)).json();
    const lines = (await (await fetch(`${base}/events.jsonl`)).text()).split('\n').filter(Boolean).map(l => JSON.parse(l));
    const names = [...new Set(lines.map(m => m.p))].filter(n => app.panes[n]);
    // Each desk's messages after its last play before the end (a recording holds one stretch).
    const tracks = {};
    for (const n of names) {
      const mine = lines.filter(m => m.p === n);
      const plays = mine.filter(m => m.k === 'ack' && m.cmd === 'play');
      const epoch = plays.length ? plays[plays.length - 1].e : -1;
      const t = { ...newTrack(), name: n, label: (meta.panes[n] || {}).label || app.panes[n].label };
      for (const m of mine) if ((m.k === 'b' || m.k === 's' || m.k === 'l' || m.k === 'pos') && (meta.live || m.e === epoch)) file(t, m);
      tracks[n] = t;
    }
    let from = meta.from || 0, seconds = meta.seconds_recorded || meta.seconds || 10;
    if (meta.live) {                                 // live: stamps are clock times
      const ts = lines.filter(m => m.t > 1e9).map(m => m.t);
      from = Math.min(...ts) + 1; seconds = Math.max(1, Math.max(...ts) - from);
    }
    const n = names.length, cw = n > 1 ? 960 : 1280, ch = Math.round(cw * 9 / 16), H = ch + 300;
    const canvas = document.createElement('canvas');
    canvas.width = cw * n; canvas.height = H;
    const g = canvas.getContext('2d');
    // Draw each pane's room at the clip's size.
    for (const nm of names) { const v = app.panes[nm].view; v.renderer.setSize(cw, ch, false); v.camera.aspect = cw / ch; v.camera.updateProjectionMatrix(); }

    const { Muxer, ArrayBufferTarget } = await import(MUXER);
    let audio = null;
    if (!meta.live) {
      const r = await fetch(`${base}/audio.wav`);
      if (r.ok) audio = await audioCtx().decodeAudioData(await r.arrayBuffer());
    }
    const muxer = new Muxer({ target: new ArrayBufferTarget(),
      video: { codec: 'V_VP9', width: canvas.width, height: canvas.height, frameRate: FPS },
      audio: audio ? { codec: 'A_OPUS', sampleRate: RATE, numberOfChannels: 2 } : undefined });
    const venc = new VideoEncoder({ output: (c, m) => muxer.addVideoChunk(c, m), error: e => console.error(e) });
    venc.configure({ codec: 'vp09.00.10.08', width: canvas.width, height: canvas.height, bitrate: 10e6, framerate: FPS });
    if (audio) {
      const aenc = new AudioEncoder({ output: (c, m) => muxer.addAudioChunk(c, m), error: e => console.error(e) });
      aenc.configure({ codec: 'opus', sampleRate: RATE, numberOfChannels: 2, bitrate: 160000 });
      const L = audio.getChannelData(0), R = audio.numberOfChannels > 1 ? audio.getChannelData(1) : L;
      const total = Math.min(L.length, Math.round(seconds * RATE));
      for (let i = 0; i < total; i += 4800) {
        const len = Math.min(4800, total - i), data = new Float32Array(len * 2);
        data.set(L.subarray(i, i + len), 0); data.set(R.subarray(i, i + len), len);
        aenc.encode(new AudioData({ format: 'f32-planar', sampleRate: RATE, numberOfFrames: len, numberOfChannels: 2,
                                    timestamp: Math.round(i / RATE * 1e6), data }));
      }
      await aenc.flush();
    }
    const frames = Math.round(seconds * FPS), every = Math.max(1, Math.round((meta.stillEvery || 2) * FPS));
    const stills = [], uploads = [];
    // Start a second early so each light has eased to where it was at the first frame.
    for (let k = -FPS; k < frames; k++) {
      const T = from + k / FPS;
      for (const nm of names) advance(tracks[nm], T, 1 / FPS);
      if (k < 0) continue;
      g.fillStyle = '#0b0b0d'; g.fillRect(0, 0, canvas.width, H);
      names.forEach((nm, i) => {
        const t = tracks[nm], v = app.panes[nm].view, x = i * cw;
        v.update(t.cur, app.kinds); v.render();
        g.drawImage(v.canvas, x, 0, cw, ch);
        overlay(g, t, x, cw, ch, meta.live ? `${(k / FPS).toFixed(1)} s` : fmt(T), meta.panes[nm] || {});
      });
      venc.encode(new VideoFrame(canvas, { timestamp: Math.round(k / FPS * 1e6) }), { keyFrame: k % (FPS * 2) === 0 });
      if (k % every === 0) {
        const idx = stills.length;
        const blob = await new Promise(res => canvas.toBlob(res, 'image/png'));
        uploads.push(fetch(`/api/record/${id}/still-${String(idx).padStart(4, '0')}.png`, { method: 'PUT', body: blob }));
        stills.push({ bm: await createImageBitmap(canvas, { resizeWidth: 480 * n, resizeHeight: Math.round(480 * H / cw) }), t: meta.live ? k / FPS : T });
      }
      if (venc.encodeQueueSize > 8) await new Promise(r => setTimeout(r, 0));
      if (k % 15 === 0) btn.textContent = `Making the clip ${Math.round(100 * k / frames)}%`;
    }
    await venc.flush();
    muxer.finalize();
    uploads.push(fetch(`/api/record/${id}/clip.webm`, { method: 'PUT', body: muxer.target.buffer }));
    if (stills.length) {
      const w = stills[0].bm.width, h = stills[0].bm.height, cols = Math.min(n > 1 ? 2 : 4, stills.length);
      const sheet = document.createElement('canvas');
      sheet.width = w * cols; sheet.height = (h + 28) * Math.ceil(stills.length / cols);
      const sg = sheet.getContext('2d');
      sg.fillStyle = '#0b0b0d'; sg.fillRect(0, 0, sheet.width, sheet.height);
      stills.forEach((s, i) => {
        const x = (i % cols) * w, y = Math.floor(i / cols) * (h + 28);
        sg.drawImage(s.bm, x, y + 28);
        sg.fillStyle = '#f2f2f2'; sg.font = '600 16px system-ui, sans-serif';
        sg.fillText(meta.live ? `${s.t.toFixed(1)} s` : fmt(s.t), x + 8, y + 20);
      });
      const blob = await new Promise(res => sheet.toBlob(res, 'image/png'));
      uploads.push(fetch(`/api/record/${id}/contact-sheet.png`, { method: 'PUT', body: blob }));
    }
    await Promise.all(uploads);
    status(`Saved: ${app.recordings}\\${id} (clip.webm, contact-sheet.png, stills, timeline.md)`);
  } catch (e) {
    console.error(e);
    status(`Couldn't make the clip: ${e.message || e}. The recording's messages and timeline are kept.`);
  } finally {
    app.rendering = false;
    btn.textContent = 'Record';
    for (const p of Object.values(app.panes)) p.view && p.view.resize();
  }
}

// Under each room in a clip: which desk, the time, what it's doing and every light in words.
function overlay(g, t, x, cw, ch, time, pane) {
  g.fillStyle = 'rgba(0,0,0,0.62)'; g.fillRect(x, 0, cw, 34);
  g.fillStyle = '#f2f2f2'; g.font = '600 18px system-ui, sans-serif';
  g.fillText(`${t.name}: ${t.label}   ${time}`, x + 12, 23);
  g.font = '14px system-ui, sans-serif';
  g.fillStyle = '#bdbdbd';
  g.fillText(trim(pane.settings || '', 120), x + 12, ch + 22);
  g.fillStyle = '#e6e6e6';
  g.fillText(trim(heardLine(t), 125), x + 12, ch + 44);
  const texts = readout(t);
  const rows = app.info.lights.filter(l => texts[l.id] !== undefined);
  const half = Math.ceil(rows.length / 2);
  rows.forEach((l, k) => {
    const col = k < half ? 0 : 1, row = k % half;
    g.fillStyle = '#9a9a9a'; g.fillText(l.name, x + 12 + col * cw / 2, ch + 76 + row * 36);
    g.fillStyle = '#f2f2f2'; g.fillText(trim(texts[l.id], 48), x + 122 + col * cw / 2, ch + 76 + row * 36);
  });
}

// --- small things ------------------------------------------------------------------------------------------------

function fmt(s) { s = Math.max(0, s || 0); return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`; }
function clock(h) { const hh = Math.floor(h), mm = Math.round((h - hh) * 60); return `${String(hh).padStart(2, '0')}:${String(mm % 60).padStart(2, '0')}`; }
function trim(s, n) { return s.length > n ? s.slice(0, n - 1) + '…' : s; }
function status(t) { $('#status').textContent = t; }

window.vr = { app, play, pause, setLive, startRecording, renderRecording, control, send, step };   // for scripts and checking
wireControls();
connect();
requestAnimationFrame(frame);
setInterval(tick, 250);
