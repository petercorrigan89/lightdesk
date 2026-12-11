// The room plan: draws the room like a lighting plan (walls, furniture, each light in its standard
// symbol with a numbered tag) and the light each one casts on the floor, live. In the editor, lights
// and furniture can be dragged. Units are metres; the TV wall (the one you face) is at the top.
const Plan = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const PAD = 0.45;
  const el = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  // How far each kind of light throws its pool (metres).
  const REACH = { ceiling: 1.5, wall: 1.1, floor: 0.95, table: 0.8 };

  // Which wall a point is nearest, and the point on it.
  function nearestWall(room, x, y) {
    const d = [["top", y], ["bottom", room.depth - y], ["left", x], ["right", room.width - x]];
    d.sort((a, b) => a[1] - b[1]);
    return d[0][0];
  }
  function snapToWall(room, x, y) {
    const w = nearestWall(room, x, y);
    if (w === "top") return [x, 0];
    if (w === "bottom") return [x, room.depth];
    if (w === "left") return [0, y];
    return [room.width, y];
  }
  // Where the light lands on the floor: wall lights throw their light into the room.
  function poolCentre(room, l) {
    if (l.mount !== "wall") return [l.x, l.y];
    const w = nearestWall(room, l.x, l.y), k = 0.45;
    return w === "top" ? [l.x, l.y + k] : w === "bottom" ? [l.x, l.y - k] : w === "left" ? [l.x + k, l.y] : [l.x - k, l.y];
  }

  function symbol(g, room, l, r) {
    const { x, y } = l;
    if (l.mount === "ceiling") {                       // recessed / ceiling light: circle with a cross
      el("circle", { class: "fit", cx: x, cy: y, r }, g);
      const k = r * 0.7;
      el("path", { class: "fitx", d: `M${x - k} ${y - k}L${x + k} ${y + k}M${x + k} ${y - k}L${x - k} ${y + k}` }, g);
    } else if (l.mount === "wall") {                   // wall light: half circle off the wall
      const w = nearestWall(room, x, y);
      const rot = { top: 0, right: 90, bottom: 180, left: 270 }[w];
      el("path", { class: "fit", d: `M${x - r * 1.2} ${y}A${r * 1.2} ${r * 1.2} 0 0 0 ${x + r * 1.2} ${y}Z`, transform: `rotate(${rot} ${x} ${y})` }, g);
    } else if (l.mount === "floor") {                  // floor fitting: a strip
      el("rect", { class: "fit", x: x - r * 3.2, y: y - r * 0.45, width: r * 6.4, height: r * 0.9 }, g);
      for (let k = 0; k < 12; k++) {                   // live LEDs for a strip made of many (filled by paint)
        el("rect", { class: "px", "data-id": l.id, "data-k": k, x: x - r * 3.2 + (k * r * 6.4) / 12, y: y - r * 0.45,
                     width: (r * 6.4) / 12, height: r * 0.9, fill: "transparent" }, g);
      }
    } else {                                           // lamp on a table: circle with a dot
      el("circle", { class: "fit", cx: x, cy: y, r }, g);
      el("circle", { class: "fitdot", cx: x, cy: y, r: r * 0.3 }, g);
    }
  }

  function landmark(g, it, label, selected) {
    const x = it.x - it.w / 2, y = it.y - it.h / 2;
    const cls = "lm lm-" + it.kind + (selected ? " sel" : "");
    if (it.kind === "door") {
      el("rect", { class: cls + " gap", x, y, width: it.w, height: it.h }, g);
      const horiz = it.w >= it.h, s = Math.max(it.w, it.h);
      el("path", { class: "lm-swing", d: horiz
        ? `M${x} ${it.y}A${s} ${s} 0 0 1 ${x + s} ${it.y - s}L${x + s} ${it.y}`
        : `M${it.x} ${y}A${s} ${s} 0 0 0 ${it.x + s} ${y + s}L${it.x} ${y + s}` }, g);
    } else {
      el("rect", { class: cls, x, y, width: it.w, height: it.h, rx: it.kind === "sofa" || it.kind === "bed" ? 0.06 : 0 }, g);
    }
    const small = Math.min(it.w, it.h) < 0.35;
    const t = el("text", { class: "lm-label", x: it.x, y: it.y, "text-anchor": "middle", "dominant-baseline": "central" }, g, label.toUpperCase());
    if (small && it.h > it.w) t.setAttribute("transform", `rotate(-90 ${it.x} ${it.y})`);
    if (small && it.kind !== "door" && it.kind !== "window") t.setAttribute("y", it.h >= it.w ? it.y : it.y + it.h / 2 + 0.16);
  }

  // opts: { room, lights (state.lights), order, selected: {type:'light'|'item', key}, editable,
  //         onSelect(sel), onMove(sel, x, y) }
  function draw(svg, opts) {
    const room = opts.room, W = room.width, D = room.depth;
    svg.setAttribute("viewBox", `${-PAD} ${-PAD} ${W + PAD * 2} ${D + PAD * 2}`);
    svg.innerHTML = "";
    const defs = el("defs", {}, svg);
    const f = el("filter", { id: svg.id + "-soft", x: "-60%", y: "-60%", width: "220%", height: "220%" }, defs);
    el("feGaussianBlur", { stdDeviation: 0.22 }, f);
    const pat = el("pattern", { id: svg.id + "-hatch", width: 0.08, height: 0.08, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
    el("line", { x1: 0, y1: 0, x2: 0, y2: 0.08, class: "hatch" }, pat);

    const byId = Object.fromEntries((opts.lights || []).map((l) => [l.id, l]));
    const order = (opts.order || []).filter((id) => room.lights[id]);
    for (const id of Object.keys(room.lights)) if (!order.includes(id)) order.push(id);

    // Light on the floor, under everything else.
    const pools = el("g", { filter: `url(#${svg.id}-soft)`, class: "pools" }, svg);
    const clip = el("clipPath", { id: svg.id + "-room" }, defs);
    el("rect", { x: 0, y: 0, width: W, height: D }, clip);
    pools.setAttribute("clip-path", `url(#${svg.id}-room)`);
    for (const id of order) {
      room.lights[id].id = id;
      const [cx, cy] = poolCentre(room, room.lights[id]);
      el("circle", { cx, cy, r: 0.01, opacity: 0, class: "pool", "data-id": id, "data-reach": REACH[room.lights[id].mount] }, pools);
    }
    paint(svg, opts.live || {});

    // Walls (with gaps where doors are).
    el("rect", { class: "wall", x: 0, y: 0, width: W, height: D }, svg);

    const items = el("g", {}, svg);
    room.items.forEach((it, i) => {
      const sel = opts.selected && opts.selected.type === "item" && opts.selected.key === i;
      const g = el("g", { class: "item" + (opts.editable ? " movable" : ""), "data-i": i }, items);
      landmark(g, it, it.name || (room.landmarks || {})[it.kind] || it.kind, sel);
      if (it.kind === "tv") g.querySelector("rect").setAttribute("fill", `url(#${svg.id}-hatch)`);
      if (opts.editable) bindDrag(svg, g, opts, { type: "item", key: i }, it);
    });

    const fits = el("g", {}, svg);
    const r = Math.max(0.09, Math.min(W, D) * 0.024);
    order.forEach((id, n) => {
      const l = room.lights[id], s = byId[id];
      const sel = opts.selected && opts.selected.type === "light" && opts.selected.key === id;
      const g = el("g", { class: "light" + (sel ? " sel" : "") + (s && !s.online ? " offline" : "") + (opts.editable ? " movable" : ""), "data-id": id }, fits);
      // Tag: placed towards the middle of the room so it never sits outside the walls.
      const tx = l.x + (l.x < W / 2 ? 1 : -1) * r * 2.6, ty = l.y + (l.y < D / 2 ? 1 : -1) * r * 2.6;
      el("path", { class: "lead", d: `M${l.x} ${l.y}L${tx} ${ty}` }, g);
      symbol(g, room, l, r);
      if (sel) {
        const k = r * 2.2, a = r * 0.8;
        el("path", { class: "bracket", d: `M${l.x - k} ${l.y - k + a}V${l.y - k}H${l.x - k + a}M${l.x + k - a} ${l.y - k}H${l.x + k}V${l.y - k + a}M${l.x + k} ${l.y + k - a}V${l.y + k}H${l.x + k - a}M${l.x - k + a} ${l.y + k}H${l.x - k}V${l.y + k - a}` }, g);
      }
      el("circle", { class: "tag", cx: tx, cy: ty, r: r * 1.15 }, g);
      el("text", { class: "tagnum", x: tx, y: ty, "text-anchor": "middle", "dominant-baseline": "central", "font-size": r * 1.3 }, g, String(n + 1));
      el("circle", { class: "hit", cx: l.x, cy: l.y, r: r * 3 }, g);       // a bigger target for fingers
      if (opts.editable) bindDrag(svg, g, opts, { type: "light", key: id }, l);
      else if (opts.onSelect) g.addEventListener("click", () => opts.onSelect({ type: "light", key: id }));
    });
    return order;
  }

  // Drag in room units; a tap without movement just selects.
  function bindDrag(svg, g, opts, sel, obj) {
    g.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      const m = svg.getScreenCTM().inverse();
      const pt = (ev) => { const p = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(m); return [p.x, p.y]; };
      const [sx, sy] = pt(e), ox = obj.x, oy = obj.y;
      let moved = false;
      opts.onSelect && opts.onSelect(sel);
      const move = (ev) => {
        const [x, y] = pt(ev);
        if (!moved && Math.hypot(x - sx, y - sy) < 0.06) return;
        moved = true;
        opts.onMove && opts.onMove(sel, ox + x - sx, oy + y - sy);
      };
      const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up); };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", up);
    });
  }

  // Update the light on the floor in place (it changes many times a second while effects run).
  // live: { id: [on, level 1–100, "#rrggbb"] }
  function paint(svg, live) {
    for (const c of svg.querySelectorAll(".pool")) {
      const v = live[c.dataset.id];
      const b = v && v[0] ? Math.max(0.03, v[1] / 100) : 0;
      if (v) c.setAttribute("fill", v[2]);
      c.setAttribute("r", (+c.dataset.reach * (0.5 + 0.5 * b)).toFixed(3));
      c.setAttribute("opacity", b ? (0.12 + 0.5 * b).toFixed(2) : 0);
    }
    for (const p of svg.querySelectorAll(".px")) {     // a strip's LEDs, live
      const v = live[p.dataset.id];
      p.setAttribute("fill", v && v[0] && v[3] ? v[3][+p.dataset.k] : "transparent");
    }
  }

  return { draw, paint, snapToWall };
})();
