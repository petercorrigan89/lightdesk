// Lighting Desk phone page. Talks to the desk over a WebSocket; the desk does all the light work.
"use strict";

const $ = (id) => document.getElementById(id);

// The desk's colour contract (lightdesk/colour.py contract(), sent with the colour library when the page connects):
// the names, so the page can name a colour live while you drag, the white slider's range and the quick buttons.
// Every swatch on the page comes from the desk (colour.swatch(): the colour it drives the light with), never worked
// out here, so a swatch is exactly what the light shows.
const contract = () => lib.contract || { hueNames: [], saturationNames: {}, whiteNames: [], colourPresets: [], whitePresets: [] };
function named(v, table) {
  let name = table.length ? table[0][1] : "";
  for (const [start, n] of table) if (v >= start) name = n;
  return name;
}
function hueName(h, s) {
  const c = contract(), shade = c.saturationNames;
  if (s < shade.white) return "White";
  const name = named(((h % 360) + 360) % 360, c.hueNames);
  if (s < shade.pale) return "Pale " + name.toLowerCase();
  if (s < shade.soft) return "Soft " + name.toLowerCase();
  return name;
}
const whiteName = (k) => named(k, contract().whiteNames);
// Name for a colour the desk reports as #rrggbb (what a light is really showing).
function hexName(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  if (mx === 0) return "Dark";
  let h = 0;
  if (d) h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return hueName((h * 60 + 360) % 360, mx ? (d / mx) * 100 : 0);
}
function colourLabel(h, s) {
  let t = `${hueName(h, s)} · ${Math.round(h)}°`;
  if (s < 95) t += ` · ${Math.round(s)}%`;
  return t;
}
// Only for painting the colour wheel itself; swatches come from the desk.
function hsToRgb(h, s) {
  s /= 100; const f = (n) => { const k = (n + h / 60) % 6; return 1 - s * Math.max(0, Math.min(k, 4 - k, 1)); };
  return [f(5), f(3), f(1)].map((v) => Math.round(v * 255));
}

// --- state ----------------------------------------------------------------------------------
let state = { master: 100, lights: [], groups: [] };
let selection = { kind: "group", id: "all" };   // or { kind: "light", id }
let busy = new Set();                            // controls the finger is on right now
let ws, retry = 0;

const selectedIds = () => {
  if (selection.kind === "light") return [selection.id];
  const g = state.groups.find((x) => x.id === selection.id);
  return g ? g.lights : state.lights.map((l) => l.id);
};
const firstSelected = () => state.lights.find((l) => l.id === selectedIds()[0]);

// --- connection -----------------------------------------------------------------------------
function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { retry = 0; setConn("Connected", "ok"); };
  ws.onclose = () => { setConn("Reconnecting…", "bad"); setTimeout(connect, Math.min(1000 * 2 ** retry++, 8000)); };
  let first = true;
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === "library") { lib = m; buildColourControls(); return; }
    if (m.type === "palette_suggested") { suggested(m); return; }
    if (m.type !== "state") return;
    if (m.palettes === undefined) m.palettes = state.palettes;   // regular updates leave the list out
    state = m; render();
    if (first) { first = false; syncControls(true); }   // open on the right tab for what's showing
  };
}
function setConn(text, cls) { const c = $("conn"); c.textContent = text; c.className = "conn " + cls; }
function send(msg) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); }

// Send at most ~20 times a second while dragging, and always send the final value.
function throttled(fn, ms = 50) {
  let last = 0, timer = null, pending = null;
  return (...args) => {
    pending = args; const now = Date.now();
    if (now - last >= ms) { last = now; fn(...pending); pending = null; }
    else if (!timer) timer = setTimeout(() => { timer = null; last = Date.now(); if (pending) fn(...pending); pending = null; }, ms - (now - last));
  };
}
const sendSet = throttled((changes) => send({ type: "set", ids: selectedIds(), ...changes }));
const sendMaster = throttled((v) => send({ type: "master", value: v }));
// While the look sets each light's level (every look but Music's colours) the slider is the lights' real
// level: the desk moves the master so the room lands there; past the look's own level every light rises together, to
// 100% (Peter, 8 Nov 2026: nothing stops at the look's level).
const sendRoomLevel = throttled((v) => send({ type: "room_level", value: v }));
const roomLevel = () => (state.roomLevel && state.roomLevel.top > 0 ? state.roomLevel : null);   // (nothing lit: the master)

// --- colour wheel ---------------------------------------------------------------------------
const wheel = $("wheel"), wctx = wheel.getContext("2d");
let wheelImage = null, wheelPos = { h: 30, s: 100 };

function drawWheelBase() {
  const dpr = window.devicePixelRatio || 1, size = Math.round(wheel.clientWidth * dpr);
  if (!size) return;                       // its tab is hidden: drawn when Lights opens
  wheel.width = wheel.height = size;
  const img = wctx.createImageData(size, size), r0 = size / 2;
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const dx = x - r0, dy = y - r0, d = Math.hypot(dx, dy) / r0, i = (y * size + x) * 4;
    if (d > 1) { img.data[i + 3] = 0; continue; }
    const h = (Math.atan2(dy, dx) * 180 / Math.PI + 360 + 90) % 360;
    const [r, g, b] = hsToRgb(h, d * 100);
    img.data[i] = r; img.data[i + 1] = g; img.data[i + 2] = b; img.data[i + 3] = 255;
  }
  wheelImage = img; drawWheel();
}
function drawWheel() {
  if (!wheelImage) return;
  wctx.putImageData(wheelImage, 0, 0);
  const size = wheel.width, r0 = size / 2, a = (wheelPos.h - 90) * Math.PI / 180, d = (wheelPos.s / 100) * r0;
  const x = r0 + Math.cos(a) * d, y = r0 + Math.sin(a) * d, dpr = window.devicePixelRatio || 1;
  wctx.lineWidth = 4 * dpr; wctx.strokeStyle = "#000"; wctx.beginPath(); wctx.arc(x, y, 14 * dpr, 0, 7); wctx.stroke();
  wctx.lineWidth = 2 * dpr; wctx.strokeStyle = "#fff"; wctx.beginPath(); wctx.arc(x, y, 14 * dpr, 0, 7); wctx.stroke();
}
function wheelPick(e) {
  const rect = wheel.getBoundingClientRect(), r0 = rect.width / 2;
  const dx = e.clientX - rect.left - r0, dy = e.clientY - rect.top - r0;
  const h = (Math.atan2(dy, dx) * 180 / Math.PI + 360 + 90) % 360, s = Math.min(1, Math.hypot(dx, dy) / r0) * 100;
  wheelPos = { h, s }; drawWheel(); showColourReadout(h, s); sendSet({ hue: Math.round(h * 10) / 10, sat: Math.round(s) });
}
wheel.addEventListener("pointerdown", (e) => { busy.add("wheel"); wheel.setPointerCapture(e.pointerId); wheelPick(e); });
wheel.addEventListener("pointermove", (e) => { if (busy.has("wheel")) wheelPick(e); });
["pointerup", "pointercancel"].forEach((t) => wheel.addEventListener(t, () => busy.delete("wheel")));

function showColourReadout(h, s) { $("colourName").textContent = colourLabel(h, s); }
function showWhiteReadout(k) { $("whiteName").textContent = `${whiteName(k)} · ${k}K`; }
// The readout swatches: the selected light's own, as the desk sends it (they follow a drag as the desk applies it).
function showSwatches(l) { $("colourSwatch").style.background = l.colourSwatch; $("whiteSwatch").style.background = l.whiteSwatch; }

// --- tabs, sliders, buttons -----------------------------------------------------------------
let tab = "colour";
function setTab(t) {
  tab = t;
  $("tabColour").classList.toggle("active", t === "colour"); $("tabWhite").classList.toggle("active", t === "white");
  $("colourPane").hidden = t !== "colour"; $("whitePane").hidden = t !== "white";
  if (t === "colour" && !wheelImage) requestAnimationFrame(drawWheelBase);
}
$("tabColour").onclick = () => setTab("colour");
$("tabWhite").onclick = () => setTab("white");

function bindSlider(el, onInput) {
  el.addEventListener("pointerdown", () => busy.add(el.id));
  ["pointerup", "pointercancel", "change"].forEach((t) => el.addEventListener(t, () => busy.delete(el.id)));
  el.addEventListener("input", () => onInput(+el.value));
}
bindSlider($("master"), (v) => {
  const real = roomLevel();
  $("masterVal").textContent = v + "%";
  (real ? sendRoomLevel : sendMaster)(v);
});
bindSlider($("bright"), (v) => { $("brightVal").textContent = v + "%"; sendSet({ brightness: v }); });
bindSlider($("kelvin"), (v) => { showWhiteReadout(v); sendSet({ kelvin: v }); });

// All on asks the desk, as the app's power button does: the mode again on every light (with the house on, the house
// decides, waking up to a morning look if it's the first switch-on of the morning). Switching each light on by hand
// took them out of the show, plain white, and held them there.
$("allOn").onclick = () => send({ type: "all_on" });
$("allOff").onclick = () => send({ type: "set", ids: state.lights.map((l) => l.id), on: false });

// The quick buttons and the white slider, from the desk's colour contract (built again each time the page connects).
function buildColourControls() {
  const c = contract(), w = c.white;
  $("colourPresets").replaceChildren();
  for (const [name, h, s, hex] of c.colourPresets) {
    const b = document.createElement("button"); b.className = "preset";
    b.innerHTML = `<span class="swatch" style="background:${hex}"></span>${name}`;
    b.onclick = () => { wheelPos = { h, s }; drawWheel(); showColourReadout(h, s); send({ type: "set", ids: selectedIds(), hue: h, sat: s }); };
    $("colourPresets").appendChild(b);
  }
  $("whitePresets").replaceChildren();
  for (const [name, k, hex] of c.whitePresets) {
    const b = document.createElement("button"); b.className = "preset";
    b.innerHTML = `<span class="swatch" style="background:${hex}"></span>${name} · ${k}K`;
    b.onclick = () => { $("kelvin").value = k; showWhiteReadout(k); send({ type: "set", ids: selectedIds(), kelvin: k }); };
    $("whitePresets").appendChild(b);
  }
  if (w) Object.assign($("kelvin"), { max: w.max, min: w.min, step: w.step });   // (max first: never min above max)
}

// --- rendering ------------------------------------------------------------------------------
// Hall lights: the cut below the room (on/off, at full brightness, at low brightness).
const sendHall = throttled((changes) => send({ type: "hall_dimmer", ...changes }));
$("hallOn").onchange = (e) => send({ type: "hall_dimmer", on: e.target.checked });
for (const [id, key] of [["hallFull", "full"], ["hallLow", "low"]]) {
  $(id).oninput = (e) => { $(id + "Val").textContent = e.target.value + "%"; sendHall({ [key]: Number(e.target.value) }); };
}
function renderHall() {
  const h = state.hallDimmer;
  $("hallPanel").hidden = !h || !h.lights.length;
  if (!h) return;
  $("hallOn").checked = h.on;
  for (const [id, key] of [["hallFull", "full"], ["hallLow", "low"]]) {
    $(id).max = h.max;
    if (document.activeElement !== $(id)) { $(id).value = h[key]; $(id + "Val").textContent = h[key] + "%"; }
    $(id).disabled = !h.on;
  }
}
// The brightness: the master, or with any look but Music's colours what the lights are actually at,
// who set it and each light's level.
function renderBrightness() {
  const real = roomLevel(), shown = real ? real.level : state.master;
  $("masterName").textContent = real ? `Brightness · ${real.label}` : "Master";
  $("master").setAttribute("aria-label", real ? `Brightness, ${real.label}` : "Master brightness");
  if (!busy.has("master")) { $("master").value = shown; $("masterVal").textContent = shown + "%"; }
  $("masterNote").hidden = $("eachLight").hidden = !real;
  if (!real) return;
  $("masterNote").textContent = `The look's own level: ${real.top}%. Past it, every light rises together, to 100%. `
    + "The room averages the lights that are on.";
  const list = $("eachLightList");
  list.textContent = "";
  for (const l of [...real.lights].sort((a, b) => b.level - a.level || a.name.localeCompare(b.name))) {
    const li = document.createElement("li");
    const name = document.createElement("span"); name.textContent = l.name;
    const bar = document.createElement("span"); bar.className = "lvlbar";
    const fill = document.createElement("span"); fill.style.width = l.level + "%"; bar.appendChild(fill);
    const val = document.createElement("span"); val.className = "lvl"; val.textContent = l.level > 0 ? l.level + "%" : "Off";
    li.append(name, bar, val); list.appendChild(li);
  }
}
function render() {
  renderHall();
  renderBrightness();

  // Groups
  const gEl = $("groups");
  if (gEl.children.length !== state.groups.length) {
    gEl.innerHTML = "";
    for (const g of state.groups) {
      const b = document.createElement("button");
      b.className = "chip"; b.dataset.id = g.id; b.textContent = g.name;
      b.onclick = () => { selection = { kind: "group", id: g.id }; syncControls(true); render(); };
      gEl.appendChild(b);
    }
  }
  for (const b of gEl.children) b.classList.toggle("active", selection.kind === "group" && selection.id === b.dataset.id);
  const g = state.groups.find((x) => x.id === selection.id);
  $("targetName").textContent = selection.kind === "group"
    ? `${g ? g.name : "Everything"} (${selectedIds().length} light${selectedIds().length === 1 ? "" : "s"})`
    : (state.lights.find((l) => l.id === selection.id) || {}).name;

  // Cards are built once and then updated in place, so a slider never vanishes under a finger.
  const sel = new Set(selection.kind === "light" ? [selection.id] : []);
  for (const l of state.lights) {
    const c = cardEls[l.id] || buildCard(l);
    c.root.className = "card" + (sel.has(l.id) ? " selected" : "") + (l.online ? "" : " offline");
    c.status.textContent = !l.online ? "Not responding" : l.on ? `${l.label} · ${l.brightness}%` : "Off";
    c.swatch.style.background = l.on ? l.swatch : "#333";
    c.toggle.className = "toggle" + (l.on ? " on" : "");
    c.toggle.textContent = l.on ? "ON" : "OFF";
    c.toggle.setAttribute("aria-label", `Turn ${l.name} ${l.on ? "off" : "on"}`);
    if (!busy.has("card-" + l.id)) c.slider.value = l.brightness;
  }
  syncControls(false);
  renderLooks();
  renderPalettes();
  renderNow();
  if (maker) renderMaker();
}

const cardEls = {};
function buildCard(l) {
  const root = document.createElement("div");
  root.innerHTML = `
    <div class="card-head">
      <div class="card-info">
        <div class="card-name"></div>
        <div class="card-sub"><span class="swatch"></span><span class="card-status"></span></div>
      </div>
      <button class="toggle"></button>
    </div>
    <input class="slider" type="range" min="1" max="100">`;
  const c = {
    root, swatch: root.querySelector(".swatch"), status: root.querySelector(".card-status"),
    toggle: root.querySelector(".toggle"), slider: root.querySelector(".slider"),
  };
  root.querySelector(".card-name").textContent = l.name;
  c.slider.setAttribute("aria-label", `${l.name} brightness`);
  root.querySelector(".card-info").onclick = () => { selection = { kind: "light", id: l.id }; syncControls(true); render(); };
  c.toggle.onclick = () => {
    const cur = state.lights.find((x) => x.id === l.id);
    send({ type: "set", ids: [l.id], on: !(cur && cur.on) });
  };
  const key = "card-" + l.id, sendOne = throttled((v) => send({ type: "set", ids: [l.id], brightness: v }));
  c.slider.addEventListener("pointerdown", () => busy.add(key));
  ["pointerup", "pointercancel", "change"].forEach((t) => c.slider.addEventListener(t, () => busy.delete(key)));
  c.slider.addEventListener("input", () => sendOne(+c.slider.value));
  $("cards").appendChild(root);
  cardEls[l.id] = c;
  return c;
}

// Point the main controls at the first selected light (unless a finger is on them).
function syncControls(force) {
  const l = firstSelected(); if (!l) return;
  showSwatches(l);
  if (force || !busy.has("bright")) { $("bright").value = l.brightness; $("brightVal").textContent = l.brightness + "%"; }
  if (force || !busy.has("wheel")) { wheelPos = { h: l.hue, s: l.sat }; drawWheel(); showColourReadout(l.hue, l.sat); }
  if (force || !busy.has("kelvin")) { $("kelvin").value = l.kelvin; showWhiteReadout(l.kelvin); }
  if (force) setTab(l.mode === "white" ? "white" : "colour");
}


// --- looks ----------------------------------------------------------------------------------
const FADE_CHOICES = [["Snap", 0], ["1 s", 1], ["3 s", 3], ["10 s", 10], ["30 s", 30]];
const OVERRIDES = [[null, "Fade: as saved"], [0, "Fade: snap"], [3, "Fade: 3 s"], [10, "Fade: 10 s"]];
let overrideIdx = 0;
const fadeText = (s) => (s <= 0 ? "snap" : `${s % 1 ? s.toFixed(1) : s} s`);

$("fadeOverride").onclick = () => {
  overrideIdx = (overrideIdx + 1) % OVERRIDES.length;
  const [v, label] = OVERRIDES[overrideIdx];
  $("fadeOverride").textContent = label;
  $("fadeOverride").classList.toggle("set", v !== null);
};

const lookEls = {};
function renderLooks() {
  const box = $("looks"), looks = state.looks || [];
  $("looksEmpty").hidden = looks.length > 0;
  const ids = looks.map((l) => l.id).join("|");
  if (box.dataset.ids !== ids) {           // rebuild only when looks are added, removed or reordered
    box.innerHTML = ""; box.dataset.ids = ids;
    for (const look of looks) {
      const b = document.createElement("button");
      b.className = "look";
      b.innerHTML = `<span class="look-name"></span><span class="look-meta"><span class="dots"></span><span class="look-info"></span></span>`;
      attachPress(b, () => recallLook(look.id), () => openEdit(look.id));
      box.appendChild(b);
      lookEls[look.id] = b;
    }
  }
  for (const look of looks) {
    const b = lookEls[look.id]; if (!b) continue;
    b.classList.toggle("active", state.activeLook === look.id);
    b.querySelector(".look-name").textContent = look.name;
    const n = look.lights.length;
    b.querySelector(".look-info").textContent =
      (state.activeLook === look.id ? "On now · " : "") + `${n} light${n === 1 ? "" : "s"} · ${fadeText(look.fade)}`;
    b.querySelector(".dots").innerHTML = look.swatches.slice(0, 6).map((c) => `<i style="background:${c}"></i>`).join("");
  }
}

function recallLook(id) {
  const fade = OVERRIDES[overrideIdx][0];
  send({ type: "look_recall", id, ...(fade === null ? {} : { fade }) });
}

// Tap = recall, press and hold = edit (no browser context menu).
function attachPress(el, onTap, onHold) {
  let timer = null, held = false, startY = 0;
  el.addEventListener("contextmenu", (e) => e.preventDefault());
  el.addEventListener("pointerdown", (e) => {
    held = false; startY = e.clientY;
    timer = setTimeout(() => { held = true; timer = null; if (navigator.vibrate) navigator.vibrate(15); onHold(); }, 550);
  });
  el.addEventListener("pointermove", (e) => { if (timer && Math.abs(e.clientY - startY) > 12) { clearTimeout(timer); timer = null; held = true; } });
  ["pointerup", "pointercancel", "pointerleave"].forEach((t) => el.addEventListener(t, () => { if (timer) { clearTimeout(timer); timer = null; } }));
  el.addEventListener("click", (e) => { e.preventDefault(); if (!held) onTap(); held = false; });
}

// The save / edit dialog
let editing = null;   // look id while editing, null while saving a new one
const dlg = $("lookDialog");
function setDialogFade(s) {
  $("lookFade").value = s; $("lookFadeVal").textContent = s <= 0 ? "no fade (snap)" : fadeText(s);
  for (const b of $("lookFadeChips").children) b.classList.toggle("on", +b.dataset.v === +s);
}
for (const [label, v] of FADE_CHOICES) {
  const b = document.createElement("button"); b.type = "button"; b.textContent = label; b.dataset.v = v;
  b.onclick = () => setDialogFade(v); $("lookFadeChips").appendChild(b);
}
$("lookFade").addEventListener("input", () => setDialogFade(+$("lookFade").value));

$("saveLook").onclick = () => {
  editing = null;
  $("lookDialogTitle").textContent = "Save look";
  $("lookName").value = ""; setDialogFade(3);
  const n = selectedIds().length;
  $("lookWhich").textContent = `Saves ${$("targetName").textContent.replace(/ \(.*\)$/, "")}: ${n} light${n === 1 ? "" : "s"}, exactly as they are now. Change "Controlling" above to save different lights.`;
  $("lookEditBtns").hidden = true; $("lookOk").textContent = "Save";
  dlg.showModal(); setTimeout(() => $("lookName").focus(), 50);
};

function openEdit(id) {
  const look = (state.looks || []).find((l) => l.id === id); if (!look) return;
  editing = id;
  $("lookDialogTitle").textContent = "Edit look";
  $("lookName").value = look.name; setDialogFade(look.fade);
  const names = look.lights.map((lid) => (state.lights.find((l) => l.id === lid) || {}).name).filter(Boolean);
  $("lookWhich").textContent = `Includes: ${names.join(", ")}.`;
  $("lookEditBtns").hidden = false; $("lookOk").textContent = "Save changes";
  dlg.showModal();
}

$("lookCancel").onclick = () => dlg.close();
$("lookForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = $("lookName").value.trim(), fade = +$("lookFade").value;
  if (!name) { $("lookName").focus(); $("lookName").placeholder = "Give it a name first"; return; }
  if (editing) send({ type: "look_edit", id: editing, name, fade });
  else send({ type: "look_save", name, fade, ids: selectedIds() });
  dlg.close();
});
$("lookUpdate").onclick = () => { if (editing) send({ type: "look_update", id: editing }); dlg.close(); };
$("lookUp").onclick = () => { if (editing) send({ type: "look_move", id: editing, delta: -1 }); };
$("lookDown").onclick = () => { if (editing) send({ type: "look_move", id: editing, delta: 1 }); };
$("lookDelete").onclick = () => {
  const look = (state.looks || []).find((l) => l.id === editing);
  if (look && confirm(`Delete "${look.name}"? This can't be undone.`)) { send({ type: "look_delete", id: editing }); dlg.close(); }
};


// --- palettes ---------------------------------------------------------------------------------
let lib = { colours: [], categories: [] };
const allColours = () => (state.myColours || []).concat(lib.colours);   // yours first, then the library by family
const colourHex = (name) => (allColours().find((c) => c.name === name) || {}).hex || "#888";
const dotsHtml = (hexes) => hexes.slice(0, 8).map((c) => `<i style="background:${c}"></i>`).join("");
const MODE_LABEL = { living: "Living", theatre: "Theatre", music: "Music" };
const modeNow = () => (state.mode || {}).name;

function paletteOptions(mode) {
  // Every palette in every mode, the whites first (Peter, 7 Nov 2026). Music runs a white look as it is, with the
  // music on top (the desk's Engine._over_look).
  // Every white is named with its colour temperature, so none relies on its swatch.
  const m = state.mode || {};
  const out = [];
  const whites = (m.whites || {})[mode];
  if (whites) {
    for (const w of whites) out.push({ id: w.id, name: w.kelvin ? `${w.name} · ${w.kelvin} K` : w.name, category: "Whites",
      mood: w.about, swatches: w.swatches });
  } else out.push({ id: "whites", name: (m.whitesName || {})[mode] || "Whites", category: "Whites",
    mood: mode !== "theatre" ? "True whites that follow the time of day" : "Neutral white light",
    swatches: mode !== "theatre" ? ["#ffd9a8", "#fff1dc", "#ffb46b"] : ["#f4f6ff", "#ffd9a8"] });
  return out.concat(state.palettes || []);
}

// Palettes tab: every palette by category. Tapping one uses it in the mode that's running (or Music).
let palKey = "";
function renderPalettes() {
  const mode = modeNow() || "music";
  const s = ((state.mode || {}).settings || {})[mode] || {};
  $("palFor").textContent = `Tap a palette to use it in ${MODE_LABEL[mode]}. Yours are at the top; press ⋯ to change one.`;
  const list = paletteOptions(mode);
  const key = JSON.stringify([mode, s.palette, list.map((x) => x.id + x.name + x.swatches.join())]);
  if (key === palKey) return;
  palKey = key;
  const box = $("palList"); box.innerHTML = "";
  let cat = null;
  for (const pal of list) {
    if (pal.category !== cat) {
      cat = pal.category;
      const h = document.createElement("h3"); h.className = "subhead"; h.textContent = cat;
      box.appendChild(h);
    }
    const row = document.createElement("div");
    row.className = "palrow" + (pal.id === s.palette ? " on" : "");
    row.innerHTML = `<button class="palpick"><span class="palname"></span><span class="dots">${dotsHtml(pal.swatches)}</span><small></small></button>`;
    row.querySelector(".palname").textContent = pal.name + (pal.id === s.palette ? " · in use" : "");
    row.querySelector("small").textContent = pal.mood || "";
    row.querySelector(".palpick").onclick = () => send({ type: "mode_tune", mode, palette: pal.id });
    if (pal.mine) {
      const more = document.createElement("button");
      more.className = "mini"; more.textContent = "⋯"; more.setAttribute("aria-label", `Change ${pal.name}`);
      more.onclick = () => openMaker(pal);
      row.appendChild(more);
    }
    box.appendChild(row);
  }
}

// Make your own palette: pick as many colours as you like from the library (names shown, so nothing relies on hue
// alone), each once: a second tap takes it out. Suggest orders asks the desk for several ways to arrange them, each
// from a different colour idea; every order had while making it is kept, to go back to (tap it again).
const PAL_MAX = 64;   // the desk's MAX_PALETTE_COLOURS
let maker = null;
const sameOrder = (a, b) => a.length === b.length && a.join("|") === b.join("|");
const sameSet = (a, b) => sameOrder(a.slice().sort(), b.slice().sort());
// An order kept for a set of colours that has since changed: the ones taken out dropped, new ones at the end.
const adaptOrder = (order, now) => order.filter((c) => now.includes(c)).concat(now.filter((c) => !order.includes(c)));
const lightOf = (name) => { const c = allColours().find((x) => x.name === name); return c && typeof c.light === "number" ? c.light : 50; };
const shortName = (name) => name.replace(/ \(L\d+\)$/, "");
function openMaker(pal) {
  // a palette never holds the same colour twice (Peter, 24 Oct): an older one that does keeps the first
  const colours = pal ? [...new Set(pal.colours)] : [];
  maker = { id: pal ? pal.id : null, name: pal ? pal.name : "", colours, options: [], note: "", asked: null,
            kept: colours.length >= 2 ? [{ label: "As you opened it", colours: [...colours] }] : [] };
  $("palMakerTitle").textContent = pal ? "Change palette" : "Make a palette";
  $("palName").value = maker.name;
  $("palDelete").hidden = !pal;
  $("palMaker").hidden = false;
  renderMaker();
}
// Keeps an order he has had (once: one kept already keeps its first name).
function keepOrder(label, order) {
  if (order.length < 2 || maker.kept.some((k) => sameOrder(k.colours, order))) return;
  maker.kept.push({ label, colours: [...order] });
  if (maker.kept.length > 12) maker.kept.shift();
}
function useOrder(order, label) {
  if (sameOrder(order, maker.colours)) return;
  keepOrder("Your order", maker.colours);
  maker.colours = [...order];
  keepOrder(label, maker.colours);
  renderMaker();
}
function moveByHand(from, to) {
  const before = [...maker.colours];
  const [c] = maker.colours.splice(from, 1); maker.colours.splice(to, 0, c);
  if (sameOrder(before, maker.colours)) return;
  keepOrder("Your order", before);
  // moves one after another are one order of his, kept once
  const last = maker.kept[maker.kept.length - 1];
  if (last && last.label === "Moved by hand" && sameOrder(last.colours, before)) {
    maker.kept = maker.kept.filter((k) => k === last || !sameOrder(k.colours, maker.colours));
    last.colours = [...maker.colours];
  } else keepOrder("Moved by hand", maker.colours);
  renderMaker();
}
// A different set of colours: suggestions for the old set no longer apply; kept orders follow along.
function coloursChanged() {
  const seen = new Set();
  maker.kept = maker.kept.map((k) => ({ ...k, colours: adaptOrder(k.colours, maker.colours) }))
    .filter((k) => k.colours.length >= 2 && !seen.has(k.colours.join("|")) && seen.add(k.colours.join("|")));
  maker.options = []; maker.note = ""; maker.asked = null;
}
// An order at a glance: a block for each colour, and under each a bar as tall as the colour is light, so the steps
// between light and deep show without relying on colour. Lightness 20 to 95 (where nearly every colour is) fills the bar.
function orderStrip(order) {
  const blocks = order.map((n) => `<i style="background:${colourHex(n)}"></i>`).join("");
  const bars = order.map((n) => `<i style="height:${2 + Math.max(0, Math.min(1, (lightOf(n) - 20) / 75)) * 12}px"></i>`).join("");
  return `<div class="ostrip" aria-hidden="true"><div class="blocks">${blocks}</div><div class="bars">${bars}</div></div>`;
}
// A suggested or kept order: its name, "In use" (a tick and the words, never colour alone), the strip and a line.
function orderCard(label, order, line) {
  const on = sameOrder(order, maker.colours);
  const b = document.createElement("button");
  b.className = "order" + (on ? " on" : "");
  b.setAttribute("aria-pressed", on);
  b.innerHTML = `<span class="top"><span></span>${on ? "<span>✓ In use</span>" : ""}</span>${orderStrip(order)}<small></small>`;
  b.querySelector(".top span").textContent = label;
  b.querySelector("small").textContent = line;
  b.onclick = () => useOrder(order, label);
  return b;
}
function renderMaker() {
  if (!maker) return;
  $("palCount").textContent = `${maker.colours.length} chosen`;
  $("palSuggest").disabled = maker.colours.length < 2 || !!maker.asked;
  $("palSuggest").textContent = maker.asked ? "Arranging…" : maker.options.length ? "Suggest again" : "Suggest orders";
  const inUse = maker.kept.find((k) => sameOrder(k.colours, maker.colours));
  const why = maker.note || (inUse && maker.kept.length > 1 ? `Order in use: ${inUse.label}` : "");
  $("palWhy").hidden = !why; $("palWhy").textContent = why;
  $("palFull").hidden = maker.colours.length < PAL_MAX;   // the limit is only mentioned when it's reached
  // Suggested orders, then every order had while making this one, newest first: tap one to use it.
  const box = $("palOrders"); box.innerHTML = "";
  const head = (t) => { const h = document.createElement("h3"); h.className = "subhead"; h.textContent = t; box.appendChild(h); };
  if (maker.options.length) {
    head("Suggested orders: tap one to use it");
    for (const o of maker.options) box.appendChild(orderCard(o.name, o.colours, o.why));
  }
  if (maker.kept.length > 1 || (maker.kept.length && maker.options.length)) {
    head("Orders you've had, newest first: tap one to go back to it");
    const few = (o) => o.slice(0, 3).map(shortName).join(", ") + (o.length > 3 ? ", …" : "");
    for (const k of [...maker.kept].reverse()) box.appendChild(orderCard(k.label, k.colours, few(k.colours)));
  }
  box.hidden = !box.children.length;
  // The whole palette in order, then every chosen colour numbered, each with Earlier, Later and Take out, and
  // draggable on a computer.
  const cols = maker.colours.map(colourHex);
  $("palPreview").hidden = cols.length === 0;
  $("palPreview").style.background = cols.length > 1 ? `linear-gradient(to right, ${cols.join(", ")})` : (cols[0] || "");
  const chosen = $("palChosen"); chosen.innerHTML = "";
  maker.colours.forEach((name, i) => {
    const short = shortName(name);
    const li = document.createElement("li");
    li.className = "palrow";
    li.draggable = true;
    li.innerHTML = `<b>${i + 1}.</b><i style="background:${colourHex(name)}"></i><span></span>`;
    li.querySelector("span").textContent = short;
    li.ondragstart = (e) => { e.dataTransfer.setData("text/plain", String(i)); li.classList.add("dragging"); };
    li.ondragend = () => li.classList.remove("dragging");
    li.ondragover = (e) => e.preventDefault();
    li.ondrop = (e) => { e.preventDefault(); const from = Number(e.dataTransfer.getData("text/plain")); if (from !== i) moveByHand(from, i); };
    const moves = document.createElement("div");
    moves.className = "moves";
    li.appendChild(moves);
    for (const [label, ok, act] of [
      ["Earlier", i > 0, () => moveByHand(i, i - 1)],
      ["Later", i < maker.colours.length - 1, () => moveByHand(i, i + 1)],
      ["Take out", true, () => { maker.colours.splice(i, 1); coloursChanged(); renderMaker(); }],
    ]) {
      const b = document.createElement("button");
      b.className = "mini"; b.textContent = label; b.disabled = !ok;
      b.setAttribute("aria-label", `${label}: ${short}`);
      b.onclick = act;
      moves.appendChild(b);
    }
    chosen.appendChild(li);
  });
  const grid = $("palColours");
  const gridKey = allColours().map((c) => c.name).join("|");
  if (grid.dataset.key !== gridKey) {
    grid.dataset.key = gridKey; grid.innerHTML = "";
    let group = null;
    for (const c of allColours()) {
      if (c.group && c.group !== group) {
        group = c.group;
        const h = document.createElement("h3"); h.className = "subhead"; h.style.gridColumn = "1 / -1"; h.textContent = group;
        grid.appendChild(h);
      }
      const b = document.createElement("button");
      b.className = "cchip"; b.dataset.name = c.name;
      b.innerHTML = `<i style="background:${c.hex}"></i><b></b><span></span>`;
      b.querySelector("span").textContent = shortName(c.name);
      // one tap adds a colour, a second takes it out: a palette holds each colour once
      b.onclick = () => {
        const at = maker.colours.indexOf(c.name);
        if (at >= 0) maker.colours.splice(at, 1);
        else if (maker.colours.length < PAL_MAX) maker.colours.push(c.name);
        else return;
        coloursChanged(); renderMaker();
      };
      grid.appendChild(b);
    }
  }
  for (const b of grid.querySelectorAll(".cchip")) {   // chosen ones show a tick and a brighter edge
    const on = maker.colours.includes(b.dataset.name);
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on);
    b.querySelector("b").textContent = on ? "✓" : "";
  }
  $("palSave").disabled = maker.colours.length === 0;
}
function suggested(m) {
  if (!maker || !maker.asked || !sameSet(maker.asked, m.colours || [])) return;   // an answer for colours since changed
  maker.asked = null;
  const options = m.options || [{ key: "smooth", name: "Suggested", why: m.why, colours: m.colours }];   // an older desk
  maker.options = options.filter((o) => sameSet(o.colours || [], maker.colours));
  maker.note = maker.options.length ? "" : m.why || "";
  renderMaker();
}
$("palSuggest").onclick = () => {
  if (!maker || maker.colours.length < 2) return;
  const asked = maker.asked = [...maker.colours];
  maker.note = "";
  send({ type: "palette_suggest", colours: maker.colours });
  renderMaker();
  setTimeout(() => {
    if (maker && maker.asked === asked) {
      maker.asked = null; maker.note = "The desk didn't answer. It may need restarting with the latest version."; renderMaker();
    }
  }, 6000);
};
$("palNew").onclick = () => openMaker(null);
$("palClose").onclick = () => { $("palMaker").hidden = true; maker = null; };
$("palSave").onclick = () => {
  const name = $("palName").value.trim();
  if (!name) { $("palName").placeholder = "Give it a name first"; $("palName").focus(); return; }
  send({ type: "palette_save", id: maker.id, name, colours: maker.colours });
  $("palMaker").hidden = true; maker = null;
};
$("palDelete").onclick = () => {
  if (maker && maker.id && confirm(`Delete "${$("palName").value || "this palette"}"?`)) send({ type: "palette_delete", id: maker.id });
  $("palMaker").hidden = true; maker = null;
};

// --- tabs (bottom bar) ----------------------------------------------------------------------------
const PANES = ["now", "lights", "palettes", "looks"];
const store = {   // remembered per phone; the page works the same if storage is blocked
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
};
let pane = PANES.includes(store.get("pane", "now")) ? store.get("pane", "now") : "now";
function showPane(p) {
  pane = p; store.set("pane", p);
  for (const k of PANES) $("tab-" + k).hidden = k !== p;
  for (const b of $("tabbar").children) {
    const on = b.dataset.tab === p;
    b.classList.toggle("on", on); b.setAttribute("aria-current", on ? "page" : "false");
  }
  window.scrollTo(0, 0);
  if (p === "lights" && tab === "colour") { wheelImage = null; requestAnimationFrame(drawWheelBase); }
}
for (const b of $("tabbar").children) b.onclick = () => showPane(b.dataset.tab);
$("nowLooksGo").onclick = () => showPane("looks");
$("palettesGo").onclick = () => showPane("palettes");

// Slide-up panels: the page behind stops scrolling while one is open.
const syncSheets = () => document.body.classList.toggle("sheet-open", !$("palMaker").hidden || !$("roomEditor").hidden);
for (const id of ["roomEditor", "palMaker"]) new MutationObserver(syncSheets).observe($(id), { attributes: true, attributeFilter: ["hidden"] });

function nowCard(name, sub, dots, active, onTap) {
  const b = document.createElement("button");
  b.className = "look small" + (active ? " active" : "");
  b.innerHTML = `<span class="look-name"></span><span class="look-meta"><span class="dots">${dots}</span><span class="look-info"></span></span>`;
  b.querySelector(".look-name").textContent = name;
  b.querySelector(".look-info").textContent = sub;
  b.onclick = onTap;
  return b;
}
// --- the room plan -----------------------------------------------------------------------------
function controlLight(id) { selection = { kind: "light", id }; syncControls(true); render(); showPane("lights"); }
let planKey = "";
function renderRoom() {
  if (!state.room) return;
  const sel = selection.kind === "light" ? { type: "light", key: selection.id } : null;
  const live = liveLights();
  Plan.paint($("nowPlan"), live);       // the light on the floor, every update
  const key = JSON.stringify([state.room, state.lights.map((l) => [l.id, l.on, l.online, l.brightness, l.label]), sel, state.running && state.running.lights]);
  if (key !== planKey) {                // the room, the selection or a light's settings changed
    planKey = key;
    Plan.draw($("nowPlan"), { room: state.room, lights: state.lights, live, order: state.room.order, selected: sel,
      onSelect: (s) => controlLight(s.key) });
  }
  const order = state.room.order.filter((id) => state.room.lights[id]);
  const tbl = $("nowKey"); tbl.innerHTML = "";
  order.forEach((id, n) => {
    const l = state.lights.find((x) => x.id === id); if (!l) return;
    const tr = document.createElement("tr");
    tr.className = sel && sel.key === id ? "sel" : "";
    tr.innerHTML = `<td class="n"><span>${n + 1}</span></td><td class="nm"></td><td class="col"><i></i><span></span></td><td class="lv"></td>`;
    tr.querySelector(".nm").textContent = l.name;
    const lv = live[id];
    tr.querySelector(".col i").style.background = lv && lv[0] ? lv[2] : "transparent";
    const inEffect = state.running && state.running.lights.includes(id);
    tr.querySelector(".col span").textContent = !l.online ? "Not responding"
      : inEffect ? (lv && lv[0] ? hexName(lv[2]) + " · show" : "Dark · show") : l.on ? l.label : "Off";
    tr.querySelector(".lv").textContent = !l.online ? "" : inEffect ? (lv && lv[0] ? lv[1] + "%" : "dark") : l.on ? l.brightness + "%" : "";
    tr.onclick = () => controlLight(id);
    tbl.appendChild(tr);
  });
}

// What each light is really showing: from the desk when it sends it, otherwise from its settings.
function liveLights() {
  if (state.live) return state.live;
  return Object.fromEntries(state.lights.map((l) => [l.id, [l.on && l.online, l.brightness, l.swatch]]));
}

// The editor works on a copy; nothing changes until Save.
let roomDraft = null, roomSel = null, roomDirty = false;
const roomCopy = (r) => ({ width: r.width, depth: r.depth, items: r.items.map((i) => ({ ...i })),
  lights: Object.fromEntries(Object.entries(r.lights).map(([k, v]) => [k, { ...v }])), landmarks: r.landmarks, mounts: r.mounts, order: r.order });
const clampTo = (v, lo, hi) => Math.round(Math.max(lo, Math.min(hi, v)) * 100) / 100;
// The plan is stored in metres; shown in feet (the size steppers move half a foot at a time).
const FT = 3.28084;
const ft = (m) => (m * FT).toFixed(1) + " ft";
function openRoom() {
  if (!state.room) return;
  roomDraft = roomCopy(state.room); roomSel = null; roomDirty = false;
  $("roomEditor").hidden = false; $("roomEditor").scrollTop = 0;
  if (!$("roomAdd").children.length) {
    for (const [k, name] of Object.entries(state.room.landmarks)) {
      const b = document.createElement("button"); b.className = "mini"; b.textContent = "+ " + name;
      b.onclick = () => {
        const size = { tv: [1.4, 0.12], sofa: [2, 0.85], island: [1, 0.6], table: [1.2, 0.8], bed: [1.6, 2], chair: [0.7, 0.7],
                       shelf: [1, 0.35], window: [0.1, 1.2], door: [0.9, 0.1], speaker: [0.25, 0.25], lamp: [0.35, 0.35] }[k] || [1, 1];
        roomDraft.items.push({ kind: k, x: roomDraft.width / 2, y: roomDraft.depth / 2, w: size[0], h: size[1] });
        roomSel = { type: "item", key: roomDraft.items.length - 1 }; roomChanged();
      };
      $("roomAdd").appendChild(b);
    }
  }
  renderRoomEditor();
}
function roomChanged() { roomDirty = true; renderRoomEditor(); }
function moveInRoom(sel, x, y) {
  if (sel.type === "light") {
    const l = roomDraft.lights[sel.key];
    [x, y] = [clampTo(x, 0, roomDraft.width), clampTo(y, 0, roomDraft.depth)];
    if (l.mount === "wall") [x, y] = Plan.snapToWall(roomDraft, x, y);
    l.x = x; l.y = y;
  } else {
    const it = roomDraft.items[sel.key];
    it.x = clampTo(x, 0, roomDraft.width); it.y = clampTo(y, 0, roomDraft.depth);
  }
  roomChanged();
}
function renderRoomEditor() {
  if (!roomDraft || $("roomEditor").hidden) return;
  Plan.draw($("editPlan"), { room: roomDraft, lights: state.lights, live: liveLights(), order: roomDraft.order, selected: roomSel, editable: true,
    onSelect: (s) => { roomSel = s; renderRoomEditor(); }, onMove: moveInRoom });
  $("roomW").textContent = ft(roomDraft.width);
  $("roomD").textContent = ft(roomDraft.depth);
  $("roomArea").textContent = `${Math.round(roomDraft.width * roomDraft.depth * FT * FT)} sq ft`;
  $("roomSaveRow").hidden = !roomDirty;
  const box = $("roomSel"); box.innerHTML = "";
  if (!roomSel) { box.innerHTML = `<p class="hint">Nothing selected. Tap a light or a piece of furniture on the plan.</p>`; return; }
  if (roomSel.type === "light") {
    const l = roomDraft.lights[roomSel.key], s = state.lights.find((x) => x.id === roomSel.key) || {};
    box.innerHTML = `<div class="row-label"><span></span><span class="muted">${ft(l.x)} across · ${ft(l.y)} back</span></div><div class="seg" id="roomMount"></div>`;
    box.querySelector(".row-label span").textContent = s.name || roomSel.key;
    for (const [k, name] of Object.entries(roomDraft.mounts)) {
      const b = document.createElement("button"); b.textContent = name; b.classList.toggle("on", l.mount === k);
      b.onclick = () => { l.mount = k; if (k === "wall") [l.x, l.y] = Plan.snapToWall(roomDraft, l.x, l.y); roomChanged(); };
      box.querySelector("#roomMount").appendChild(b);
    }
  } else {
    const it = roomDraft.items[roomSel.key];
    box.innerHTML = `<div class="row-label"><span></span><span class="muted">${ft(it.w)} × ${ft(it.h)}</span></div>
      <div class="steps">
        <div><span>Width</span><button data-k="w" data-d="-0.5">−</button><b>${ft(it.w)}</b><button data-k="w" data-d="0.5">+</button></div>
        <div><span>Depth</span><button data-k="h" data-d="-0.5">−</button><b>${ft(it.h)}</b><button data-k="h" data-d="0.5">+</button></div>
      </div>
      <div class="row2"><button class="btn" id="itTurn">Turn 90°</button><button class="btn btn-off" id="itDel">Remove</button></div>`;
    box.querySelector(".row-label span").textContent = it.name || roomDraft.landmarks[it.kind] || it.kind;
    for (const b of box.querySelectorAll(".steps button")) b.onclick = () => { it[b.dataset.k] = clampTo(it[b.dataset.k] + +b.dataset.d / FT, 0.1, 12); roomChanged(); };
    box.querySelector("#itTurn").onclick = () => { [it.w, it.h] = [it.h, it.w]; roomChanged(); };
    box.querySelector("#itDel").onclick = () => { roomDraft.items.splice(roomSel.key, 1); roomSel = null; roomChanged(); };
  }
}
for (const b of document.querySelectorAll("#roomEditor > .steps button")) b.onclick = () => {
  const k = b.dataset.k, old = roomDraft[k], v = clampTo(old + +b.dataset.d / FT, 1.5, 20);
  roomDraft[k] = v;
  // Everything stretches with the room, so the plan keeps its shape: positions and furniture sizes.
  const r = v / old, axis = k === "width" ? "x" : "y", size = k === "width" ? "w" : "h";
  for (const l of Object.values(roomDraft.lights)) l[axis] = clampTo(l[axis] * r, 0, v);
  for (const it of roomDraft.items) { it[axis] = clampTo(it[axis] * r, 0, v); it[size] = clampTo(it[size] * r, 0.05, v); }
  roomChanged();
};
const closeRoom = () => { $("roomEditor").hidden = true; roomDraft = null; roomSel = null; roomDirty = false; };
const saveRoom = () => { const { landmarks, mounts, order, ...room } = roomDraft; send({ type: "room_set", room }); roomDirty = false; renderRoomEditor(); };
$("roomEdit").onclick = openRoom;
$("roomSave").onclick = saveRoom;
$("roomDiscard").onclick = () => { roomDraft = roomCopy(state.room); roomSel = null; roomDirty = false; renderRoomEditor(); };
$("roomDone").onclick = () => {
  if (roomDirty && confirm("Save your changes to the room plan? OK saves them; Cancel throws them away.")) saveRoom();
  closeRoom();
};

// Which patterns are playing, with More / Less votes that Auto learns from.
function renderPatterns(p) {
  const box = $("nowPatterns");
  const key = JSON.stringify(p);
  if (box.dataset.key === key) return;
  box.dataset.key = key; box.innerHTML = "";
  for (const kind of ["bar", "room"]) {
    const it = p[kind]; if (!it) continue;
    const row = document.createElement("div"); row.className = "pattern";
    row.innerHTML = `<div class="ptext"><b></b> <span class="pname"></span><small></small></div>
      <div class="pvotes"><button class="mini" data-v="1">More</button><button class="mini" data-v="-1">Less</button></div>`;
    row.querySelector("b").textContent = kind === "bar" ? "Bar:" : "Room:";
    row.querySelector(".pname").textContent = it.name + (it.vote > 0 ? " (liked)" : it.vote < 0 ? " (voted down)" : "");
    row.querySelector("small").textContent = it.about;
    for (const b of row.querySelectorAll("button")) b.onclick = () => send({ type: "pattern_vote", kind, key: it.key, vote: +b.dataset.v });
    box.appendChild(row);
  }
}

// --- the Now tab: Mode -> Vibe -> Colour -> Feel ---------------------------------------------------
const tune = (changes) => { const m = modeNow(); if (m) send({ type: "mode_tune", mode: m, ...changes }); };
const sendTune = throttled(tune, 150);
const pct = (v) => Math.round(v) + "%";
for (const b of $("modeSeg").children) b.onclick = () => send({ type: "mode_set", mode: b.dataset.v });
bindSlider($("tuneExc"), (v) => { $("tuneExcVal").textContent = pct(v); sendTune({ excitement: v / 100 }); });
bindSlider($("tuneBg"), (v) => { $("tuneBgVal").textContent = pct(v); sendTune({ background: v / 100 }); });
bindSlider($("range"), (v) => { $("rangeVal").textContent = rangeText(v); sendTune({ freedom: v / 100 }); });
function rangeText(v) { return v >= 95 ? "music decides" : v <= 5 ? "fixed" : `±${Math.round(v)}%`; }
for (const b of $("flowSeg").children) b.onclick = () => tune({ flow: b.dataset.v === "on" });
$("showStop").onclick = () => send({ type: "show_stop" });

function segButtons(id, entries, current, onPick) {
  const seg = $(id);
  const key = entries.map(([k]) => k).join("|");
  if (seg.dataset.key !== key) {
    seg.dataset.key = key; seg.innerHTML = "";
    for (const [k, label] of entries) {
      const b = document.createElement("button");
      b.dataset.v = k; b.textContent = label; b.onclick = () => onPick(k);
      seg.appendChild(b);
    }
  }
  for (const b of seg.children) b.classList.toggle("on", b.dataset.v === String(current));
}

function levelText(m) {
  if (!m || m.peak === undefined || m.silent) return "";
  if (m.clipping) return " · level too high (distorting)";
  if (m.source === "line in" && m.peak < -30) return " · level low";
  return m.source === "line in" ? " · level good" : "";
}

function renderMode() {
  const m = state.mode || {};
  const name = m.name;
  for (const b of $("modeSeg").children) b.classList.toggle("on", b.dataset.v === name);
  $("modeLiving").hidden = name !== "living";
  $("modeTheatre").hidden = name !== "theatre";
  $("modeMusic").hidden = name !== "music";
  $("nowIdle").hidden = !!name;
  $("colourPanel").hidden = $("feelPanel").hidden = !name;
  $("showStop").hidden = !state.running;
  $("livingText").textContent = m.living || "";
  segButtons("sceneSeg", Object.entries(m.scenes || {}), m.scene, (k) => tune({ scene: k }));
  const bias = (state.lights.find((l) => l.id === m.bias) || {}).name;
  $("sceneText").textContent = ((m.sceneAbout || {})[m.scene] || "")
    + (bias ? ` The ${bias} is the bias light.` : " Put the TV on the room plan to choose the bias light.")
    + (m.musicScene > 0.15 ? " Music scene: the room is moving with it." : "")
    + (m.theatreWhite ? ` ${m.theatreWhite}` : "");
  const s = (m.settings || {})[name] || {};
  if (name === "music") {
    const vibes = m.vibes || {};
    segButtons("vibeSeg", Object.entries(vibes), s.vibe, (k) => tune({ vibe: k }));
    $("vibeHint").textContent = (m.vibeHints || {})[s.vibe] || "";
    $("vibeNow").textContent = s.vibe === "auto" && m.vibeNow ? `now ${vibes[m.vibeNow]}` : "";
    $("autoControls").hidden = s.vibe !== "auto";
    segButtons("leanSeg", [["none", "Nothing"], ...Object.entries(vibes).filter(([k]) => k !== "auto")],
      s.lean || "none", (k) => tune({ lean: k === "none" ? null : k }));
    if (!busy.has("range")) { $("range").value = Math.round((s.freedom || 0) * 100); $("rangeVal").textContent = rangeText((s.freedom || 0) * 100); }
  }
  const held = (m.held || []).map((id) => (state.lights.find((l) => l.id === id) || {}).name).filter(Boolean);
  $("modeHeld").hidden = !held.length;
  $("modeHeld").textContent = `Set by hand: ${held.join(", ")}. Tap ${MODE_LABEL[name] || "the mode"} again to bring ${held.length === 1 ? "it" : "them"} back.`;
  return name;
}

function renderRunning() {
  const r = state.running;
  $("running").hidden = !r;
  if (!r) return;
  $("runName").textContent = r.show;
  const mu = state.music;
  $("runMusic").hidden = !mu;
  if (mu) {
    $("runMusicBar").style.width = Math.round(mu.intensity * 100) + "%";
    $("runMusicText").textContent = (mu.source === "no input" ? "Listening: line input unplugged"   /* same words as the phone (mode.dart unpluggedText) */
       : mu.silent ? `Listening (${mu.source}): no music right now` : `Hearing ${mu.source}`) + levelText(mu);
  }
  renderPatterns(r.patterns || {});
}

function renderTune(name) {
  const s = ((state.mode || {}).settings || {})[name];
  if (!s) return;
  if (!busy.has("tuneExc")) { $("tuneExc").value = Math.round(s.excitement * 100); $("tuneExcVal").textContent = pct(s.excitement * 100); }
  if (!busy.has("tuneBg")) { $("tuneBg").value = Math.round(s.background * 100); $("tuneBgVal").textContent = pct(s.background * 100); }
  $("flowRow").hidden = name !== "music";
  for (const b of $("flowSeg").children) b.classList.toggle("on", (b.dataset.v === "on") === !!s.flow);
  const options = paletteOptions(name);
  const current = options.find((o) => o.id === s.palette);
  const running = state.running && state.running.palette;
  $("tunePaletteName").textContent = name === "music" && s.flow && running && current && running !== current.name
    ? `${current.name} → now ${running}` : current ? current.name : "";
  const box = $("tunePalettes");
  const key = name + "#" + s.palette + "#" + options.map((o) => o.id + o.name).join("|");
  if (box.dataset.key === key) return;
  box.dataset.key = key; box.innerHTML = "";
  for (const o of options) {
    box.appendChild(nowCard(o.name, o.id === s.palette ? "Chosen" : "", dotsHtml(o.swatches), o.id === s.palette,
      () => tune({ palette: o.id })));
  }
  const on = box.querySelector(".active");
  if (on) box.scrollLeft = on.offsetLeft - 16;
}

function renderNow() {
  renderRoom();
  const mode = renderMode();
  renderRunning();
  if (mode) renderTune(mode);
  const looks = state.looks || [];
  const lKey = looks.map((l) => l.id + l.name).join("|") + "#" + (state.activeLook || "");
  const lBox = $("nowLooks");
  if (lBox.dataset.key !== lKey) {
    lBox.dataset.key = lKey; lBox.innerHTML = "";
    for (const look of looks) {
      lBox.appendChild(nowCard(look.name, state.activeLook === look.id ? "On now" : "", dotsHtml(look.swatches),
        state.activeLook === look.id, () => recallLook(look.id)));
    }
  }
  $("nowLooksEmpty").hidden = looks.length > 0;
}

window.addEventListener("resize", () => { wheelImage = null; if (tab === "colour") drawWheelBase(); });
setTab("colour");
showPane(pane);
connect();
