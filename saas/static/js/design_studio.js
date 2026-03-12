/* =====================================================
   KMU SaaS — Design Studio (client-only)
   - Persists UI tokens in localStorage
   - Applies via CSS variables + html/body data attributes
   - Safe: no backend calls

   NOTE (App-Shell): pages can swap without full reload.
   Therefore we re-init on `kmu:page` events.
   ===================================================== */

(function(){
  'use strict';

  const KEY = 'kmu_design_settings_v1';

  const DEFAULTS = {
    uiScale: 1.00,
    radiusXL: 22,
    blur: 16,
    gridOpacity: 0.08,
    density: 'comfortable', // compact | comfortable | spacious
    bgVariant: 'grid', // grid | stars | none
    cursorGlow: 'on', // on | off
    shadow: 1.00,
    contrast: 0.55, // affects border strength
  };

  function clamp(n, a, b){
    n = Number(n);
    if (!Number.isFinite(n)) return a;
    return Math.max(a, Math.min(b, n));
  }

  function tryJsonParse(s){
    try{ return JSON.parse(String(s||'')); } catch(e){ return null; }
  }

  function load(){
    try{
      const raw = localStorage.getItem(KEY);
      const obj = tryJsonParse(raw);
      if (!obj || typeof obj !== 'object') return { ...DEFAULTS };
      return { ...DEFAULTS, ...obj };
    } catch(e){
      return { ...DEFAULTS };
    }
  }

  function save(state){
    try{ localStorage.setItem(KEY, JSON.stringify(state)); } catch(e) {}
  }

  function computeRadii(radiusXL){
    const xl = clamp(radiusXL, 12, 40);
    const lg = clamp(Math.round(xl * 0.73), 10, 32);
    const md = clamp(Math.round(xl * 0.55), 8, 26);
    return { xl, lg, md };
  }

  function apply(state){
    const s = { ...DEFAULTS, ...(state||{}) };

    const root = document.documentElement;
    const body = document.body;
    if (!root || !body) return;

    // Scale
    const uiScale = clamp(s.uiScale, 0.85, 1.15);
    root.style.setProperty('--ui-scale', uiScale.toFixed(3));

    // Density (set on BOTH html + body; CSS supports both)
    const density = (String(s.density||'comfortable').toLowerCase());
    const den = (density === 'compact' || density === 'spacious') ? density : 'comfortable';
    try { root.dataset.density = den; } catch(e) {}
    try { body.dataset.density = den; } catch(e) {}

    // Background variant
    const bgv = (String(s.bgVariant||'grid').toLowerCase());
    const bg = (bgv === 'stars' || bgv === 'none') ? bgv : 'grid';
    try { root.dataset.bgVariant = bg; } catch(e) {}
    try { body.dataset.bgVariant = bg; } catch(e) {}

    // Cursor glow
    const cg = (String(s.cursorGlow||'on').toLowerCase());
    const cgv = (cg === 'off') ? 'off' : 'on';
    try { root.dataset.cursorGlow = cgv; } catch(e) {}
    try { body.dataset.cursorGlow = cgv; } catch(e) {}

    // Radius
    const r = computeRadii(s.radiusXL);
    root.style.setProperty('--radius-xl', r.xl + 'px');
    root.style.setProperty('--radius-lg', r.lg + 'px');
    root.style.setProperty('--radius-md', r.md + 'px');

    // Blur
    root.style.setProperty('--blur', clamp(s.blur, 0, 28).toFixed(1) + 'px');

    // Grid opacity
    root.style.setProperty('--grid-opacity', clamp(s.gridOpacity, 0, 0.18).toFixed(3));

    // Shadow intensity
    const sh = clamp(s.shadow, 0.25, 1.25);
    root.style.setProperty('--shadow-card', `0 16px 46px rgba(0,0,0,${(0.22*sh).toFixed(3)})`);
    root.style.setProperty('--shadow-soft', `0 18px 60px rgba(0,0,0,${(0.38*sh).toFixed(3)})`);

    // Contrast
    const c = clamp(s.contrast, 0.10, 1.00);
    root.style.setProperty('--border', `rgba(255,255,255,${(0.06 + 0.14*c).toFixed(3)})`);
    root.style.setProperty('--border2', `rgba(255,255,255,${(0.10 + 0.18*c).toFixed(3)})`);

    // Inform other scripts
    try{ window.dispatchEvent(new CustomEvent('kmu:designchange', { detail: s })); } catch(e) {}

    return s;
  }

  // Expose small API
  window.KMUDesign = {
    KEY,
    DEFAULTS,
    load,
    save,
    apply,
    reset: function(){
      const d = { ...DEFAULTS };
      save(d);
      apply(d);
      return d;
    }
  };

  // Bind UI if present
  function qs(id){ return document.getElementById(id); }

  function setVal(el, v){
    if (!el) return;
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = String(v);
  }

  function getVal(el){
    if (!el) return null;
    if (el.type === 'checkbox') return el.checked;
    return el.value;
  }

  function syncUi(state){
    setVal(qs('dsUiScale'), state.uiScale);
    setVal(qs('dsRadius'), state.radiusXL);
    setVal(qs('dsBlur'), state.blur);
    setVal(qs('dsGrid'), state.gridOpacity);
    setVal(qs('dsShadow'), state.shadow);
    setVal(qs('dsContrast'), state.contrast);
    setVal(qs('dsDensity'), state.density);
    setVal(qs('dsBgVariant'), state.bgVariant);
    setVal(qs('dsCursorGlow'), state.cursorGlow);

    const out = qs('dsJson');
    if (out){ out.value = JSON.stringify(state, null, 2); }

    const badge = qs('dsBadge');
    if (badge){
      badge.textContent = `Radius ${Math.round(state.radiusXL)} · Blur ${Math.round(state.blur)} · Scale ${Number(state.uiScale).toFixed(2)}`;
    }
  }

  function readUiInto(state){
    const s = { ...state };
    s.uiScale = clamp(getVal(qs('dsUiScale')), 0.85, 1.15);
    s.radiusXL = clamp(getVal(qs('dsRadius')), 12, 40);
    s.blur = clamp(getVal(qs('dsBlur')), 0, 28);
    s.gridOpacity = clamp(getVal(qs('dsGrid')), 0, 0.18);
    s.shadow = clamp(getVal(qs('dsShadow')), 0.25, 1.25);
    s.contrast = clamp(getVal(qs('dsContrast')), 0.10, 1.00);

    const den = String(getVal(qs('dsDensity')) || 'comfortable').toLowerCase();
    s.density = (den === 'compact' || den === 'spacious') ? den : 'comfortable';

    const bgv = String(getVal(qs('dsBgVariant')) || 'grid').toLowerCase();
    s.bgVariant = (bgv === 'stars' || bgv === 'none') ? bgv : 'grid';

    const cg = String(getVal(qs('dsCursorGlow')) || 'on').toLowerCase();
    s.cursorGlow = (cg === 'off') ? 'off' : 'on';

    return s;
  }

  function bind(){
    const panel = document.querySelector('[data-design-studio]');
    if (!panel) return;

    // Avoid double-binding in App-Shell swaps.
    if (panel.dataset && panel.dataset.bound === '1') return;
    try { panel.dataset.bound = '1'; } catch(e) {}

    let state = load();
    state = apply(state) || state;
    syncUi(state);

    const controls = panel.querySelectorAll('input, select');
    controls.forEach(el => {
      el.addEventListener('input', () => {
        state = readUiInto(state);
        save(state);
        apply(state);
        syncUi(state);
      });
      el.addEventListener('change', () => {
        state = readUiInto(state);
        save(state);
        apply(state);
        syncUi(state);
      });
    });

    const btnReset = qs('dsReset');
    if (btnReset){
      btnReset.addEventListener('click', () => {
        state = window.KMUDesign.reset();
        syncUi(state);
      });
    }

    const btnCopy = qs('dsCopy');
    if (btnCopy){
      btnCopy.addEventListener('click', async () => {
        try{
          const txt = JSON.stringify(state, null, 2);
          await navigator.clipboard.writeText(txt);
          if (typeof window.kmuToast === 'function') window.kmuToast('success', 'Design JSON kopiert');
        } catch(e){
          try { alert('Kopieren nicht möglich (Browser).'); } catch(_) {}
        }
      });
    }

    const btnApplyJson = qs('dsApplyJson');
    if (btnApplyJson){
      btnApplyJson.addEventListener('click', () => {
        const ta = qs('dsJson');
        const obj = tryJsonParse(ta ? ta.value : '');
        if (!obj || typeof obj !== 'object'){
          try { alert('Ungültiges JSON.'); } catch(_) {}
          return;
        }
        state = { ...DEFAULTS, ...obj };
        save(state);
        apply(state);
        syncUi(state);
      });
    }

    const btnClear = qs('dsClear');
    if (btnClear){
      btnClear.addEventListener('click', () => {
        try{ localStorage.removeItem(KEY); } catch(e) {}
        state = { ...DEFAULTS };
        apply(state);
        syncUi(state);
      });
    }

    // Quick presets
    document.querySelectorAll('[data-ds-preset]').forEach(btn => {
      btn.addEventListener('click', () => {
        const p = btn.getAttribute('data-ds-preset') || '';
        if (p === 'ultra'){ state = { ...state, uiScale: 1.02, radiusXL: 26, blur: 18, gridOpacity: 0.09, shadow: 1.10, contrast: 0.62, density: 'comfortable', bgVariant: 'grid', cursorGlow: 'on' }; }
        else if (p === 'clean'){ state = { ...state, uiScale: 0.98, radiusXL: 18, blur: 10, gridOpacity: 0.04, shadow: 0.85, contrast: 0.55, density: 'compact', bgVariant: 'none', cursorGlow: 'off' }; }
        else if (p === 'neon'){ state = { ...state, uiScale: 1.02, radiusXL: 24, blur: 20, gridOpacity: 0.12, shadow: 1.20, contrast: 0.70, density: 'comfortable', bgVariant: 'stars', cursorGlow: 'on' }; }
        save(state);
        apply(state);
        syncUi(state);
      });
    });
  }

  function init(){
    try{ apply(load()); } catch(e) {}
    try{ bind(); } catch(e) {}
  }

  // Expose (optional) for debugging
  window.KMU_INIT_DESIGN_STUDIO = init;

  // DOM ready
  document.addEventListener('DOMContentLoaded', () => {
    init();
  }, { once: true });

  // App-Shell swaps
  window.addEventListener('kmu:page', () => {
    // Run after swap DOM is in place.
    setTimeout(init, 0);
  });

})();
