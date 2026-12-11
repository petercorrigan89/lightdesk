// The vine's controls beside the room: the pencil, the paths, each path's LEDs, the figures (length, current, power),
// what it plays and the wall photos. Everything the vine is lives in VineStore (vine.js); this only shows and edits it.

import { DENSITIES, MIN_SIZE, figures, photoLook, settingsOf, unwrapNear, layout, previewPattern } from './vine.js';
import { LED_TYPES, TYPE_ORDER, SHOW_LEVEL, power, feedWords, typeOf, picksArt, bendOf } from './vinekit.js';
import { grow, growRoom, newSeed, suggestedArt, PATTERN_WORDS } from './vinegrow.js';

const $ = (s) => document.querySelector(s);

export function wirePanel(store, onPencil) {
  const el = {
    pencil: $('#pencil'), path: $('#vine-path'), name: $('#vine-name'), by: $('#vine-by'),
    spacing: $('#vine-spacing'), spacingOut: $('#vine-spacing-out'), count: $('#vine-count'),
    size: $('#vine-size'), sizeOut: $('#vine-size-out'), glow: $('#vine-glow'), glowOut: $('#vine-glow-out'),
    reverse: $('#vine-reverse'), smooth: $('#vine-smooth'), figures: $('#vine-figures'),
    saved: $('#vine-saved'), settings: $('#vine-settings'), type: $('#vine-type'), typeNote: $('#vine-type-note'),
    art: $('#vine-art'), weave: $('#vine-weave'), allOver: $('#vine-all-over'), suggest: $('#vine-suggest'),
    tools: $('#vine-tools'), toolNote: $('#vine-tool-note'), tendrils: $('#vine-tendrils'),
    sugWhere: $('#sug-where'), sugWild: $('#sug-wild'), sugWildOut: $('#sug-wild-out'), sugBox: $('#sug-box'),
    sugWords: $('#sug-words'), sugBack: $('#sug-back'), sugForward: $('#sug-forward'), sugCount: $('#sug-count'),
    sugPlay: $('#sug-play'), sugKeep: $('#sug-keep'), sugDrop: $('#sug-drop'), sugPlaying: $('#sug-playing'),
    earlierList: $('#vine-earlier-list'), restore: $('#vine-restore'),
    wall: $('#photo-wall'), look: $('#photo-look'), note: $('#photo-note'), file: $('#photo-file'),
    left: $('#photo-left'), width: $('#photo-width'), bottom: $('#photo-bottom'), height: $('#photo-height'),
  };
  el.spacing.max = DENSITIES.length - 1;
  el.type.innerHTML = TYPE_ORDER.map(k => `<option value="${k}">${LED_TYPES[k].name}</option>`).join('');
  el.wall.innerHTML = store.run.segs.map(g => `<option value="${g.id}">${g.name}</option>`).join('');
  el.wall.value = 'dj';

  const setPencil = (on) => {
    store.pencil = on;
    el.pencil.textContent = on ? 'Pencil: on' : 'Pencil: off';
    el.pencil.classList.toggle('on', on);
    el.pencil.setAttribute('aria-pressed', on);
    onPencil(on);
    store.changed(false);
  };
  el.pencil.onclick = () => setPencil(!store.pencil);

  // What the pencil does: Draw (freehand strokes), Shape (points), Erase. Choosing one turns the pencil on.
  const TOOL_NOTES = {
    draw: 'Press and drag on a wall to draw in one stroke; let go and it becomes a smooth path. Start on a path\'s end (a ring) to carry it on. A click adds one point. Right-drag looks around, scroll moves closer.',
    shape: 'Drag a point to move it, click a line to add a point in it, click a wall to add one after the chosen point. Delete removes the chosen point.',
    erase: 'Drag over the vine to rub it out; through the middle it leaves two paths. Ctrl+Z puts it back.',
  };
  const setTool = (tool) => {
    store.tool = tool;
    for (const b of el.tools.querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.tool === tool);
    el.toolNote.textContent = TOOL_NOTES[tool];
    if (!store.pencil) setPencil(true); else store.changed(false);
  };
  el.tools.onclick = (e) => { const b = e.target.closest('button[data-tool]'); if (b) setTool(b.dataset.tool); };
  el.toolNote.textContent = TOOL_NOTES[store.tool];

  // A slider or field: one undo step for the whole drag, saved when let go.
  let sliding = false;
  const setting = (input, key, read, evt = 'input') => {
    input.addEventListener(evt, () => {
      const p = store.path;
      if (!p) return;
      if (!sliding) { store.snapshot(); sliding = true; }
      // The hidden strip is one strip in one housing, so its Glow is the whole vine's: every hidden-strip path follows.
      const cove = (q) => typeOf(settingsOf(q)).look === 'cove';
      const all = key === 'glow' && cove(p) ? store.data.paths.filter(cove) : [p];
      for (const q of all) q.settings = { ...settingsOf(q), [key]: read() };
      store.changed(false);
    });
    input.addEventListener('change', () => { sliding = false; store.changed(true); });
  };
  setting(el.by, 'by', () => el.by.value, 'change');
  setting(el.spacing, 'per_metre', () => DENSITIES[Number(el.spacing.value)]);
  setting(el.count, 'count', () => Math.max(1, Math.min(3000, Math.round(Number(el.count.value) || 1))));
  setting(el.size, 'size_mm', () => Number(el.size.value));
  setting(el.glow, 'glow', () => Number(el.glow.value));
  setting(el.reverse, 'reverse', () => el.reverse.checked, 'change');
  setting(el.smooth, 'smooth', () => el.smooth.checked, 'change');
  setting(el.tendrils, 'tendrils', () => el.tendrils.checked, 'change');
  el.name.addEventListener('change', () => {
    if (store.path) store.edit(() => { store.path.name = el.name.value.trim().slice(0, 60) || store.path.name; });
  });
  el.path.onchange = () => { store.sel = { path: Number(el.path.value), point: -1 }; store.changed(false); };

  // The LED type: sets the spacing, size, glow and look; the sliders can still fine-tune it.
  el.type.onchange = () => {
    const p = store.path, t = LED_TYPES[el.type.value];
    if (!p || !t) return;
    store.edit(() => {
      const extra = t.per_metre ? { by: 'spacing', per_metre: t.per_metre, size_mm: t.size_mm, glow: t.glow } : {};
      p.settings = { ...settingsOf(p), type: el.type.value, ...extra };
    });
  };

  // Art crossings: each behind the frame (the default: hidden and off) or over it and lit. Auto puts back the chosen
  // crossings made from the room photos (path.picks, each with its reason); All behind clears every choice.
  el.weave.onclick = () => { if (store.path) store.edit(() => { store.path.art = picksArt(store.path); }); };
  el.allOver.onclick = () => { if (store.path && store.path.art) store.edit(() => { delete store.path.art; }); };
  el.art.onclick = (e) => {
    const b = e.target.closest('button[data-key]');
    if (!b || !store.path) return;
    const key = b.dataset.key, now = (store.path.art || {})[key] === 'over' ? 'over' : 'behind';
    store.edit(() => { store.path.art = { ...(store.path.art || {}), [key]: now === 'behind' ? 'over' : 'behind' }; });
  };

  // Suggest: a new vine every press (vinegrow.js), shown as a path named Suggestion until kept or thrown away. The
  // last ten are kept for Back and Forward; Wildness regrows the one showing with the same seed.
  const sug = { list: [], i: -1, name: null };
  const sugIndex = () => sug.name ? store.data.paths.findIndex(p => p.name === sug.name) : -1;
  let pickA = null;
  const stopPicking = (words) => {
    store.picking = null; pickA = null;
    el.suggest.textContent = 'Suggest';
    el.suggest.classList.remove('on');
    if (words !== undefined) store.note = words;
  };
  const wildWords = (v) => v < 0.2 ? 'calm' : v < 0.45 ? 'gentle' : v < 0.7 ? 'lively' : v < 0.9 ? 'lush' : 'wild';
  el.sugWildOut.textContent = wildWords(Number(el.sugWild.value));
  el.sugWild.oninput = () => { el.sugWildOut.textContent = wildWords(Number(el.sugWild.value)); };
  el.sugWild.onchange = () => {
    const e = sug.list[sug.i];
    if (e && sugIndex() >= 0) suggestOne({ ...e, wild: Number(el.sugWild.value) });
  };
  function suggestOne({ seed, wild, where, pick }) {
    const extras = ((store.info.model.extras || {}).list) || [];
    const room = growRoom(store.run, where, extras, pick);
    if (!room) return;
    const idx = sugIndex();
    const base = idx >= 0 ? settingsOf(store.data.paths[idx]) : store.path ? settingsOf(store.path) : {};
    const g = grow(room, { seed, wild, bend: bendOf(base) });
    sug.list = sug.list.slice(0, sug.i + 1).concat([{ seed, wild, where, pick, g }]).slice(-10);
    sug.i = sug.list.length - 1;
    showSuggestion();
  }
  function showSuggestion() {
    const e = sug.list[sug.i];
    if (!e) return;
    const g = e.g, idx = sugIndex();
    const base = idx >= 0 ? settingsOf(store.data.paths[idx]) : store.path ? settingsOf(store.path) : {};
    const settings = { ...base, tendrils: true, seed: e.seed, wild: e.wild, reverse: false };
    const l = layout(store.run, { wall_points: g.points, settings });
    const art = suggestedArt(g, l.cross, l.curve);
    // Its over crossings are its picks too, so Auto (my picks) can put them back after All behind or a flip.
    const picks = {};
    for (const x of l.cross) if (art[x.key] === 'over') picks[x.key] = { mode: 'over', why: `The suggestion weaves in and out round a loop here: so it goes over the ${x.art.what}` };
    if (idx >= 0) {
      store.edit(d => {
        const p = d.paths[idx];
        p.wall_points = g.points; p.settings = settings;
        if (Object.keys(art).length) p.art = art; else delete p.art;
        if (Object.keys(picks).length) p.picks = picks; else delete p.picks;
      });
      store.sel = { path: idx, point: -1 };
      store.changed(false);
    } else {
      sug.name = store.freeName('Suggestion');
      store.addPath(g.points, { name: sug.name, settings, art, picks });
    }
    if (store.preview) startPreview();
    el.sugWild.value = e.wild; el.sugWildOut.textContent = wildWords(e.wild);
    store.note = '';
    sugFill();
  }
  function sugFill() {
    const e = sug.list[sug.i], on = !!e && sugIndex() >= 0;
    el.sugBox.hidden = !on;
    el.suggest.textContent = on ? 'Another one' : 'Suggest';
    if (!on) { if (store.preview) stopPreview(); return; }
    el.sugWords.textContent = e.g.words;
    el.sugCount.textContent = `${sug.i + 1} of ${sug.list.length}`;
    el.sugBack.disabled = sug.i <= 0;
    el.sugForward.disabled = sug.i >= sug.list.length - 1;
  }
  el.suggest.onclick = () => {
    if (store.picking) { stopPicking(''); return; }
    const where = el.sugWhere.value, wild = Number(el.sugWild.value);
    if (where !== 'pick') { suggestOne({ seed: newSeed(), wild, where }); return; }
    if (!store.pencil) setPencil(true);
    el.suggest.textContent = 'Click where it starts (Esc stops)';
    el.suggest.classList.add('on');
    store.pickWords = 'click where the vine starts';
    store.picking = (hit) => {
      if (!pickA) { pickA = [hit.s, hit.h]; store.pickWords = 'now click where it ends'; el.suggest.textContent = 'Click where it ends (Esc stops)'; return; }
      const pick = [pickA, [unwrapNear(store.run, hit.s, pickA[0]), hit.h]];
      stopPicking();
      suggestOne({ seed: newSeed(), wild, where: 'pick', pick });
    };
  };
  el.sugBack.onclick = () => { if (sug.i > 0) { sug.i--; showSuggestion(); } };
  el.sugForward.onclick = () => { if (sug.i < sug.list.length - 1) { sug.i++; showSuggestion(); } };
  el.sugKeep.onclick = () => {
    const idx = sugIndex();
    if (idx < 0) return;
    const name = store.freeName('Vine');
    store.edit(d => { d.paths[idx].name = name; });
    sug.name = null; stopPreview();
    store.note = `Kept as ${name}. Shape or Erase change it like any path.`;
    sugFill();
  };
  el.sugDrop.onclick = () => {
    const idx = sugIndex();
    if (idx < 0) return;
    store.edit(d => { d.paths.splice(idx, 1); });
    store.sel = { path: Math.min(store.sel.path, store.data.paths.length - 1), point: -1 };
    sug.name = null; stopPreview();
    store.changed(false);
    sugFill();
  };
  // Play it: a chase along it, then the patterns its ideas suit, a few seconds each (vine.js previewAt).
  function startPreview() {
    const e = sug.list[sug.i], idx = sugIndex();
    if (!e || idx < 0) return;
    const pats = ['chase', ...e.g.patterns.filter(x => x !== 'chase')].slice(0, 4);
    store.preview = { path: idx, t0: performance.now(), patterns: pats, centre: e.g.centre };
    el.sugPlay.setAttribute('aria-pressed', 'true');
    el.sugPlay.textContent = 'Stop playing';
  }
  function stopPreview() {
    store.preview = null;
    el.sugPlay.setAttribute('aria-pressed', 'false');
    el.sugPlay.textContent = 'Play it';
    el.sugPlaying.textContent = '';
  }
  el.sugPlay.onclick = () => (store.preview ? stopPreview() : startPreview());
  setInterval(() => {
    if (!store.preview) return;
    const idx = sugIndex();
    if (idx < 0) { stopPreview(); return; }
    store.preview.path = idx;
    const pv = store.preview, now = previewPattern(pv);
    el.sugPlaying.textContent = `Playing: ${PATTERN_WORDS[now] || now}. Then ${pv.patterns.filter(x => x !== now).map(x => PATTERN_WORDS[x] || x).join(', then ')}.`;
  }, 250);

  // Earlier versions: every design this one replaced, newest first; bringing one back keeps the current one too.
  async function loadEarlier() {
    try {
      const list = await (await fetch('/api/vine/earlier')).json();
      el.earlierList.innerHTML = list.length
        ? list.map(v => `<option value="${esc(v.file)}">${esc(v.when)}: ${v.paths} path${v.paths === 1 ? '' : 's'}, ${v.leds} LEDs, ${v.metres.toFixed(1)} m</option>`).join('')
        : '<option value="">None yet</option>';
      el.restore.disabled = !list.length;
    } catch (e) { /* the server is away: tried again on the next open */ }
  }
  el.earlierList.onfocus = loadEarlier;
  el.restore.onclick = async () => {
    const file = el.earlierList.value;
    if (!file) return;
    clearTimeout(store.saveTimer);                  // a pending save of the current design goes first
    if (!(await store.save())) { store.note = 'Not brought back: the design now could not be saved first, so it would be lost.'; fill(); return; }
    const r = await fetch('/api/vine/restore', { method: 'POST', body: JSON.stringify({ file }), headers: { 'Content-Type': 'application/json' } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { store.note = `Not brought back: ${j.error || r.status}`; return; }
    await store.load();
    store.undoStack = []; store.redoStack = [];
    store.changed(false);
    store.note = 'Brought back. The design it replaced is in Earlier versions.' + (store.note ? ` ${store.note}` : '');
    loadEarlier();
  };
  loadEarlier();

  $('#vine-new').onclick = () => { store.newPath(); if (!store.pencil) setPencil(true); };
  $('#vine-undo').onclick = () => store.undo();
  $('#vine-redo').onclick = () => store.redo();
  const deletePoint = () => {
    const p = store.path, k = store.sel.point;
    if (!p || k < 0 || !p.wall_points[k]) return;
    store.edit(() => { p.wall_points.splice(k, 1); });
    store.sel.point = Math.min(k, p.wall_points.length - 1);
    store.changed(false);
  };
  $('#vine-del-point').onclick = deletePoint;
  $('#vine-del-path').onclick = () => {
    if (!store.path) return;
    store.edit(d => { d.paths.splice(store.sel.path, 1); });
    store.sel = { path: Math.min(store.sel.path, store.data.paths.length - 1), point: -1 };
    store.changed(false);
  };
  $('#vine-earlier').onclick = () => move(-1);
  $('#vine-later').onclick = () => move(1);
  function move(by) {
    const i = store.sel.path, j = i + by;
    if (i < 0 || j < 0 || j >= store.data.paths.length) return;
    store.edit(d => { [d.paths[i], d.paths[j]] = [d.paths[j], d.paths[i]]; });
    store.sel.path = j;
    store.changed(false);
  }

  window.addEventListener('keydown', (e) => {
    const t = e.target.tagName;
    if (t === 'INPUT' || t === 'SELECT' || t === 'TEXTAREA') return;
    const k = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && k === 'z') { e.preventDefault(); e.shiftKey ? store.redo() : store.undo(); }
    else if ((e.ctrlKey || e.metaKey) && k === 'y') { e.preventDefault(); store.redo(); }
    else if (store.pencil && (e.key === 'Delete' || e.key === 'Backspace')) { e.preventDefault(); deletePoint(); }
    else if (store.picking && e.key === 'Escape') { stopPicking(''); sugFill(); }
    else if (store.pencil && e.key === 'Escape') { store.sel.point = -1; store.changed(false); }
  });

  // Wall photos.
  el.wall.onchange = showPhoto;
  el.look.onchange = () => store.edit(d => { d.show_photos = el.look.value; });
  el.file.onchange = async () => {
    const f = el.file.files[0];
    el.file.value = '';
    if (!f) return;
    el.note.textContent = 'Saving the photo...';
    try { await store.uploadPhoto(el.wall.value, f); } catch (e) { el.note.textContent = `Photo not saved: ${e.message}`; }
  };
  $('#photo-remove').onclick = () => store.removePhoto(el.wall.value);
  $('#photo-folder').onclick = () => fetch('/api/open-photos-folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  $('#photo-reset').onclick = () => store.edit(d => { delete d.photos[el.wall.value]; });
  for (const [key, input] of [['left', el.left], ['width', el.width], ['bottom', el.bottom], ['height', el.height]]) {
    input.addEventListener('change', () => {
      let v = input.value.trim() === '' ? NaN : Number(input.value);
      if (!Number.isFinite(v)) { showPhoto(); return; }               // empty or not a number: back to what it was
      if (key === 'width' || key === 'height') v = Math.max(MIN_SIZE, v);
      input.value = v.toFixed(2);
      store.edit(d => { d.photos[el.wall.value] = { ...store.photoPlace(el.wall.value), [key]: Math.round(v * 1000) / 1000 }; });
    });
  }

  function showPhoto() {
    const wall = el.wall.value, g = store.run.byId[wall], m = (store.info.model.walls || {})[wall] || {};
    const has = !!store.photoFiles[wall], pl = store.photoPlace(wall);
    $('#photo-remove').disabled = !has;
    for (const k of ['left', 'width', 'bottom', 'height']) if (document.activeElement !== el[k]) el[k].value = pl[k].toFixed(2);
    let note = has ? `Photo on the ${g.name}.` : `No photo on the ${g.name} yet: choose one, or drop it onto the wall in the room.`;
    const guessed = { across: 'along the wall', up: 'up the wall' };
    const open = m.fit ? Object.keys(guessed).filter(k => m.fit[k] === 'assumed').map(k => guessed[k]) : [];
    if (wall in (store.info.model.walls || {}) && !m.width) note += ' Not measured yet: the plan\'s size is used.';
    else if (open.length) note += ` Placed partly by guesswork (${open.join(' and ')}): a tape measurement would fix it.`;
    el.note.textContent = note;
  }

  function fill() {
    const st = store, paths = st.data.paths;
    el.path.innerHTML = paths.length
      ? paths.map((p, i) => `<option value="${i}">${i + 1}. ${esc(p.name)} (${st.layouts[i].n} LEDs, ${st.layouts[i].length.toFixed(2)} m)</option>`).join('')
      : '<option value="-1">No paths yet</option>';
    el.path.value = String(st.sel.path);
    const p = st.path;
    el.settings.disabled = !p;
    if (p) {
      const s = settingsOf(p);
      if (document.activeElement !== el.name) el.name.value = p.name;
      el.by.value = s.by;
      el.spacing.value = String(nearestDensity(s.per_metre));
      el.spacing.disabled = s.by !== 'spacing';
      el.count.disabled = s.by !== 'count';
      if (document.activeElement !== el.count) el.count.value = s.by === 'count' ? s.count : st.layouts[st.sel.path].n;
      el.size.value = s.size_mm; el.glow.value = s.glow;
      el.reverse.checked = !!s.reverse; el.smooth.checked = s.smooth !== false; el.tendrils.checked = !!s.tendrils;
      const t = typeOf(s);
      el.type.value = LED_TYPES[s.type] ? s.type : 'custom';
      el.typeNote.textContent = `${t.chip}, ${t.volts} V.` + (t.note ? ` ${t.note}` : '');
      artList();
      el.spacingOut.textContent = s.by === 'spacing' ? spacingWords(s.per_metre) : 'set by count';
      el.sizeOut.textContent = `${s.size_mm} mm`;
      el.glowOut.textContent = `${Math.round(s.glow * 100)}%`;
    }
    el.look.value = photoLook(st.data.show_photos);
    $('#vine-undo').disabled = !st.undoStack.length;
    $('#vine-redo').disabled = !st.redoStack.length;
    $('#vine-del-point').disabled = !p || st.sel.point < 0;
    if (!p) { el.art.innerHTML = ''; el.weave.disabled = el.allOver.disabled = true; }
    showPhoto();
    figuresText();
  }

  // The crossings of art on the chosen path, in order along it, each with its own Over / Behind switch (words, not
  // colour: the switch says which it is).
  function artList() {
    const l = store.layouts[store.sel.path];
    const list = l ? l.cross : [];
    const picks = store.path.picks || {};
    el.weave.disabled = !list.some(x => (picks[x.key] || {}).mode === 'over');   // no pick on a crossing it still makes
    el.allOver.disabled = !list.length || !Object.values(store.path.art || {}).includes('over');
    el.art.innerHTML = list.length
      ? list.map((x, i) => `<li title="${esc((picks[x.key] || {}).why || '')}"><span>${i + 1}. ${esc(x.art.what)}`
          + `${x.key.includes('.') ? ' (again)' : ''}</span>`
          + `<button data-key="${esc(x.key)}" aria-pressed="${x.mode === 'over'}" title="Switch between behind the frame and over it">`
          + `${x.mode === 'over' ? 'Over the frame, lit' : 'Behind, off'}</button></li>`).join('')
      : '<li class="note">This path crosses no framed art.</li>';
  }

  function figuresText() {
    const st = store, lines = [];
    const p = st.path, l = p && st.layouts[st.sel.path];
    if (l) {
      const f = figures(l.n, l.length), pw = power(l.set, l.n, l.length);
      const hidden = l.hidden.filter(Boolean).length;
      lines.push(`<b>${esc(p.name)}</b>: ${f.length.toFixed(2)} m, ${f.n} ${l.look === 'dots' ? 'LEDs' : 'sections'}` + (f.n > 1 ? `, one every ${(f.spacing * 100).toFixed(1)} cm` : '')
        + (hidden ? ` (${hidden} behind art)` : ''));
      lines.push(`${pw.volts} V. Full white ${pw.fullW.toFixed(0)} W, ${pw.fullA.toFixed(1)} A · a typical show (about ${Math.round(SHOW_LEVEL * 100)}% of that) ${pw.showW.toFixed(0)} W, ${pw.showA.toFixed(1)} A`);
      if (l.n) lines.push(feedWords(pw, l.length));
      const b = l.bend;
      if (b && b.r < 5 && b.where) {
        const limit = Math.round(b.limit * 100), r = Math.max(0.5, b.r * 100);
        const g = st.run.segs.find(x => ((b.where[0] % st.run.P) + st.run.P) % st.run.P < x.s0 + x.len) || st.run.segs[0];
        const along = (((b.where[0] % st.run.P) + st.run.P) % st.run.P - g.s0).toFixed(2);
        if (b.r < b.limit) lines.push(`<span class="warn">Tightest bend ${r.toFixed(0)} cm round, on the ${esc(g.name)} ${along} m along: this LED type takes about ${limit} cm. Ease it there (Shape), or use an S-shape strip or pixels on wire.</span>`);
        else lines.push(`Tightest bend ${r.toFixed(0)} cm round (this LED type takes about ${limit} cm).`);
      }
    }
    const n = st.layouts.reduce((a, x) => a + x.n, 0), len = st.layouts.reduce((a, x) => a + x.length, 0);
    const byVolts = {};
    for (const x of st.layouts) {
      if (!x.n) continue;
      const pw = power(x.set, x.n, x.length);
      byVolts[pw.volts] = (byVolts[pw.volts] || 0) + pw.fullW;
    }
    if (st.layouts.length > 1 || !l) {
      const parts = Object.entries(byVolts).map(([v, w]) => `${v} V: ${w.toFixed(0)} W, ${(w / v).toFixed(1)} A`);
      lines.push(`<b>Whole vine</b>: ${len.toFixed(2)} m, ${n} LEDs · full white ${parts.join('; ') || '0 W'}`);
    }
    if (n) {
      lines.push(`Now, with the show: about ${st.liveA.toFixed(1)} A (as if 5 V pixels)`);
      const supplies = Object.entries(byVolts).map(([v, w]) => `${v} V, ${Math.ceil(w / v * 1.2)} A or more`);
      lines.push(`Power supply: ${supplies.join(' and ')} (full white and a fifth spare), or less with WLED's current limit set.`);
      if (st.layouts.some(x => x.n > 1 && x.length / x.n > 1)) lines.push('Pixels over 1 m apart: the data wire between them gets long; keep it short or add a signal booster.');
    }
    el.figures.innerHTML = lines.map(t => `<span>${t}</span>`).join('');
    const sides = st.sidesError && `LED sides not known (${st.sidesError}), so the glow leaves out the strip's far side.`;
    el.saved.textContent = [st.note, sides, st.saveState].filter(Boolean).join(' · ');
  }

  store.on(fill);
  store.on((why) => { if (why !== 'saved' && why !== 'sides') sugFill(); });
  setInterval(figuresText, 500);
  setPencil(false);
  fill();
}

function nearestDensity(v) {
  let best = 0;
  DENSITIES.forEach((d, i) => { if (Math.abs(Math.log(d / v)) < Math.abs(Math.log(DENSITIES[best] / v))) best = i; });
  return best;
}
function spacingWords(perMetre) {
  const cm = 100 / perMetre;
  return `${perMetre} per metre, every ${cm >= 10 ? cm.toFixed(0) : cm.toFixed(1)} cm`;
}
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
