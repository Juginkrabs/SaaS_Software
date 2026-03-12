/* ======================================================
   VC Funding Ready — Max Effects Pack
   - WebGL background particles (fallback to 2D)
   - Realtime pulse graph (purely visual)
   Safe: no dependencies, no API calls, no feature impact.
   ====================================================== */

(function(){
  'use strict';

  // Lightweight embed mode (iframes in 3D cockpit): skip heavy GPU loops.
  try {
    if (window.KMU_EMBED || (document.body && document.body.dataset && document.body.dataset.embed === '1')) return;
  } catch (e) {}

  function prefersReducedMotion(){
    try { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch(e){ return false; }
  }

  function clamp(n, a, b){ return Math.max(a, Math.min(b, n)); }

  function getPowerMode(){
    // Prefer resolved mode from app.js (auto may become low on heavy pages).
    try {
      const m = (document.body && document.body.dataset && document.body.dataset.power) ? document.body.dataset.power : '';
      if (m === 'low' || m === 'high' || m === 'max') return m;
    } catch (e) {}

    // Prefer explicit user preference if present.
    try {
      const pref = (localStorage.getItem('kmu_power') || '').toLowerCase();
      if (pref === 'low' || pref === 'high' || pref === 'max') return pref;
    } catch (e) {}

    // Auto: reduce if motion reduced or device likely low-power.
    try {
      const coarse = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
      const cores = navigator.hardwareConcurrency || 8;
      const mem = navigator.deviceMemory || 8;
      if (coarse || cores <= 4 || mem <= 4) return 'low';
    } catch (e) {}

    return prefersReducedMotion() ? 'low' : 'high';
  }

  // Prevent stacking multiple fullscreen background engines.
  // Priority: Shader (boss_fx) > Liquid/3D (ultra_pp) > Particles (this file).
  function shaderIsActive(){
    try{
      const pref = (localStorage.getItem('kmu_shader_bg') || 'auto').toLowerCase();
      if (pref === 'off') return false;
      if (pref === 'on') return true;
      return getPowerMode() === 'max';
    }catch(e){
      return getPowerMode() === 'max';
    }
  }

  function ultraToggle(key){
    try{
      const v = (localStorage.getItem(key) || '').toLowerCase();
      if (v === 'on' || v === 'off') return v;
    }catch(e){}
    // Smart default (matches Ultra++ default): in Max allow it unless Shader is active.
    if (getPowerMode() === 'max' && !shaderIsActive()) return 'on';
    return 'off';
  }

  function setParticlesVisible(on){
    try{
      const c = document.getElementById('vcBg');
      if (!c) return;
      c.style.display = on ? '' : 'none';
    }catch(e){}
  }

  // If another background engine is active, skip particles entirely.
  try{
    if (shaderIsActive()) { setParticlesVisible(false); return; }
    if (ultraToggle('kmu_liquid') === 'on') { setParticlesVisible(false); return; }
    if (ultraToggle('kmu_ambient3d') === 'on') { setParticlesVisible(false); return; }
    setParticlesVisible(true);
  }catch(e){}

  // Pointer interaction (cursor-reactive particles)
  const mouse = { x: 0, y: 0, active: false, t: 0 };
  (function bindMouse(){
    try {
      if (window.matchMedia && !window.matchMedia('(pointer:fine)').matches) return;
      window.addEventListener('pointermove', (e) => {
        const p = getPowerMode();
        const cap = prefersReducedMotion() ? 1 : (p === 'low' ? 1.05 : (p === 'max' ? 1.55 : 1.35));
        const dpr = Math.max(1, Math.min(cap, window.devicePixelRatio || 1));
        mouse.x = (e.clientX || 0) * dpr;
        mouse.y = (e.clientY || 0) * dpr;
        mouse.active = true;
        mouse.t = performance.now();
      }, { passive: true });
      window.addEventListener('pointerleave', () => { mouse.active = false; }, { passive: true });
    } catch (e) {}
  })();

  function cssVar(name, fallback){
    try {
      const v = getComputedStyle(document.body).getPropertyValue(name);
      return (v && v.trim()) ? v.trim() : fallback;
    } catch(e){
      return fallback;
    }
  }

  function hexToRgb(hex){
    const h = (hex || '').trim();
    if (!h) return null;
    let x = h;
    if (x[0] !== '#') return null;
    if (x.length === 4) x = '#' + x[1]+x[1] + x[2]+x[2] + x[3]+x[3];
    if (x.length !== 7) return null;
    const r = parseInt(x.slice(1,3), 16);
    const g = parseInt(x.slice(3,5), 16);
    const b = parseInt(x.slice(5,7), 16);
    if ([r,g,b].some(n => Number.isNaN(n))) return null;
    return [r/255, g/255, b/255];
  }

  function resizeCanvasToDisplaySize(canvas){
    // DPR caps are the biggest performance win for full-screen FX.
    // Keeps it smooth on mid-range GPUs without killing sharpness.
    const power = getPowerMode();
    const dprCap = prefersReducedMotion() ? 1 : (power === 'low' ? 1.05 : (power === 'max' ? 1.55 : 1.35));
    const dpr = Math.max(1, Math.min(dprCap, window.devicePixelRatio || 1));
    const w = Math.max(1, Math.floor(window.innerWidth * dpr));
    const h = Math.max(1, Math.floor(window.innerHeight * dpr));
    if (canvas.width !== w || canvas.height !== h){
      canvas.width = w;
      canvas.height = h;
      canvas.style.width = window.innerWidth + 'px';
      canvas.style.height = window.innerHeight + 'px';
      return true;
    }
    return false;
  }

  /* ---------- WebGL background particles ---------- */
  function createShader(gl, type, src){
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)){
      const msg = gl.getShaderInfoLog(sh);
      gl.deleteShader(sh);
      throw new Error('Shader compile failed: ' + msg);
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
      throw new Error('Program link failed: ' + msg);
    }
    return p;
  }

  function initWebGLParticles(canvas){
    let gl = null;
    try {
      const reduce = prefersReducedMotion();
      const power = getPowerMode();
      gl = canvas.getContext('webgl', {
        alpha: true,
        antialias: (!reduce && power !== 'low'),
        premultipliedAlpha: true,
        powerPreference: (power === 'low') ? 'low-power' : 'high-performance'
      });
    } catch(e){ gl = null; }
    if (!gl) return false;

    const reduce = prefersReducedMotion();
    let power = getPowerMode();
    let running = false;
    try {
      window.addEventListener('kmu:powerchange', () => {
        power = getPowerMode();
        if (!reduce && power !== 'low' && !running) requestAnimationFrame(frame);
      }, { passive: true });
    } catch (e) {}

    const vsSrc = `
      attribute vec2 a_pos;
      attribute float a_size;
      uniform vec2 u_res;
      void main(){
        vec2 clip = (a_pos / u_res) * 2.0 - 1.0;
        gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);
        gl_PointSize = a_size;
      }
    `;

    const fsSrc = `
      precision mediump float;
      uniform vec3 u_col1;
      uniform vec3 u_col2;
      void main(){
        vec2 p = gl_PointCoord * 2.0 - 1.0;
        float d = dot(p, p);
        float a = smoothstep(1.0, 0.0, d);
        vec3 col = mix(u_col1, u_col2, gl_PointCoord.x);
        gl_FragColor = vec4(col, a * 0.22);
      }
    `;

    let program;
    try {
      program = createProgram(gl, vsSrc, fsSrc);
    } catch(e){
      try { gl.getExtension('WEBGL_lose_context')?.loseContext(); } catch(e2) {}
      return false;
    }

    const locPos = gl.getAttribLocation(program, 'a_pos');
    const locSize = gl.getAttribLocation(program, 'a_size');
    const locRes = gl.getUniformLocation(program, 'u_res');
    const locCol1 = gl.getUniformLocation(program, 'u_col1');
    const locCol2 = gl.getUniformLocation(program, 'u_col2');

    const count = reduce ? 30 : (power === 'low' ? 48 : (power === 'max' ? 150 : 110));
    const pos = new Float32Array(count * 2);
    const vel = new Float32Array(count * 2);
    const size = new Float32Array(count);

    function seed(){
      const w = canvas.width;
      const h = canvas.height;
      for (let i = 0; i < count; i++){
        pos[i*2+0] = Math.random() * w;
        pos[i*2+1] = Math.random() * h;
        const sp = reduce ? 0.02 : 0.06;
        vel[i*2+0] = (Math.random() - 0.5) * sp * w * 0.001;
        vel[i*2+1] = (Math.random() - 0.5) * sp * h * 0.001;
        size[i] = (reduce ? 2.0 : 2.5) + Math.random() * (reduce ? 2.0 : 5.0);
      }
    }

    const bufPos = gl.createBuffer();
    const bufSize = gl.createBuffer();

    function resize(){
      resizeCanvasToDisplaySize(canvas);
      gl.viewport(0, 0, canvas.width, canvas.height);
    }

    // Colors from theme accent
    const c1 = hexToRgb(cssVar('--accent', '#e31b23')) || [0.89, 0.11, 0.14];
    const c2 = hexToRgb(cssVar('--accent2', '#8aa2ff')) || [0.54, 0.64, 1.0];

    function frame(){
      if (!document.body || document.body.dataset.vc !== '1') return;
      if (document.hidden){
        running = false;
        return;
      }
      running = true;
      resize();

      const w = canvas.width;
      const h = canvas.height;

      // Cursor-reactive motion (repulsion field)
      const tNow = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
      const mouseActive = (!reduce && power !== 'low' && mouse.active && (tNow - mouse.t) < 1200);
      const R = Math.max(140, Math.min(w, h) * 0.20);
      const R2 = R * R;

      // Update
      for (let i = 0; i < count; i++){
        const ix = i*2;

        if (mouseActive){
          const dx = pos[ix+0] - mouse.x;
          const dy = pos[ix+1] - mouse.y;
          const d2 = dx*dx + dy*dy;
          if (d2 > 4 && d2 < R2){
            const d = Math.sqrt(d2);
            const f = (1 - (d / R)) * 0.018;
            vel[ix+0] += (dx / d) * f;
            vel[ix+1] += (dy / d) * f;
          }
        }

        pos[ix+0] += vel[ix+0];
        pos[ix+1] += vel[ix+1];
        // wrap
        if (pos[ix+0] < -20) pos[ix+0] = w + 20;
        if (pos[ix+0] > w + 20) pos[ix+0] = -20;
        if (pos[ix+1] < -20) pos[ix+1] = h + 20;
        if (pos[ix+1] > h + 20) pos[ix+1] = -20;
      }

      gl.clearColor(0,0,0,0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(program);
      gl.uniform2f(locRes, w, h);
      gl.uniform3f(locCol1, c1[0], c1[1], c1[2]);
      gl.uniform3f(locCol2, c2[0], c2[1], c2[2]);

      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

      // Positions
      gl.bindBuffer(gl.ARRAY_BUFFER, bufPos);
      gl.bufferData(gl.ARRAY_BUFFER, pos, gl.DYNAMIC_DRAW);
      gl.enableVertexAttribArray(locPos);
      gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

      // Sizes
      gl.bindBuffer(gl.ARRAY_BUFFER, bufSize);
      gl.bufferData(gl.ARRAY_BUFFER, size, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(locSize);
      gl.vertexAttribPointer(locSize, 1, gl.FLOAT, false, 0, 0);

      gl.drawArrays(gl.POINTS, 0, count);

      if (!reduce && power !== 'low') requestAnimationFrame(frame);
      else running = false;
    }

    function onThemeChange(){
      const n1 = hexToRgb(cssVar('--accent', '#e31b23'));
      const n2 = hexToRgb(cssVar('--accent2', '#8aa2ff'));
      if (n1) { c1[0]=n1[0]; c1[1]=n1[1]; c1[2]=n1[2]; }
      if (n2) { c2[0]=n2[0]; c2[1]=n2[1]; c2[2]=n2[2]; }
    }

    resize();
    seed();

    window.addEventListener('resize', () => { resize(); }, { passive: true });
    window.addEventListener('kmu:themechange', onThemeChange);
    window.addEventListener('kmu:accentchange', onThemeChange);

    // Pause/resume when tab visibility changes
    try {
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) return;
        power = getPowerMode();
        if (!reduce && power !== 'low' && !running) requestAnimationFrame(frame);
      }, { passive: true });
    } catch (e) {}

    // Run
    if (!reduce && power !== 'low') { running = true; requestAnimationFrame(frame); }
    else { running = false; frame(); }
    return true;
  }

  /* ---------- 2D fallback ---------- */
  function init2DFallback(canvas){
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduce = prefersReducedMotion();
    let power = getPowerMode();
    let running = false;
    try {
      window.addEventListener('kmu:powerchange', () => {
        power = getPowerMode();
        if (!reduce && power !== 'low' && !running) requestAnimationFrame(frame);
      }, { passive: true });
    } catch (e) {}

    const count = reduce ? 24 : (power === 'low' ? 42 : 86);
    const p = [];

    function resize(){
      resizeCanvasToDisplaySize(canvas);
    }

    function seed(){
      p.length = 0;
      const w = canvas.width;
      const h = canvas.height;
      for (let i=0;i<count;i++){
        p.push({
          x: Math.random()*w,
          y: Math.random()*h,
          vx: (Math.random()-0.5) * (reduce ? 0.02 : 0.06) * w * 0.001,
          vy: (Math.random()-0.5) * (reduce ? 0.02 : 0.06) * h * 0.001,
          r: (reduce? 1.5:2.0) + Math.random()*(reduce?2.5:5.5)
        });
      }
    }

    function frame(){
      if (document.hidden){
        running = false;
        return;
      }
      running = true;
      resize();
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0,0,w,h);

      const accent = cssVar('--accent', '#e31b23');
      const accent2 = cssVar('--accent2', '#8aa2ff');

      const tNow = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
      const mouseActive = (!reduce && power !== 'low' && mouse.active && (tNow - mouse.t) < 1200);
      const R = Math.max(140, Math.min(w, h) * 0.20);
      const R2 = R * R;

      ctx.globalCompositeOperation = 'lighter';
      for (const o of p){
        // Cursor-reactive field (repulsion)
        if (mouseActive){
          const dx = o.x - mouse.x;
          const dy = o.y - mouse.y;
          const d2 = dx*dx + dy*dy;
          if (d2 > 9 && d2 < R2){
            const d = Math.sqrt(d2);
            const f = (1 - (d / R)) * 0.020;
            o.vx += (dx / d) * f;
            o.vy += (dy / d) * f;
          }
        }

        o.x += o.vx; o.y += o.vy;
        if (o.x < -20) o.x = w + 20; if (o.x > w + 20) o.x = -20;
        if (o.y < -20) o.y = h + 20; if (o.y > h + 20) o.y = -20;

        const g = ctx.createRadialGradient(o.x,o.y,0,o.x,o.y,o.r*10);
        g.addColorStop(0, accent);
        g.addColorStop(1, 'transparent');
        ctx.fillStyle = g;
        ctx.globalAlpha = 0.10;
        ctx.beginPath();
        ctx.arc(o.x,o.y,o.r*3.5,0,Math.PI*2);
        ctx.fill();

        const g2 = ctx.createRadialGradient(o.x,o.y,0,o.x,o.y,o.r*8);
        g2.addColorStop(0, accent2);
        g2.addColorStop(1, 'transparent');
        ctx.fillStyle = g2;
        ctx.globalAlpha = 0.08;
        ctx.beginPath();
        ctx.arc(o.x,o.y,o.r*2.6,0,Math.PI*2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';

      if (!reduce && power !== 'low') requestAnimationFrame(frame);
      else running = false;
    }

    resize();
    seed();
    window.addEventListener('resize', () => { resize(); }, { passive: true });

    if (!reduce && power !== 'low') { running = true; requestAnimationFrame(frame); }
    else { running = false; frame(); }
  }

  function initBackground(){
    const canvas = document.getElementById('vcBg');
    if (!canvas) return;
    const ok = initWebGLParticles(canvas);
    if (!ok) init2DFallback(canvas);
  }

  /* ---------- Realtime pulse graph (decorative) ---------- */
  function initPulse(){
    const canvas = document.getElementById('vcPulse');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduce = prefersReducedMotion();

    const N = 120;
    const series = new Float32Array(N);
    let t = 0;

    function resize(){
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(1, Math.floor(rect.width * dpr));
      const h = Math.max(1, Math.floor(rect.height * dpr));
      if (canvas.width !== w || canvas.height !== h){
        canvas.width = w;
        canvas.height = h;
      }
    }

    function seed(){
      let v = 0.5;
      for (let i=0;i<N;i++){
        v += (Math.random()-0.5)*0.08;
        v = clamp(v, 0.15, 0.95);
        series[i] = v;
      }
    }

    function draw(){
      resize();
      const w = canvas.width;
      const h = canvas.height;

      const accent = cssVar('--accent', '#e31b23');
      const accent2 = cssVar('--accent2', '#8aa2ff');

      ctx.clearRect(0,0,w,h);

      // Background wash
      const bg = ctx.createLinearGradient(0,0,w,h);
      bg.addColorStop(0, 'rgba(255,255,255,0.02)');
      bg.addColorStop(1, 'rgba(255,255,255,0.00)');
      ctx.fillStyle = bg;
      ctx.fillRect(0,0,w,h);

      // Line
      ctx.lineWidth = Math.max(1, Math.floor(w * 0.002));
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';

      // Underfill
      ctx.beginPath();
      for (let i=0;i<N;i++){
        const x = (i/(N-1))*w;
        const y = (1 - series[i]) * (h*0.86) + h*0.07;
        if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
      }
      ctx.lineTo(w, h);
      ctx.lineTo(0, h);
      ctx.closePath();
      const fill = ctx.createLinearGradient(0,0,0,h);
      fill.addColorStop(0, accent2);
      fill.addColorStop(1, 'transparent');
      ctx.globalAlpha = 0.14;
      ctx.fillStyle = fill;
      ctx.fill();

      // Stroke
      ctx.globalAlpha = 0.85;
      const stroke = ctx.createLinearGradient(0,0,w,0);
      stroke.addColorStop(0, accent);
      stroke.addColorStop(1, accent2);
      ctx.strokeStyle = stroke;
      ctx.beginPath();
      for (let i=0;i<N;i++){
        const x = (i/(N-1))*w;
        const y = (1 - series[i]) * (h*0.86) + h*0.07;
        if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
      }
      ctx.stroke();

      // Glow pass
      ctx.globalCompositeOperation = 'lighter';
      ctx.globalAlpha = 0.12;
      ctx.lineWidth = Math.max(2, Math.floor(w * 0.004));
      ctx.stroke();

      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';
    }

    function tick(){
      if (!document.body || document.body.dataset.vc !== '1') return;
      // shift
      for (let i=0;i<N-1;i++) series[i] = series[i+1];
      // new point (smooth)
      const last = series[N-2];
      const drift = Math.sin(t*0.018) * 0.02 + (Math.random()-0.5)*0.06;
      let v = clamp(last + drift, 0.18, 0.95);
      series[N-1] = v;
      t++;

      draw();
      requestAnimationFrame(tick);
    }

    seed();
    draw();

    window.addEventListener('resize', () => { draw(); }, { passive: true });

    if (!reduce) requestAnimationFrame(tick);
  }

  function init(){
    try {
      const body = document.body;
      if (!body) return;
      if (!body.dataset.vc) body.dataset.vc = '1';
      initBackground();
      initPulse();
    } catch(e) {}
  }

  if (document.readyState === 'loading'){
    window.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
