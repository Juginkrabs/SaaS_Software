/* =====================================================
   KMU SaaS — 3D Cockpit Mode (no external libs)
   - CSS 3D room + fly controls (WASD + mouse look)
   - Interactive portals are same-origin iframes (full feature parity)
   - NEW: Mini-map + Teleport
   - NEW: Edit Mode (drag portals) + Save/Reset layout (per company)
   ===================================================== */

(function(){
  'use strict';

  function clamp(n, a, b){ return Math.max(a, Math.min(b, n)); }
  const DEG2RAD = Math.PI / 180;
  function approachExp(cur, target, rate, dt){
    // Exponential approach (frame-rate independent)
    const k = 1 - Math.exp(-Math.max(0, rate) * Math.max(0, dt));
    return cur + (target - cur) * k;
  }

  const stage = document.querySelector('.stage');
  const world = document.getElementById('kmu3dWorld');
  if (!stage || !world) return;

  const body = document.body;

  const AUTH_STATE = String((body && body.dataset && body.dataset.authState) || '');

  const COMPANY_ID = (typeof window.KMU_3D_COMPANY_ID === 'number' ? window.KMU_3D_COMPANY_ID : Number(window.KMU_3D_COMPANY_ID || 0)) || 0;
  // Layout key is versioned so we can safely invalidate bad/corrupted layouts.
  const OLD_STORAGE_KEY = `kmu_3d_portals_v1_c${COMPANY_ID || 0}`;
  const STORAGE_KEY = `kmu_3d_portals_v2_c${COMPANY_ID || 0}`;

  const state = {
    x: 0,
    y: 260,
    z: 0,
    yaw: 0,
    pitch: 0,
    // Movement (legacy fields kept for backwards compatibility)
    speed: 8.0,
    boost: 2.6,
    fly: 0,
    interact: 0,
    edit: 0,
    keys: Object.create(null),
    last: performance.now(),

    // Smooth movement (maximum-level feel)
    vx: 0,
    vy: 0,
    vz: 0,
  };

  // Room bounds (matches CSS room planes) — prevents flying into infinity.
  const ROOM = {
    // Keep in sync with mini-map bounds for intuitive navigation.
    minX: -2600,
    maxX:  1600,
    minZ: -2600,
    maxZ:  700,
    minY: -780,
    maxY:  620,
    rXZ: 62,
    rY:  56,
  };

  const MOVE = {
    baseSpeed: 520,      // units / sec
    boostMult: 1.95,
    verticalSpeed: 360,
    accel: 12.0,         // response rate
    decel: 16.0,
    lookPadMult: 1.25,
  };

  // Quality / FX settings (persisted)
  const VIS_KEY = 'kmu_3d_vis_v1';
  const vis = {
    perspective: 1200,
    fx: 'high',
    // When false (default): hide live iframes while flying for max smoothness
    // and show lightweight previews instead (prevents flicker / eye strain).
    live: false,
  };
  function loadVis(){
    try{
      const raw = localStorage.getItem(VIS_KEY);
      if (!raw) return;
      const o = JSON.parse(raw);
      if (!o || typeof o !== 'object') return;
      const p = Number(o.perspective);
      if (Number.isFinite(p)) vis.perspective = clamp(p, 820, 1900);
      const fx = String(o.fx || 'high');
      vis.fx = (fx === 'low') ? 'low' : 'high';
      if (typeof o.live === 'boolean') vis.live = !!o.live;
    }catch(e){}
  }
  function saveVis(){
    try{ localStorage.setItem(VIS_KEY, JSON.stringify({ perspective: vis.perspective, fx: vis.fx, live: !!vis.live })); }catch(e){}
  }
  loadVis();

  // ===== Look settings (persisted) =====
  // Many users expect: mouse left -> look left, mouse right -> look right.
  // Inverse-camera math + CSS 3D can easily flip this. We normalize here.
  const LOOK_KEY = `kmu_3d_look_v1`;
  const look = {
    sensX: 0.12,
    sensY: 0.10,
    // Defaults: non-inverted.
    invertX: false,
    invertY: false,
  };

  function loadLook(){
    try{
      const raw = localStorage.getItem(LOOK_KEY);
      if (!raw) return;
      const o = JSON.parse(raw);
      if (!o || typeof o !== 'object') return;
      const sx = Number(o.sensX); if (Number.isFinite(sx)) look.sensX = clamp(sx, 0.04, 0.35);
      const sy = Number(o.sensY); if (Number.isFinite(sy)) look.sensY = clamp(sy, 0.04, 0.35);
      if (typeof o.invertX === 'boolean') look.invertX = !!o.invertX;
      if (typeof o.invertY === 'boolean') look.invertY = !!o.invertY;
    }catch(e){}
  }

  function saveLook(){
    try{ localStorage.setItem(LOOK_KEY, JSON.stringify({ sensX: look.sensX, sensY: look.sensY, invertX: !!look.invertX, invertY: !!look.invertY })); }catch(e){}
  }

  loadLook();


// ===== Auth/onboarding state sync (3D lobby ↔ iframes) =====
// Embedded pages (kmu3d=1) postMessage auth state to the parent 3D space.
const initialAuth = String(body.dataset.authenticated || '0') === '1';
const initialOnboarded = String(body.dataset.onboarded || '0') === '1';
let lastAuth = initialAuth;
let lastOnboarded = initialOnboarded;

window.addEventListener('message', (ev) => {
  try{
    if (!ev || ev.origin !== window.location.origin) return;
    const d = ev.data || {};
    const type = String(d.type || '');
    if (type !== 'KMU_3D_STATE' && type !== 'KMU_3D_AUTH') return;
    const a = !!d.authenticated;
    const o = (typeof d.onboarded === 'boolean') ? !!d.onboarded : lastOnboarded;
    if (a !== lastAuth || o !== lastOnboarded){
      lastAuth = a;
      lastOnboarded = o;
      try{ window.location.reload(); } catch(e) { window.location.href = window.location.href; }
    }
  }catch(e){}
});

  function setFlags(){
    try{ body.dataset.fly = String(state.fly ? 1 : 0); } catch(e) {}
    try{ body.dataset.interact = String(state.interact ? 1 : 0); } catch(e) {}
    try{ body.dataset.edit = String(state.edit ? 1 : 0); } catch(e) {}
  }

  function applyTransform(){
    // Inverse camera: rotate then translate (CSS applies right-to-left)
    const ry = -state.yaw;
    const rx = -state.pitch;
    const tx = -state.x;
    const ty = -state.y;
    const tz = -state.z;

    world.style.transform = `translate3d(-50%, -50%, 0) rotateX(${rx.toFixed(3)}deg) rotateY(${ry.toFixed(3)}deg) translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, ${tz.toFixed(1)}px)`;
  }

  function applyVis(){
    try{ body.dataset.fx = vis.fx; }catch(e){}
    try{ body.dataset.live = vis.live ? '1' : '0'; }catch(e){}
    try{ stage.style.perspective = `${Math.round(vis.perspective)}px`; }catch(e){}
  }

  function enforceRoomBounds(){
    const minX = ROOM.minX + ROOM.rXZ;
    const maxX = ROOM.maxX - ROOM.rXZ;
    const minZ = ROOM.minZ + ROOM.rXZ;
    const maxZ = ROOM.maxZ - ROOM.rXZ;
    const minY = ROOM.minY + ROOM.rY;
    const maxY = ROOM.maxY - ROOM.rY;

    if (state.x < minX){ state.x = minX; state.vx = 0; }
    else if (state.x > maxX){ state.x = maxX; state.vx = 0; }
    if (state.z < minZ){ state.z = minZ; state.vz = 0; }
    else if (state.z > maxZ){ state.z = maxZ; state.vz = 0; }
    if (state.y < minY){ state.y = minY; state.vy = 0; }
    else if (state.y > maxY){ state.y = maxY; state.vy = 0; }
  }

  function resetPosition(){
    // Defaults depend on auth state so the user spawns looking at the right "floating" portals.
    if (AUTH_STATE === 'anon'){
      state.x = 0;
      state.y = 180;
      state.z = 520;
      state.yaw = 0;
      state.pitch = -6;
    } else if (AUTH_STATE === 'onboarding'){
      state.x = 0;
      state.y = 210;
      state.z = 420;
      state.yaw = 0;
      state.pitch = -4;
    } else {
      state.x = 0;
      state.y = 260;
      state.z = 0;
      state.yaw = 0;
      state.pitch = 0;
    }
    applyTransform();
    enforceRoomBounds();
  }

  function setInteract(on){
    state.interact = on ? 1 : 0;
    if (state.interact){
      try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e) {}
      state.fly = 0;
      state.vx = state.vy = state.vz = 0;
    }
    setFlags();
  }

  function setFly(on){
    if (state.edit) return; // edit mode blocks fly
    state.fly = on ? 1 : 0;
    if (state.fly){
      state.interact = 0;
      // Start from a stable velocity so the first frame doesn't "snap".
      state.vx = state.vy = state.vz = 0;
      enforceRoomBounds();
    }
    if (!state.fly){
      state.vx = state.vy = state.vz = 0;
    }
    setFlags();
  }

  function setEdit(on){
    state.edit = on ? 1 : 0;
    if (state.edit){
      // Editing needs pointer + headers, no pointer lock.
      try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e) {}
      state.fly = 0;
      state.interact = 1;
    }
    setFlags();
  }

  
// ===== Entry overlay (spawn button) =====
const enterWrap = document.getElementById('kmu3dEnter');
const enterBtn = document.getElementById('kmu3dEnterBtn');
const enterBtnInteract = document.getElementById('kmu3dEnterInteract');
const enterBtnNoLock = document.getElementById('kmu3dEnterNoLock');

const enterSub = enterWrap ? enterWrap.querySelector('.enter-sub') : null;

function hideEnter(){
  if (!enterWrap) return;
  try{ enterWrap.hidden = true; } catch(e){}
}

function showEnter(){
  if (!enterWrap) return;
  try{ enterWrap.hidden = false; } catch(e){}
}

// Visible by default; hides once we get pointer lock or user chooses interact.
try { if (enterWrap) enterWrap.hidden = false; } catch(e){}

// ===== Fly fallback (no pointer-lock) =====
// Some browsers/extensions block Pointer-Lock on localhost. In that case we still allow flying:
// - WASD movement works
// - Look with click+drag (hold left mouse button) on empty space
const freeLook = {
  active: false,
  pointerId: null,
  lastX: 0,
  lastY: 0,
};

function hasPointerLock(){
  try{ return !!document.pointerLockElement; } catch(e){ return false; }
}

function startFlyNoLock(){
  if (state.edit) return;
  state.interact = 0;
  state.fly = 1;
  setFlags();
  hideEnter();
  try{ showHint('Fly ohne Pointer‑Lock: Halte Klick gedrückt und zieh die Maus zum Umschauen. WASD bewegt.'); }catch(e){}
}


// ===== Portal Layout (parse, save, load) =====

  function parseTransformString(s){
    const out = { tx: 0, ty: 0, tz: 0, rx: 0, ry: 0, rz: 0 };
    const str = String(s || '');

    const t3 = str.match(/translate3d\(\s*([-0-9.]+)px\s*,\s*([-0-9.]+)px\s*,\s*([-0-9.]+)px\s*\)/i);
    if (t3){
      out.tx = Number(t3[1]) || 0;
      out.ty = Number(t3[2]) || 0;
      out.tz = Number(t3[3]) || 0;
    }

    const rx = str.match(/rotateX\(\s*([-0-9.]+)deg\s*\)/i);
    const ry = str.match(/rotateY\(\s*([-0-9.]+)deg\s*\)/i);
    const rz = str.match(/rotateZ\(\s*([-0-9.]+)deg\s*\)/i);
    if (rx) out.rx = Number(rx[1]) || 0;
    if (ry) out.ry = Number(ry[1]) || 0;
    if (rz) out.rz = Number(rz[1]) || 0;

    return out;
  }

  function buildTransformString(p){
    const tx = Number(p.tx || 0);
    const ty = Number(p.ty || 0);
    const tz = Number(p.tz || 0);
    const rx = Number(p.rx || 0);
    const ry = Number(p.ry || 0);
    const rz = Number(p.rz || 0);

    const parts = [`translate3d(${tx.toFixed(1)}px, ${ty.toFixed(1)}px, ${tz.toFixed(1)}px)`];
    if (Math.abs(rx) > 0.0001) parts.push(`rotateX(${rx.toFixed(3)}deg)`);
    if (Math.abs(ry) > 0.0001) parts.push(`rotateY(${ry.toFixed(3)}deg)`);
    if (Math.abs(rz) > 0.0001) parts.push(`rotateZ(${rz.toFixed(3)}deg)`);
    return parts.join(' ');
  }

  function getPortalId(el){
    return (el.getAttribute('data-portal-id') || '').trim() || ('p' + Math.random().toString(36).slice(2));
  }

  function getPortalTitle(el){
    return (el.getAttribute('data-portal-title') || '').trim() || (el.querySelector('.title') ? (el.querySelector('.title').textContent || '').trim() : '') || getPortalId(el);
  }

  const portals = Array.from(document.querySelectorAll('.portal')).map((el) => {
    const id = getPortalId(el);
    const t = parseTransformString(el.style.transform || '');
    const def = { ...t };
    return { el, id, title: getPortalTitle(el), ...t, __default: def };
  });

  // Lightweight portal previews (shown while flying when live frames are disabled).
  function escapeHtml(s){
    return String(s || '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;','\'':'&#39;'}[c] || c));
  }
  function ensurePortalPreviews(){
    portals.forEach((p) => {
      try{
        if (!p || !p.el) return;
        if (p.el.querySelector('.preview')) return;
        const title = escapeHtml(p.title || getPortalTitle(p.el) || 'Portal');
        const pv = document.createElement('div');
        pv.className = 'preview';
        pv.setAttribute('aria-hidden', 'true');
        pv.innerHTML = `
          <div class="pv-inner">
            <div class="pv-title">${title}</div>
            <div class="pv-sub">WASD bewegen · <span class="kbd">E</span> Interact · <span class="kbd">F</span> Fokus</div>
          </div>
        `;
        p.el.appendChild(pv);
      }catch(e){}
    });
  }
  ensurePortalPreviews();

  function applyPortal(p){
    p.el.style.transform = buildTransformString(p);
  }

  function applyAllPortals(){
    portals.forEach(applyPortal);
  }

  function saveLayout(){
    try{
      const data = {};
      portals.forEach(p => {
        data[p.id] = { tx: p.tx, ty: p.ty, tz: p.tz, rx: p.rx, ry: p.ry, rz: p.rz };
      });
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ v: 2, company_id: COMPANY_ID, portals: data }));
      return true;
    }catch(e){
      return false;
    }
  }

  function layoutLooksSane(map){
    try{
      if (!map || typeof map !== 'object') return false;

      // Hard bounds (keeps portals in a reasonable neighborhood)
      const LIM = { xMin: -3200, xMax: 2000, yMin: -1400, yMax: 1400, zMin: -3200, zMax: 1400 };
      let bad = 0;

      const sizes = new Map();
      portals.forEach((p) => {
        let w = 1100, h = 720;
        try{
          const cs = window.getComputedStyle ? getComputedStyle(p.el) : null;
          const cw = cs ? parseFloat(cs.width) : NaN;
          const ch = cs ? parseFloat(cs.height) : NaN;
          if (Number.isFinite(cw) && cw > 100) w = cw;
          if (Number.isFinite(ch) && ch > 100) h = ch;
        }catch(e){}
        sizes.set(p.id, { w, h });
      });

      const pts = [];
      portals.forEach((p) => {
        const v = map[p.id];
        if (!v) return;
        const tx = Number(v.tx), ty = Number(v.ty), tz = Number(v.tz);
        if (!Number.isFinite(tx) || !Number.isFinite(ty) || !Number.isFinite(tz)) { bad++; return; }
        if (tx < LIM.xMin || tx > LIM.xMax) bad++;
        if (ty < LIM.yMin || ty > LIM.yMax) bad++;
        if (tz < LIM.zMin || tz > LIM.zMax) bad++;
        const sz = sizes.get(p.id) || { w: 1100, h: 720 };
        pts.push({ id: p.id, tx, ty, tz, w: sz.w, h: sz.h });
      });

      // Overlap heuristic: too many near-coplanar overlaps -> likely a broken saved layout.
      let overlaps = 0;
      for (let i=0;i<pts.length;i++){
        for (let j=i+1;j<pts.length;j++){
          const a = pts[i], b = pts[j];
          const dz = Math.abs(a.tz - b.tz);
          if (dz > 900) continue; // far apart in depth -> ok
          const dx = Math.abs((a.tx + a.w/2) - (b.tx + b.w/2));
          const dy = Math.abs((a.ty + a.h/2) - (b.ty + b.h/2));
          if (dx < (a.w + b.w) * 0.42 && dy < (a.h + b.h) * 0.42) overlaps++;
        }
      }
      if (overlaps > 6) bad += overlaps;
      return bad === 0;
    }catch(e){
      return false;
    }
  }

  function loadLayout(){
    try{
      // Prefer v2 layout. If missing, attempt to migrate a sane v1 layout.
      let raw = localStorage.getItem(STORAGE_KEY);
      let fromOld = false;
      if (!raw){ raw = localStorage.getItem(OLD_STORAGE_KEY); fromOld = !!raw; }
      if (!raw) return false;

      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return false;
      const map = obj.portals || {};
      if (!layoutLooksSane(map)){
        // Corrupted / uncomfortable layout -> drop it so the user gets a clean cockpit.
        try{ localStorage.removeItem(STORAGE_KEY); }catch(e){}
        try{ if (fromOld) localStorage.removeItem(OLD_STORAGE_KEY); }catch(e){}
        return false;
      }

      portals.forEach(p => {
        const v = map[p.id];
        if (!v) return;
        p.tx = Number(v.tx); if (!Number.isFinite(p.tx)) p.tx = p.__default.tx;
        p.ty = Number(v.ty); if (!Number.isFinite(p.ty)) p.ty = p.__default.ty;
        p.tz = Number(v.tz); if (!Number.isFinite(p.tz)) p.tz = p.__default.tz;
        p.rx = Number(v.rx); if (!Number.isFinite(p.rx)) p.rx = p.__default.rx;
        p.ry = Number(v.ry); if (!Number.isFinite(p.ry)) p.ry = p.__default.ry;
        p.rz = Number(v.rz); if (!Number.isFinite(p.rz)) p.rz = p.__default.rz;
      });
      applyAllPortals();

      // One-way migrate v1 -> v2 so future loads are deterministic.
      if (fromOld){
        try{ saveLayout(); }catch(e){}
      }
      return true;
    }catch(e){
      return false;
    }
  }

  function resetLayout(){
    try{ localStorage.removeItem(STORAGE_KEY); }catch(e){}
    try{ localStorage.removeItem(OLD_STORAGE_KEY); }catch(e){}
    portals.forEach(p => {
      p.tx = p.__default.tx;
      p.ty = p.__default.ty;
      p.tz = p.__default.tz;
      p.rx = p.__default.rx;
      p.ry = p.__default.ry;
      p.rz = p.__default.rz;
    });
    applyAllPortals();
  }

  // ===== Teleport + Mini-map =====

  const mapWrap = document.getElementById('kmu3dMap');
  const mapCanvas = document.getElementById('kmu3dMiniMap');
  const mapList = document.getElementById('kmu3dTeleportList');

  function portalNormal(p){
    // Start normal: facing +Z.
    let nx = 0, ny = 0, nz = 1;
    const rx = (p.rx || 0) * Math.PI / 180;
    const ry = (p.ry || 0) * Math.PI / 180;

    // rotateX
    if (Math.abs(rx) > 1e-6){
      const cy = Math.cos(rx);
      const sy = Math.sin(rx);
      const ny2 = ny * cy - nz * sy;
      const nz2 = ny * sy + nz * cy;
      ny = ny2; nz = nz2;
    }

    // rotateY
    if (Math.abs(ry) > 1e-6){
      const cx = Math.cos(ry);
      const sx = Math.sin(ry);
      const nx2 = nx * cx + nz * sx;
      const nz2 = -nx * sx + nz * cx;
      nx = nx2; nz = nz2;
    }

    const len = Math.hypot(nx, ny, nz) || 1;
    return { nx: nx/len, ny: ny/len, nz: nz/len };
  }

  function teleportToPortal(p){
    const n = portalNormal(p);
    const dist = 1050;

    // Move camera to a point in front of portal.
    state.x = p.tx + n.nx * dist;
    state.y = p.ty + n.ny * dist + 40;
    state.z = p.tz + n.nz * dist;

    // Face portal: yaw follows portal ry; pitch a bit towards portal
    state.yaw = Number(p.ry || 0);
    state.pitch = clamp(Number(p.rx || 0) * 0.35, -35, 35);

    enforceRoomBounds();
    applyTransform();
  }

  function buildTeleportList(){
    if (!mapList) return;
    mapList.innerHTML = '';
    portals.forEach(p => {
      const item = document.createElement('div');
      item.className = 'map-item';
      item.setAttribute('role','button');
      item.tabIndex = 0;
      item.innerHTML = `
        <span class="dot"></span>
        <div class="meta">
          <div class="name"></div>
          <div class="sub"></div>
        </div>
      `;
      const name = item.querySelector('.name');
      const sub = item.querySelector('.sub');
      if (name) name.textContent = p.title;
      if (sub) sub.textContent = `x ${Math.round(p.tx)} · y ${Math.round(p.ty)} · z ${Math.round(p.tz)}`;
      const go = () => {
        teleportToPortal(p);
        hideMap();
      };
      item.addEventListener('click', go);
      item.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
      mapList.appendChild(item);
    });
  }

  function showMap(){
    if (!mapWrap) return;
    mapWrap.hidden = false;
    buildTeleportList();
    drawMiniMap(true);
  }

  function hideMap(){
    if (!mapWrap) return;
    mapWrap.hidden = true;
  }

  function toggleMap(){
    if (!mapWrap) return;
    if (mapWrap.hidden) showMap();
    else hideMap();
  }

  function drawMiniMap(force){
    if (!mapCanvas) return;
    const ctx = mapCanvas.getContext('2d');
    if (!ctx) return;

    // Throttle drawing
    const now = performance.now();
    if (!force){
      const last = Number(mapCanvas.dataset.lastDraw || '0');
      if (now - last < 60) return;
      mapCanvas.dataset.lastDraw = String(now);
    }

    // Room bounds (matches CSS room-ish coordinates)
    const minX = -2600, maxX = 1600;
    const minZ = -2600, maxZ = 700;

    const w = mapCanvas.width;
    const h = mapCanvas.height;

    ctx.clearRect(0, 0, w, h);

    // Background
    ctx.fillStyle = 'rgba(0,0,0,0.25)';
    ctx.fillRect(0, 0, w, h);

    // Grid
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    for (let i=1;i<6;i++){
      const x = (w/6)*i;
      const y = (h/6)*i;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }

    function px(x){ return ( (x - minX) / (maxX - minX) ) * w; }
    function pz(z){ return ( (z - minZ) / (maxZ - minZ) ) * h; }

    // Portals
    portals.forEach(p => {
      const x = px(p.tx);
      const y = pz(p.tz);
      ctx.fillStyle = 'rgba(255,255,255,0.85)';
      ctx.beginPath();
      ctx.arc(x, y, 4.4, 0, Math.PI*2);
      ctx.fill();
    });

    // Camera position
    const cx = px(state.x);
    const cz = pz(state.z);
    ctx.fillStyle = 'rgba(227,27,35,0.92)';
    ctx.beginPath();
    ctx.arc(cx, cz, 5.2, 0, Math.PI*2);
    ctx.fill();

    // Facing direction (yaw)
    const yawRad = state.yaw * Math.PI / 180;
    const dx = Math.sin(yawRad);
    const dz = -Math.cos(yawRad);
    ctx.strokeStyle = 'rgba(227,27,35,0.9)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(cx, cz);
    ctx.lineTo(cx + dx * 18, cz + dz * 18);
    ctx.stroke();
  }

  function portalByMiniMapPoint(px, py){
    if (!mapCanvas) return null;
    const w = mapCanvas.width;
    const h = mapCanvas.height;

    const minX = -2600, maxX = 1600;
    const minZ = -2600, maxZ = 700;

    function ux(x){ return (x / w) * (maxX - minX) + minX; }
    function uz(y){ return (y / h) * (maxZ - minZ) + minZ; }

    const wx = ux(px);
    const wz = uz(py);

    let best = null;
    let bestD = 1e9;
    for (const p of portals){
      const d = Math.hypot((p.tx - wx), (p.tz - wz));
      if (d < bestD){ bestD = d; best = p; }
    }
    // threshold
    if (best && bestD < 450) return best;
    return null;
  }

  if (mapCanvas){
    mapCanvas.addEventListener('click', (e) => {
      const r = mapCanvas.getBoundingClientRect();
      const x = (e.clientX - r.left) * (mapCanvas.width / Math.max(1, r.width));
      const y = (e.clientY - r.top) * (mapCanvas.height / Math.max(1, r.height));
      const p = portalByMiniMapPoint(x, y);
      if (p){
        teleportToPortal(p);
        hideMap();
      }
    });
  }

  // ===== Edit Mode dragging =====

  let drag = null;

  function startDrag(portal, ev){
    if (!state.edit) return;
    const sx = ev.clientX;
    const sy = ev.clientY;
    drag = {
      portal,
      sx,
      sy,
      tx: portal.tx,
      ty: portal.ty,
      tz: portal.tz,
    };
    try { ev.preventDefault(); } catch(e) {}
    try { ev.stopPropagation(); } catch(e) {}
  }

  function onDragMove(ev){
    if (!drag) return;

    const dx = ev.clientX - drag.sx;
    const dy = ev.clientY - drag.sy;

    const fine = (ev.shiftKey ? 0.35 : 1.0);

    // Alt = change depth (Z), otherwise move X/Y
    if (ev.altKey){
      drag.portal.tz = clamp(drag.tz + dy * 2.0 * fine, -3200, 1200);
    } else {
      drag.portal.tx = clamp(drag.tx + dx * 2.0 * fine, -3200, 1800);
      drag.portal.ty = clamp(drag.ty + dy * 2.0 * fine, -1200, 1200);
    }

    applyPortal(drag.portal);
    drawMiniMap(true);
    try {
      const it = mapList ? mapList.querySelectorAll('.map-item') : null;
      // light refresh later
      if (it && it.length) setTimeout(buildTeleportList, 0);
    } catch(e) {}
  }

  function endDrag(){ drag = null; }

  // Drag on portal header bar
  portals.forEach(p => {
    const bar = p.el.querySelector('.bar');
    if (!bar) return;
    bar.addEventListener('pointerdown', (ev) => {
      if (!state.edit) return;
      bar.setPointerCapture && bar.setPointerCapture(ev.pointerId);
      startDrag(p, ev);
    });
  });

  window.addEventListener('pointermove', onDragMove, { passive: false });
  window.addEventListener('pointerup', endDrag, { passive: true });
  window.addEventListener('pointercancel', endDrag, { passive: true });

  // ===== Movement loop =====

  // Aim/hover portal (center of screen)
  let aimPortalEl = null;
  function getAimPortal(){
    try{
      const el = document.elementFromPoint(window.innerWidth/2, window.innerHeight/2);
      const p = el && el.closest ? el.closest('.portal') : null;
      return p || null;
    }catch(e){ return null; }
  }
  function getPortalTitleFromEl(el){
    try{
      if (!el) return '';
      const t = (el.getAttribute('data-portal-title') || '').trim();
      if (t) return t;
      const bar = el.querySelector('.title');
      return (bar && bar.textContent ? bar.textContent : '').trim();
    }catch(e){ return ''; }
  }
  function setAimPortal(el){
    if (el === aimPortalEl) return;
    try{ if (aimPortalEl) aimPortalEl.classList.remove('portal-hover'); }catch(e){}
    aimPortalEl = el;
    try{ if (aimPortalEl) aimPortalEl.classList.add('portal-hover'); }catch(e){}
    try{
      if (aimPortalEl){
        const t = getPortalTitleFromEl(aimPortalEl);
        if (t) showHint(`Ziel: ${t} · Klick = Interact · F = Fokus · T = Teleport`);
      }
    }catch(e){}
  }

  // Gamepad + Touch input (optional, auto)
  const gp = { idx: null, connected: false };
  function deadzone(v, dz){
    const d = (typeof dz === 'number') ? dz : 0.14;
    const n = Number(v) || 0;
    if (Math.abs(n) < d) return 0;
    // re-map outside deadzone
    const s = (Math.abs(n) - d) / (1 - d);
    return Math.sign(n) * clamp(s, 0, 1);
  }

  const touch = {
    enabled: false,
    moveX: 0,
    moveZ: 0,
    lookX: 0,
    lookY: 0,
    el: null,
  };

  function setupTouchControls(){
    // Only for touch / coarse pointer devices.
    try{
      const isTouch = ('ontouchstart' in window) || (window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
      if (!isTouch) return;
      // Don’t show by default unless user enters Fly (keeps desktop clean).
      const wrap = document.createElement('div');
      wrap.className = 'kmu3d-touch';
      wrap.hidden = true;
      wrap.innerHTML = `
        <div class="pad left" data-pad="move">
          <div class="label">MOVE</div>
          <div class="stick"></div>
        </div>
        <div class="pad right" data-pad="look">
          <div class="label">LOOK</div>
          <div class="stick"></div>
        </div>
      `;
      document.body.appendChild(wrap);
      touch.el = wrap;
      touch.enabled = true;

      function bindPad(pad, kind){
        const stick = pad.querySelector('.stick');
        const st = { active:false, id:null, sx:0, sy:0 };
        const max = 54;

        pad.addEventListener('pointerdown', (ev) => {
          if (!touch.enabled) return;
          st.active = true; st.id = ev.pointerId;
          st.sx = ev.clientX; st.sy = ev.clientY;
          try{ pad.setPointerCapture && pad.setPointerCapture(ev.pointerId); }catch(e){}
        });
        pad.addEventListener('pointermove', (ev) => {
          if (!st.active || ev.pointerId !== st.id) return;
          const dx = clamp((ev.clientX - st.sx), -max, max);
          const dy = clamp((ev.clientY - st.sy), -max, max);
          if (stick) stick.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;
          const nx = dx / max;
          const ny = dy / max;
          if (kind === 'move'){
            touch.moveX = nx;
            touch.moveZ = ny; // up is negative (forward)
          } else {
            touch.lookX = nx;
            touch.lookY = ny;
          }
        });
        function end(ev){
          if (!st.active) return;
          if (ev && st.id !== null && ev.pointerId !== st.id) return;
          st.active = false; st.id = null;
          if (stick) stick.style.transform = 'translate3d(0,0,0)';
          if (kind === 'move'){ touch.moveX = 0; touch.moveZ = 0; }
          else { touch.lookX = 0; touch.lookY = 0; }
        }
        pad.addEventListener('pointerup', end);
        pad.addEventListener('pointercancel', end);
        pad.addEventListener('pointerleave', end);
      }

      const left = wrap.querySelector('.pad.left');
      const right = wrap.querySelector('.pad.right');
      if (left) bindPad(left, 'move');
      if (right) bindPad(right, 'look');
    }catch(e){}
  }

  setupTouchControls();

  window.addEventListener('gamepadconnected', (e) => {
    try{ gp.idx = e.gamepad.index; gp.connected = true; }catch(err){}
  });
  window.addEventListener('gamepaddisconnected', (e) => {
    try{ if (gp.idx === e.gamepad.index){ gp.idx = null; gp.connected = false; } }catch(err){}
  });

  // Tiny UI sound (oscillator). Only after a user gesture.
  let audioCtx = null;
  function ensureAudio(){
    if (audioCtx) return;
    try{ audioCtx = new (window.AudioContext || window.webkitAudioContext)(); }catch(e){}
  }
  function blip(freq, dur){
    try{
      if (!audioCtx) return;
      const o = audioCtx.createOscillator();
      const g = audioCtx.createGain();
      o.type = 'sine';
      o.frequency.value = freq;
      g.gain.value = 0.0001;
      o.connect(g); g.connect(audioCtx.destination);
      const t = audioCtx.currentTime;
      g.gain.exponentialRampToValueAtTime(0.06, t + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, t + (dur || 0.08));
      o.start();
      o.stop(t + (dur || 0.08) + 0.02);
    }catch(e){}
  }

  function step(now){
    const dtSec = clamp((now - state.last) / 1000, 0, 0.05);
    state.last = now;

    // Update aim/hover in Fly mode
    if (state.fly && !state.interact && !state.edit){
      setAimPortal(getAimPortal());
    } else {
      setAimPortal(null);
    }

    // Touch pads visible only while flying (keeps UI clean)
    try{
      if (touch && touch.enabled && touch.el){
        touch.el.hidden = !(state.fly && !state.interact && !state.edit);
      }
    }catch(e){}

    // Movement (smooth + bounded)
    if (state.fly){
      const yawRad = state.yaw * DEG2RAD;
      const sin = Math.sin(yawRad);
      const cos = Math.cos(yawRad);

      // Keyboard input
      let mx = 0;
      let mz = 0;
      let my = 0;
      if (state.keys['KeyW'] || state.keys['ArrowUp']){ mz += -1; }
      if (state.keys['KeyS'] || state.keys['ArrowDown']){ mz += 1; }
      if (state.keys['KeyA'] || state.keys['ArrowLeft']){ mx += -1; }
      if (state.keys['KeyD'] || state.keys['ArrowRight']){ mx += 1; }
      if (state.keys['Space']) my += -1;
      if (state.keys['ControlLeft'] || state.keys['ControlRight']) my += 1;

      // Touch input
      if (touch.enabled){
        mx += touch.moveX;
        mz += touch.moveZ;
      }

      // Gamepad input
      let gx = 0, gz = 0, gy = 0, lx = 0, ly = 0;
      try{
        const pads = navigator.getGamepads ? navigator.getGamepads() : null;
        const g = pads && ((gp.idx !== null) ? pads[gp.idx] : pads[0]);
        if (g){
          gp.connected = true;
          gx = deadzone(g.axes[0] || 0);
          gz = deadzone(g.axes[1] || 0);
          // Right stick look
          lx = deadzone(g.axes[2] || 0);
          ly = deadzone(g.axes[3] || 0);
          // Triggers / bumpers: vertical
          const lt = (g.buttons && g.buttons[6] && g.buttons[6].value) ? g.buttons[6].value : 0;
          const rt = (g.buttons && g.buttons[7] && g.buttons[7].value) ? g.buttons[7].value : 0;
          gy = clamp((lt - rt), -1, 1); // RT up (-1), LT down (+1)
        }
      }catch(e){}

      mx += gx;
      mz += gz;
      my += gy;

      // Normalize horizontal input
      const len = Math.hypot(mx, mz);
      if (len > 1e-6){ mx /= len; mz /= len; }

      const fast = state.keys['ShiftLeft'] || state.keys['ShiftRight'];
      const maxSp = MOVE.baseSpeed * (fast ? MOVE.boostMult : 1.0);

      // Convert local (mx/mz) to world direction (same feel as legacy)
      const dirX = (mx * cos + mz * sin);
      const dirZ = (mz * cos - mx * sin);

      const targetVx = dirX * maxSp;
      const targetVz = dirZ * maxSp;
      const targetVy = clamp(my, -1, 1) * MOVE.verticalSpeed * (fast ? 1.15 : 1.0);

      const hasHoriz = (Math.abs(mx) + Math.abs(mz)) > 0.001;
      const hasVert = Math.abs(my) > 0.001;

      state.vx = approachExp(state.vx, targetVx, hasHoriz ? MOVE.accel : MOVE.decel, dtSec);
      state.vz = approachExp(state.vz, targetVz, hasHoriz ? MOVE.accel : MOVE.decel, dtSec);
      state.vy = approachExp(state.vy, targetVy, hasVert ? MOVE.accel : MOVE.decel, dtSec);

      state.x += state.vx * dtSec;
      state.y += state.vy * dtSec;
      state.z += state.vz * dtSec;

      enforceRoomBounds();

      // Gamepad / touch look (in addition to mouse)
      if (Math.abs(lx) > 0.001 || Math.abs(ly) > 0.001){
        const sx = (look.sensX * 95) * (look.invertX ? -1 : 1);
        const sy = (look.sensY * 95) * (look.invertY ? -1 : 1);
        state.yaw -= lx * sx * dtSec;
        // Pitch direction: non-inverted should feel natural.
        // In CSS-3D camera stacks the intuitive mapping is achieved with "+=".
        state.pitch += ly * sy * dtSec;
        state.pitch = clamp(state.pitch, -75, 75);
      }

      if (touch.enabled && (Math.abs(touch.lookX) > 0.001 || Math.abs(touch.lookY) > 0.001)){
        const sx = (look.sensX * 85 * MOVE.lookPadMult) * (look.invertX ? -1 : 1);
        const sy = (look.sensY * 85 * MOVE.lookPadMult) * (look.invertY ? -1 : 1);
        state.yaw -= touch.lookX * sx * dtSec;
        state.pitch += touch.lookY * sy * dtSec;
        state.pitch = clamp(state.pitch, -75, 75);
      }

      applyTransform();
    }

    if (mapWrap && !mapWrap.hidden){
      drawMiniMap(false);
    }

    requestAnimationFrame(step);
  }

  // Pointer lock mouse look
  function onMouseMove(e){
    if (!state.fly) return;
    const mx = e.movementX || 0;
    const my = e.movementY || 0;
    // IMPORTANT: yaw sign must feel natural.
    // With our movement math (yaw positive turns left), we subtract movementX.
    const sx = look.sensX * (look.invertX ? -1 : 1);
    const sy = look.sensY * (look.invertY ? -1 : 1);
    state.yaw -= mx * sx;
    state.pitch += my * sy;
    state.pitch = clamp(state.pitch, -75, 75);
    applyTransform();
  }

  function onKeyDown(e){
    state.keys[e.code] = true;

    if (e.code === 'KeyE'){
      e.preventDefault();
      if (state.edit) return;
      setInteract(!state.interact);
    }
    if (e.code === 'KeyR'){
      e.preventDefault();
      resetPosition();
    }
    if (e.code === 'KeyM'){
      e.preventDefault();
      toggleMap();
    }
    if (e.code === 'KeyP'){
      e.preventDefault();
      setEdit(!state.edit);
    }
    if (e.code === 'KeyL'){
      // quick save
      if (!state.edit) return;
      e.preventDefault();
      saveLayout();
    }
    if (e.code === 'KeyQ'){
      e.preventDefault();
      toggleMenu();
    }

    if (e.code === 'KeyF'){
      // Focus the portal in the crosshair: teleport + switch to Interact
      if (!state.fly || state.edit) return;
      e.preventDefault();
      try{
        const pEl = getAimPortal();
        if (pEl){
          // Map element -> portal model (for correct normal)
          const id = (pEl.getAttribute('data-portal-id') || '').trim();
          const pm = portals.find(pp => pp.id === id) || null;
          if (pm){
            teleportToPortal(pm);
          }
          try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e2) {}
          setInteract(1);
          ensureAudio();
          blip(740, 0.07);
          showHint('Fokus: Interact aktiv (du kannst direkt klicken).');
        } else {
          showHint('Kein Portal im Fadenkreuz.');
        }
      }catch(err){}
    }

    if (e.code === 'KeyT'){
      // Teleport to portal in crosshair (stay in Fly)
      if (!state.fly || state.edit) return;
      e.preventDefault();
      try{
        const pEl = getAimPortal();
        if (pEl){
          const id = (pEl.getAttribute('data-portal-id') || '').trim();
          const pm = portals.find(pp => pp.id === id) || null;
          if (pm) teleportToPortal(pm);
          ensureAudio();
          blip(520, 0.06);
        }
      }catch(err){}
    }
    if (e.code === 'Escape'){
      // Close menu/map first, then stop fly/pointer lock.
      try{ if (menuWrap && !menuWrap.hidden){ hideMenu(); e.preventDefault(); return; } }catch(e2){}
      try{ if (mapWrap && !mapWrap.hidden){ hideMap(); e.preventDefault(); return; } }catch(e2){}
      setFly(0);
      setFlags();
    }
  }

  function onKeyUp(e){
    state.keys[e.code] = false;
  }

  function requestFly(){
    if (state.interact || state.edit) return;

    // Keep the overlay visible until we actually get pointer-lock,
    // otherwise it feels like "nothing happened".
    try{ if (enterBtnNoLock) enterBtnNoLock.style.display = 'none'; }catch(e){}
    try{ if (enterSub) enterSub.innerHTML = 'Versuche Pointer‑Lock… Wenn nichts passiert: Browser‑Einstellungen → <b>Mauszeiger sperren</b> erlauben. Alternativ: <b>Fly ohne Pointer‑Lock</b>.'; }catch(e){}

    // Attempt fullscreen first (still inside the user gesture call stack) to improve reliability.
    try{ stage.focus && stage.focus(); }catch(e2){}
    try{
      if (!document.fullscreenElement && stage.requestFullscreen){
        stage.requestFullscreen().catch(()=>{});
      }
    }catch(e){}
    try{
      stage.requestPointerLock();
    }catch(e){}

    // If pointer-lock was blocked, show a visible action: "Fly without pointer-lock".
    window.clearTimeout(window.__kmu3dPLTimer);
    window.__kmu3dPLTimer = window.setTimeout(() => {
      try{
        if (!hasPointerLock()){
          // Auto‑fallback: still allow flying (WASD + drag-look) so "nothing happens" never occurs.
          if (enterBtnNoLock) enterBtnNoLock.style.display = '';
          showHint('Pointer‑Lock blockiert → Fly ohne Pointer‑Lock ist aktiv (Look via Drag).');
          startFlyNoLock();
        }
      }catch(e){}
    }, 260);
  }

  function onPointerLockError(){
    try{
      showHint('Pointer‑Lock konnte nicht aktiviert werden. Nutze „Fly ohne Pointer‑Lock“ oder erlaube Pointer‑Lock in den Website‑Einstellungen.');
      if (enterBtnNoLock) enterBtnNoLock.style.display = '';
      showEnter();
    }catch(e){}
  }

  function onPointerLockChange(){
    const locked = hasPointerLock();
    setFly(locked ? 1 : 0);
    if (locked) hideEnter();
  }

// ===== 3D Menu (keeps HUD minimal) =====
const menuWrap = document.getElementById('kmu3dMenu');
const btnMenu = document.querySelector('[data-3d-menu]');
const btnMenuClose = document.querySelector('[data-3d-menu-close]');

function showMenu(){
  if (!menuWrap) return;
  menuWrap.hidden = false;
  // Menu needs pointer; stop fly.
  try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e) {}
  setInteract(1);
}
function hideMenu(){
  if (!menuWrap) return;
  menuWrap.hidden = true;
}
function toggleMenu(){
  if (!menuWrap) return;
  if (menuWrap.hidden) showMenu();
  else hideMenu();
}

  
// Entry buttons
if (enterBtn){
  enterBtn.addEventListener('click', () => {
    ensureAudio();
    blip(720, 0.06);
    try{ hideMenu(); hideMap(); }catch(e){}
    try{ setEdit(0); }catch(e){}
    try{ setInteract(0); }catch(e){}
    // Do NOT hide overlay yet; we only hide once pointer-lock actually succeeds.
    requestFly();
  });
}
if (enterBtnInteract){
  enterBtnInteract.addEventListener('click', () => {
    ensureAudio();
    blip(520, 0.06);
    try{ hideMenu(); hideMap(); }catch(e){}
    try{ setEdit(0); }catch(e){}
    setInteract(1);
    hideEnter();
    try{ showHint('Interact aktiv: Klick auf ein Panel. Drück E oder klick in leeren Raum für Fly.'); }catch(e){}
  });
}

if (enterBtnNoLock){
  enterBtnNoLock.addEventListener('click', () => {
    ensureAudio();
    blip(640, 0.06);
    try{ hideMenu(); hideMap(); }catch(e){}
    try{ setEdit(0); }catch(e){}
    try{ setInteract(0); }catch(e){}
    startFlyNoLock();
  });
}

// UI buttons
  const btnInteract = document.querySelector('[data-3d-interact]');
  const btnFly = document.querySelector('[data-3d-fly]');
  const btnReset = document.querySelector('[data-3d-reset]');
  const btnMap = document.querySelector('[data-3d-map]');
  const btnMapClose = document.querySelector('[data-3d-map-close]');
  const btnEdit = document.querySelector('[data-3d-edit]');
  const btnSave = document.querySelector('[data-3d-save]');
  const btnResetPortals = document.querySelector('[data-3d-reset-portals]');

  // Look settings UI
  const btnInvertX = document.querySelector('[data-3d-invert-x]');
  const btnInvertY = document.querySelector('[data-3d-invert-y]');
  const btnSensDown = document.querySelector('[data-3d-sens-down]');
  const btnSensUp = document.querySelector('[data-3d-sens-up]');
  const lookReadout = document.getElementById('kmu3dLookReadout');

  // Quality UI
  const btnFovDown = document.querySelector('[data-3d-fov-down]');
  const btnFovUp = document.querySelector('[data-3d-fov-up]');
  const btnFxToggle = document.querySelector('[data-3d-fx-toggle]');
  const btnLiveToggle = document.querySelector('[data-3d-live-toggle]');
  const qualityReadout = document.getElementById('kmu3dQualityReadout');

  function updateLookUi(){
    try{ if (btnInvertX) btnInvertX.setAttribute('aria-pressed', look.invertX ? 'true' : 'false'); }catch(e){}
    try{ if (btnInvertY) btnInvertY.setAttribute('aria-pressed', look.invertY ? 'true' : 'false'); }catch(e){}
    try{
      if (lookReadout){
        const sx = (look.sensX || 0).toFixed(2);
        const sy = (look.sensY || 0).toFixed(2);
        lookReadout.textContent = `Look: Sens ${sx}/${sy} · Invert X ${look.invertX ? 'ON' : 'OFF'} · Y ${look.invertY ? 'ON' : 'OFF'}`;
      }
    }catch(e){}
  }

  function updateQualityUi(){
    try{
      if (qualityReadout){
        qualityReadout.textContent = `Quality: Perspective ${Math.round(vis.perspective)}px · FX ${vis.fx.toUpperCase()} · Live ${vis.live ? 'ON' : 'OFF'}`;
      }
    }catch(e){}
    try{ if (btnLiveToggle) btnLiveToggle.setAttribute('aria-pressed', vis.live ? 'true' : 'false'); }catch(e){}
  }

  if (btnInteract){
    btnInteract.addEventListener('click', () => {
      if (state.edit) return;
      setInteract(!state.interact);
    });
  }
  if (btnFly){
    btnFly.addEventListener('click', () => {
      if (state.edit) return;
      if (state.fly){
        try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e) {}
        setFly(0);
      } else {
        // If pointer-lock fails, user can switch to no-lock mode via overlay.
        showEnter();
        requestFly();
      }
    });
  }
  if (btnReset){
    btnReset.addEventListener('click', () => resetPosition());
  }
  if (btnMap){
    btnMap.addEventListener('click', () => toggleMap());
  }
  if (btnMapClose){
    btnMapClose.addEventListener('click', () => hideMap());
  }
  if (btnEdit){
    btnEdit.addEventListener('click', () => {
      setEdit(!state.edit);
      if (state.edit) showMap();
    });
  }
  if (btnSave){
    btnSave.addEventListener('click', () => {
      if (!state.edit) return;
      saveLayout();
      showMap();
    });
  }
  if (btnResetPortals){
    btnResetPortals.addEventListener('click', () => {
      resetLayout();
      showMap();
    });
  }

  if (btnInvertX){
    btnInvertX.addEventListener('click', () => {
      look.invertX = !look.invertX;
      saveLook();
      updateLookUi();
      ensureAudio();
      blip(620, 0.06);
      try{ showHint(`Invert X: ${look.invertX ? 'ON' : 'OFF'}`); }catch(e){}
    });
  }
  if (btnInvertY){
    btnInvertY.addEventListener('click', () => {
      look.invertY = !look.invertY;
      saveLook();
      updateLookUi();
      ensureAudio();
      blip(620, 0.06);
      try{ showHint(`Invert Y: ${look.invertY ? 'ON' : 'OFF'}`); }catch(e){}
    });
  }
  if (btnSensDown){
    btnSensDown.addEventListener('click', () => {
      look.sensX = clamp((look.sensX || 0.12) - 0.01, 0.04, 0.35);
      look.sensY = clamp((look.sensY || 0.10) - 0.01, 0.04, 0.35);
      saveLook();
      updateLookUi();
      ensureAudio();
      blip(520, 0.05);
      try{ showHint(`Sens: ${(look.sensX).toFixed(2)}/${(look.sensY).toFixed(2)}`); }catch(e){}
    });
  }
  if (btnSensUp){
    btnSensUp.addEventListener('click', () => {
      look.sensX = clamp((look.sensX || 0.12) + 0.01, 0.04, 0.35);
      look.sensY = clamp((look.sensY || 0.10) + 0.01, 0.04, 0.35);
      saveLook();
      updateLookUi();
      ensureAudio();
      blip(520, 0.05);
      try{ showHint(`Sens: ${(look.sensX).toFixed(2)}/${(look.sensY).toFixed(2)}`); }catch(e){}
    });
  }

  if (btnFovDown){
    btnFovDown.addEventListener('click', () => {
      // Wider feel (more 3D) -> smaller perspective value
      vis.perspective = clamp((vis.perspective || 1200) - 80, 820, 1900);
      saveVis();
      applyVis();
      updateQualityUi();
      ensureAudio();
      blip(460, 0.05);
      try{ showHint(`Perspective: ${Math.round(vis.perspective)}px`); }catch(e){}
    });
  }
  if (btnFovUp){
    btnFovUp.addEventListener('click', () => {
      // Narrower feel (less distortion) -> bigger perspective value
      vis.perspective = clamp((vis.perspective || 1200) + 80, 820, 1900);
      saveVis();
      applyVis();
      updateQualityUi();
      ensureAudio();
      blip(460, 0.05);
      try{ showHint(`Perspective: ${Math.round(vis.perspective)}px`); }catch(e){}
    });
  }
  if (btnFxToggle){
    btnFxToggle.addEventListener('click', () => {
      vis.fx = (vis.fx === 'low') ? 'high' : 'low';
      saveVis();
      applyVis();
      updateQualityUi();
      ensureAudio();
      blip(vis.fx === 'low' ? 380 : 620, 0.06);
      try{ showHint(`FX: ${vis.fx.toUpperCase()}`); }catch(e){}
    });
  }

  if (btnLiveToggle){
    btnLiveToggle.addEventListener('click', () => {
      vis.live = !vis.live;
      saveVis();
      applyVis();
      updateQualityUi();
      ensureAudio();
      blip(vis.live ? 660 : 420, 0.06);
      try{
        showHint(vis.live
          ? 'Live Frames: ON (mehr Detail, kann auf schwachen GPUs ruckeln)'
          : 'Live Frames: OFF (max smooth; Frames werden beim Fliegen ausgeblendet)');
      }catch(e){}
    });
  }

if (btnMenu){
  btnMenu.addEventListener('click', () => toggleMenu());
}
if (btnMenuClose){
  btnMenuClose.addEventListener('click', () => hideMenu());
}


  // Improve iframes in interact mode: focus inside frame on click
  document.querySelectorAll('.portal').forEach(p => {
    p.addEventListener('click', (e) => {
      if (!state.interact || state.edit) return;
      const f = p.querySelector('iframe');
      try { f && f.focus(); } catch(err) {}
    }, { capture: true });
  });

  // Start
  loadLayout();
  buildTeleportList();
  updateLookUi();
  applyVis();
  updateQualityUi();
  setFlags();
  resetPosition();
  requestAnimationFrame(step);

  window.addEventListener('mousemove', onMouseMove, { passive: true });
  window.addEventListener('keydown', onKeyDown);
  window.addEventListener('keyup', onKeyUp);
  document.addEventListener('pointerlockchange', onPointerLockChange);
  document.addEventListener('pointerlockerror', onPointerLockError);

  // Robustness: avoid stuck keys / runaway movement when tab loses focus
  function clearInputs(){
    try{ state.keys = Object.create(null); }catch(e){}
    try{ state.vx = state.vy = state.vz = 0; }catch(e){}
    try{ stopFreeLook && stopFreeLook(); }catch(e){}
  }
  window.addEventListener('blur', () => {
    clearInputs();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden){
      clearInputs();
      try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e) {}
      try{ setFly(0); setFlags(); }catch(e2){}
    }
  });

  // Small, non-intrusive helper message at the bottom.
  const hintEl = document.querySelector('.help');
  let hintTimer = null;
  function showHint(msg){
    try{
      if (!hintEl) return;
      hintEl.textContent = String(msg || '').trim() || hintEl.textContent;
      hintEl.style.opacity = '1';
      if (hintTimer) window.clearTimeout(hintTimer);
      hintTimer = window.setTimeout(() => {
        try { hintEl.style.opacity = ''; } catch(e){}
      }, 4200);
    }catch(e){}
  }

  // Click-to-fly: works even if the user forgot to toggle modes.
  // - If in Interact mode and the user clicks empty space (not a portal/hud), we switch to Fly.
  // - Clicking inside iframes never reaches us (good), so forms are unaffected.
  stage.addEventListener('click', (ev) => {
    if (state.edit) return;
    const t = ev && ev.target;
    const onHud = t && t.closest ? (t.closest('.hud') || t.closest('#kmu3dMenu') || t.closest('#kmu3dMap')) : null;
    if (onHud) return;
    const onPortal = t && t.closest ? t.closest('.portal') : null;

    // UX: When flying, a click should allow interacting with panels.
    // In pointer-lock, the click target is usually the stage, so we use the crosshair center.
    if (state.fly){
      try{
        const centerEl = document.elementFromPoint(window.innerWidth/2, window.innerHeight/2);
        const centerPortal = centerEl && centerEl.closest ? centerEl.closest('.portal') : null;
        // Exit pointer-lock and enable Interact so the iframe can receive clicks.
        try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e2) {}
        setInteract(1);

        const p = centerPortal || onPortal;
        if (p){
          // Brief focus highlight so the user knows what will be clickable next.
          try{ p.classList.add('portal-focus'); }catch(e3){}
          window.setTimeout(() => { try{ p.classList.remove('portal-focus'); }catch(e4){} }, 900);
          const f = p.querySelector('iframe');
          try{ f && f.focus(); }catch(e5){}
          showHint('Interact aktiv. Klick jetzt ins Panel (Formulare/Buttons).');
        } else {
          showHint('Interact aktiv. Klick ein Panel. (E wechselt Fly/Interact)');
        }
      }catch(e){
        try { if (document.pointerLockElement) document.exitPointerLock(); } catch(e2) {}
        setInteract(1);
      }
      return;
    }

    if (state.interact){
      if (!onPortal){
        setInteract(0);
        requestFly();
      }
      return;
    }
    if (!state.fly) requestFly();
  });

  // Free-look (no pointer-lock): click+drag to look around.
  // Only active when Fly is on but pointer-lock is not.
  stage.addEventListener('pointerdown', (ev) => {
    if (!state.fly) return;
    if (state.edit || state.interact) return;
    if (hasPointerLock()) return;
    const t = ev && ev.target;
    const onHud = t && t.closest ? (t.closest('.hud') || t.closest('#kmu3dMenu') || t.closest('#kmu3dMap') || t.closest('#kmu3dEnter')) : null;
    const onPortal = t && t.closest ? t.closest('.portal') : null;
    if (onHud || onPortal) return;

    freeLook.active = true;
    freeLook.pointerId = ev.pointerId;
    freeLook.lastX = ev.clientX;
    freeLook.lastY = ev.clientY;
    try{ stage.setPointerCapture && stage.setPointerCapture(ev.pointerId); }catch(e){}
  });

  stage.addEventListener('pointermove', (ev) => {
    if (!freeLook.active) return;
    if (freeLook.pointerId !== null && ev.pointerId !== freeLook.pointerId) return;
    const dx = (ev.clientX - freeLook.lastX) || 0;
    const dy = (ev.clientY - freeLook.lastY) || 0;
    freeLook.lastX = ev.clientX;
    freeLook.lastY = ev.clientY;
    const sx = (look.sensX * 1.5) * (look.invertX ? -1 : 1);
    const sy = (look.sensY * 1.6) * (look.invertY ? -1 : 1);
    state.yaw -= dx * sx;
    state.pitch += dy * sy;
    state.pitch = clamp(state.pitch, -75, 75);
    applyTransform();
  });

  function stopFreeLook(){
    freeLook.active = false;
    freeLook.pointerId = null;
  }
  stage.addEventListener('pointerup', stopFreeLook);
  stage.addEventListener('pointercancel', stopFreeLook);

  // First-load hint.
  try{
    if (AUTH_STATE === 'anon'){
      showHint('Klick in den leeren Raum → Fly (WASD + Maus). Drück E → Interact (Formulare anklicken).');
    } else {
      showHint('Klick in den Raum → Fly. Drück E → Interact. Q → Menu / M → Mini‑Map.');
    }
  }catch(e){}

})();
