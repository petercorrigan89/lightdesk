// The vibe playing, its own settings: the seven dials and the bar and room patterns it may use. Shaped through the
// desk's own path, as the phone app shapes a vibe (lightdesk/desk.py try_vibe while a slider moves, save_vibe when it
// is let go, reset_vibe for Reset), on this room's desk only. *Save to the house* is the one thing that reaches the
// Pi, only when pressed and confirmed: just what he changed here (dials moved, patterns added or taken off), for the
// vibe he was shaping, which the server merges onto the Pi's own settings for it (server.py save_vibe_to_house).

const $ = (s) => document.querySelector(s);
const DIAL_WORDS = {
  contrast: 'Contrast', pulse: 'Pulse', motion: 'Motion', colour: 'Colour', darkness: 'Darkness', attack: 'Attack', fade: 'Fade',
};
const DIALS = Object.keys(DIAL_WORDS);

export function wireVibe(control) {
  const box = $('#vibe-dials');
  if (!box) return { fill() {} };
  let cur = null;          // {id, name, built-in base or null, settings being shown}
  let dragging = false, t = 0;
  // The vibe he is shaping, locked when he starts (Auto may move on to another vibe; the button stays with this one):
  // {id, name, origin: its settings before his first change, now: its settings now}.
  let edit = null;
  const copy = (s) => ({ dials: { ...s.dials }, bar: [...s.bar], room: [...s.room], colours: s.colours });
  const startEdit = () => {
    if (edit && edit.id === cur.id) return;
    if (edit && changesOf(edit).words.length) $('#vibe-where').textContent = `${edit.name}'s changes stay in this room only (not sent to the house).`;
    edit = { id: cur.id, name: cur.name, origin: copy(cur.s), now: copy(cur.s) };
  };
  const noteEdit = () => { if (edit && cur && edit.id === cur.id) edit.now = copy(cur.s); houseButton(); };

  box.innerHTML = DIALS.map(k => `<label class="vd" data-k="${k}">${DIAL_WORDS[k]} <span class="changed-mark"></span>`
    + `<output></output><input type="range" min="0" max="1" step="0.01" data-dial="${k}"></label>`).join('');

  const settings = () => ({ dials: { ...cur.s.dials }, bar: [...cur.s.bar], room: [...cur.s.room], colours: cur.s.colours });
  const tryNow = () => control({ type: 'vibe_try', vibe: cur.id, settings: settings() });
  const keep = () => control({ type: 'vibe_save', vibe: cur.id, settings: settings() });

  box.addEventListener('input', (e) => {
    const k = e.target.dataset.dial;
    if (!k || !cur) return;
    dragging = true;
    startEdit();
    cur.s.dials[k] = Number(e.target.value);
    noteEdit();
    marks();
    clearTimeout(t);
    t = setTimeout(tryNow, 100);               // heard on the song as it moves
  });
  box.addEventListener('change', (e) => {
    if (!e.target.dataset.dial || !cur) return;
    clearTimeout(t);
    dragging = false;
    keep();                                      // kept on this room's desk
  });
  const toggles = (el, key) => el.addEventListener('change', (e) => {
    const p = e.target.dataset.p;
    if (!p || !cur) return;
    startEdit();
    const list = new Set(cur.s[key]);
    e.target.checked ? list.add(p) : list.delete(p);
    cur.s[key] = cur.base ? cur.base[key].filter(x => list.has(x)).concat([...list].filter(x => !cur.base[key].includes(x))) : [...list];
    noteEdit();
    marks();
    keep();
  });
  toggles($('#vibe-bar'), 'bar');
  toggles($('#vibe-room'), 'room');
  $('#vibe-reset').onclick = () => { if (cur) control({ type: 'vibe_reset', vibe: cur.id }); };
  $('#vibe-house').onclick = async () => {
    const ch = edit && changesOf(edit);
    if (!ch || !ch.words.length) return;
    if (!confirm(`Send ${edit.name}'s changes to the Pi?\n\n${ch.words.join('\n')}\n\nEverything else about ${edit.name} stays as the house has it.`)) return;
    const note = $('#vibe-where'), sent = edit;
    note.textContent = `Sending ${sent.name}'s changes to the house...`;
    try {
      const r = await fetch('/api/house/vibe', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                body: JSON.stringify({ vibe: sent.id, changes: ch.changes }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.saved) {
        if (edit === sent) edit = null;           // sent: nothing more to send until he changes it again
        note.textContent = `Saved ${sent.name}'s changes to the house (the Pi) at ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}: ${ch.words.join('; ')}.`;
      } else note.textContent = `Not saved to the house: ${j.error || r.status}. Only this room has it.`;
    } catch (e) { note.textContent = `Not saved to the house: ${e.message || e}.`; }
    houseButton();
  };

  // What he changed in the vibe he is shaping since he started, as the server takes it and in words.
  function changesOf(e) {
    const changes = { dials: {}, bar: { add: [], remove: [] }, room: { add: [], remove: [] } }, words = [];
    for (const k of DIALS) {
      const a = e.origin.dials[k], b = e.now.dials[k];
      if (Math.abs(a - b) > 0.005) { changes.dials[k] = b; words.push(`${DIAL_WORDS[k]} ${Math.round(a * 100)}% to ${Math.round(b * 100)}%`); }
    }
    for (const key of ['bar', 'room']) {
      for (const x of e.now[key]) if (!e.origin[key].includes(x)) { changes[key].add.push(x); words.push(`${key === 'bar' ? 'Bar' : 'Room'} pattern added: ${patternName(key, x)}`); }
      for (const x of e.origin[key]) if (!e.now[key].includes(x)) { changes[key].remove.push(x); words.push(`${key === 'bar' ? 'Bar' : 'Room'} pattern taken off: ${patternName(key, x)}`); }
    }
    return { changes, words };
  }
  let names = { bar: {}, room: {} };
  const patternName = (key, x) => names[key][x] || x;
  function houseButton() {
    const b = $('#vibe-house'), n = edit ? changesOf(edit).words.length : 0;
    b.disabled = !n;
    b.textContent = n ? `Save ${edit.name}'s changes to the house` : 'Save to the house (nothing changed here)';
  }

  // Which dials and patterns differ from the built-in: a mark and words, not colour.
  function marks() {
    for (const el of box.querySelectorAll('.vd')) {
      const k = el.dataset.k, v = cur.s.dials[k], b = cur.base && cur.base.dials[k];
      const changed = cur.base && Math.abs(v - b) > 0.005;
      el.classList.toggle('changed', !!changed);
      el.querySelector('.changed-mark').textContent = changed ? `(changed; built-in ${Math.round(b * 100)}%)` : '';
      el.querySelector('output').textContent = `${Math.round(v * 100)}%`;
    }
    for (const [key, el] of [['bar', $('#vibe-bar')], ['room', $('#vibe-room')]]) {
      for (const inp of el.querySelectorAll('input')) {
        const on = cur.s[key].includes(inp.dataset.p), was = cur.base ? cur.base[key].includes(inp.dataset.p) : on;
        inp.checked = on;
        inp.parentElement.querySelector('.changed-mark').textContent = on !== was ? (on ? ' (added)' : ' (taken off)') : '';
      }
    }
  }

  function fill(snap) {
    const v = snap && snap.vibes, mode = snap && snap.mode;
    if (!v || !v.list || !mode) return;
    const music = (mode.settings || {}).music || {};
    const id = mode.vibeNow || (music.vibe !== 'auto' ? music.vibe : music.lean) || 'groove';
    const d = v.list.find(x => x.id === id);
    if (!d) return;
    const trying = v.trying && v.trying.vibe === id ? v.trying : null;
    const shown = trying || d;
    const base = v.builtIn[d.mine ? d.from : d.id] || null;
    const fresh = !cur || cur.id !== id;
    names = { bar: Object.fromEntries(v.barPatterns.map(([k, n]) => [k, n])), room: Object.fromEntries(v.roomPatterns.map(([k, n]) => [k, n])) };
    if (fresh) {
      $('#vibe-bar').innerHTML = v.barPatterns.map(([k, n, about]) => `<label class="check" title="${esc(about)}"><input type="checkbox" data-p="${k}"> ${esc(n)}<span class="changed-mark"></span></label>`).join('');
      $('#vibe-room').innerHTML = v.roomPatterns.map(([k, n, about]) => `<label class="check" title="${esc(about)}"><input type="checkbox" data-p="${k}"> ${esc(n)}<span class="changed-mark"></span></label>`).join('');
      $('#vibe-where').textContent = 'Changes here play at once and stay in this room only. Save to the house sends this vibe to the Pi.';
    }
    if (dragging && !fresh) return;            // a slider in the hand: the desk's word comes when it's let go
    cur = { id, name: d.name, base, s: { dials: { ...shown.dials }, bar: [...shown.bar], room: [...shown.room], colours: shown.colours } };
    $('#vibe-name').textContent = (music.vibe === 'auto' ? `${d.name} (Auto's choice now)` : d.name) + (d.changed ? ', changed in this room' : '');
    for (const inp of box.querySelectorAll('input')) if (document.activeElement !== inp) inp.value = cur.s.dials[inp.dataset.dial];
    $('#vibe-reset').disabled = !d.changed || d.mine;
    $('#vibe-reset').textContent = `Reset ${d.name}`;
    noteEdit();
    marks();
  }
  return { fill };
}

function esc(s) { return String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
