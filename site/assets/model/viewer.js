// Oscar the Bot: 3D model viewer. Uses three.js (MIT licence), served from this site.
import * as THREE from './three.module.min.js';
import { OrbitControls } from './OrbitControls.js';

const STATUS = {
  stock:       { label: 'Stock, unchanged',            color: '#B4BAB6' },
  remix:       { label: 'Remix file',                  color: '#3E6680' },
  remix_stock: { label: 'Remix, simplified',       color: '#93B4C8' },
  merged:      { label: 'Merged by us',                color: '#2F8F68' },
  mod:         { label: 'Stock part, changed by us',   color: '#7B5EA7' },
  todo:        { label: 'Change still to design',             color: '#D98A1F' },
  own:         { label: 'New part, our design',        color: '#B8284F' },
  bought:      { label: 'Bought part, simplified', color: '#6D7A86' },
  hardware:    { label: 'Screws and small hardware',    color: '#7C847F' },
};
const GROUP_ORDER = ['Body','Front panel','Electronics','Head','Neck','Arms','Wheels left','Wheels right','Track left','Track right','Hardware'];
const SHELL = new Set(['Body']);
const $ = (id) => document.getElementById(id);
const canvas = $('c'), stage = $('stage');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.localClippingEnabled = true;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(32, 1, 5, 6000);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true; controls.dampingFactor = 0.12; controls.zoomSpeed = 1.2;
scene.add(new THREE.HemisphereLight(0xffffff, 0x54585a, 1.15));
const key = new THREE.DirectionalLight(0xffffff, 1.6); key.position.set(300, 500, 600); scene.add(key);
const fill = new THREE.DirectionalLight(0xffffff, 0.7); fill.position.set(-500, 200, -400); scene.add(fill);
const root = new THREE.Group(); scene.add(root);
const clip = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
let dirty = true; const redraw = () => { dirty = true; };
controls.addEventListener('change', redraw);

function themeBg() {
  const c = getComputedStyle(document.documentElement).getPropertyValue('--view').trim() || '#E9E6DD';
  renderer.setClearColor(new THREE.Color(c)); redraw();
}
themeBg();
new MutationObserver(themeBg).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', themeBg);

function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); redraw();
}
new ResizeObserver(resize).observe(stage);

const S = { parts: [], sel: null, colour: 'real', shell: 'solid', layout: '', cutAxis: null, cutFlip: false, statusOn: {}, groupOn: {}, rowOn: {}, explode: 0 };
let box = new THREE.Box3(), centre = new THREE.Vector3(), radius = 300;

function b64(s) { const b = atob(s), a = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i); return a.buffer; }

async function load() {
  const res = await fetch(new URL('./oscar-model.json', import.meta.url));
  if (!res.ok) throw new Error('status ' + res.status);
  const M = await res.json();
  const buf = b64(M.bin); delete M.bin;
  const geoms = {};
  for (const [id, g] of Object.entries(M.geoms)) {
    const q = new Uint16Array(buf, g.vo, g.vn * 3), pos = new Float32Array(g.vn * 3);
    for (let i = 0; i < g.vn; i++) for (let k = 0; k < 3; k++) pos[i * 3 + k] = g.mn[k] + q[i * 3 + k] / 65535 * g.ext[k];
    const idx = g.i32 ? new Uint32Array(buf, g.io, g.inn) : new Uint16Array(buf, g.io, g.inn);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setIndex(new THREE.BufferAttribute(idx, 1));
    geo.computeBoundingBox();
    geoms[id] = geo;
  }
  M.parts.forEach((p, i) => {
    const metal = p.tag === 'screw' || p.name === 'drive motor';
    const mat = new THREE.MeshStandardMaterial({ color: p.color || '#999999', flatShading: true, roughness: metal ? 0.45 : 0.82, metalness: metal ? 0.6 : 0.02,
      side: THREE.DoubleSide, clippingPlanes: [], transparent: p.opacity < 1, opacity: p.opacity });
    const mesh = new THREE.Mesh(geoms[p.geom], mat);
    if (p.matrix) { const m = new THREE.Matrix4().set(...p.matrix.flat()); mesh.applyMatrix4(m); }
    mesh.updateMatrixWorld(true);
    const bb = new THREE.Box3().setFromObject(mesh);
    const part = { ...p, i, mesh, mat, bb, c: bb.getCenter(new THREE.Vector3()), size: bb.getSize(new THREE.Vector3()), base: mesh.position.clone(), on: true, row: p.group + '|' + p.name };
    mesh.userData.part = part; root.add(mesh); S.parts.push(part);
  });
  for (const p of S.parts) if (!p.tag || p.tag.length > 1 || false) box.union(p.bb);
  box.getCenter(centre); radius = box.getSize(new THREE.Vector3()).length() / 2;
  root.position.copy(centre).multiplyScalar(-1);
  for (const k of Object.keys(STATUS)) S.statusOn[k] = true;
  for (const g of GROUP_ORDER) S.groupOn[g] = true;
  $('k-changed').textContent = S.parts.filter(p => p.printed && (p.status === 'remix' || p.status === 'merged' || p.status === 'remix_stock' || p.status === 'own' || p.status === 'mod')).length;
  $('k-todo').textContent = S.parts.filter(p => p.status === 'todo').length;
  $('k-printed').textContent = S.parts.filter(p => p.printed).length;
  buildChips(); buildTree(); apply(); view('iso'); $('start').remove();
}

function visible(p) {
  if (p.tag && p.tag.length === 1 && p.tag !== S.layout) return false;
  if (!S.statusOn[p.status] || !S.groupOn[p.group] || S.rowOn[p.row] === false || !p.on) return false;
  if (S.shell === 'off' && SHELL.has(p.group)) return false;
  return true;
}
function apply() {
  const planes = S.cutAxis ? [clip] : [];
  for (const p of S.parts) {
    p.mesh.visible = visible(p);
    const glass = S.shell === 'glass' && SHELL.has(p.group);
    p.mat.color.set(S.colour === 'real' ? (p.color || '#999') : STATUS[p.status].color);
    const op = glass ? 0.22 : p.opacity;
    p.mat.transparent = op < 1; p.mat.opacity = op; p.mat.depthWrite = op >= 0.5;
    p.mat.emissive.set(S.sel === p ? '#F5547C' : '#000000'); p.mat.emissiveIntensity = S.sel === p ? 0.55 : 0;
    p.mat.clippingPlanes = planes; p.mat.needsUpdate = true;
    p.mesh.renderOrder = glass ? 2 : 0;
  }
  syncTree(); redraw();
}
function explode() {
  const k = S.explode, v = new THREE.Vector3();
  for (const p of S.parts) {
    v.copy(p.c).sub(centre);
    const lift = (p.group === 'Head' ? 1.2 : p.group === 'Neck' ? 0.7 : 0) * 90 * k;
    p.mesh.position.copy(p.base).addScaledVector(v, k * 1.1); p.mesh.position.y += lift;
  }
  redraw();
}
function setCut() {
  if (!S.cutAxis) return;
  const ax = { x: 0, y: 1, z: 2 }[S.cutAxis], t = +$('cut-pos').value / 1000;
  const lo = box.min.getComponent(ax) - centre.getComponent(ax) - 2, hi = box.max.getComponent(ax) - centre.getComponent(ax) + 2;
  const at = lo + (hi - lo) * t, n = new THREE.Vector3(); n.setComponent(ax, S.cutFlip ? 1 : -1);
  clip.normal.copy(n); clip.constant = S.cutFlip ? -at : at; redraw();
}
function view(name) {
  const d = { iso: [0.62, 0.42, 1], front: [0, 0.06, 1], back: [0, 0.06, -1], left: [-1, 0.06, 0], right: [1, 0.06, 0], top: [0, 1, 0.001], fit: null }[name];
  const dist = radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.02;
  const dir = d ? new THREE.Vector3(...d).normalize() : camera.position.clone().sub(controls.target).normalize();
  controls.target.set(0, 0, 0); camera.position.copy(dir.multiplyScalar(dist)); camera.near = dist / 200; camera.far = dist * 6; camera.updateProjectionMatrix(); controls.update(); redraw();
}
function zoomTo(p) {
  const c = p.bb.getCenter(new THREE.Vector3()).sub(centre).add(p.mesh.position).sub(p.base);
  const r = Math.max(p.size.length() / 2, 12), dist = r / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.6;
  const dir = camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(c); camera.position.copy(c).addScaledVector(dir, dist); controls.update(); redraw();
}

// ---------- status chips ----------
function buildChips() {
  const el = $('chips');
  for (const [k, s] of Object.entries(STATUS)) {
    const n = S.parts.filter(p => p.status === k && !(p.tag && p.tag.length === 1 && true)).length;
    if (!n) continue;
    const b = document.createElement('button'); b.className = 'chip'; b.id = 'chip-' + k; b.setAttribute('aria-pressed', 'true');
    const dt = document.createElement('span'); dt.className = 'dot'; dt.style.background = s.color; const ct = document.createElement('i'); ct.textContent = n; b.append(dt, ' ' + s.label + ' ', ct);
    b.onclick = () => { S.statusOn[k] = !S.statusOn[k]; b.setAttribute('aria-pressed', S.statusOn[k]); apply(); };
    el.append(b);
  }
}
function setStatuses(keys) {
  for (const k of Object.keys(STATUS)) { S.statusOn[k] = keys.includes(k); const b = $('chip-' + k); if (b) b.setAttribute('aria-pressed', S.statusOn[k]); }
  apply();
}
$('show-all').onclick = () => { for (const p of S.parts) p.on = true; S.rowOn = {}; for (const g of GROUP_ORDER) S.groupOn[g] = true; setShell('solid'); setStatuses(Object.keys(STATUS)); };
$('only-changed').onclick = () => setStatuses(['remix', 'remix_stock', 'merged', 'mod', 'todo', 'own']);
$('bow-show').onclick = () => { setStatuses(Object.keys(STATUS)); for (const p of S.parts) p.on = p.group === 'Head' || (p.group === 'Hardware' && p.name === 'eye glass'); S.rowOn = {}; for (const g of GROUP_ORDER) { S.groupOn[g] = true; groupBoxes.get(g) && (groupBoxes.get(g).checked = true); } apply(); view('front'); };
$('fp-show').onclick = () => { setStatuses(Object.keys(STATUS)); for (const p of S.parts) p.on = p.group === 'Front panel' || p.name === 'body-front'; S.rowOn = {}; for (const g of GROUP_ORDER) { S.groupOn[g] = true; groupBoxes.get(g) && (groupBoxes.get(g).checked = true); } apply(); view('front'); };

// ---------- tree ----------
const rows = new Map(), groupBoxes = new Map();
function buildTree() {
  const tree = $('tree');
  for (const g of GROUP_ORDER) {
    const ps = S.parts.filter(p => p.group === g); if (!ps.length) continue;
    const det = document.createElement('details'); det.className = 'grp';
    const sum = document.createElement('summary');
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = true; cb.id = 'g-' + g.replace(/\W+/g, '-'); cb.setAttribute('aria-label', 'Show ' + g);
    cb.onclick = (e) => { e.stopPropagation(); S.groupOn[g] = cb.checked; apply(); };
    const nm = document.createElement('span'); nm.textContent = g;
    const cnt = document.createElement('span'); cnt.className = 'cnt';
    const printed = ps.filter(p => p.printed).length; cnt.textContent = printed ? printed + ' printed' : '';
    sum.append(cb, nm, cnt); det.append(sum); groupBoxes.set(g, cb);
    const byRow = new Map(); for (const p of ps) { if (!byRow.has(p.row)) byRow.set(p.row, []); byRow.get(p.row).push(p); }
    for (const [rk, list] of byRow) {
      const r = document.createElement('div'); r.className = 'trow'; r.tabIndex = 0; r.setAttribute('role', 'button');
      const rc = document.createElement('input'); rc.type = 'checkbox'; rc.checked = true; rc.id = 'r-' + rows.size; rc.setAttribute('aria-label', 'Show ' + list[0].name);
      rc.onclick = (e) => { e.stopPropagation(); S.rowOn[rk] = rc.checked; if (rc.checked) list.forEach(p => p.on = true); apply(); };
      const dot = document.createElement('span'); dot.className = 'dot'; dot.style.background = STATUS[list[0].status].color;
      const n2 = document.createElement('span'); n2.className = 'nm'; n2.textContent = list[0].name + (list[0].tag && list[0].tag.length === 1 ? '' : '');
      const c2 = document.createElement('span'); c2.className = 'cnt'; c2.textContent = list.length > 1 ? '×' + list.length : '';
      r.append(rc, dot, n2, c2);
      const pick = () => { const cur = list.indexOf(S.sel); select(list[(cur + 1) % list.length], false); };
      r.onclick = pick; r.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } };
      det.append(r); rows.set(rk, { r, rc, list });
    }
    tree.append(det);
  }
}
function syncTree() {
  for (const [rk, o] of rows) {
    const lay = o.list.filter(p => !(p.tag && p.tag.length === 1 && p.tag !== S.layout));
    o.r.style.display = lay.length ? '' : 'none';
    o.r.classList.toggle('sel', !!S.sel && o.list.includes(S.sel));
    o.r.classList.toggle('off', lay.length > 0 && !lay.some(p => p.mesh.visible));
    o.rc.checked = S.rowOn[rk] !== false;
  }
}

// ---------- selection ----------
function select(p, fromView) {
  S.sel = p;
  if (!p) { $('card').style.display = 'none'; apply(); return; }
  $('card').style.display = 'block';
  $('card-name').textContent = p.name;
  $('card-dot').style.background = STATUS[p.status].color; $('card-status').textContent = STATUS[p.status].label;
  $('card-kind').textContent = p.printed ? 'Printed part' : (p.status === 'bought' ? 'Bought part' : 'Hardware');
  const s = [p.size.x, p.size.y, p.size.z].map(v => v.toFixed(1)); $('card-dim').textContent = `${s[0]} × ${s[1]} × ${s[2]}`;
  $('card-note').textContent = p.note || ''; $('card-note').style.display = p.note ? '' : 'none';
  $('a-hide').textContent = 'Hide';
  if (!fromView) { const o = rows.get(p.row); const d = o.r.closest('details'); d.open = true; o.r.scrollIntoView({ block: 'nearest' }); }
  apply();
}
$('card-x').onclick = () => select(null);
$('a-hide').onclick = () => { if (S.sel) { S.sel.on = false; select(null); } };
$('a-iso').onclick = () => { if (!S.sel) return; const g = S.sel.group; for (const k of GROUP_ORDER) { S.groupOn[k] = k === g; groupBoxes.get(k) && (groupBoxes.get(k).checked = k === g); } apply(); };
$('a-zoom').onclick = () => S.sel && zoomTo(S.sel);

const ray = new THREE.Raycaster(), ptr = new THREE.Vector2(); let down = null;
canvas.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
canvas.addEventListener('pointerup', (e) => {
  if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
  const r = canvas.getBoundingClientRect();
  ptr.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ptr, camera);
  const hits = ray.intersectObjects(S.parts.filter(p => p.mesh.visible).map(p => p.mesh), false)
    .filter(h => !S.cutAxis || clip.distanceToPoint(h.point) >= 0);
  const solid = hits.find(h => h.object.userData.part.mat.opacity >= 0.5) || hits[0];
  select(solid ? solid.object.userData.part : null, true);
  if (solid) { const o = rows.get(solid.object.userData.part.row); o.r.closest('details').open = true; o.r.scrollIntoView({ block: 'nearest' }); }
});

// ---------- controls ----------
function seg(ids, fn) { ids.forEach(id => $(id).onclick = () => { ids.forEach(j => $(j).setAttribute('aria-pressed', j === id)); fn(id); }); }
seg(['col-real', 'col-status'], id => { S.colour = id === 'col-real' ? 'real' : 'status'; apply(); });
function setShell(v) { S.shell = v; ['solid', 'glass', 'off'].forEach(k => $('sh-' + k).setAttribute('aria-pressed', k === v)); apply(); }
seg(['sh-solid', 'sh-glass', 'sh-off'], id => setShell(id.slice(3)));
seg(['cut-off', 'cut-x', 'cut-y', 'cut-z'], id => { S.cutAxis = id === 'cut-off' ? null : id.slice(4); $('cut-pos').disabled = $('cut-flip').disabled = !S.cutAxis; setCut(); apply(); });
$('cut-pos').oninput = setCut;
$('cut-flip').onclick = () => { S.cutFlip = !S.cutFlip; setCut(); };
$('explode').oninput = (e) => { S.explode = +e.target.value / 100; explode(); };
document.querySelectorAll('input[name=lay]').forEach(r => r.onchange = () => { S.layout = r.value; if (S.sel && S.sel.tag && S.sel.tag.length === 1) select(null); apply(); });
document.querySelectorAll('#views button').forEach(b => b.onclick = () => view(b.dataset.v));

function tick() { requestAnimationFrame(tick); if (controls.update() || dirty) { dirty = false; renderer.render(scene, camera); } }
resize(); tick();
$('start-btn').onclick = () => { const s = $('start').firstElementChild; s.textContent = 'Loading the model'; load().catch(err => { s.textContent = 'The model could not be loaded: ' + err.message; }); };
