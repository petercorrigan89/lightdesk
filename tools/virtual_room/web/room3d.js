// Peter's living room in 3D, lit by what each light was told.
//
// Light is drawn as light: every bulb, every three LEDs of the bar and every lamp is an emitter with its real
// position, a beam shape for its fixture and its lumens; each surface adds up what reaches it (inverse square,
// angle of arrival, the fixture's beam) and reflects its share. Light bounced round the room is one even "ambient"
// term worked from the total light and the room's size. No shadows from furniture. The hallway is lit through its
// doorway only. The result goes through a fixed exposure (no auto-brightness, so levels compare) and a tone curve
// that keeps colours' hue; bright sources get a soft halo.
//
// The light is worked out at the points of a fine mesh (every 3-5 cm on every surface) and blended between them:
// light from these fittings changes smoothly across a surface, and it keeps two rooms side by side smooth on a
// laptop's graphics (worked out for every pixel it took 43 ms a frame, too slow to show the bar's 40 frames a second).

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const MAX = 64;                 // emitters the shader takes
const EXPOSURE = 0.012;         // scene light (cd/m2) to screen; one setting for every light so levels compare
const GLOW = 0.011;             // a light's own surface brightness per lumen (for the glow of the source)
const BAR_GROUP = 3;            // LEDs per emitter on the bar (the wash is the same; the shader does a third)
const STEP = 0.05;              // metres between the mesh's points
const STEP_FRONT = 0.03;        // ... on the TV wall, where the bar and the sconces wash it close up

const VERT = `
precision highp float;
precision highp sampler2D;
uniform sampler2D uLights;
uniform int uCount;
uniform vec3 uAmbient;
uniform vec4 uDoor;        // the hallway's mouth: its line (plan y; the hallway is beyond it), from x, to x, top
varying vec3 vE;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vec3 pos = wp.xyz;
  vec3 N = normalize(mat3(modelMatrix) * normal);
  vec3 E = uAmbient;
  bool here = pos.z < uDoor.x;
  for (int i = 0; i < ${MAX}; i++) {
    if (i >= uCount) break;
    vec4 C = texelFetch(uLights, ivec2(i, 2), 0);
    if (C.r + C.g + C.b <= 0.0) continue;
    vec4 P = texelFetch(uLights, ivec2(i, 0), 0);   // position; w: 0 all round, 1 one way, 2 both ways
    vec4 D = texelFetch(uLights, ivec2(i, 1), 0);   // beam direction; w: how tight
    vec4 Q = texelFetch(uLights, ivec2(i, 3), 0);   // the side it can't shine into (a wall, the floor); w: share all round
    vec3 L = P.xyz - pos;
    float d2 = max(dot(L, L), 0.004);
    vec3 l = L * inversesqrt(d2);
    float ndl = dot(N, l);
    if (ndl <= 0.0) continue;
    vec3 w = -l;
    float c = dot(w, D.xyz);
    float lobe = P.w > 1.5 ? abs(c) : (P.w > 0.5 ? max(c, 0.0) : 1.0);
    float g = Q.w + (1.0 - Q.w) * pow(lobe, D.w);
    if (dot(Q.xyz, Q.xyz) > 0.0) g *= smoothstep(-0.04, 0.10, dot(w, Q.xyz));
    bool there = P.z < uDoor.x;
    if (here != there) {                            // through the hallway's mouth or not at all
      float t = (uDoor.x - P.z) / (pos.z - P.z);
      vec3 h = P.xyz + t * (pos - P.xyz);
      if (h.x < uDoor.y || h.x > uDoor.z || h.y > uDoor.w) continue;
    }
    E += C.rgb * g * ndl / d2;
  }
  vE = E;
  gl_Position = projectionMatrix * viewMatrix * wp;
}`;

const FRAG = `
precision highp float;
uniform vec3 uAlbedo;
uniform float uExposure;
varying vec3 vE;
void main() {
  gl_FragColor = vec4(uAlbedo * vE * (0.31830989 * uExposure), 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

// The vine's light where it lands on the walls (vine.js): a map in the walls' strip (s along, h up) of the light each
// spot of wall gets straight from the vine, added to the wall's own light (so the wall's colour and the photo on it
// are lit by it, nothing is painted on top). A wall's material knows where it sits on the strip.
const VINE_HEAD = `
precision highp sampler2D;
uniform sampler2D uVMap;
uniform vec4 uVInfo;     // the map's first s and h, a cell's width along and height (metres)
uniform vec3 uVSize;     // cells along, cells up, the whole strip's length round the room
uniform vec4 uWall;      // this wall: its start (x, plan y) and its direction along
uniform float uWallS0;   // where this wall starts on the strip
varying vec3 vWP;
vec3 vineLight() {
  if (uVSize.x < 1.0) return vec3(0.0);
  float s = uWallS0 + dot(vWP.xz - uWall.xy, uWall.zw);
  vec2 c = vec2(mod(s - uVInfo.x, uVSize.z) / uVInfo.z, (vWP.y - uVInfo.y) / uVInfo.w) - 0.5;
  if (c.x < -0.5 || c.y < -0.5 || c.x > uVSize.x - 0.5 || c.y > uVSize.y - 0.5) return vec3(0.0);
  c = clamp(c, vec2(0.0), uVSize.xy - 1.0);
  ivec2 i = ivec2(floor(c)), j = min(i + 1, ivec2(uVSize.xy) - 1);
  vec2 f = c - vec2(i);
  vec3 a = texelFetch(uVMap, i, 0).rgb, b = texelFetch(uVMap, ivec2(j.x, i.y), 0).rgb;
  vec3 d = texelFetch(uVMap, ivec2(i.x, j.y), 0).rgb, e = texelFetch(uVMap, j, 0).rgb;
  return mix(mix(a, b, f.x), mix(d, e, f.x), f.y);
}`;
const vineVert = (v) => v.replace('varying vec3 vE;', 'varying vec3 vE;\nvarying vec3 vWP;').replace('vE = E;', 'vE = E;\n  vWP = pos;');
const vineFrag = (f) => f.replace('varying vec3 vE;', 'varying vec3 vE;' + VINE_HEAD).replace(' * vE * (', ' * (vE + vineLight()) * (');

// The share of a beam's light that leaves it, over the whole sphere (for spreading a light's lumens).
function beamSolidAngle(mode, iso, p) {
  if (mode === 0) return 4 * Math.PI;
  const shaped = (mode === 2 ? 4 * Math.PI : 2 * Math.PI) / (p + 1);
  return 4 * Math.PI * iso + (1 - iso) * shaped;
}

// A soft round halo for bright sources (added on top).
function haloTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  r.addColorStop(0, 'rgba(255,255,255,1)');
  r.addColorStop(0.2, 'rgba(255,255,255,0.4)');
  r.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = r;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

// The area of a four-cornered piece of floor (corners in order round it).
function quadArea(q) {
  let a = 0;
  for (let i = 0; i < 4; i++) a += q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1];
  return Math.abs(a) / 2;
}

// A flat rectangle (u along, v up) as a fine grid, facing +z before it's turned into place.
function grid(u0, u1, v0, v1, step) {
  const nu = Math.max(1, Math.ceil((u1 - u0) / step)), nv = Math.max(1, Math.ceil((v1 - v0) / step));
  const g = new THREE.PlaneGeometry(u1 - u0, v1 - v0, nu, nv);
  g.translate((u0 + u1) / 2, (v0 + v1) / 2, 0);
  return g;
}

export class RoomView {
  constructor(canvas, info, labelLayer) {
    this.canvas = canvas;
    this.info = info;
    this.labelLayer = labelLayer;
    this.eye = 1;
    const plan = info.plan, model = info.model;
    this.H = model.ceiling.height;

    const r = this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    r.toneMapping = THREE.NeutralToneMapping;
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.setClearColor(0x050506);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(70, 16 / 9, 0.05, 60);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;

    this.data = new Float32Array(MAX * 4 * 4);
    this.tex = new THREE.DataTexture(this.data, MAX, 4, THREE.RGBAFormat, THREE.FloatType);
    this.tex.minFilter = this.tex.magFilter = THREE.NearestFilter;
    this.tex.needsUpdate = true;
    const mouth = model.outline.hallway;
    this.shared = {
      uLights: { value: this.tex }, uCount: { value: 0 }, uExposure: { value: EXPOSURE },
      uDoor: { value: new THREE.Vector4(mouth.y, mouth.from, mouth.to, mouth.top) },
    };
    const none = new THREE.DataTexture(new Float32Array(4), 1, 1, THREE.RGBAFormat, THREE.FloatType);
    none.needsUpdate = true;
    this.vineU = { uVMap: { value: none }, uVInfo: { value: new THREE.Vector4(0, 0, 1, 1) }, uVSize: { value: new THREE.Vector3(0, 0, 1) } };
    this.ambientRoom = { value: new THREE.Vector3() };
    this.ambientHall = { value: new THREE.Vector3() };
    this.mats = {};
    this.emitters = [];
    this.labels = [];
    this.halos = [];
    this.cores = [];          // bulbs inside a fitting: each its own small glow
    this.diffusers = [];
    this.haloTex = haloTexture();
    this.build();
    this.buildHalos();
    this.setView('sofa');
    this.resize();
  }

  // --- materials and shapes ---
  mat(name, hall = false, twoSided = false) {
    const key = name + (hall ? ':hall' : '') + (twoSided ? ':2' : '');
    if (!this.mats[key]) {
      const a = this.info.model.surfaces[name] || [0.5, 0.5, 0.5];
      this.mats[key] = new THREE.ShaderMaterial({
        vertexShader: VERT, fragmentShader: FRAG, side: twoSided ? THREE.DoubleSide : THREE.FrontSide,
        uniforms: { ...this.shared, uAlbedo: { value: new THREE.Vector3(...a) },
                    uAmbient: hall ? this.ambientHall : this.ambientRoom },
      });
    }
    return this.mats[key];
  }

  // A wall's own material: the surface `name`, plus the vine's light where its map covers this wall (seg: the wall's
  // start, direction along and where it starts on the strip).
  wallMat(name, hall, seg) {
    const a = this.info.model.surfaces[name] || [0.5, 0.5, 0.5];
    return new THREE.ShaderMaterial({
      vertexShader: vineVert(VERT), fragmentShader: vineFrag(FRAG),
      uniforms: { ...this.shared, ...this.vineU, uAlbedo: { value: new THREE.Vector3(...a) },
                  uAmbient: hall ? this.ambientHall : this.ambientRoom, ...this.wallU(seg) },
    });
  }
  wallU(seg) {
    return { uWall: { value: new THREE.Vector4(seg.a[0], seg.a[1], seg.dir[0], seg.dir[1]) }, uWallS0: { value: seg.s0 } };
  }

  // The vine's light map (vine.js): tex a float texture w x h cells, cell (0, 0) at s0, h0, each cs along and ch up;
  // P the strip's length round the room. null: none.
  setVineMap(m) {
    const u = this.vineU;
    if (!m) { u.uVSize.value.set(0, 0, 1); return; }
    u.uVMap.value = m.tex;
    u.uVInfo.value.set(m.s0, m.h0, m.cs, m.ch);
    u.uVSize.value.set(m.w, m.h, m.P);
  }

  add(geo, mat, x = 0, y = 0, z = 0) {
    const m = new THREE.Mesh(geo, mat);
    m.position.set(x, y, z);
    this.scene.add(m);
    return m;
  }

  box(w, h, d, x, y, z, name, hall = false) {      // x, z: centre; y: bottom
    const n = (v) => Math.max(1, Math.ceil(v / STEP));
    return this.add(new THREE.BoxGeometry(w, h, d, n(w), n(h), n(d)), this.mat(name, hall), x, y + h / 2, z);
  }

  // A potted plant standing in the box b (x, y: its middle on the plan; w, d: how far its leaves spread; h: its top): a
  // dark pot, a trunk, and stems ending in clusters of five long leaves (a money tree, as in the photos), each leaf a
  // thin two-sided blade lit like any surface. Laid out the same every time (seeded by where it stands), so the room
  // doesn't change between loads. Light passes between the leaves, so it reads as a plant, not a solid block.
  plant(b) {
    const group = new THREE.Group();
    group.position.set(b.x, b.from || 0, b.y);
    this.scene.add(group);
    let seed = Math.round(Math.abs(b.x * 7919 + b.y * 104729)) + 1;
    const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
    const R = Math.min(b.w, b.d) / 2, H = b.h, potH = Math.min(0.3, H * 0.22), trunkTop = H * 0.55;
    const part = (geo, name, y) => { const m = new THREE.Mesh(geo, this.mat(name)); m.position.y = y; group.add(m); };
    part(new THREE.CylinderGeometry(0.16, 0.12, potH, 24, 3), 'lamp_base', potH / 2);
    const trunkEnd = trunkTop + H * 0.27;                                      // the stems leave it all the way up
    part(new THREE.CylinderGeometry(0.018, 0.04, trunkEnd - potH, 10, 8), 'wood_dark', (potH + trunkEnd) / 2);
    // Each leaf: a long diamond from the stem's tip (base, two sides, point), facing up; each stem a thin strip.
    const pos = [], nor = [], idx = [];
    const blade = (p0, along, side, len, wide) => {
      const up = new THREE.Vector3().crossVectors(side, along).normalize();
      if (up.y < 0) up.negate();
      const k = pos.length / 3;
      const pts = [p0, p0.clone().addScaledVector(along, len * 0.4).addScaledVector(side, wide / 2),
                   p0.clone().addScaledVector(along, len), p0.clone().addScaledVector(along, len * 0.4).addScaledVector(side, -wide / 2)];
      for (const p of pts) { pos.push(p.x, p.y, p.z); nor.push(up.x, up.y, up.z); }
      idx.push(k, k + 1, k + 2, k, k + 2, k + 3);
    };
    const stems = 26;
    for (let i = 0; i < stems; i++) {
      const az = (i * 2.399 + rnd() * 0.6), el = (20 + rnd() * 50) * Math.PI / 180;     // round the trunk, up it
      const base = new THREE.Vector3(0, trunkTop - 0.05 + (i / stems) * H * 0.3, 0);
      const out = new THREE.Vector3(Math.cos(el) * Math.cos(az), Math.sin(el), Math.cos(el) * Math.sin(az));
      const reach = 0.14 + rnd() * 0.2;
      const tip = base.clone().addScaledVector(out, reach);
      const flat = new THREE.Vector3(Math.cos(az), 0, Math.sin(az)), across = new THREE.Vector3(-Math.sin(az), 0, Math.cos(az));
      blade(base, out, across, reach, 0.008);                                  // the stem
      for (let j = 0; j < 5; j++) {                                            // five leaves spread like a hand
        const spread = (j - 2) * 0.42 + (rnd() - 0.5) * 0.15, droop = -0.15 - rnd() * 0.35;
        const along = flat.clone().multiplyScalar(Math.cos(spread)).addScaledVector(across, Math.sin(spread));
        along.y = droop;
        along.normalize();
        const side = new THREE.Vector3(-along.z, 0, along.x).normalize();
        blade(tip, along, side, 0.15 + rnd() * 0.08, 0.055 + rnd() * 0.02);
      }
    }
    // Kept inside its box: the spread no wider than w and d, the top no higher than h.
    let far = 0, top = 0;
    for (let i = 0; i < pos.length; i += 3) { far = Math.max(far, Math.hypot(pos[i], pos[i + 2])); top = Math.max(top, pos[i + 1]); }
    const kx = far > R ? R / far : 1, ky = top > H ? H / top : 1;
    for (let i = 0; i < pos.length; i += 3) { pos[i] *= kx; pos[i + 1] *= ky; pos[i + 2] *= kx; }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    g.setIndex(idx);
    group.add(new THREE.Mesh(g, this.mat(b.surface || 'plant', false, true)));
    return group;
  }

  // A four-cornered piece of floor (up) or ceiling at height y: corners [x, plan y] in order round it, a fine grid
  // between them (straight edges, so the tiger wall's slant is a clean edge).
  quad(c, y, up, name, hall = false) {
    const d = (p, q) => Math.hypot(q[0] - p[0], q[1] - p[1]);
    let [p0, p1, p2, p3] = c;
    // which way round: the grid's u runs p0 to p1, v p0 to p3; the face looks up when (p1 - p0) x (p3 - p0) does
    if ((((p1[1] - p0[1]) * (p3[0] - p0[0]) - (p1[0] - p0[0]) * (p3[1] - p0[1])) > 0) !== up) [p1, p3] = [p3, p1];
    const nu = Math.max(1, Math.ceil(Math.max(d(p0, p1), d(p3, p2)) / STEP));
    const nv = Math.max(1, Math.ceil(Math.max(d(p0, p3), d(p1, p2)) / STEP));
    const g = new THREE.PlaneGeometry(1, 1, nu, nv), P = g.attributes.position, N = g.attributes.normal;
    for (let i = 0; i < P.count; i++) {
      const u = P.getX(i) + 0.5, v = P.getY(i) + 0.5;
      const x = (1 - u) * (1 - v) * p0[0] + u * (1 - v) * p1[0] + u * v * p2[0] + (1 - u) * v * p3[0];
      const z = (1 - u) * (1 - v) * p0[1] + u * (1 - v) * p1[1] + u * v * p2[1] + (1 - u) * v * p3[1];
      P.setXYZ(i, x, y, z);
      N.setXYZ(i, 0, up ? 1 : -1, 0);
    }
    return this.add(g, this.mat(name, hall));
  }

  // A flat wall (u along it, v up) with at most one rectangular hole, turned into place facing into the room.
  wall(len, height, holes, place, name, hall = false, step = STEP, seg = null) {
    const parts = [];
    if (!holes.length) parts.push([0, len, 0, height]);
    else {
      const [a, b, c, d] = holes[0];
      parts.push([0, a, 0, height], [b, len, 0, height], [a, b, 0, c], [a, b, d, height]);
    }
    for (const [u0, u1, v0, v1] of parts) {
      if (u1 - u0 < 1e-3 || v1 - v0 < 1e-3) continue;
      const g = grid(u0, u1, v0, v1, step);
      g.applyMatrix4(place);
      this.add(g, seg ? this.wallMat(name, hall, seg) : this.mat(name, hall));
    }
  }

  // A light's own surface: bright, with a faint halo round it.
  glow(geo, x, y, z, halo = true) {
    const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x000000 }));
    m.position.set(x, y, z);
    this.scene.add(m);
    if (halo) { m.halo = this.halos.length; this.halos.push([x, y, z]); }
    return m;
  }

  // A bulb inside a fitting: a small bright core, seen through the diffuser, with its own small halo.
  bulbCore(x, y, z) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.026, 14, 10), new THREE.MeshBasicMaterial({ color: 0x000000 }));
    m.position.set(x, y, z);
    m.renderOrder = 1;
    this.scene.add(m);
    m.core = this.cores.length;
    this.cores.push([x, y, z]);
    return m;
  }

  // A fitting's diffuser (the dome's glass, the lantern's paper) lit by each of its bulbs on its own: every point of it
  // glows with each bulb's light, strongest nearest that bulb (a soft spot `sigma` metres wide) over an even share of
  // the whole fitting (`base`). flat: the distance ignores across the lantern (its paper is lit through, all round).
  diffuser(geo, x, y, z, bulbs, o) {
    const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0xffffff, vertexColors: true, transparent: true,
                                                                   opacity: 0.86, depthWrite: false }));
    mesh.position.set(x, y, z);
    mesh.renderOrder = 2;
    this.scene.add(mesh);
    const P = geo.attributes.position, n = P.count;
    geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    const w = bulbs.map(b => {
      const out = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        const dx = o.flat ? 0 : P.getX(i) + x - b.x, dy = o.flat ? P.getY(i) + y - b.y : 0, dz = P.getZ(i) + z - b.z;
        out[i] = o.base + o.peak * Math.exp(-(dx * dx + dy * dy + dz * dz) / (2 * o.sigma * o.sigma));
      }
      return out;
    });
    return { mesh, bulbs: bulbs.map(b => b.id), w, gain: o.gain };
  }

  buildHalos() {
    const points = (positions, size) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(positions.flat()), 3));
      const colour = new THREE.BufferAttribute(new Float32Array(positions.length * 3), 3);
      g.setAttribute('color', colour);
      this.scene.add(new THREE.Points(g, new THREE.PointsMaterial({
        size, map: this.haloTex, vertexColors: true, transparent: true, depthWrite: false,
        blending: THREE.AdditiveBlending, sizeAttenuation: true, toneMapped: false })));
      return colour;
    };
    this.haloColour = points(this.halos, 0.6);
    if (this.cores.length) this.coreHalo = points(this.cores, 0.16);
    if (this.barX) this.barHalo = points(this.barX.map(x => [x, 0.03, this.barZ + 0.012]), 0.1);
  }

  setGlow(m, r, g, b) {
    m.material.color.setRGB(r, g, b);
    if (m.core !== undefined) {
      const k = 0.02;
      this.coreHalo.setXYZ(m.core, Math.min(0.5, r * k), Math.min(0.5, g * k), Math.min(0.5, b * k));
    }
    if (m.halo !== undefined) {
      const k = 0.04;
      this.haloColour.setXYZ(m.halo, Math.min(0.6, r * k), Math.min(0.6, g * k), Math.min(0.6, b * k));
    }
  }

  emitter(o) {
    // o: {id, kind, pos:[x,y,z], mode, dir, p, iso, cut, hall, index}
    const e = { mode: 0, dir: [0, -1, 0], p: 1, iso: 1, cut: [0, 0, 0], ...o };
    e.sr = beamSolidAngle(e.mode, e.iso, e.p);
    e.slot = this.emitters.length;
    this.emitters.push(e);
    const b = e.slot * 4;
    const d = new THREE.Vector3(...e.dir).normalize();
    this.data.set([e.pos[0], e.pos[1], e.pos[2], e.mode], b);
    this.data.set([d.x, d.y, d.z, e.p], MAX * 4 + b);
    this.data.set([0, 0, 0, 0], MAX * 8 + b);
    this.data.set([e.cut[0], e.cut[1], e.cut[2], e.iso], MAX * 12 + b);
    return e;
  }

  label(ids, x, y, z, title) {
    const el = document.createElement('div');
    el.className = 'lbl';
    this.labelLayer.appendChild(el);
    this.labels.push({ ids, pos: new THREE.Vector3(x, y, z), el, title });
  }

  // --- the room ---
  build() {
    const { H } = this;
    const model = this.info.model, plan = this.info.plan;
    const M = (fn) => fn(new THREE.Matrix4());
    const rotY = (a) => new THREE.Matrix4().makeRotationY(a);
    const out = model.outline, hallWalls = new Set(out.hall_walls);

    // Floor and ceiling: four-cornered pieces of the outline, each a fine grid (the hallway's lit as the hallway).
    for (const q of out.floor) { this.quad(q, 0, true, 'floor'); this.quad(q, H, false, 'ceiling'); }
    for (const q of out.hall_floor) { this.quad(q, 0, true, 'floor', true); this.quad(q, H, false, 'ceiling', true); }
    // The walls as Peter's tape has them (room_model.json outline): one ring, the TV wall first, each wall from its
    // corner to the next, facing in. The hallway's three walls are lit through its mouth only.
    const outWalls = out.walls;
    this.areas = { room: 0, hall: 0 };
    let s0 = 0;                          // where each wall starts on the strip round the room (vinekit.js wallRun)
    outWalls.forEach(([id, a], i) => {
      const b = outWalls[(i + 1) % outWalls.length][1];
      const dx = b[0] - a[0], dz = b[1] - a[1], len = Math.hypot(dx, dz), hall = hallWalls.has(id);
      const place = M(m => m.makeTranslation(a[0], 0, a[1]).multiply(rotY(Math.atan2(-dz, dx))));
      this.wall(len, H, [], place, hall ? 'hallway' : 'wall', hall, id === 'tv' ? STEP_FRONT : STEP,
                { a, dir: [dx / len, dz / len], s0 });
      s0 += len;
      this.areas[hall ? 'hall' : 'room'] += len * H;
    });
    for (const q of out.floor) this.areas.room += 2 * quadArea(q);
    for (const q of out.hall_floor) this.areas.hall += 2 * quadArea(q);
    // The bulkhead over the hallway's mouth.
    const mouth = out.hallway;
    this.box(mouth.to - mouth.from, H - mouth.top, 0.1, (mouth.from + mouth.to) / 2, mouth.top, mouth.y, 'wall');

    // Furniture from the plan.
    const furn = model.furniture;
    for (const it of plan.items || []) {
      if (it.kind === 'tv') {
        const [lo, hi] = furn.tv_height;
        this.box(it.w, hi - lo, 0.05, it.x, lo, Math.max(it.y, 0.03) + 0.025, 'tv');
      } else if (it.kind === 'sofa') {
        const s = furn.sofa, back = it.y + it.h / 2 - s.back_depth / 2;
        this.box(it.w, s.seat, it.h, it.x, 0, it.y, 'sofa');
        this.box(it.w, s.back, s.back_depth, it.x, 0, back, 'sofa');
        for (const side of [-1, 1]) this.box(0.16, s.arm, it.h, it.x + side * (it.w / 2 - 0.08), 0, it.y, 'sofa');
      } else if (it.kind === 'island') {
        const h = furn.island_height;
        this.box(it.w, h - 0.04, it.h, it.x, 0, it.y, 'island');
        this.box(it.w + 0.04, 0.04, it.h + 0.04, it.x, h - 0.04, it.y, 'island_top');
      } else if (['table', 'chair', 'shelf', 'bed'].includes(it.kind)) {
        this.box(it.w, 0.7, it.h, it.x, 0, it.y, 'island');
      }
    }

    // The furniture and art from Peter's photos (room_model.json extras).
    // turn: a piece against a wall that isn't square to the room (the kitchen's far wall) turned with it, about its
    // middle (degrees, its w side from along x towards along y). shape plant: a plant, not a box.
    this.extraMeshes = ((model.extras || {}).list || []).map(b => {
      const mesh = b.shape === 'plant' ? this.plant(b) : this.box(b.w, b.h, b.d, b.x, b.from || 0, b.y, b.surface);
      if (b.turn) mesh.rotation.y = -b.turn * Math.PI / 180;
      return { b, mesh };
    });

    // The lights.
    const pos = (id) => plan.lights[id];
    const spec = (id) => model.lights[id] || {};
    const byId = Object.fromEntries(this.info.lights.map(l => [l.id, l]));
    const name = (id) => (byId[id] && byId[id].name) || id;
    this.names = Object.fromEntries(this.info.lights.map(l => [l.id, l.name]));
    const has = (id) => !!byId[id];
    this.bulbs = {};

    // Sconces: against the wall, open top and bottom: a wash up and down the wall.
    for (const id of ['sconceL', 'sconceR']) {
      if (!pos(id) || !has(id)) continue;
      const p = pos(id), h = p.z, x = Math.max(0.1, p.x), z = 0.1;           // (h: its height, from the plan)
      this.box(0.14, 0.24, 0.09, x, h - 0.12, 0.045, 'fixture');
      const gTop = new THREE.PlaneGeometry(0.11, 0.06); gTop.rotateX(-Math.PI / 2);
      const gBot = new THREE.PlaneGeometry(0.11, 0.06); gBot.rotateX(Math.PI / 2);
      const glows = [this.glow(gTop, x, h + 0.121, 0.05), this.glow(gBot, x, h - 0.121, 0.05, false)];
      const e = this.emitter({ id, kind: 'bulb', pos: [x, h, z], mode: 2, dir: [0, 1, 0], p: 3, iso: 0.1, cut: [0, 0, 1] });
      this.bulbs[id] = { e, glows, area: 0.5 };
      this.label([id], x, h + 0.35, z, name(id));
    }

    // The sofa light: a round flush dome at the ceiling with three bulbs behind its diffuser, each where Peter's plan
    // puts it (a few centimetres from the middle). Each bulb is its own emitter, mostly down, and lights its own patch
    // of the diffuser, so one changing while its neighbours hold shows on the dome as it does in the room.
    const ring = (this.info.fixtures.find(f => f.id === 'sofa') || {}).bulbs || ['ceiling1', 'ceiling2', 'ceiling3'];
    const ringIds = ring.filter(id => pos(id) && has(id));
    if (ringIds.length) {
      const cx = ringIds.reduce((s, id) => s + pos(id).x, 0) / ringIds.length;
      const cz = ringIds.reduce((s, id) => s + pos(id).y, 0) / ringIds.length;
      const h = pos(ringIds[0]).z;                                    // the bulbs' height, from the plan
      const dome = new THREE.SphereGeometry(0.23, 48, 14, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2);   // a flush dome
      dome.scale(1, Math.min(0.12, Math.max(0.03, H - h)) / 0.23, 1);   // flush: 3 to 12 cm deep, whatever the plan says
      const parts = ringIds.map((id) => {
        const bx = pos(id).x, bz = pos(id).y, by = H - 0.035;
        const e = this.emitter({ id, kind: 'bulb', pos: [bx, h, bz], mode: 1, dir: [0, -1, 0], p: 1, iso: 0.3 });
        this.bulbs[id] = { e, glows: [this.bulbCore(bx, by, bz)], area: 0.12 };
        return { id, x: bx, y: by, z: bz };
      });
      this.diffusers.push(this.diffuser(dome, cx, H, cz, parts, { sigma: 0.042, base: 0.14, peak: 1.8, gain: 0.55 }));
      this.label(ringIds, cx, h - 0.25, cz, 'Sofa light');
    }

    // The island light: one paper lattice lantern over the peninsula (photo), its two bulbs inside it where the plan
    // has them (12 cm apart, along the peninsula). The paper glows all round, brightest nearest each bulb, and the
    // open bottom throws more down.
    const line = (this.info.fixtures.find(f => f.id === 'islandlight') || {}).bulbs || ['island', 'island2'];
    const lineIds = line.filter(id => pos(id) && has(id));
    if (lineIds.length) {
      const cx = lineIds.reduce((s, id) => s + pos(id).x, 0) / lineIds.length;
      const cz = lineIds.reduce((s, id) => s + pos(id).y, 0) / lineIds.length;
      // h: the lantern's bottom. It is a ceiling fitting with its glass off and the lantern fitted on (Peter, 27 Nov):
      // the lantern's top is at the ceiling, no cord, its body hanging below; the bulbs sit at the plan's measured
      // height, up at its top.
      const tall = 0.34, h = H - tall;
      const paper = new THREE.BoxGeometry(0.26, tall, 0.26, 4, 8, 14);
      const parts = lineIds.map((id) => {
        const bx = pos(id).x, by = Math.min(h + tall - 0.03, Math.max(h + 0.03, pos(id).z)), bz = pos(id).y;   // inside it
        const e = this.emitter({ id, kind: 'bulb', pos: [bx, by, bz], mode: 1, dir: [0, -1, 0], p: 1.5, iso: 0.45 });
        this.bulbs[id] = { e, glows: [this.bulbCore(bx, by, bz)], area: 0.12 };
        return { id, x: bx, y: by, z: bz };
      });
      this.diffusers.push(this.diffuser(paper, cx, h + tall / 2, cz, parts, { sigma: 0.065, base: 0.25, peak: 1.2, gain: 0.3, flat: true }));
      this.label(lineIds, cx, h + tall + 0.12, cz, 'Island light');
    }

    // The hallway's bulbs, off the plan: each in a glass sconce on the hallway's wall (hall-entry photo), shining up
    // and down it and out into the hallway.
    const hallIds = this.info.lights.filter(l => l.room === 'Hallway').map(l => l.id);
    for (const id of hallIds) {
      const s = spec(id);
      if (s.x === undefined) continue;
      const [nx, nz] = s.facing || [0, 1], h = s.height || 1.7;
      this.add(new THREE.CylinderGeometry(0.055, 0.055, 0.2, 20), this.mat('fixture', true), s.x, h, s.y);
      const gTop = new THREE.CircleGeometry(0.05, 20); gTop.rotateX(-Math.PI / 2);
      const gBot = new THREE.CircleGeometry(0.05, 20); gBot.rotateX(Math.PI / 2);
      const glows = [this.glow(gTop, s.x, h + 0.101, s.y), this.glow(gBot, s.x, h - 0.101, s.y, false)];
      const e = this.emitter({ id, kind: 'bulb', pos: [s.x, h, s.y], mode: 2, dir: [0, 1, 0], p: 2, iso: 0.25,
                               cut: [nx, 0, nz], hall: true });
      this.bulbs[id] = { e, glows, area: 0.4 };
    }
    if (hallIds.length) this.label(hallIds, (mouth.from + mouth.to) / 2, mouth.top + 0.02, mouth.y - 0.3, 'Hallway');

    // The light bar: LEDs on the floor under the TV, washing the wall up.
    const bar = this.info.lights.find(l => l.driver === 'wled' && l.pixels && !l.runs_along);   // (not the vine)
    if (bar && pos(bar.id)) {
      const s = spec(bar.id), p = pos(bar.id), pts = this.info.space[bar.id], n = pts.length, L = p.length;
      const z = Math.max(p.y, 0.06), y = p.z;                       // (each pixel's place: the desk's space.points)
      this.box(L + 0.02, 0.02, 0.03, p.x, 0, z, 'fixture');
      const led = new THREE.BoxGeometry(L / n * 0.8, 0.006, 0.012);
      this.barLeds = new THREE.InstancedMesh(led, new THREE.MeshBasicMaterial({ color: 0xffffff }), n);
      const m = new THREE.Matrix4();
      this.barX = [];
      this.barZ = z;
      for (let i = 0; i < n; i++) {
        const x = pts[i][0];
        this.barX.push(x);
        m.makeTranslation(x, 0.023, z);
        this.barLeds.setMatrixAt(i, m);
        this.barLeds.setColorAt(i, new THREE.Color(0, 0, 0));
      }
      this.scene.add(this.barLeds);
      this.barEmit = [];
      for (let g = 0; g < n; g += BAR_GROUP) {
        const xs = this.barX.slice(g, g + BAR_GROUP);
        const x = xs.reduce((a, b) => a + b, 0) / xs.length;
        this.barEmit.push(this.emitter({ id: bar.id, kind: 'bar', pos: [x, y, z], mode: 1, dir: s.aim || [0, 1, -0.35],
                                         p: 2.5, iso: 0.03, cut: [0, 1, 0], index: g }));
      }
      this.bar = { id: bar.id, n };
      this.label([bar.id], p.x, 0.35, z + 0.1, name(bar.id));
    }

    // The Lamp OS lamps: each shows its spot along the wisp's palette.
    const lamps = this.info.lights.find(l => l.driver === 'wisp');
    this.lamps = [];
    if (lamps) {
      for (const [i, lp] of model.lamps.list.entries()) {
        if (lp.x === undefined) continue;                  // on neither the plan nor the model: not drawn
        // A table lamp with a fabric shade (photo), on its furniture: height is the bulb's, the shade round it.
        const shadeY = lp.height;
        // The base stands on the furniture under it (the highest extras box top below the shade, else the floor) and
        // reaches up to the shade, so an estimated bulb height never leaves the lamp floating.
        const under = ((model.extras || {}).list || []).filter(b => b && b.w && b.d
          && Math.abs(lp.x - b.x) <= b.w / 2 && Math.abs(lp.y - b.y) <= b.d / 2 && (b.from || 0) + b.h < shadeY - 0.14);
        const foot = Math.max(0, ...under.map(b => (b.from || 0) + b.h)), stem = Math.max(0.05, shadeY - 0.14 - foot);
        const hall = lp.y < model.outline.hallway.y;       // beyond the mouth (Striated): lit, and lighting, as the hallway
        this.add(new THREE.CylinderGeometry(0.06, 0.08, stem, 20), this.mat('lamp_base', hall), lp.x, foot + stem / 2, lp.y);
        const glows = [this.glow(new THREE.CylinderGeometry(0.12, 0.19, 0.28, 28, 1, true), lp.x, shadeY, lp.y)];
        glows[0].material.side = THREE.DoubleSide;
        const e = this.emitter({ id: lamps.id, kind: 'lamp', pos: [lp.x, shadeY, lp.y], mode: 2, dir: [0, 1, 0], p: 2, iso: 0.35,
                                 hall });
        this.lamps.push({ ...lp, i, e, glows });
      }
      // Each lamp its own label: its name from the plan, and its colour and level where it sits on the palette.
      for (const lp of this.lamps) this.label([`${lamps.id}#${lp.i}`], lp.x, lp.height + 0.22, lp.y, lp.name);
    }
    this.shared.uCount.value = this.emitters.length;
    this.tex.needsUpdate = true;
    this.maxEmitters = MAX;
    this.baseEmitters = this.emitters.length;       // the rest of the shader's emitters are the vine's (vine.js)
  }

  // Emitters added after the room's own (the vine's LEDs in groups): replaces the last set. Returns their slots.
  setExtraEmitters(list) {
    this.emitters.length = this.baseEmitters;
    const slots = list.slice(0, MAX - this.baseEmitters).map(o => this.emitter(o).slot);
    this.shared.uCount.value = this.emitters.length;
    this.tex.needsUpdate = true;
    return slots;
  }

  // A wall photo lit by the room's light like the wall itself (vine.js): the photo is the wall's colour. seg: the wall
  // it lies on (start, direction, where it starts on the strip), so the vine's light lands on it too; none for
  // anything not flat on a wall (the vine's own stem).
  photoMaterial(map, gain = { value: new THREE.Vector3(1, 1, 1) }, seg = null) {
    const vert = VERT.replace('varying vec3 vE;', 'varying vec3 vE;\nvarying vec2 vUv;').replace('vE = E;', 'vE = E;\n  vUv = uv;');
    const frag = FRAG.replace('uniform vec3 uAlbedo;', 'uniform sampler2D uMap;\nuniform vec3 uGain;\nvarying vec2 vUv;')
      .replace('uAlbedo * vE', 'min(texture2D(uMap, vUv).rgb * uGain, vec3(0.92)) * vE');
    return new THREE.ShaderMaterial({
      vertexShader: seg ? vineVert(vert) : vert, fragmentShader: seg ? vineFrag(frag) : frag,
      uniforms: { ...this.shared, uMap: { value: map }, uGain: gain, uAmbient: this.ambientRoom,
                  ...(seg ? { ...this.vineU, ...this.wallU(seg) } : {}) },
    });
  }

  // --- each frame ---
  setColour(e, rgbLumens) {          // rgbLumens: light leaving it, lumens per channel
    const b = MAX * 8 + e.slot * 4;
    this.data[b] = rgbLumens[0] / e.sr; this.data[b + 1] = rgbLumens[1] / e.sr; this.data[b + 2] = rgbLumens[2] / e.sr;
  }

  // state: {bulbs: {id: {d:[r,g,b] 0-1, w: kelvin}}, bar: Float32Array(n*3) 0-1, lamps: [[r,g,b] per lamp 0-1]}
  update(state, kinds) {
    const room = [0, 0, 0], hall = [0, 0, 0], told = {};
    const addTo = (acc, f, k = 1) => { acc[0] += f[0] * k; acc[1] += f[1] * k; acc[2] += f[2] * k; };
    const g = GLOW * this.eye;
    for (const [id, b] of Object.entries(this.bulbs)) {
      const s = state.bulbs[id];
      const kind = kinds.byId[id] || kinds.wled_bulb;
      let f = [0, 0, 0];
      if (s && s.wd) {                       // colour LEDs and white LEDs together
        f = [0, 1, 2].map(i => s.d[i] * kind.lumens_colour + s.wd[i] * kind.lumens_white);
      } else if (s) {                        // an older recording: white or colour, never both
        const lm = s.w ? kind.lumens_white : kind.lumens_colour;
        f = [s.d[0] * lm, s.d[1] * lm, s.d[2] * lm];
      }
      this.setColour(b.e, f);
      if (b.e.hall) { addTo(hall, f); addTo(room, f, 0.12); } else { addTo(room, f); addTo(hall, f, 0.08); }
      for (const m of b.glows) this.setGlow(m, f[0] * g / b.area, f[1] * g / b.area, f[2] * g / b.area);
      told[id] = f;
    }
    for (const d of this.diffusers) {
      const col = d.mesh.geometry.attributes.color, a = col.array, n = col.count;
      a.fill(0);
      d.bulbs.forEach((id, k) => {
        const f = told[id], w = d.w[k], s = g * d.gain;
        if (!f || f[0] + f[1] + f[2] <= 0) return;
        for (let i = 0; i < n; i++) { const q = w[i] * s; a[i * 3] += f[0] * q; a[i * 3 + 1] += f[1] * q; a[i * 3 + 2] += f[2] * q; }
      });
      col.needsUpdate = true;
    }
    if (this.bar) {
      const px = state.bar, lm = kinds.wled.lumens_per_led, e = this.eye;
      const c = new THREE.Color();
      for (let i = 0; i < this.bar.n; i++) {
        const r = px ? px[i * 3] : 0, gg = px ? px[i * 3 + 1] : 0, bb = px ? px[i * 3 + 2] : 0;
        c.setRGB(r * 6 * e, gg * 6 * e, bb * 6 * e);
        this.barLeds.setColorAt(i, c);
        this.barHalo.setXYZ(i, Math.min(1, r * 0.3 * e), Math.min(1, gg * 0.3 * e), Math.min(1, bb * 0.3 * e));
      }
      this.barLeds.instanceColor.needsUpdate = true;
      this.barHalo.needsUpdate = true;
      for (const em of this.barEmit) {
        const f = [0, 0, 0];
        for (let k = em.index; px && k < Math.min(em.index + BAR_GROUP, this.bar.n); k++) {
          f[0] += px[k * 3] * lm; f[1] += px[k * 3 + 1] * lm; f[2] += px[k * 3 + 2] * lm;
        }
        this.setColour(em, f);
        addTo(room, f);
      }
    }
    if (this.vine) addTo(room, this.vine.update(state, kinds, this.eye));
    const lampLm = kinds.wisp.lumens;
    this.lamps.forEach((lp) => {
      const s = state.lamps && state.lamps[lp.i] ? state.lamps[lp.i] : [0, 0, 0];
      const f = [s[0] * lampLm, s[1] * lampLm, s[2] * lampLm];
      this.setColour(lp.e, f);
      if (lp.e.hall) { addTo(hall, f); addTo(room, f, 0.12); } else { addTo(room, f); addTo(hall, f, 0.08); }
      for (const m of lp.glows) this.setGlow(m, f[0] * g * 3, f[1] * g * 3, f[2] * g * 3);
    });
    // Light bounced round the room: the total light spread over the room's surfaces, times what they reflect (a
    // room whose surfaces reflect about 45% on average: E = flux * rho / (area * (1 - rho))).
    const k = 0.45 / (this.areas.room * 0.55), kh = 0.45 / (this.areas.hall * 0.55);
    this.ambientRoom.value.set(room[0] * k, room[1] * k, room[2] * k);
    this.ambientHall.value.set(hall[0] * kh, hall[1] * kh, hall[2] * kh);
    this.tex.needsUpdate = true;
    this.haloColour.needsUpdate = true;
    if (this.coreHalo) this.coreHalo.needsUpdate = true;
    this.shared.uExposure.value = EXPOSURE * this.eye;
  }

  render() {
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }

  // Labels: each light's level and colour in words, beside it.
  placeLabels(texts, show) {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    const v = new THREE.Vector3();
    for (const l of this.labels) {
      if (!show) { l.el.style.display = 'none'; continue; }
      v.copy(l.pos).project(this.camera);
      if (v.z > 1 || v.x < -1.2 || v.x > 1.2 || v.y < -1.2 || v.y > 1.2) { l.el.style.display = 'none'; continue; }
      l.el.style.display = '';
      l.el.style.transform = `translate(${((v.x + 1) / 2 * w).toFixed(0)}px, ${((1 - v.y) / 2 * h).toFixed(0)}px) translate(-50%, -100%)`;
      // A fitting with several bulbs: each bulb on its own line, by name.
      const lines = l.ids.filter(id => texts[id]).map(id => l.ids.length > 1 ? `${this.names[id] || id}: ${texts[id]}` : texts[id]);
      const html = `<b>${l.title}</b>` + lines.map(t => `<span>${t}</span>`).join('');
      if (l.el._html !== html) { l.el.innerHTML = html; l.el._html = html; }
    }
  }

  setView(name) {
    const v = this.info.model.views[name];
    if (!v) return;
    this.camera.position.set(...v.eye);
    this.controls.target.set(...v.look);
    this.camera.fov = v.fov;
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  copyView(other) {
    this.camera.position.copy(other.camera.position);
    this.controls.target.copy(other.controls.target);
    this.camera.fov = other.camera.fov;
    this.camera.updateProjectionMatrix();
  }

  resize() {
    const w = this.canvas.clientWidth || 640, h = this.canvas.clientHeight || 360;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }
}
