/* =====================================================
   Ultra++ Pack
   - Liquid / Fluid background (Canvas 2D)
   - Ambient 3D depth scene (Canvas 2D, 3D math + faux DOF/bloom)
   - Split panes (resizable)
   - Keyboard HUD (cheat sheet)
   - Investor Demo Autopilot (F9)
   - Toasts from server flash messages
   - Async Confirm Modal (replaces confirm() usage in templates)
   Safe: no backend calls, no feature removal.
   ===================================================== */

(function(){
  'use strict';

  // Embed mode (iframes in 3D cockpit): keep controls working, but skip heavy FX loops.
  const IS_EMBED = (function(){
    try {
      return !!(window.KMU_EMBED || (document.body && document.body.dataset && document.body.dataset.embed === '1'));
    } catch (e) {
      return false;
    }
  })();

  const LAYOUT_KEY = 'kmu_layout'; // single | split
  const SPLIT_W_KEY = 'kmu_split_w'; // px
  const LIQUID_KEY = 'kmu_liquid'; // on | off
  const AMBIENT3D_KEY = 'kmu_ambient3d'; // on | off
  const HUD_KEY = 'kmu_hud';
  const NOTES_KEY = 'kmu_notes';
  const ACTIVITY_KEY = 'kmu_activity';

  const DEMO_KEY = 'kmu_demo_active';
  const DEMO_STEP_KEY = 'kmu_demo_step';

  const escapeHtml = (typeof window.escapeHtml === "function") ? window.escapeHtml : function(str){
    return (str || "").toString()
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  };

  function prefersReducedMotion(){
    try { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch(e){ return false; }
  }

  function getSaved(key, fallback){
    try {
      const v = localStorage.getItem(key);
      return (v == null || v === '') ? fallback : v;
    } catch(e){
      return fallback;
    }
  }

  function setSaved(key, value){
    try { localStorage.setItem(key, String(value)); } catch(e) {}
  }

  function clamp(n, a, b){ return Math.max(a, Math.min(b, n)); }

  function powerMode(){
    try { return (document.body && document.body.dataset && document.body.dataset.power) ? document.body.dataset.power : 'high'; }
    catch(e){ return 'high'; }
  }

  function isUltra(){
    const p = powerMode();
    return p !== 'low' && !prefersReducedMotion();
  }

  function cssVar(name, fallback){
    try {
      const v = getComputedStyle(document.body).getPropertyValue(name);
      return (v && v.trim()) ? v.trim() : fallback;
    } catch(e){
      return fallback;
    }
  }

  function parseCssColorToRgb(css){
    // returns [0..255]
    const s = String(css||'').trim();
    if (!s) return [255,255,255];
    if (s.startsWith('#')){
      let h = s;
      if (h.length === 4) h = '#' + h[1]+h[1] + h[2]+h[2] + h[3]+h[3];
      if (h.length !== 7) return [255,255,255];
      const r = parseInt(h.slice(1,3),16);
      const g = parseInt(h.slice(3,5),16);
      const b = parseInt(h.slice(5,7),16);
      if ([r,g,b].some(x=>Number.isNaN(x))) return [255,255,255];
      return [r,g,b];
    }
    // rgb(a)
    const m = s.match(/rgba?\(([^)]+)\)/i);
    if (m){
      const parts = m[1].split(',').map(x=>x.trim());
      const r = Number(parts[0]);
      const g = Number(parts[1]);
      const b = Number(parts[2]);
      if ([r,g,b].some(x=>!Number.isFinite(x))) return [255,255,255];
      return [clamp(r,0,255), clamp(g,0,255), clamp(b,0,255)];
    }
    return [255,255,255];
  }

  /* =============================
     Toasts
     ============================= */

  function toastIconFor(cat){
    const c = (cat||'').toLowerCase();
    if (c.includes('success')) return 'bi-check2-circle';
    if (c.includes('danger') || c.includes('error')) return 'bi-exclamation-octagon';
    if (c.includes('warning')) return 'bi-exclamation-triangle';
    return 'bi-info-circle';
  }

  function normalizeCategory(cat){
    const c = (cat||'').toLowerCase();
    if (c.includes('success')) return 'success';
    if (c.includes('danger') || c.includes('error')) return 'danger';
    if (c.includes('warning')) return 'warning';
    return 'info';
  }

  function showToast(message, category, opts){
    opts = opts || {};
    const stack = document.getElementById('kmuToasts');
    if (!stack) return;

    const cat = normalizeCategory(category);
    const ttl = opts.title || (cat === 'success' ? 'Erfolg' : (cat === 'danger' ? 'Fehler' : (cat === 'warning' ? 'Hinweis' : 'Info')));

    const el = document.createElement('div');
    el.className = 'kmu-toast is-' + cat;

    const icon = toastIconFor(cat);
    const safeMsg = (message || '').toString();

    const dur = clamp(Number(opts.duration || 4600), 1400, 12000);

    el.innerHTML = `
      <div class="t-head">
        <div class="t-icon"><i class="bi ${icon}"></i></div>
        <div>
          <div class="t-title">${escapeHtml(ttl)}</div>
        </div>
        <button class="btn btn-sm btn-neo-outline t-close" type="button" aria-label="Close"><i class="bi bi-x-lg"></i></button>
      </div>
      <div class="t-body">${escapeHtml(safeMsg)}</div>
      <div class="t-progress"></div>
    `;

    const prog = el.querySelector('.t-progress');
    const closeBtn = el.querySelector('.t-close');

    const remove = () => {
      try {
        el.style.transition = 'opacity .18s var(--ease-out), transform .18s var(--ease-out)';
        el.style.opacity = '0';
        el.style.transform = 'translateY(6px)';
        setTimeout(() => { try { el.remove(); } catch(e){} }, 220);
      } catch(e) {
        try { el.remove(); } catch(e2){}
      }
    };

    closeBtn && closeBtn.addEventListener('click', (e) => { e.preventDefault(); try { window.playSfx && playSfx('close'); } catch(_){} remove(); });

    stack.appendChild(el);

    // animate progress
    try {
      if (prog){
        prog.animate([{ transform: 'scaleX(1)' }, { transform: 'scaleX(0)' }], { duration: dur, easing: 'linear', fill: 'forwards' });
      }
    } catch(e) {}

    setTimeout(remove, dur);
  }

  function consumeServerAlerts(){
    try {
      const root = document.getElementById('pageRoot') || document;
      const alerts = Array.from(root.querySelectorAll('.alert.alert-dismissible'));
      if (!alerts.length) return;

      alerts.forEach((a) => {
        const classes = a.className || '';
        const m = classes.match(/alert-([a-z]+)/i);
        const cat = m ? m[1] : 'info';
        const msg = (a.childNodes && a.childNodes.length) ? (a.cloneNode(true).textContent || '').trim() : (a.textContent || '').trim();
        if (msg) showToast(msg, cat);
        try { a.remove(); } catch(e) { a.style.display = 'none'; }
      });
    } catch(e) {}
  }

  /* =============================
     Async Confirm Modal
     ============================= */

  function initConfirmModal(){
    if (window.KMU_CONFIRM) return;

    const modalEl = document.getElementById('kmuConfirmModal');
    const titleEl = document.getElementById('kmuConfirmTitle');
    const bodyEl = document.getElementById('kmuConfirmBody');
    const okBtn = document.getElementById('kmuConfirmOk');
    const cancelBtn = document.getElementById('kmuConfirmCancel');

    let bs = null;
    try { if (modalEl && window.bootstrap) bs = bootstrap.Modal.getOrCreateInstance(modalEl, { backdrop: 'static' }); } catch(e) {}

    function ask(message, opts){
      opts = opts || {};

      // Fallback if modal not present
      if (!modalEl || !okBtn || !cancelBtn || !window.bootstrap || !bs){
        return Promise.resolve(window.confirm(String(message || 'Bestätigen?')));
      }

      return new Promise((resolve) => {
        const ttl = opts.title || 'Bestätigen';
        const okText = opts.okText || 'OK';
        const cancelText = opts.cancelText || 'Abbrechen';

        if (titleEl) titleEl.textContent = ttl;
        if (bodyEl) bodyEl.textContent = String(message || '');
        okBtn.textContent = okText;
        cancelBtn.textContent = cancelText;

        // styling by kind
        const kind = (opts.kind || '').toLowerCase();
        okBtn.classList.remove('btn-danger', 'btn-warning', 'btn-neo');
        if (kind === 'danger') okBtn.classList.add('btn-danger');
        else if (kind === 'warning') okBtn.classList.add('btn-warning');
        else okBtn.classList.add('btn-neo');

        let done = false;
        const finish = (val) => {
          if (done) return;
          done = true;
          try { bs.hide(); } catch(e) {}
          resolve(!!val);
        };

        const onOk = (e) => { e.preventDefault(); try { window.playSfx && playSfx('click'); } catch(_){} finish(true); };
        const onCancel = (e) => { e.preventDefault(); try { window.playSfx && playSfx('close'); } catch(_){} finish(false); };

        okBtn.addEventListener('click', onOk, { once: true });
        cancelBtn.addEventListener('click', onCancel, { once: true });
        modalEl.addEventListener('hidden.bs.modal', () => finish(false), { once: true });

        try { window.playSfx && playSfx('open'); } catch(_){}
        bs.show();
      });
    }

    window.KMU_CONFIRM = { ask };
  }

  /* =============================
     Split panes
     ============================= */

  function applySplitWidth(px){
    const v = clamp(Number(px || 380), 280, Math.min(720, Math.floor(window.innerWidth * 0.7)));
    document.documentElement.style.setProperty('--split-secondary', v + 'px');
    setSaved(SPLIT_W_KEY, String(v));
  }

  function setLayout(mode){
    const m = (mode === 'split') ? 'split' : 'single';
    try { document.body.dataset.layout = (m === 'split') ? 'split' : ''; } catch(e) {}
    setSaved(LAYOUT_KEY, m);

    // accessibility: update resizer focusability
    const r = document.getElementById('kmuSplitResizer');
    if (r){
      r.tabIndex = (m === 'split') ? 0 : -1;
    }
  }

  function toggleLayout(){
    const cur = getSaved(LAYOUT_KEY, 'single');
    setLayout(cur === 'split' ? 'single' : 'split');
    try { window.playSfx && playSfx('click'); } catch(_){}
  }



  function syncLayoutButtons(){
    try {
      const cur = getSaved(LAYOUT_KEY, 'single');
      document.querySelectorAll('.layout-option').forEach(btn => {
        const v = (btn.getAttribute('data-layout') || 'single');
        const on = (v === cur);
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-current', on ? 'true' : 'false');
      });
    } catch(e) {}
  }

  function syncUltraToggles(){
    try {
      const liq = (getSaved(LIQUID_KEY, 'on') || 'on').toLowerCase();
      document.querySelectorAll('.liquid-option').forEach(btn => {
        const v = (btn.getAttribute('data-liquid') || 'off').toLowerCase();
        const on = (v === liq);
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-current', on ? 'true' : 'false');
      });

      const amb = (getSaved(AMBIENT3D_KEY, 'on') || 'on').toLowerCase();
      document.querySelectorAll('.ambient3d-option').forEach(btn => {
        const v = (btn.getAttribute('data-ambient3d') || 'off').toLowerCase();
        const on = (v === amb);
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-current', on ? 'true' : 'false');
      });
    } catch(e) {}
  }

  function initSplitPanes(){
    const root = document.getElementById('kmuSplitRoot');
    const resizer = document.getElementById('kmuSplitResizer');
    const closeBtn = document.querySelector('[data-split-close]');
    if (!root || !resizer) return;

    // initial state
    const savedLayout = getSaved(LAYOUT_KEY, 'single');
    setLayout(savedLayout);

    syncLayoutButtons();
    syncUltraToggles();

    document.querySelectorAll('.layout-option').forEach((btn) => {
      if (btn.dataset.boundLayout === '1') return;
      btn.dataset.boundLayout = '1';
      btn.addEventListener('click', () => {
        const v = btn.getAttribute('data-layout') || 'single';
        setLayout(v);
        try { window.playSfx && playSfx('click'); } catch(_){}
      });
    });

    document.querySelectorAll('.liquid-option').forEach((btn) => {
      if (btn.dataset.boundLiquid === '1') return;
      btn.dataset.boundLiquid = '1';
      btn.addEventListener('click', () => {
        const v = (btn.getAttribute('data-liquid') || 'off').toLowerCase();
        setSaved(LIQUID_KEY, v);
        syncUltraToggles();
        try { const c = document.getElementById('vcFluid'); if (c) c.dataset.bound = '0'; } catch(e) {}
        try { if (!IS_EMBED) initLiquid(); } catch(e) {}
      });
    });

    document.querySelectorAll('.ambient3d-option').forEach((btn) => {
      if (btn.dataset.boundA3d === '1') return;
      btn.dataset.boundA3d = '1';
      btn.addEventListener('click', () => {
        const v = (btn.getAttribute('data-ambient3d') || 'off').toLowerCase();
        setSaved(AMBIENT3D_KEY, v);
        syncUltraToggles();
        try { const c = document.getElementById('vc3dScene'); if (c) c.dataset.bound = '0'; } catch(e) {}
        try { if (!IS_EMBED) initAmbient3D(); } catch(e) {}
      });
    });

    const wSaved = Number(getSaved(SPLIT_W_KEY, '380'));
    if (Number.isFinite(wSaved)) applySplitWidth(wSaved);

    // notes
    const notes = document.getElementById('kmuNotes');
    if (notes && !notes.dataset.bound){
      notes.dataset.bound = '1';
      try { notes.value = getSaved(NOTES_KEY, ''); } catch(e) {}
      notes.addEventListener('input', () => setSaved(NOTES_KEY, notes.value || ''), { passive: true });
    }

    // tab switch
    document.querySelectorAll('[data-inspector-tab]').forEach((btn) => {
      if (btn.dataset.boundTab === '1') return;
      btn.dataset.boundTab = '1';
      btn.addEventListener('click', () => {
        const tab = btn.getAttribute('data-inspector-tab');
        document.querySelectorAll('[data-inspector-tab]').forEach(b => {
          const on = b === btn;
          b.classList.toggle('active', on);
          b.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        document.querySelectorAll('[data-inspector-pane]').forEach(p => {
          p.hidden = (p.getAttribute('data-inspector-pane') !== tab);
        });
        try { window.playSfx && playSfx('click'); } catch(_){}
      });
    });

    // close button
    if (closeBtn && !closeBtn.dataset.bound){
      closeBtn.dataset.bound = '1';
      closeBtn.addEventListener('click', () => setLayout('single'));
    }

    // Inspector buttons
    document.querySelectorAll('[data-hud-toggle]').forEach((b) => {
      if (b.dataset.boundHud === '1') return;
      b.dataset.boundHud = '1';
      b.addEventListener('click', () => toggleHud(true));
    });
    document.querySelectorAll('[data-demo-toggle]').forEach((b) => {
      if (b.dataset.boundDemo === '1') return;
      b.dataset.boundDemo = '1';
      b.addEventListener('click', () => demoToggle());
    });

    // resizer drag
    if (resizer.dataset.bound !== '1'){
      resizer.dataset.bound = '1';
      let dragging = false;
      let startX = 0;
      let startW = 380;

      const onMove = (e) => {
        if (!dragging) return;
        const dx = (e.clientX || 0) - startX;
        applySplitWidth(startW - dx);
      };
      const onUp = () => {
        if (!dragging) return;
        dragging = false;
        document.body.classList.remove('is-resizing');
        window.removeEventListener('pointermove', onMove, true);
        window.removeEventListener('pointerup', onUp, true);
      };

      resizer.addEventListener('pointerdown', (e) => {
        if (getSaved(LAYOUT_KEY, 'single') !== 'split') return;
        dragging = true;
        startX = e.clientX || 0;
        const cur = getComputedStyle(document.documentElement).getPropertyValue('--split-secondary').trim();
        const n = Number(cur.replace('px',''));
        startW = Number.isFinite(n) ? n : 380;
        document.body.classList.add('is-resizing');
        window.addEventListener('pointermove', onMove, true);
        window.addEventListener('pointerup', onUp, true);
        try { resizer.setPointerCapture && resizer.setPointerCapture(e.pointerId); } catch(_){}
        e.preventDefault();
      });

      // keyboard resize
      resizer.addEventListener('keydown', (e) => {
        if (getSaved(LAYOUT_KEY, 'single') !== 'split') return;
        const step = (e.shiftKey ? 24 : 12);
        if (e.key === 'ArrowLeft'){
          e.preventDefault();
          const cur = Number(getComputedStyle(document.documentElement).getPropertyValue('--split-secondary').replace('px','')) || 380;
          applySplitWidth(cur + step);
        }
        if (e.key === 'ArrowRight'){
          e.preventDefault();
          const cur = Number(getComputedStyle(document.documentElement).getPropertyValue('--split-secondary').replace('px','')) || 380;
          applySplitWidth(cur - step);
        }
      });
    }

    // Save small activity log (local)
    try { logActivity('Page: ' + (document.body?.dataset?.page || document.title || '')); } catch(e) {}
    renderActivity();
  }

  function logActivity(line){
    try {
      const arr = JSON.parse(getSaved(ACTIVITY_KEY, '[]'));
      const ts = new Date();
      const stamp = ts.toLocaleString('de-DE', { hour: '2-digit', minute: '2-digit' });
      arr.unshift({ t: stamp, m: String(line||'') });
      while (arr.length > 25) arr.pop();
      setSaved(ACTIVITY_KEY, JSON.stringify(arr));
    } catch(e) {}
  }

  function renderActivity(){
    const el = document.getElementById('kmuActivityLog');
    if (!el) return;
    try {
      const arr = JSON.parse(getSaved(ACTIVITY_KEY, '[]'));
      if (!Array.isArray(arr) || !arr.length){
        el.innerHTML = '<div class="text-muted small">Noch keine Einträge.</div>';
        return;
      }
      el.innerHTML = arr.slice(0, 12).map(x => `<div class="d-flex justify-content-between gap-2 small"><span class="text-muted">${escapeHtml(x.t)}</span><span>${escapeHtml(x.m)}</span></div>`).join('');
    } catch(e){
      el.innerHTML = '<div class="text-muted small">—</div>';
    }
  }

  /* =============================
     HUD
     ============================= */

  function buildHudItems(){
    return [
      { k: 'Ctrl + K', label: 'Command Palette', desc: 'Schnellnavigation + Aktionen' },
      { k: '/', label: 'Suche', desc: 'Global Search fokussieren' },
      { k: 'F9', label: 'Investor Demo', desc: 'Autopilot Pitch‑Modus starten/stoppen' },
      { k: '?', label: 'Shortcuts HUD', desc: 'Cheat‑Sheet Overlay (auch Alt halten)' },
      { k: 'Ctrl + \\', label: 'Split‑Pane', desc: 'Terminal‑Layout toggeln' },
      { k: 'Esc', label: 'Close', desc: 'HUD/Demo schließen' },
      { k: 'Alt (hold)', label: 'HUD Peek', desc: 'Kurzer Blick ohne togglen' },
      { k: 'Shift + Pfeile', label: 'Resize Split', desc: 'Split‑Pane schneller ziehen' }
    ];
  }

  function renderHud(){
    const grid = document.getElementById('kmuHudGrid');
    if (!grid) return;
    const items = buildHudItems();
    grid.innerHTML = items.map(it => {
      const parts = String(it.k).split('+').map(s => s.trim());
      const keys = parts.map(p => `<span class="kbd">${escapeHtml(p)}</span>`).join(' <span class="text-muted">+</span> ');
      return `<div class="hud-item"><div class="label">${escapeHtml(it.label)}</div><div class="desc">${keys}<div class="mt-2 text-muted small">${escapeHtml(it.desc)}</div></div></div>`;
    }).join('');
  }

  function hudEl(){ return document.getElementById('kmuHud'); }

  function setHudOpen(open){
    const el = hudEl();
    if (!el) return;
    el.classList.toggle('is-open', !!open);
    el.setAttribute('aria-hidden', open ? 'false' : 'true');
    setSaved(HUD_KEY, open ? '1' : '0');
  }

  function toggleHud(forceOpen){
    const el = hudEl();
    if (!el) return;
    const open = el.classList.contains('is-open');
    setHudOpen(forceOpen ? true : !open);
    try { window.playSfx && playSfx(open ? 'close' : 'open'); } catch(_){}
  }

  function initHud(){
    const el = hudEl();
    if (!el) return;

    if (!el.dataset.bound){
      el.dataset.bound = '1';
      renderHud();

      el.addEventListener('click', (e) => {
        const close = e.target && e.target.closest ? e.target.closest('[data-hud-close]') : null;
        if (!close) return;
        e.preventDefault();
        setHudOpen(false);
        try { window.playSfx && playSfx('close'); } catch(_){}
      });

      // Esc closes
      window.addEventListener('keydown', (e) => {
        if (e.key === 'Escape'){
          const open = el.classList.contains('is-open');
          if (open){ setHudOpen(false); }
        }
      });

      // Keyboard shortcuts
      let altPeek = false;
      window.addEventListener('keydown', (e) => {
        const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
        const typing = tag === 'input' || tag === 'textarea' || (e.target && e.target.isContentEditable);
        if (typing) return;

        // '?' toggles
        if (e.key === '?' || (e.shiftKey && e.key === '/')){
          e.preventDefault();
          toggleHud(false);
        }

        // Ctrl+\\ toggles split
        if ((e.ctrlKey || e.metaKey) && (e.key === '\\')){
          e.preventDefault();
          toggleLayout();
        }

        // Alt peek
        if (e.key === 'Alt' && !altPeek){
          altPeek = true;
          if (!el.classList.contains('is-open')){
            el.classList.add('is-open');
            el.setAttribute('aria-hidden','false');
            el.dataset.peek = '1';
          }
        }

        // F9 demo
        if (e.key === 'F9'){
          e.preventDefault();
          demoToggle();
        }
      }, { capture: true });

      window.addEventListener('keyup', (e) => {
        if (e.key === 'Alt'){
          if (el.dataset.peek === '1'){
            el.dataset.peek = '';
            el.classList.remove('is-open');
            el.setAttribute('aria-hidden','true');
          }
          altPeek = false;
        }
      }, { capture: true });

      // restore
      if (getSaved(HUD_KEY, '0') === '1'){
        setHudOpen(true);
      }
    }

    // Expose for Command Palette
    window.KMU_TOGGLE_HUD = () => toggleHud(false);
    window.KMU_TOGGLE_SPLIT = () => toggleLayout();
  }

  /* =============================
     Liquid background (Canvas 2D)
     ============================= */

  function initLiquid(){
    const canvas = document.getElementById('vcFluid');
    if (!canvas) return;

    // Disable in performance
    if (!isUltra()) return;

    // User pref
    const pref = (getSaved(LIQUID_KEY, 'on') || 'on').toLowerCase();
    if (pref === 'off') return;

    // Stop previous instance if any (prevents duplicate RAF loops after shell swaps)
    try { if (window.__kmuLiquid && typeof window.__kmuLiquid.stop === 'function') window.__kmuLiquid.stop(); } catch(e) {}

    if (canvas.dataset.bound === '1') return;
    canvas.dataset.bound = '1';

    const ctx = canvas.getContext('2d', { alpha: true, desynchronized: true });
    if (!ctx) return;

    // Render into a smaller buffer and upscale — huge perf win vs. full-res blur filters.
    const buf = document.createElement('canvas');
    const bctx = buf.getContext('2d', { alpha: true, desynchronized: true });
    if (!bctx) return;

    // Quality ladder (auto-throttles if frame cost spikes)
    const PROFILES = [
      { fps: 24, scale: 0.52, blobs: 9, drift: 0.85 },
      { fps: 30, scale: 0.62, blobs: 12, drift: 0.95 },
      { fps: 45, scale: 0.72, blobs: 16, drift: 1.05 }
    ];
    let q = 2; // start high
    let slow = 0, fast = 0;

    const a1 = parseCssColorToRgb(cssVar('--accent', '#e31b23'));
    const a2 = parseCssColorToRgb(cssVar('--accent2', '#8aa2ff'));

    function rand(a,b){ return a + Math.random()*(b-a); }

    // Pre-seed max blobs; we only render first N based on profile.
    const blobs = [];
    const BMAX = 18;

    let W=1, H=1, DPR=1, BW=1, BH=1, SCALE=1;
    function dprCap(){
      // Background FX doesn't need full DPR; cap keeps it smooth.
      return (powerMode() === 'high') ? 1.35 : 1.20;
    }

    function resize(){
      const dpr = Math.max(1, Math.min(dprCap(), window.devicePixelRatio || 1));
      const w = Math.max(1, Math.floor(window.innerWidth * dpr));
      const h = Math.max(1, Math.floor(window.innerHeight * dpr));
      if (canvas.width !== w || canvas.height !== h){
        canvas.width = w; canvas.height = h;
        canvas.style.width = window.innerWidth + 'px';
        canvas.style.height = window.innerHeight + 'px';
      }
      const prof = PROFILES[q];
      const bw = Math.max(1, Math.floor(w * prof.scale));
      const bh = Math.max(1, Math.floor(h * prof.scale));
      if (buf.width !== bw || buf.height !== bh){
        buf.width = bw; buf.height = bh;
      }
      W=w; H=h; DPR=dpr; BW=bw; BH=bh; SCALE=prof.scale;
    }

    resize();

    for (let i=0;i<BMAX;i++){
      blobs.push({
        x: rand(0, BW),
        y: rand(0, BH),
        r: rand(90, 260),
        vx: rand(-0.22,0.22),
        vy: rand(-0.22,0.22),
        c: (i%2===0)?a1:a2
      });
    }

    let mouse = { x: BW*0.5, y: BH*0.45, active: false, t: 0 };
    const onMove = (e) => {
      mouse.x = (e.clientX || 0) * DPR * SCALE;
      mouse.y = (e.clientY || 0) * DPR * SCALE;
      mouse.active = true;
      mouse.t = performance.now();
    };
    const onLeave = () => { mouse.active = false; };
    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerleave', onLeave, { passive: true });

    let running = true;
    let paused = false;
    let last = performance.now();
    let lastDraw = 0;

    function adapt(drawCost){
      // Hysteresis: drop quality fast, raise slowly.
      if (drawCost > 10){ slow++; fast = 0; }
      else if (drawCost < 6){ fast++; slow = 0; }
      else { slow = 0; fast = 0; }

      if (slow > 12 && q > 0){ q--; slow = 0; }
      if (fast > 120 && q < 2){ q++; fast = 0; }
    }

    const stop = () => {
      running = false;
      try { window.removeEventListener('pointermove', onMove); } catch(e) {}
      try { window.removeEventListener('pointerleave', onLeave); } catch(e) {}
      try { document.removeEventListener('visibilitychange', onVis); } catch(e) {}
      try { canvas.dataset.bound = '0'; } catch(e) {}
      try { ctx.clearRect(0,0,canvas.width,canvas.height); } catch(e) {}
    };

    function onVis(){
      if (!running) return;
      if (document.hidden) return;
      if (paused){
        paused = false;
        last = performance.now();
        lastDraw = 0;
        requestAnimationFrame(frame);
      }
    }
    document.addEventListener('visibilitychange', onVis, { passive: true });

    function frame(now){
      if (!running) return;
      if (document.hidden){ paused = true; return; }
      if (!document.body || (document.body.dataset && document.body.dataset.power === 'low')){ stop(); return; }

      const prof = PROFILES[q];
      const interval = 1000 / prof.fps;
      if (now - lastDraw < interval){ requestAnimationFrame(frame); return; }
      lastDraw = now;

      const dt = Math.min(40, now - last);
      last = now;

      resize();

      const t0 = performance.now();

      // Draw into buffer (smaller res)
      bctx.clearRect(0,0,BW,BH);
      bctx.globalCompositeOperation = 'source-over';
      bctx.fillStyle = 'rgba(0,0,0,0.12)';
      bctx.fillRect(0,0,BW,BH);

      bctx.globalCompositeOperation = 'lighter';

      const k = dt / 16.67;
      const n = Math.min(BMAX, prof.blobs);
      const mouseActive = mouse.active && ((performance.now() - mouse.t) < 1100);

      for (let i=0;i<n;i++){
        const b = blobs[i];
        // motion
        b.x += b.vx * k;
        b.y += b.vy * k;

        // drift
        const drift = prof.drift;
        b.vx += Math.sin((now*0.00018)+(i*1.7)) * 0.0016 * drift;
        b.vy += Math.cos((now*0.00016)+(i*1.3)) * 0.0016 * drift;
        b.vx = clamp(b.vx, -0.34, 0.34);
        b.vy = clamp(b.vy, -0.34, 0.34);

        // wrap
        if (b.x < -b.r) b.x = BW + b.r;
        if (b.x > BW + b.r) b.x = -b.r;
        if (b.y < -b.r) b.y = BH + b.r;
        if (b.y > BH + b.r) b.y = -b.r;

        // mouse attract (cheap + subtle)
        if (mouseActive){
          const dx = mouse.x - b.x;
          const dy = mouse.y - b.y;
          const d2 = dx*dx + dy*dy;
          const pull = 1 / (1 + d2 / 160000);
          b.x += dx * pull * 0.00055 * dt;
          b.y += dy * pull * 0.00055 * dt;
        }

        const col = b.c;
        const g = bctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, b.r);
        g.addColorStop(0, `rgba(${col[0]},${col[1]},${col[2]},0.30)`);
        g.addColorStop(1, `rgba(${col[0]},${col[1]},${col[2]},0.00)`);
        bctx.fillStyle = g;
        bctx.beginPath();
        bctx.arc(b.x, b.y, b.r, 0, Math.PI*2);
        bctx.fill();
      }

      // Composite to full canvas (upscale + 2nd pass for glow without blur filters)
      ctx.clearRect(0,0,W,H);
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 0.90;
      ctx.drawImage(buf, 0, 0, W, H);
      ctx.globalAlpha = 0.33;
      ctx.drawImage(buf, -W*0.01, -H*0.01, W*1.02, H*1.02);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';

      const cost = performance.now() - t0;
      adapt(cost);

      requestAnimationFrame(frame);
    }

    window.__kmuLiquid = { stop };
    requestAnimationFrame(frame);

    window.addEventListener('kmu:powerchange', () => {
      // If user switches to performance, stop drawing.
      if (powerMode() === 'low') stop();
    }, { passive: true });
  }

  /* =============================
     Ambient 3D scene (Canvas 2D)
     ============================= */

  function initAmbient3D(){
    const canvas = document.getElementById('vc3dScene');
    if (!canvas) return;
    if (!isUltra()) return;

    const pref = (getSaved(AMBIENT3D_KEY, 'on') || 'on').toLowerCase();
    if (pref === 'off') return;

    // Stop previous instance if any (prevents duplicate RAF loops after shell swaps)
    try { if (window.__kmuAmbient3D && typeof window.__kmuAmbient3D.stop === 'function') window.__kmuAmbient3D.stop(); } catch(e) {}

    if (canvas.dataset.bound === '1') return;
    canvas.dataset.bound = '1';

    const ctx = canvas.getContext('2d', { alpha: true, desynchronized: true });
    if (!ctx) return;

    // Render into a smaller buffer and upscale (keeps the look, saves tons of GPU)
    const buf = document.createElement('canvas');
    const bctx = buf.getContext('2d', { alpha: true, desynchronized: true });
    if (!bctx) return;

    const PROFILES = [
      { fps: 18, scale: 0.55, panels: 8 },
      { fps: 26, scale: 0.65, panels: 11 },
      { fps: 36, scale: 0.75, panels: 14 }
    ];
    let q = 2;
    let slow = 0, fast = 0;

    function dprCap(){ return (powerMode() === 'high') ? 1.35 : 1.20; }

    let W=1, H=1, DPR=1, BW=1, BH=1, SCALE=1;
    function resize(){
      const dpr = Math.max(1, Math.min(dprCap(), window.devicePixelRatio || 1));
      const w = Math.max(1, Math.floor(window.innerWidth * dpr));
      const h = Math.max(1, Math.floor(window.innerHeight * dpr));
      if (canvas.width !== w || canvas.height !== h){
        canvas.width = w; canvas.height = h;
        canvas.style.width = window.innerWidth + 'px';
        canvas.style.height = window.innerHeight + 'px';
      }
      const prof = PROFILES[q];
      const bw = Math.max(1, Math.floor(w * prof.scale));
      const bh = Math.max(1, Math.floor(h * prof.scale));
      if (buf.width !== bw || buf.height !== bh){
        buf.width = bw; buf.height = bh;
      }
      W=w; H=h; DPR=dpr; BW=bw; BH=bh; SCALE=prof.scale;
    }

    resize();

    const accent = parseCssColorToRgb(cssVar('--accent', '#e31b23'));
    const accent2 = parseCssColorToRgb(cssVar('--accent2', '#8aa2ff'));

    // Camera
    let cam = { rx: 0, ry: 0, fov: 520 * DPR };
    let mouse = { x: 0.5, y: 0.45 };
    const onMove = (e) => {
      mouse.x = (e.clientX || 0) / Math.max(1, window.innerWidth);
      mouse.y = (e.clientY || 0) / Math.max(1, window.innerHeight);
    };
    window.addEventListener('pointermove', onMove, { passive: true });

    function rand(a,b){ return a + Math.random()*(b-a); }

    // Glass panels in 3D (max pool; we render first N)
    const panels = [];
    const NMAX = 16;
    for (let i=0;i<NMAX;i++){
      panels.push({
        x: rand(-1.6, 1.6),
        y: rand(-1.0, 1.0),
        z: rand(0.45, 3.2),
        w: rand(0.32, 0.92),
        h: rand(0.20, 0.62),
        rz: rand(-0.25, 0.25),
        spin: rand(-0.006, 0.006),
        hue: (i%2===0) ? accent : accent2
      });
    }

    function project(pt){
      // rotation around y and x
      const cy = Math.cos(cam.ry), sy = Math.sin(cam.ry);
      const cx = Math.cos(cam.rx), sx = Math.sin(cam.rx);

      let x = pt.x;
      let y = pt.y;
      let z = pt.z;

      const x1 = x*cy + z*sy;
      const z1 = -x*sy + z*cy;
      x = x1; z = z1;

      const y1 = y*cx - z*sx;
      const z2 = y*sx + z*cx;
      y = y1; z = z2;

      const fov = cam.fov;
      const scale = fov / (fov + z*420*DPR);
      const sxp = (BW*0.5) + x * (BW*0.32) * scale;
      const syp = (BH*0.5) + y * (BH*0.32) * scale;
      return { x: sxp, y: syp, s: scale, z };
    }

    function roundRectPath(ctx, x,y,w,h,r){
      const rr = Math.max(0, Math.min(r, Math.min(w,h)*0.5));
      ctx.beginPath();
      ctx.moveTo(x+rr, y);
      ctx.arcTo(x+w, y, x+w, y+h, rr);
      ctx.arcTo(x+w, y+h, x, y+h, rr);
      ctx.arcTo(x, y+h, x, y, rr);
      ctx.arcTo(x, y, x+w, y, rr);
      ctx.closePath();
    }
    function roundRectFill(ctx,x,y,w,h,r){ roundRectPath(ctx,x,y,w,h,r); ctx.fill(); }
    function roundRectStroke(ctx,x,y,w,h,r){ roundRectPath(ctx,x,y,w,h,r); ctx.stroke(); }

    function drawPanel(p){
      const pr = project(p);
      const ww = p.w * (BW*0.34) * pr.s;
      const hh = p.h * (BH*0.34) * pr.s;

      // Depth -> opacity (cheap DOF feel without blur filters)
      const depth = clamp((p.z - 0.45) / 3.2, 0, 1);
      const glassA = 0.28 + (1 - depth) * 0.18;
      const edgeA = 0.18 + (1 - depth) * 0.12;

      bctx.save();
      bctx.translate(pr.x, pr.y);
      bctx.rotate(p.rz);

      // Additive halo
      bctx.globalCompositeOperation = 'lighter';
      bctx.globalAlpha = 0.10 + (1 - depth) * 0.08;
      bctx.fillStyle = `rgba(${p.hue[0]},${p.hue[1]},${p.hue[2]},0.55)`;
      roundRectFill(bctx, -ww*0.53, -hh*0.53, ww*1.06, hh*1.06, 18*pr.s);

      // Glass body
      bctx.globalCompositeOperation = 'source-over';
      bctx.globalAlpha = glassA;
      const g = bctx.createLinearGradient(-ww*0.6, -hh*0.6, ww*0.7, hh*0.7);
      g.addColorStop(0, 'rgba(255,255,255,0.24)');
      g.addColorStop(0.45, 'rgba(255,255,255,0.10)');
      g.addColorStop(1, 'rgba(255,255,255,0.00)');
      bctx.fillStyle = g;
      roundRectFill(bctx, -ww*0.5, -hh*0.5, ww, hh, 16*pr.s);

      // Edge
      bctx.globalAlpha = edgeA;
      bctx.strokeStyle = `rgba(${p.hue[0]},${p.hue[1]},${p.hue[2]},0.44)`;
      bctx.lineWidth = Math.max(1, 1.0 * pr.s * DPR);
      roundRectStroke(bctx, -ww*0.5, -hh*0.5, ww, hh, 16*pr.s);

      bctx.restore();
      bctx.globalAlpha = 1;
    }

    function adapt(drawCost){
      if (drawCost > 9){ slow++; fast = 0; }
      else if (drawCost < 5){ fast++; slow = 0; }
      else { slow = 0; fast = 0; }

      if (slow > 12 && q > 0){ q--; slow = 0; }
      if (fast > 140 && q < 2){ q++; fast = 0; }
    }

    let running = true;
    let paused = false;
    let last = performance.now();
    let lastDraw = 0;

    const stop = () => {
      running = false;
      try { window.removeEventListener('pointermove', onMove); } catch(e) {}
      try { document.removeEventListener('visibilitychange', onVis); } catch(e) {}
      try { canvas.dataset.bound = '0'; } catch(e) {}
      try { ctx.clearRect(0,0,canvas.width,canvas.height); } catch(e) {}
    };

    function onVis(){
      if (!running) return;
      if (document.hidden) return;
      if (paused){
        paused = false;
        last = performance.now();
        lastDraw = 0;
        requestAnimationFrame(frame);
      }
    }
    document.addEventListener('visibilitychange', onVis, { passive: true });

    function frame(now){
      if (!running) return;
      if (document.hidden){ paused = true; return; }
      if (!document.body || (document.body.dataset && document.body.dataset.power === 'low')){ stop(); return; }

      const prof = PROFILES[q];
      const interval = 1000 / prof.fps;
      if (now - lastDraw < interval){ requestAnimationFrame(frame); return; }
      lastDraw = now;

      const dt = Math.min(40, now - last);
      last = now;

      resize();
      cam.fov = 520 * DPR;

      // camera parallax
      const tx = (mouse.y - 0.5) * 0.32;
      const ty = (mouse.x - 0.5) * 0.42;
      cam.rx += (tx - cam.rx) * 0.05;
      cam.ry += (ty - cam.ry) * 0.05;

      const t0 = performance.now();

      // Clear buffer
      bctx.clearRect(0,0,BW,BH);

      // Update panels (slow drift)
      const k = dt / 16.67;
      for (let i=0;i<panels.length;i++){
        const p = panels[i];
        p.rz += p.spin * k;
        p.x += Math.sin((now*0.00012) + p.z*2.4) * 0.00055 * k;
        p.y += Math.cos((now*0.00011) + p.z*2.1) * 0.00048 * k;
      }

      // Depth sort: far first
      const sorted = panels.slice().sort((a,b)=>b.z-a.z);
      for (let i=0;i<Math.min(sorted.length, prof.panels);i++) drawPanel(sorted[i]);

      // Composite to full canvas (upscale + glow pass)
      ctx.clearRect(0,0,W,H);

      // Subtle vignette (full res, cheap)
      const vg = ctx.createRadialGradient(W*0.5, H*0.5, 0, W*0.5, H*0.5, Math.max(W,H)*0.65);
      vg.addColorStop(0, 'rgba(0,0,0,0.00)');
      vg.addColorStop(1, 'rgba(0,0,0,0.24)');
      ctx.fillStyle = vg;
      ctx.fillRect(0,0,W,H);

      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 0.88;
      ctx.drawImage(buf, 0, 0, W, H);
      ctx.globalAlpha = 0.22;
      ctx.drawImage(buf, -W*0.008, -H*0.008, W*1.016, H*1.016);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';

      const cost = performance.now() - t0;
      adapt(cost);

      requestAnimationFrame(frame);
    }

    window.__kmuAmbient3D = { stop };
    requestAnimationFrame(frame);

    window.addEventListener('kmu:powerchange', () => {
      if (powerMode() === 'low') stop();
    }, { passive: true });

    // Re-color on theme changes
    window.addEventListener('kmu:accentchange', () => {
      // stop + restart on next init to pick up new colors
      try { stop(); } catch(e) {}
    }, { passive: true });
  }

  /* =============================
     Investor Demo Mode (Autopilot)
     ============================= */

  const DEMO_STEPS = [
    { url: '/dashboard', title: 'Dashboard', text: 'KPIs + Sparklines + Heat‑Glow: schneller Überblick auf einen Blick.', sel: '.kpi-strip, .kpi-tile, .kpi-value' },
    { url: '/umsatz', title: 'Umsatz', text: 'Rechnungen, Status, Exporte — alles in einer schnellen Oberfläche.', sel: 'table#dataTable, .btn[href*="invoice"], .page-header, h1' },
    { url: '/money', title: 'Geld', text: 'Bank‑Abgleich, Transaktionen, OPOS / Lock & Storno (append‑only).', sel: 'table#dataTable, #bankForm, .btn' },
    { url: '/expenses', title: 'Ausgaben', text: 'Belege/Rechnungen inkl. Steuersatz, Reverse‑Charge & Zahlungsstatus.', sel: 'table#dataTable, #expenseForm, .btn' },
    { url: '/customers', title: 'Kunden', text: 'CRM‑Liste, Tags, schnelle Aktionen — perfekt für KMU Workflows.', sel: 'table#dataTable, #customerForm, .btn' },
    { url: '/settings', title: 'UI / Settings', text: 'Ultra++ Effekte, Performance‑Modus und lokale Notizen im Split‑Pane.', sel: 'h1, .card' }
  ];

  function demoEls(){
    return {
      root: document.getElementById('kmuDemo'),
      spot: document.getElementById('kmuDemoSpot'),
      step: document.getElementById('kmuDemoStep'),
      text: document.getElementById('kmuDemoText'),
      next: document.querySelector('[data-demo-next]'),
      prev: document.querySelector('[data-demo-prev]'),
      stop: document.querySelectorAll('[data-demo-stop]')
    };
  }

  function demoActive(){ return getSaved(DEMO_KEY, '0') === '1'; }

  function setDemoActive(on){
    setSaved(DEMO_KEY, on ? '1' : '0');
    if (!on) setSaved(DEMO_STEP_KEY, '0');
  }

  function setDemoOpen(open){
    const { root } = demoEls();
    if (!root) return;
    root.classList.toggle('is-open', !!open);
    root.setAttribute('aria-hidden', open ? 'false' : 'true');
  }

  function clearDemoHighlight(){
    try { document.querySelectorAll('.demo-target').forEach(n => n.classList.remove('demo-target')); } catch(e) {}
  }

  function highlightSelector(sel){
    clearDemoHighlight();
    if (!sel) return;
    const nodes = Array.from(document.querySelectorAll(sel));
    for (const n of nodes){
      const r = n.getBoundingClientRect();
      if (r.width > 10 && r.height > 10){
        n.classList.add('demo-target');
        try { n.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' }); } catch(e) {}
        return;
      }
    }
  }

  function getDemoStep(){
    const i = Number(getSaved(DEMO_STEP_KEY, '0'));
    return Number.isFinite(i) ? clamp(i, 0, DEMO_STEPS.length - 1) : 0;
  }

  function setDemoStep(i){
    const n = clamp(Number(i||0), 0, DEMO_STEPS.length - 1);
    setSaved(DEMO_STEP_KEY, String(n));
  }

  function navigate(url){
    try {
      if (window.KMU_SHELL_NAVIGATE) return window.KMU_SHELL_NAVIGATE(url, { push: true, scrollTop: true, dir: 'forward' });
    } catch(e) {}
    window.location.href = url;
  }

  function renderDemoUI(){
    const { step, text } = demoEls();
    const i = getDemoStep();
    const s = DEMO_STEPS[i];
    if (step) step.textContent = `${i+1}/${DEMO_STEPS.length} · ${s.title}`;
    if (text) text.textContent = s.text;
    highlightSelector(s.sel);
  }

  function runDemo(){
    if (!demoActive()) return;
    setDemoOpen(true);
    renderDemoUI();

    // Navigate to the right page if needed
    try {
      const i = getDemoStep();
      const s = DEMO_STEPS[i];
      const path = window.location.pathname || '';
      if (s.url && path !== s.url){
        // navigate via shell
        navigate(s.url);
      }
    } catch(e) {}
  }

  function demoToggle(){
    const on = !demoActive();
    setDemoActive(on);
    setDemoOpen(on);
    if (on){
      setDemoStep(0);
      try { showToast('Investor Demo gestartet (F9 zum Stoppen).', 'info', { duration: 3200 }); } catch(e) {}
      runDemo();
    } else {
      clearDemoHighlight();
      try { showToast('Investor Demo beendet.', 'info', { duration: 2400 }); } catch(e) {}
    }
  }

  function initDemo(){
    const els = demoEls();
    if (!els.root) return;

    if (!els.root.dataset.bound){
      els.root.dataset.bound = '1';

      // bind buttons
      if (els.next) els.next.addEventListener('click', () => {
        const i = getDemoStep();
        setDemoStep(i + 1);
        runDemo();
      });
      if (els.prev) els.prev.addEventListener('click', () => {
        const i = getDemoStep();
        setDemoStep(i - 1);
        runDemo();
      });
      els.stop.forEach(b => b.addEventListener('click', () => { setDemoActive(false); setDemoOpen(false); clearDemoHighlight(); }));

      // esc stops
      window.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && demoActive()){
          setDemoActive(false);
          setDemoOpen(false);
          clearDemoHighlight();
        }
      }, { capture: true });

      // Expose for command palette
      window.KMU_DEMO_TOGGLE = () => demoToggle();

      // If demo is active after refresh
      if (demoActive()){
        setTimeout(runDemo, 250);
      }
    } else {
      // re-render highlight after shell swaps
      if (demoActive()){
        setTimeout(renderDemoUI, 180);
      }
    }
  }

  /* =============================
     Confirm replacements in templates
     ============================= */

  function patchConfirmCalls(){
    // No-op: templates have been updated to call KMU_CONFIRM.ask.
    // Keep for future safety.
  }



  /* =============================
     Dimension helpers (Projects / Cost Centers)
     - Adds datalist suggestions to existing inputs (expenses, invoices, etc.)
     - Uses existing API: /api/finance/projects/list (returns both lists)
     ============================= */

  function initDimensionDatalists(){
    try{
      // Only on authenticated app pages
      if (!document.body) return;

      const DLP = 'kmuProjectsDatalist';
      const DLC = 'kmuCostCentersDatalist';

      function ensureDatalist(id){
        let dl = document.getElementById(id);
        if (!dl){
          dl = document.createElement('datalist');
          dl.id = id;
          document.body.appendChild(dl);
        }
        return dl;
      }

      const dlProjects = ensureDatalist(DLP);
      const dlCost = ensureDatalist(DLC);

      function attachToInputs(){
        try{
          const projInputs = Array.from(document.querySelectorAll('input[name="project"], input[data-dim="project"], input[placeholder*="Projekt"], input[placeholder*="projekt"]'));
          projInputs.forEach(inp => { if (!inp.getAttribute('list')) inp.setAttribute('list', DLP); });

          const ccInputs = Array.from(document.querySelectorAll('input[name="cost_center"], input[data-dim="cost_center"], input[placeholder*="Kostenstelle"], input[placeholder*="kostenstelle"]'));
          ccInputs.forEach(inp => { if (!inp.getAttribute('list')) inp.setAttribute('list', DLC); });
        }catch(e){}
      }

      attachToInputs();

      // Observe dynamic forms (line items)
      try{
        if (!document.body.dataset.kmuDimObs){
          const mo = new MutationObserver(() => attachToInputs());
          mo.observe(document.body, {childList:true, subtree:true});
          document.body.dataset.kmuDimObs = '1';
        }
      }catch(e){}

      // Cache fetch for a short period
      const key = 'kmu_dim_cache_v1';
      let cached = null;
      try{
        cached = JSON.parse(sessionStorage.getItem(key) || 'null');
      }catch(e){ cached = null; }

      const now = Date.now();
      const fresh = cached && cached.t && (now - cached.t) < (10*60*1000) && cached.data;

      function fill(d){
        try{
          const prows = (d.projects || []).slice(0, 500);
          const crows = (d.cost_centers || []).slice(0, 500);

          dlProjects.innerHTML = prows.map(p => {
            const val = (p.code || p.name || '').trim();
            const label = (p.name || p.code || '').trim();
            if (!val) return '';
            return `<option value="${escapeHtml(val)}" label="${escapeHtml(label)}"></option>`;
          }).join('');

          dlCost.innerHTML = crows.map(c => {
            const val = (c.code || c.name || '').trim();
            const label = (c.name || c.code || '').trim();
            if (!val) return '';
            return `<option value="${escapeHtml(val)}" label="${escapeHtml(label)}"></option>`;
          }).join('');
        }catch(e){}
      }

      if (fresh){
        fill(cached.data);
        return;
      }

      fetch('/api/finance/projects/list', { headers: {'X-Requested-With':'fetch'} })
        .then(r => r.json())
        .then(j => {
          if (!j || !j.ok) return;
          fill(j);
          try{ sessionStorage.setItem(key, JSON.stringify({t: Date.now(), data: {projects: j.projects||[], cost_centers: j.cost_centers||[]}})); }catch(e){}
        })
        .catch(() => {});
    }catch(e){}
  }

  /* =============================
     Initialization / re-init hook
     ============================= */

  function initAll(){
    try { syncLayoutButtons(); } catch(e) {}
    try { syncUltraToggles(); } catch(e) {}
    try { initConfirmModal(); } catch(e) {}
    try { initHud(); } catch(e) {}
    try { initDemo(); } catch(e) {}
    try { if (!IS_EMBED) initSplitPanes(); } catch(e) {}
    try { consumeServerAlerts(); } catch(e) {}
    try { initLiquid(); } catch(e) {}
    try { initAmbient3D(); } catch(e) {}
    try { patchConfirmCalls(); } catch(e) {}
    try { initDimensionDatalists(); } catch(e) {}
  }

  // DOM ready
  document.addEventListener('DOMContentLoaded', () => {
    initAll();
  });

  // After App Shell swaps
  window.addEventListener('kmu:page', () => {
    initAll();
  });

  // If power mode changes, allow restarts on next init
  window.addEventListener('kmu:powerchange', () => {
    try {
      const c1 = document.getElementById('vcFluid');
      const c2 = document.getElementById('vc3dScene');
      if (c1) c1.dataset.bound = '0';
      if (c2) c2.dataset.bound = '0';
    } catch(e) {}
    setTimeout(initAll, 220);
  }, { passive: true });

})();
