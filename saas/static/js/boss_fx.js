/* =====================================================
   BOSS FX Engine (2026-02-21)
   - Adds GPU Shader Nebula background (vcShader)
   - Adds "Max Boss" as power mode (handled in app.js)
   - Adds Background Engine toggle (Auto/Shader/Off)
   - Adds Auto FX-Guard: when FPS drops, temporarily hides heavy layers
   Safe: UI-only, no backend calls, no feature changes.
   ===================================================== */

(function(){
  'use strict';

  // Lightweight embed mode (iframes in 3D cockpit): skip shader background.
  try {
    if (window.KMU_EMBED || (document.body && document.body.dataset && document.body.dataset.embed === '1')) return;
  } catch (e) {}

  const SHADER_KEY = 'kmu_shader_bg'; // auto | on | off

  function prefersReducedMotion(){
    try { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch(e){ return false; }
  }

  function clamp(n,a,b){ return Math.max(a, Math.min(b, n)); }

  function powerMode(){
    try { return (document.body && document.body.dataset && document.body.dataset.power) ? document.body.dataset.power : 'high'; }
    catch(e){ return 'high'; }
  }

  function normalizeShaderPref(v){
    const s = (v||'').toLowerCase();
    return (s === 'on' || s === 'off') ? s : 'auto';
  }

  function getShaderPref(){
    try { return normalizeShaderPref(localStorage.getItem(SHADER_KEY) || 'auto'); }
    catch(e){ return 'auto'; }
  }

  function setShaderPref(v){
    const n = normalizeShaderPref(v);
    try { localStorage.setItem(SHADER_KEY, n); } catch(e) {}
    syncShaderButtons(n);
    try { window.dispatchEvent(new CustomEvent('kmu:shaderchange', { detail: { pref: n } })); } catch(e) {}
    applyShaderEngine();
    try {
      if (needsGuard() && !document.hidden) ensureGuardRunning();
      else scheduleIdleGuard();
    } catch(e) {}
  }

  function syncShaderButtons(pref){
    try {
      document.querySelectorAll('.shader-option').forEach(btn => {
        const v = normalizeShaderPref(btn.getAttribute('data-shader') || 'auto');
        const on = (v === pref);
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-current', on ? 'true' : 'false');
      });
    } catch(e) {}
  }

  function shouldRunShader(){
    if (prefersReducedMotion()) return false;
    const pref = getShaderPref();
    const p = powerMode();
    if (pref === 'off') return false;
    if (pref === 'on') return true;
    // auto
    return p === 'max';
  }

  function hash01(str){
    const s = String(str || '');
    let h = 5381;
    for (let i=0;i<s.length;i++) h = ((h<<5)+h) ^ s.charCodeAt(i);
    // 0..1
    return ((h >>> 0) % 100000) / 100000;
  }

  function pageId(){
    try { return (document.body && document.body.dataset && document.body.dataset.page) ? document.body.dataset.page : (location.pathname||''); }
    catch(e){ return location.pathname||''; }
  }

  function pageProfile(id){
    const k = String(id||'').toLowerCase();
    // Hand-tuned heroes (feel different per module)
    if (k.includes('dashboard')) return { speed: 1.05, swirl: 0.95, chroma: 0.65, intensity: 0.78 };
    if (k.includes('umsatz')) return { speed: 1.25, swirl: 1.25, chroma: 0.95, intensity: 0.84 };
    if (k.includes('money')) return { speed: 0.92, swirl: 0.75, chroma: 0.55, intensity: 0.74 };
    if (k.includes('expenses')) return { speed: 1.10, swirl: 1.05, chroma: 0.70, intensity: 0.80 };
    if (k.includes('customers')) return { speed: 1.00, swirl: 0.90, chroma: 0.62, intensity: 0.76 };
    if (k.includes('settings')) return { speed: 0.82, swirl: 0.62, chroma: 0.45, intensity: 0.70 };

    const h = hash01(k);
    return {
      speed: 0.85 + h * 0.55,
      swirl: 0.60 + (1-h) * 0.70,
      chroma: 0.45 + (h*h) * 0.70,
      intensity: 0.68 + h * 0.22
    };
  }

  function getAccentRgb(){
    try {
      const cs = getComputedStyle(document.body);
      const c1 = (window.parseCssColorToRgb ? window.parseCssColorToRgb(cs.getPropertyValue('--accent')) : [1,1,1]);
      const c2 = (window.parseCssColorToRgb ? window.parseCssColorToRgb(cs.getPropertyValue('--accent2')) : [1,1,1]);
      return { c1, c2 };
    } catch(e){
      return { c1:[1,1,1], c2:[1,1,1] };
    }
  }

  /* =============================
     WebGL Shader Engine
     ============================= */

  const state = {
    gl: null,
    prog: null,
    buf: null,
    uni: {},
    raf: 0,
    running: false,
    canvas: null,
    lastFrame: 0,
    fps: 60,
    fpsAvg: 60,
    fxGuard: false,
    mouse: { x: 0.5, y: 0.5 },
    // page morph
    seed: 0.13,
    seedTarget: 0.13,
    prof: pageProfile(pageId()),
    profTarget: pageProfile(pageId()),
    qDown: 0
  };

  function createShader(gl, type, src){
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)){
      const msg = gl.getShaderInfoLog(sh);
      gl.deleteShader(sh);
      throw new Error('shader compile failed: ' + msg);
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc){
    const vs = createShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = createShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    const p = gl.createProgram();
    gl.attachShader(p, vs);
    gl.attachShader(p, fs);
    gl.linkProgram(p);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)){
      const msg = gl.getProgramInfoLog(p);
      gl.deleteProgram(p);
      throw new Error('program link failed: ' + msg);
    }
    return p;
  }

  function desiredCaps(){
    const p = powerMode();
    const dpr = Math.max(1, Math.min(p === 'max' ? 1.55 : (p === 'low' ? 1.05 : 1.35), window.devicePixelRatio || 1));
    // render scale: lower = faster (we upscale)
    let scale = (p === 'low') ? 0.45 : (p === 'max' ? 0.82 : 0.62);
    // If FX guard active, downshift a bit more
    if (state.qDown > 0) scale *= 0.78;

    // fps target
    const fps = (p === 'max') ? 42 : (p === 'low' ? 22 : 30);
    return { dpr, scale, fps };
  }

  function resizeCanvas(){
    const c = state.canvas;
    if (!c) return;
    const { dpr, scale } = desiredCaps();

    const w = Math.max(1, Math.floor(window.innerWidth * dpr * scale));
    const h = Math.max(1, Math.floor(window.innerHeight * dpr * scale));

    if (c.width !== w || c.height !== h){
      c.width = w;
      c.height = h;
      c.style.width = window.innerWidth + 'px';
      c.style.height = window.innerHeight + 'px';
      try { state.gl && state.gl.viewport(0,0,w,h); } catch(e) {}
    }
  }

  function initGL(){
    const canvas = document.getElementById('vcShader');
    if (!canvas) return false;
    state.canvas = canvas;

    // Avoid double init
    if (canvas.dataset.boundShader === '1' && state.gl) return true;

    let gl = null;
    try {
      const p = powerMode();
      gl = canvas.getContext('webgl', {
        alpha: true,
        antialias: false,
        premultipliedAlpha: true,
        powerPreference: (p === 'low') ? 'low-power' : 'high-performance'
      });
    } catch(e){ gl = null; }

    if (!gl) return false;

    const vsSrc = `
      attribute vec2 a_pos;
      varying vec2 v_uv;
      void main(){
        v_uv = a_pos * 0.5 + 0.5;
        gl_Position = vec4(a_pos, 0.0, 1.0);
      }
    `;

    const fsSrc = `
      precision mediump float;
      varying vec2 v_uv;
      uniform vec2 u_res;
      uniform float u_time;
      uniform vec2 u_mouse;
      uniform vec3 u_c1;
      uniform vec3 u_c2;
      uniform float u_seed;
      uniform float u_intensity;
      uniform float u_swirl;
      uniform float u_speed;
      uniform float u_chroma;

      float hash(vec2 p){
        return fract(sin(dot(p, vec2(127.1, 311.7)) + u_seed*37.7) * 43758.5453123);
      }

      float noise(vec2 p){
        vec2 i = floor(p);
        vec2 f = fract(p);
        float a = hash(i);
        float b = hash(i + vec2(1.0, 0.0));
        float c = hash(i + vec2(0.0, 1.0));
        float d = hash(i + vec2(1.0, 1.0));
        vec2 u = f*f*(3.0-2.0*f);
        return mix(a, b, u.x) + (c - a) * u.y * (1.0 - u.x) + (d - b) * u.x * u.y;
      }

      float fbm(vec2 p){
        float v = 0.0;
        float a = 0.55;
        mat2 m = mat2(1.6, 1.2, -1.2, 1.6);
        for(int i=0;i<4;i++){
          v += a * noise(p);
          p = m * p + vec2(0.13, 0.07);
          a *= 0.52;
        }
        return v;
      }

      void main(){
        vec2 uv = v_uv;
        vec2 p = uv - 0.5;
        p.x *= u_res.x / max(1.0, u_res.y);

        float t = u_time * u_speed;
        vec2 m = (u_mouse - 0.5);

        float r = length(p);
        float ang = atan(p.y, p.x);
        ang += (u_swirl * 0.85) * (0.7 - r) * sin(t*0.75 + u_seed*6.3);
        ang += m.x * 0.45 + m.y * 0.25;
        vec2 sp = vec2(cos(ang), sin(ang)) * r;

        vec2 q = sp * (2.6 + 0.35*sin(t*0.2));
        q += vec2(u_seed*1.7, u_seed*2.3);
        q += vec2(0.0, t*0.14);
        q += 0.22 * vec2(m.x, -m.y);

        float f = fbm(q);
        float g = fbm(q*1.9 + 1.7);

        // Refraction-like drift
        vec2 disp = (vec2(f, g) - 0.5) * (0.18 + 0.10*sin(t*0.3));
        vec2 q2 = q + disp;
        float f2 = fbm(q2);

        // Chroma cheap trick: shift the mix field per channel
        float fcR = fbm(q2 + vec2(0.06*u_chroma, 0.0));
        float fcB = fbm(q2 - vec2(0.06*u_chroma, 0.0));

        float mix0 = smoothstep(0.08, 0.92, f2);
        float mixR = smoothstep(0.10, 0.90, fcR);
        float mixB = smoothstep(0.10, 0.90, fcB);

        vec3 base = mix(u_c1, u_c2, mix0);
        vec3 colR = mix(u_c1, u_c2, mixR);
        vec3 colB = mix(u_c1, u_c2, mixB);
        vec3 col = vec3(colR.r, base.g, colB.b);

        // Volumetric glow
        float core = pow(max(0.0, 1.0 - r), 2.2);
        float fog = smoothstep(0.95, 0.05, r) * (0.55 + 0.55*f);
        float highlight = core * (0.38 + 0.62*mix0);

        // HUD micro scanlines
        float scan = sin((uv.y + t*0.10) * u_res.y * 0.012) * 0.012;
        float grain = (hash(uv * u_res + u_time) - 0.5) * 0.06;

        col *= 0.70 + 0.50*fog;
        col += highlight * mix(u_c2, vec3(1.0), 0.22);
        col += (scan + grain) * 0.14;

        // Vignette
        float vig = smoothstep(1.12, 0.35, r);
        col *= 0.62 + 0.38*vig;

        float a = u_intensity * (0.20 + 0.80*fog);
        gl_FragColor = vec4(col, a);
      }
    `;

    let prog;
    try { prog = createProgram(gl, vsSrc, fsSrc); } catch(e){ return false; }

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    // Fullscreen triangle
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1, -1,
       3, -1,
      -1,  3
    ]), gl.STATIC_DRAW);

    const aPos = gl.getAttribLocation(prog, 'a_pos');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    gl.useProgram(prog);

    state.gl = gl;
    state.prog = prog;
    state.buf = buf;

    const uni = {
      uRes: gl.getUniformLocation(prog, 'u_res'),
      uTime: gl.getUniformLocation(prog, 'u_time'),
      uMouse: gl.getUniformLocation(prog, 'u_mouse'),
      uC1: gl.getUniformLocation(prog, 'u_c1'),
      uC2: gl.getUniformLocation(prog, 'u_c2'),
      uSeed: gl.getUniformLocation(prog, 'u_seed'),
      uIntensity: gl.getUniformLocation(prog, 'u_intensity'),
      uSwirl: gl.getUniformLocation(prog, 'u_swirl'),
      uSpeed: gl.getUniformLocation(prog, 'u_speed'),
      uChroma: gl.getUniformLocation(prog, 'u_chroma'),
    };

    state.uni = uni;

    // Blending: pre-multiplied alpha looks best with screen overlays
    gl.disable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    resizeCanvas();

    return true;
  }

  function stopShader(){
    state.running = false;
    if (state.raf) cancelAnimationFrame(state.raf);
    state.raf = 0;
    try { if (state.canvas) state.canvas.style.display = 'none'; } catch(e) {}
  }

  function updateTargetFromPage(){
    const id = pageId();
    state.seedTarget = hash01(id) * 1.7 + 0.15;
    state.profTarget = pageProfile(id);
  }

  function applyUniforms(now){
    const gl = state.gl;
    if (!gl) return;

    const { c1, c2 } = getAccentRgb();
    const w = Math.max(1, state.canvas.width);
    const h = Math.max(1, state.canvas.height);

    const p = powerMode();

    // Smooth page morph
    state.seed += (state.seedTarget - state.seed) * 0.055;
    state.prof.speed += (state.profTarget.speed - state.prof.speed) * 0.05;
    state.prof.swirl += (state.profTarget.swirl - state.prof.swirl) * 0.05;
    state.prof.chroma += (state.profTarget.chroma - state.prof.chroma) * 0.05;
    state.prof.intensity += (state.profTarget.intensity - state.prof.intensity) * 0.05;

    // Global intensity scaling by power
    let intensity = state.prof.intensity;
    if (p === 'low') intensity *= 0.55;
    else if (p === 'max') intensity *= 1.10;

    const swirl = state.prof.swirl * (p === 'max' ? 1.15 : 1.0);
    const speed = state.prof.speed * (p === 'max' ? 1.10 : 1.0);
    const chroma = state.prof.chroma * (p === 'low' ? 0.35 : (p === 'max' ? 1.15 : 0.90));

    gl.uniform2f(state.uni.uRes, w, h);
    gl.uniform1f(state.uni.uTime, (now || 0) * 0.001);
    gl.uniform2f(state.uni.uMouse, state.mouse.x, state.mouse.y);
    gl.uniform3fv(state.uni.uC1, new Float32Array(c1));
    gl.uniform3fv(state.uni.uC2, new Float32Array(c2));
    gl.uniform1f(state.uni.uSeed, state.seed);
    gl.uniform1f(state.uni.uIntensity, intensity);
    gl.uniform1f(state.uni.uSwirl, swirl);
    gl.uniform1f(state.uni.uSpeed, speed);
    gl.uniform1f(state.uni.uChroma, chroma);
  }

  function fxGuardCheck(dt){
    // compute smoothed fps
    const fps = (dt > 0) ? (1000 / dt) : 60;
    state.fpsAvg = state.fpsAvg * 0.92 + fps * 0.08;

    const p = powerMode();
    if (p === 'low') {
      // no guard in performance mode; already disabled heavy layers
      if (state.fxGuard) {
        state.fxGuard = false;
        try { document.body.removeAttribute('data-fxguard'); } catch(e) {}
      }
      return;
    }

    // guard thresholds
    const lowThresh = (p === 'max') ? 26 : 24;
    const highThresh = (p === 'max') ? 38 : 34;

    if (!state.fxGuard && state.fpsAvg < lowThresh) {
      state.qDown = clamp(state.qDown + 1, 0, 3);
      if (state.qDown >= 2) {
        state.fxGuard = true;
        try { document.body.setAttribute('data-fxguard', '1'); } catch(e) {}
        try { window.dispatchEvent(new CustomEvent('kmu:fxguard', { detail: { on: true } })); } catch(e) {}
      }
    }

    if (state.fxGuard && state.fpsAvg > highThresh) {
      state.qDown = clamp(state.qDown - 1, 0, 3);
      if (state.qDown <= 0) {
        state.fxGuard = false;
        try { document.body.removeAttribute('data-fxguard'); } catch(e) {}
        try { window.dispatchEvent(new CustomEvent('kmu:fxguard', { detail: { on: false } })); } catch(e) {}
      }
    }
  }

  
  // Lightweight FPS guard (for Ultra++ Liquid/3D) — but only when a heavy layer is actually enabled.
  // Previously this ran a permanent requestAnimationFrame loop even on completely static pages.
  // Now it's event-driven + idles via setTimeout when not needed.
  let guardLast = 0;
  let guardRaf = 0;
  let guardTimer = 0;

  function effectivePower(){
    try { return (document.body && document.body.dataset && document.body.dataset.power) ? document.body.dataset.power : 'high'; }
    catch(e){ return 'high'; }
  }

  function ultraDefaultOn(){
    const p = effectivePower();
    // Match Ultra++ smart default: in Max, allow Liquid/3D unless Shader is active.
    if (p === 'max' && !shouldRunShader()) return 'on';
    return 'off';
  }

  function ultraPref(key){
    try{
      const v = (localStorage.getItem(key) || '').toLowerCase();
      if (v === 'on' || v === 'off') return v;
    }catch(e){}
    return ultraDefaultOn();
  }

  function needsGuard(){
    try{
      if (prefersReducedMotion()) return false;
      // Shader loop already calls fxGuardCheck()
      if (state.running) return false;
      if (effectivePower() === 'low') return false;
      return (ultraPref('kmu_liquid') === 'on' || ultraPref('kmu_ambient3d') === 'on');
    }catch(e){
      return false;
    }
  }

  function ensureGuardRunning(){
    try { if (guardTimer) { window.clearTimeout(guardTimer); guardTimer = 0; } } catch(e) {}
    if (guardRaf) return;
    guardLast = performance.now();
    guardRaf = requestAnimationFrame(guardLoop);
  }

  function scheduleIdleGuard(){
    if (guardRaf) return;
    if (guardTimer) return;
    guardTimer = window.setTimeout(() => {
      guardTimer = 0;
      if (needsGuard() && !document.hidden) ensureGuardRunning();
      else scheduleIdleGuard();
    }, 900);
  }

  function guardLoop(now){
    try {
      if (document.hidden || !needsGuard()) {
        guardRaf = 0;
        scheduleIdleGuard();
        return;
      }

      const dt = now - (guardLast || now);
      guardLast = now;
      fxGuardCheck(dt);
    } catch(e) {}
    guardRaf = requestAnimationFrame(guardLoop);
  }
function frame(now){
    if (!state.running) return;
    if (document.hidden) {
      // pause when hidden
      state.lastFrame = now;
      state.raf = requestAnimationFrame(frame);
      return;
    }

    const { fps } = desiredCaps();
    const minDt = 1000 / fps;
    const dt = now - (state.lastFrame || now);

    if (dt < minDt) {
      state.raf = requestAnimationFrame(frame);
      return;
    }

    state.lastFrame = now;

    resizeCanvas();

    try {
      updateTargetFromPage();
      applyUniforms(now);
      state.gl.clearColor(0,0,0,0);
      state.gl.clear(state.gl.COLOR_BUFFER_BIT);
      state.gl.drawArrays(state.gl.TRIANGLES, 0, 3);
    } catch(e) {}

    fxGuardCheck(dt);

    state.raf = requestAnimationFrame(frame);
  }

  function startShader(){
    if (!initGL()) return;
    state.running = true;
    try { state.canvas.style.display = 'block'; } catch(e) {}
    state.lastFrame = performance.now();
    state.raf = requestAnimationFrame(frame);
  }

  function applyShaderEngine(){
    const c = document.getElementById('vcShader');
    if (!c) return;

    const run = shouldRunShader();

    try {
      document.body.dataset.shader = run ? 'on' : 'off';
    } catch(e) {}

    if (!run) {
      stopShader();
      return;
    }

    // If we are in Performance mode, shader still runs but super light.
    if (!state.running) startShader();
  }

  function bindMouse(){
    if (state._mouseBound) return;
    state._mouseBound = true;
    try {
      if (window.matchMedia && !window.matchMedia('(pointer:fine)').matches) return;
    } catch(e) {}

    window.addEventListener('pointermove', (e) => {
      try {
        const x = (e.clientX || 0) / Math.max(1, window.innerWidth);
        const y = (e.clientY || 0) / Math.max(1, window.innerHeight);
        state.mouse.x = clamp(x, 0, 1);
        state.mouse.y = clamp(y, 0, 1);
      } catch(err) {}
    }, { passive: true });
  }

  function bindControls(){
    const pref = getShaderPref();
    syncShaderButtons(pref);

    document.querySelectorAll('.shader-option').forEach(btn => {
      if (btn.dataset.shaderBound === '1') return;
      btn.dataset.shaderBound = '1';
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        const v = normalizeShaderPref(btn.getAttribute('data-shader') || 'auto');
        setShaderPref(v);
        try { window.playSfx && playSfx('click'); } catch(_) {}
      });
    });
  }

  function bindEvents(){
    if (window.__kmuBossFxBound) return;
    window.__kmuBossFxBound = true;

    // Re-apply on theme/power changes
    window.addEventListener('kmu:powerchange', () => {
      // Reset guard quickly when user changes mode
      state.qDown = 0;
      try { document.body.removeAttribute('data-fxguard'); } catch(e) {}
      state.fxGuard = false;
      applyShaderEngine();
      try {
        if (needsGuard() && !document.hidden) ensureGuardRunning();
        else scheduleIdleGuard();
      } catch(e) {}
    }, { passive: true });

    window.addEventListener('kmu:themechange', () => applyShaderEngine(), { passive: true });
    window.addEventListener('kmu:modechange', () => applyShaderEngine(), { passive: true });
    window.addEventListener('kmu:accentchange', () => applyShaderEngine(), { passive: true });
    // When Ultra++ toggles Liquid/3D, restart/idle the guard accordingly.
    window.addEventListener('kmu:ultrachange', () => {
      try {
        if (needsGuard() && !document.hidden) ensureGuardRunning();
        else scheduleIdleGuard();
      } catch(e) {}
    }, { passive: true });
    window.addEventListener('kmu:page', () => {
      // new page morph target
      updateTargetFromPage();
      // tiny burst feels premium
      try { window.dispatchEvent(new CustomEvent('kmu:shaderpulse')); } catch(e) {}
    }, { passive: true });

    window.addEventListener('resize', () => resizeCanvas(), { passive: true });

    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        if (state.running) state.lastFrame = performance.now();
        try {
          if (needsGuard()) ensureGuardRunning();
        } catch(e) {}
      }
    });
  }

  function init(){
    bindMouse();
    bindControls();
    bindEvents();
    applyShaderEngine();
    try {
      if (needsGuard() && !document.hidden) ensureGuardRunning();
      else scheduleIdleGuard();
    } catch(e) {}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }

})();
