/* KMU SaaS — Global helpers + Sci‑Fi UI */

function getCsrfTokenFromDom() {
  const el = document.querySelector('input[name="csrf_token"]');
  return el ? el.value : "";
}

window.CSRF_TOKEN = getCsrfTokenFromDom();

async function apiPost(url, formData) {
  if (!formData.get("csrf_token")) {
    formData.append("csrf_token", getCsrfTokenFromDom());
  }
  const resp = await fetch(url, {
    method: "POST",
    body: formData,
    headers: {
      "X-CSRF-Token": getCsrfTokenFromDom()
    }
  });

  let data = {};
  try { data = await resp.json(); } catch (e) {}
  data.status = resp.status;
  data.ok = !!data.ok && resp.ok;
  if (!resp.ok && !data.error) {
    data.error = "HTTP " + resp.status;
  }
  try { if (data.ok) playSfx('success'); else if (data.error) playSfx('error'); } catch (e) {}
  return data;
}

async function apiGet(url) {
  const resp = await fetch(url, {
    method: "GET",
    headers: {
      "X-CSRF-Token": getCsrfTokenFromDom()
    }
  });
  let data = {};
  try { data = await resp.json(); } catch (e) {}
  data.status = resp.status;
  data.ok = !!data.ok && resp.ok;
  if (!resp.ok && !data.error) {
    data.error = "HTTP " + resp.status;
  }
  return data;
}

window.apiGet = apiGet;

function escapeHtml(str) {
  return (str || "").toString()
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}


/* ===== Multi‑Mandant: Workspace switcher (Punkt 12) ===== */
function initWorkspaceSwitcher(){
  try{
    const menu = document.getElementById('workspaceMenu');
    const loading = document.getElementById('workspaceLoading');
    const createForm = document.getElementById('companyCreateForm');
    if (!menu) return;

    let cached = null;
    let lastFetch = 0;

    function render(listRes){
      if (!listRes || !listRes.ok) return;
      const companies = listRes.companies || [];
      const activeId = listRes.active_company_id;

      // Clear all dynamic entries, keep header + divider + actions
      const nodes = Array.from(menu.querySelectorAll('[data-workspace-item]'));
      nodes.forEach(n => n.remove());

      // Insert after header
      const header = menu.querySelector('.dropdown-header');
      const anchor = header ? header.nextSibling : menu.firstChild;

      companies.forEach(c => {
        const li = document.createElement('li');
        li.setAttribute('data-workspace-item','1');
        const isActive = Number(c.id) === Number(activeId);
        li.innerHTML = `
          <button class="dropdown-item d-flex align-items-center justify-content-between" type="button" data-company-switch="${c.id}">
            <span class="text-truncate" style="max-width: 220px">
              <i class="bi bi-building me-2"></i>${escapeHtml(c.name || ('Mandant #' + c.id))}
            </span>
            ${isActive ? '<span class="badge text-bg-success">Aktiv</span>' : ''}
          </button>
        `;
        menu.insertBefore(li, menu.querySelector('hr.dropdown-divider'));
      });

      // bind
      menu.querySelectorAll('[data-company-switch]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const cid = btn.getAttribute('data-company-switch');
          if (!cid) return;
          const fd = new FormData();
          fd.append('company_id', cid);
          const res = await apiPost('/api/company/switch', fd);
          if (!res.ok) { alert(res.error || 'Switch fehlgeschlagen'); return; }
          try { playSfx('nav'); } catch(e) {}
          // Reload current page to re-scope all queries to active company
          location.reload();
        });
      });

      if (loading) loading.remove();
    }

    async function fetchList(force){
      const now = Date.now();
      if (!force && cached && (now - lastFetch) < 15000) return cached;
      const res = await apiGet('/api/company/list');
      if (res && res.ok){
        cached = res;
        lastFetch = now;
        render(res);
      }
      return res;
    }

    // Load on first open
    const toggle = document.querySelector('[data-workspace-toggle]');
    if (toggle){
      toggle.addEventListener('click', () => { fetchList(false); }, { passive: true });
    } else {
      // Fallback: load once
      fetchList(false);
    }

    // Create company
    if (createForm && !createForm.__kmuBound){
      createForm.__kmuBound = true;
      createForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(createForm);
        const res = await apiPost('/api/company/create', fd);
        if (!res.ok) { alert(res.error || 'Konnte Firma nicht anlegen'); return; }
        try{
          const m = bootstrap.Modal.getInstance(document.getElementById('companyCreateModal'));
          if (m) m.hide();
        }catch(x){}
        // Refresh and reload in new workspace
        await fetchList(true);
        location.reload();
      });
    }

  }catch(e){}
}


/* ===== Optional Sound / Haptics (VC polish) ===== */
function normalizeSfxPref(v){
  const s = (v || '').toLowerCase();
  return (s === 'on') ? 'on' : 'off';
}

function getSfxPref(){
  return normalizeSfxPref(getSaved(SFX_KEY, 'off'));
}

function applySfxPref(pref, persist){
  const p = normalizeSfxPref(pref);
  try { document.body.dataset.sfx = p; } catch (e) {}
  if (persist !== false){
    try { localStorage.setItem(SFX_KEY, p); } catch (e) {}
  }
  syncSfxButtons(p);
}

function syncSfxButtons(pref){
  try {
    document.querySelectorAll('.sfx-option').forEach(btn => {
      const v = (btn.getAttribute('data-sfx') || 'off').toLowerCase();
      const on = (v === pref);
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-current', on ? 'true' : 'false');
    });
  } catch (e) {}
}

function ensureAudioContext(){
  if (window.__kmuAudioCtx) return window.__kmuAudioCtx;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    const ctx = new Ctx();
    window.__kmuAudioCtx = ctx;
    return ctx;
  } catch (e) {
    return null;
  }
}

function armAudioOnce(){
  if (window.__kmuAudioArmed) return;
  window.__kmuAudioArmed = true;
  const arm = () => {
    try {
      const ctx = ensureAudioContext();
      if (ctx && ctx.state === 'suspended') ctx.resume().catch(() => {});
    } catch (e) {}
    window.removeEventListener('pointerdown', arm, true);
    window.removeEventListener('keydown', arm, true);
  };
  window.addEventListener('pointerdown', arm, true);
  window.addEventListener('keydown', arm, true);
}

function playTone(freq, dur, type, gain){
  const pref = (document.body && document.body.dataset && document.body.dataset.sfx) ? document.body.dataset.sfx : 'off';
  if (pref !== 'on') return;
  const ctx = ensureAudioContext();
  if (!ctx) return;

  const t0 = ctx.currentTime;
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = type || 'sine';
  o.frequency.value = freq || 440;
  g.gain.value = 0.0001;

  o.connect(g);
  g.connect(ctx.destination);

  const peak = Math.max(0.0001, Math.min(0.06, gain || 0.02));
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(peak, t0 + 0.01);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + (dur || 0.12));

  o.start(t0);
  o.stop(t0 + (dur || 0.12) + 0.02);
}

function playSfx(kind){
  try {
    if (prefersReducedMotion()) return;
    if (!document.body || document.body.dataset.sfx !== 'on') return;

    // Light haptic on touch devices (optional)
    try { if (navigator.vibrate && window.matchMedia && window.matchMedia('(pointer:coarse)').matches) navigator.vibrate(8); } catch (e) {}

    const k = (kind || '').toLowerCase();
    if (k === 'nav') { playTone(220, 0.09, 'triangle', 0.018); playTone(440, 0.07, 'sine', 0.012); return; }
    if (k === 'open') { playTone(520, 0.07, 'sine', 0.018); playTone(880, 0.06, 'sine', 0.010); return; }
    if (k === 'close') { playTone(420, 0.08, 'triangle', 0.016); return; }
    if (k === 'success') { playTone(740, 0.08, 'sine', 0.020); playTone(980, 0.07, 'sine', 0.014); return; }
    if (k === 'error') { playTone(180, 0.12, 'sawtooth', 0.016); return; }
    if (k === 'click') { playTone(640, 0.05, 'square', 0.010); return; }
  } catch (e) {}
}

function initSfx(){
  try {
    armAudioOnce();
    const pref = getSfxPref();
    applySfxPref(pref, false);

    if (!window.__kmuSfxBound){
      window.__kmuSfxBound = true;

      document.addEventListener('click', (e) => {
        const btn = e.target && e.target.closest ? e.target.closest('.sfx-option') : null;
        if (!btn) return;
        e.preventDefault();
        const v = (btn.getAttribute('data-sfx') || 'off').toLowerCase();
        applySfxPref(v, true);
        playSfx('click');
      }, { capture: true });

      // optional: play subtle click on primary UI interactions
      document.addEventListener('click', (e) => {
        const t = e.target && e.target.closest ? e.target.closest('button.btn, a.btn, .navitem, .nav-link') : null;
        if (!t) return;
        if (t.classList.contains('sfx-option')) return;
        if (t.closest('.dropdown-menu')) return;
        playSfx('click');
      }, { passive: true });
    }

    syncSfxButtons(pref);
  } catch (e) {}
}


/* ===== CountUp + Data morphing ===== */
window.kmuCountUp = function (el, toValue, formatter, opts) {
  try {
    if (!el) return;
    opts = opts || {};
    const duration = opts.duration || 650;
    const start = (opts.from != null) ? Number(opts.from) : 0;
    const end = Number(toValue || 0);
    const fmt = (typeof formatter === 'function') ? formatter : (n) => String(n);
    if (prefersReducedMotion()) { el.textContent = fmt(end); return; }

    const t0 = performance.now();
    const ease = (t) => 1 - Math.pow(1 - t, 3); // easeOutCubic

    function tick(now) {
      const p = Math.min(1, (now - t0) / duration);
      const v = start + (end - start) * ease(p);
      el.textContent = fmt(v);
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  } catch (e) {
    try { if (el) el.textContent = (typeof formatter === 'function') ? formatter(toValue) : String(toValue); } catch (e2) {}
  }
};

function scanCountUps() {
  try {
    const nodes = document.querySelectorAll('[data-countup]');
    nodes.forEach((el) => {
      const v = Number(el.getAttribute('data-countup') || '0');
      const kind = el.getAttribute('data-countup-kind') || '';
      if (kind === 'eur') {
        window.kmuCountUp(el, v, (n) => {
          try { return new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" }).format(Number(n || 0)); }
          catch (e) { return (Number(n||0)).toFixed(2) + " €"; }
        }, { duration: 800 });
      } else {
        window.kmuCountUp(el, v, (n) => Math.round(Number(n||0)).toString(), { duration: 600 });
      }
      // Remove attribute to avoid re-animating on minor swaps
      try { el.removeAttribute('data-countup'); } catch (e) {}
    });
  } catch (e) {}
}

function tableFilterInit() {
  const input = document.getElementById("tableFilter");
  const table = document.getElementById("dataTable");
  if (!input || !table) return;

  // Bind only once
  if (input.dataset.bound === "1") return;
  input.dataset.bound = "1";

  input.addEventListener("input", () => {
    const q = input.value.trim().toLowerCase();
    const rows = table.querySelectorAll("tbody tr");
    const hits = [];
    rows.forEach(tr => {
      const text = tr.innerText.toLowerCase();
      const ok = text.includes(q);
      tr.style.display = ok ? "" : "none";
      if (q && ok) hits.push(tr);
    });

    // Spotlight animation for first matches (premium feel)
    if (q && hits.length) {
      hits.slice(0, 6).forEach(tr => {
        try {
          tr.classList.remove('spotlight-hit');
          // Force reflow so animation can re-trigger
          void tr.offsetWidth;
          tr.classList.add('spotlight-hit');
        } catch (e) {}
      });
    }
  });

  // Optional: server-side search (press Enter) for pages that opt-in via data-server-search="1".
  if (input.dataset.serverSearch === "1") {
    input.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      const q2 = input.value.trim();
      const params = new URLSearchParams(location.search || "");
      if (q2) params.set("q", q2); else params.delete("q");
      params.set("page", "1");

      // Prefer a per-page selector if present; fall back to dataset.
      try {
        const sel = document.getElementById("customersPerPage") || document.getElementById("expensesPerPage");
        if (sel && sel.value) params.set("per_page", sel.value);
        else if (input.dataset.serverPerPage) params.set("per_page", input.dataset.serverPerPage);
      } catch (e) {}

      const anchor = input.dataset.serverAnchor ? ("#" + input.dataset.serverAnchor) : "";
      location.href = location.pathname + (params.toString() ? ("?" + params.toString()) : "") + anchor;
    });
  }
}

/* ===== Theme + Mode switching (Accent + Dark/Light) ===== */
const THEME_KEY = "kmu_theme";
const MODE_KEY = "kmu_mode";
const PRESET_KEY = "kmu_preset";
const ACCENT_KEY = "kmu_accent";
const ACCENT2_KEY = "kmu_accent2";
const FONT_KEY = "kmu_font_ui";
const POWER_KEY = "kmu_power"; // auto | high | low
const SFX_KEY = "kmu_sfx"; // off | on
const TOUR_DONE_KEY = "kmu_tour_done";
const UI_VERSION_KEY = "kmu_ui_version";
const UI_VERSION = "vc_cinematic1";

const THEME_DEFAULTS = {
  tesla: { accent: "#e31b23", accent2: "#8aa2ff" },
  cyber: { accent: "#00f0ff", accent2: "#ff4ac4" }
};

function getPreferredMode() {
  try {
    return (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) ? "light" : "dark";
  } catch (e) {
    return "dark";
  }
}

function syncThemeButtons(theme) {
  document.querySelectorAll(".theme-option").forEach(btn => {
    const isActive = (btn.getAttribute("data-theme") === theme);
    btn.classList.toggle("active", isActive);
    btn.setAttribute("aria-current", isActive ? "true" : "false");
  });
}

function syncModeButtons(mode) {
  const nextIcon = (mode === "light") ? "bi-moon-stars" : "bi-sun";
  const title = (mode === "light") ? "Dark Mode" : "Light Mode";

  document.querySelectorAll('.mode-toggle').forEach(btn => {
    const icon = btn.querySelector('i');
    if (icon) {
      icon.className = 'bi ' + nextIcon + (btn.classList.contains('sidebar') ? ' me-1' : '');
    }
    btn.setAttribute('title', title);
    btn.setAttribute('aria-label', title);
  });
}

function syncPresetButtons(preset) {
  document.querySelectorAll('.preset-option').forEach(btn => {
    const isActive = (btn.getAttribute('data-preset') === preset);
    btn.classList.toggle('active', isActive);
    btn.setAttribute('aria-current', isActive ? 'true' : 'false');
  });
}

function syncAccentButtons(accent) {
  document.querySelectorAll('.accent-option').forEach(btn => {
    const a = (btn.getAttribute('data-accent') || '').toLowerCase();
    btn.classList.toggle('is-active', !!accent && a === accent.toLowerCase());
  });
  const picker = document.querySelector('.accent-picker');
  if (picker && accent) {
    try { picker.value = accent; } catch (e) {}
  }
}

function normalizePreset(p) {
  const x = (p || '').toLowerCase();
  return (x === 'solid' || x === 'neon') ? x : 'glass';
}

function normalizeHexColor(c) {
  const s = (c || '').trim();
  if (!s) return '';
  if (/^#[0-9a-fA-F]{6}$/.test(s)) return s.toLowerCase();
  if (/^#[0-9a-fA-F]{3}$/.test(s)) {
    const h = s.slice(1).split('').map(ch => ch + ch).join('');
    return ('#' + h).toLowerCase();
  }
  return '';
}

function normalizeFontFamily(v){
  const s = (v || '').toString().trim();
  if (!s) return '';
  // very conservative sanitation
  if (/[;{}\n\r]/.test(s)) return '';
  return s.slice(0, 120);
}

function applyFontFamily(font, persist){
  const f = normalizeFontFamily(font);
  try {
    const root = document.documentElement;
    if (root){
      if (f) root.style.setProperty('--font-ui', f);
      else root.style.removeProperty('--font-ui');
    }
  } catch (e) {}

  if (persist !== false){
    try { localStorage.setItem(FONT_KEY, f); } catch (e) {}
  }
  return f;
}

function applyUi(theme, mode, preset, accent, accent2, font) {
  const t = (theme === "cyber") ? "cyber" : "tesla";
  const m = (mode === "light") ? "light" : "dark";
  const p = normalizePreset(preset);

  // Accent can be custom; if empty, fall back to theme defaults (from CSS)
  const a1 = normalizeHexColor(accent);
  const a2 = normalizeHexColor(accent2);

  const body = document.body;
  if (!body) return;

  body.dataset.theme = t;
  body.dataset.mode = m;
  body.dataset.preset = p;
  body.setAttribute("data-bs-theme", m); // Bootstrap 5.3

  // Apply / reset accent overrides
  if (a1) body.style.setProperty('--accent', a1); else body.style.removeProperty('--accent');
  if (a2) body.style.setProperty('--accent2', a2); else body.style.removeProperty('--accent2');

  // Apply font (company default or local override)
  const f = applyFontFamily((font != null ? font : getSaved(FONT_KEY, '')), false);

  try { localStorage.setItem(THEME_KEY, t); } catch (e) {}
  try { localStorage.setItem(MODE_KEY, m); } catch (e) {}
  try { localStorage.setItem(PRESET_KEY, p); } catch (e) {}
  try { localStorage.setItem(ACCENT_KEY, a1); } catch (e) {}
  try { localStorage.setItem(ACCENT2_KEY, a2); } catch (e) {}
  try { if (font != null) localStorage.setItem(FONT_KEY, applyFontFamily(font, false)); } catch (e) {}

  syncThemeButtons(t);
  syncModeButtons(m);
  syncPresetButtons(p);
  syncAccentButtons(a1 || (THEME_DEFAULTS[t]?.accent || ''));

  try {
    window.dispatchEvent(new CustomEvent("kmu:themechange", { detail: { theme: t } }));
    window.dispatchEvent(new CustomEvent("kmu:modechange", { detail: { mode: m } }));
    window.dispatchEvent(new CustomEvent("kmu:presetchange", { detail: { preset: p } }));
    window.dispatchEvent(new CustomEvent("kmu:accentchange", { detail: { accent: a1, accent2: a2 } }));
  } catch (e) {}
}

function getSaved(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v || fallback;
  } catch (e) {
    return fallback;
  }
}

function initTheme() {
  const savedTheme = getSaved(THEME_KEY, "tesla");
  const savedMode = getSaved(MODE_KEY, getPreferredMode());
  const savedPreset = getSaved(PRESET_KEY, 'glass');
  const savedAccent = getSaved(ACCENT_KEY, '');
  const savedAccent2 = getSaved(ACCENT2_KEY, '');
  const savedFont = getSaved(FONT_KEY, '');
  applyUi(savedTheme, savedMode, savedPreset, savedAccent, savedAccent2, savedFont);

  document.querySelectorAll(".theme-option").forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      const t = btn.getAttribute("data-theme") || "tesla";
      const m = document.body?.dataset?.mode || savedMode;
      const p = document.body?.dataset?.preset || savedPreset;

      // Keep custom accent if user set one; otherwise let theme pick defaults
      const a1 = getSaved(ACCENT_KEY, '');
      const a2 = getSaved(ACCENT2_KEY, '');
      const f = getSaved(FONT_KEY, '');
      applyUi(t, m, p, a1, a2, f);

      // Close dropdown if clicked inside one
      const dd = btn.closest('.dropdown-menu');
      if (dd) {
        const toggle = dd.previousElementSibling;
        if (toggle && window.bootstrap) {
          try {
            const inst = bootstrap.Dropdown.getInstance(toggle) || new bootstrap.Dropdown(toggle);
            inst.hide();
          } catch (err) {}
        }
      }
    });
  });

  document.querySelectorAll('.mode-toggle').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      const cur = document.body?.dataset?.mode || savedMode;
      const next = (cur === 'light') ? 'dark' : 'light';
      const t = document.body?.dataset?.theme || savedTheme;
      const p = document.body?.dataset?.preset || savedPreset;
      const a1 = getSaved(ACCENT_KEY, '');
      const a2 = getSaved(ACCENT2_KEY, '');
      const f = getSaved(FONT_KEY, '');
      applyUi(t, next, p, a1, a2, f);
    });
  });

  // Presets
  document.querySelectorAll('.preset-option').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      const p = btn.getAttribute('data-preset') || 'glass';
      const t = document.body?.dataset?.theme || savedTheme;
      const m = document.body?.dataset?.mode || savedMode;
      const a1 = getSaved(ACCENT_KEY, '');
      const a2 = getSaved(ACCENT2_KEY, '');
      const f = getSaved(FONT_KEY, '');
      applyUi(t, m, p, a1, a2, f);
    });
  });

  // Accent swatches (also paint them to show their own gradient)
  document.querySelectorAll('.accent-option').forEach(btn => {
    const a1 = normalizeHexColor(btn.getAttribute('data-accent'));
    const a2 = normalizeHexColor(btn.getAttribute('data-accent2'));
    if (a1 && a2) {
      btn.style.background = `linear-gradient(135deg, ${a1}, ${a2})`;
    } else if (a1) {
      btn.style.background = a1;
    }
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      const t = document.body?.dataset?.theme || savedTheme;
      const m = document.body?.dataset?.mode || savedMode;
      const p = document.body?.dataset?.preset || savedPreset;
      const f = getSaved(FONT_KEY, '');
      applyUi(t, m, p, a1, a2 || '', f);
    });
  });

  const picker = document.querySelector('.accent-picker');
  if (picker) {
    // Initialize picker with current (resolved) accent
    const curAccent = normalizeHexColor(getSaved(ACCENT_KEY, '')) || (THEME_DEFAULTS[savedTheme]?.accent || '#e31b23');
    try { picker.value = curAccent; } catch (e) {}
    picker.addEventListener('input', () => {
      const t = document.body?.dataset?.theme || savedTheme;
      const m = document.body?.dataset?.mode || savedMode;
      const p = document.body?.dataset?.preset || savedPreset;
      const a1 = normalizeHexColor(picker.value);
      const a2 = getSaved(ACCENT2_KEY, '');
      const f = getSaved(FONT_KEY, '');
      applyUi(t, m, p, a1, a2, f);
    });
  }
}
// Apply company branding defaults to THIS browser (LocalStorage) and refresh.
// Used by Settings page (per-company presets).
window.KMU_BRANDING_APPLY_LOCAL = function(brand){
  try{
    if (!brand || typeof brand !== 'object') return;
    if (brand.theme) localStorage.setItem(THEME_KEY, String(brand.theme));
    if (brand.preset) localStorage.setItem(PRESET_KEY, String(brand.preset));
    if (brand.accent) localStorage.setItem(ACCENT_KEY, String(brand.accent));
    if (brand.accent2) localStorage.setItem(ACCENT2_KEY, String(brand.accent2));
    if (brand.font) localStorage.setItem(FONT_KEY, String(brand.font));
    if (brand.logo_url) localStorage.setItem('kmu_brand_logo_url', String(brand.logo_url));

    // Apply immediately (no need to wait for reload)
    const t = getSaved(THEME_KEY, 'tesla');
    const m = getSaved(MODE_KEY, getPreferredMode());
    const p = getSaved(PRESET_KEY, 'glass');
    const a1 = getSaved(ACCENT_KEY, '');
    const a2 = getSaved(ACCENT2_KEY, '');
    const f = getSaved(FONT_KEY, '');
    applyUi(t, m, p, a1, a2, f);
    try { if (window.KMUDesign && window.KMUDesign.apply) window.KMUDesign.apply(window.KMUDesign.load()); } catch(e) {}
  }catch(e){}
  try{ location.reload(); } catch(e) {}
};



/* ===== Page transitions ===== */

/* ===== Spring motion (WAAPI) ===== */
function springViewEnter() {
  if (prefersReducedMotion()) return;
  try {
    const view = document.getElementById('kmuShellView');
    if (view && view.animate) {
      view.animate([
        { opacity: 0.0, transform: 'translate3d(0, 10px, 0) scale(0.995)' },
        { opacity: 1.0, transform: 'translate3d(0, 0, 0) scale(1.01)' },
        { opacity: 1.0, transform: 'translate3d(0, 0, 0) scale(1.0)' }
      ], { duration: 520, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'both' });
    }
    const card = document.getElementById('mainCard');
    if (card && card.animate) {
      card.animate([
        { transform: 'translate3d(0, 6px, 0) scale(0.995)', filter: 'blur(0.0px)' },
        { transform: 'translate3d(0, 0, 0) scale(1.0)', filter: 'blur(0.0px)' }
      ], { duration: 520, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'both' });
    }
  } catch (e) {}
}

function initPageTransitions() {
  // Embed mode (3D cockpit iframes): keep it simple, skip App-Shell swaps.
  try {
    if (window.KMU_EMBED || (document.body && document.body.dataset && document.body.dataset.embed === '1')) {
      try { document.body.classList.add('is-ready'); } catch (e) {}
      return;
    }
  } catch (e) {}

  // Entrance
  requestAnimationFrame(() => {
    document.body.classList.add("is-ready");
    document.body.classList.remove("is-leaving");
    hideSkeleton();
    try { initReveals(); } catch (e) {}

    const prog = document.getElementById('navProgress');
    const bar = prog ? prog.querySelector('span') : null;
    if (bar) {
      bar.style.transition = 'none';
      bar.style.width = '0%';
    }
  });

  // bfcache restore
  window.addEventListener('pageshow', () => {
    document.body.classList.add("is-ready");
    document.body.classList.remove("is-leaving");
    hideSkeleton();
    try { initReveals(); } catch (e) {}
  });

  // Avoid double-binding
  if (window.__kmuShellNavBound) return;
  window.__kmuShellNavBound = true;

  // Track already loaded external scripts (prevents double-loading on App Shell swaps)
  window.__kmuLoadedScripts = window.__kmuLoadedScripts || new Set();
  document.querySelectorAll('script[src]').forEach((s) => {
    try { window.__kmuLoadedScripts.add(new URL(s.src, window.location.href).toString()); } catch (e) {}
  });

  const shellEnabled = () => !!document.getElementById('kmuShellView');

  // Instant navigation cache (short TTL) — improves "no reload" feel.
  const CACHE_TTL_MS = 15000;
  window.__kmuHtmlCache = window.__kmuHtmlCache || new Map();

  function cacheKey(urlStr) {
    try {
      const u = new URL(urlStr, window.location.href);
      return u.pathname + u.search;
    } catch (e) {
      return urlStr;
    }
  }

  function getCachedHtml(urlStr) {
    const k = cacheKey(urlStr);
    const it = window.__kmuHtmlCache.get(k);
    if (!it) return null;
    if ((Date.now() - it.t) > CACHE_TTL_MS) return null;
    return it.html || null;
  }

  function putCachedHtml(urlStr, html) {
    const k = cacheKey(urlStr);
    window.__kmuHtmlCache.set(k, { html, t: Date.now() });
  }

  async function prefetchHtml(urlStr) {
    if (!shellEnabled()) return;
    try {
      const u = new URL(urlStr, window.location.href);
      if (u.origin !== window.location.origin) return;
      if (!isHtmlLikePath(u)) return;
      const k = cacheKey(u.toString());
      if (window.__kmuHtmlCache.has(k)) return;

      const resp = await fetch(u.toString(), {
        method: 'GET',
        headers: { 'X-KMU-AppShell': '1', 'X-Requested-With': 'kmu-appshell' }
      });
      const ctype = (resp.headers.get('content-type') || '').toLowerCase();
      if (!resp.ok || !ctype.includes('text/html')) return;
      const html = await resp.text();
      putCachedHtml(u.toString(), html);
    } catch (e) {}
  }

  function initRoutePreload() {
    if (prefersReducedMotion()) return;
    // Only after login (App Shell exists).
    if (!shellEnabled()) return;

    const links = Array.from(document.querySelectorAll('a.navitem, .navbar a.nav-link, .cmdk-list a, a.btn'))
      .map(a => a.getAttribute('href'))
      .filter(Boolean)
      .filter(h => !h.startsWith('#') && !h.startsWith('mailto:') && !h.startsWith('tel:'));

    const uniq = [];
    const seen = new Set();
    for (const h of links) {
      try {
        const u = new URL(h, window.location.href);
        if (u.origin !== window.location.origin) continue;
        const key = cacheKey(u.toString());
        if (seen.has(key)) continue;
        seen.add(key);
        uniq.push(u.toString());
      } catch (e) {}
      if (uniq.length >= 8) break;
    }

    const run = () => uniq.forEach((u, i) => setTimeout(() => prefetchHtml(u), 180 + i * 120));
    if ('requestIdleCallback' in window) requestIdleCallback(run, { timeout: 1500 });
    else setTimeout(run, 350);
  }

  // Hover prefetch (Chrome: makes it feel instant)
  if (!window.__kmuHoverPrefetch) {
    window.__kmuHoverPrefetch = true;
    document.addEventListener('mouseover', (e) => {
      const a = e.target && e.target.closest ? e.target.closest('a') : null;
      if (!a) return;
      const href = a.getAttribute('href') || '';
      if (!href || href.startsWith('#')) return;
      prefetchHtml(href);
    }, { passive: true });
  }

  function isHtmlLikePath(url) {
    const p = (url && url.pathname) ? url.pathname : '';
    if (!p) return false;
    if (p.startsWith('/api/') || p.startsWith('/static/')) return false;
    if (/\.(csv|pdf|zip|xml|json)$/i.test(p)) return false;
    return true;
  }

  function sameUrl(a, b) {
    try {
      const ua = new URL(a, window.location.href);
      const ub = new URL(b, window.location.href);
      return ua.pathname === ub.pathname && ua.search === ub.search && ua.hash === ub.hash;
    } catch (e) {
      return false;
    }
  }

  function setProgress(pct, instant) {
    const prog = document.getElementById('navProgress');
    const bar = prog ? prog.querySelector('span') : null;
    if (!bar) return;
    if (instant) bar.style.transition = 'none';
    bar.style.width = (pct || 0) + '%';
    if (instant) requestAnimationFrame(() => { bar.style.transition = 'width 700ms cubic-bezier(.2,.9,.2,1)'; });
  }

  function setActiveNavByUrl(urlStr) {
    let url;
    try { url = new URL(urlStr, window.location.href); } catch (e) { return; }
    const path = url.pathname;

    // Sidebar
    document.querySelectorAll('.navstack a.navitem').forEach(a => {
      try {
        const u = new URL(a.getAttribute('href') || '', window.location.href);
        const active = (u.pathname === path);
        a.classList.toggle('active', active);
      } catch (e) {}
    });

    // Top navbar
    document.querySelectorAll('.navbar .nav-link').forEach(a => {
      const href = a.getAttribute('href') || '';
      if (!href || href.startsWith('#')) return;
      try {
        const u = new URL(href, window.location.href);
        const active = (u.pathname === path);
        a.classList.toggle('active', active);
      } catch (e) {}
    });

    // Reposition highlighter (shared element)
    if (typeof window.KMU_UPDATE_NAV_HL === 'function') {
      window.KMU_UPDATE_NAV_HL();
    } else {
      try { initSharedElements(); } catch (e) {}
    }
  }

  async function ensureScriptLoaded(src, attrs) {
    if (!src) return;
    const abs = new URL(src, window.location.href).toString();
    window.__kmuLoadedScripts = window.__kmuLoadedScripts || new Set();
    if (window.__kmuLoadedScripts.has(abs)) return;

    await new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = abs;
      if (attrs) {
        if (attrs.type) s.type = attrs.type;
        if (attrs.noModule) s.noModule = true;
        if (attrs.crossOrigin) s.crossOrigin = attrs.crossOrigin;
        if (attrs.referrerPolicy) s.referrerPolicy = attrs.referrerPolicy;
        if (attrs.integrity) s.integrity = attrs.integrity;
      }
      s.onload = () => resolve();
      s.onerror = () => reject(new Error('script load failed: ' + abs));
      document.body.appendChild(s);
    });

    window.__kmuLoadedScripts.add(abs);
  }

  function runInlineScript(code) {
    if (!code || !code.trim()) return;
    const s = document.createElement('script');
    s.textContent = code;
    document.body.appendChild(s);
    // Remove to keep DOM clean (script already executed)
    try { s.remove(); } catch (e) {}
  }

  async function replacePageScripts(doc) {
    const cur = document.getElementById('kmuPageScripts');
    if (!cur) return;

    // Clear old scripts container (prevents stale inline script tags from hanging around)
    cur.innerHTML = '';

    const next = doc.getElementById('kmuPageScripts');
    if (!next) return;

    // Load external scripts first (keep order)
    const scripts = Array.from(next.querySelectorAll('script'));
    for (const sc of scripts) {
      const src = sc.getAttribute('src');
      if (src) {
        await ensureScriptLoaded(src, {
          type: sc.getAttribute('type') || '',
          noModule: sc.noModule,
          integrity: sc.getAttribute('integrity') || '',
          crossOrigin: sc.getAttribute('crossorigin') || '',
          referrerPolicy: sc.getAttribute('referrerpolicy') || ''
        });
      }
    }

    // Execute inline scripts (keep order)
    for (const sc of scripts) {
      const src = sc.getAttribute('src');
      if (src) continue;
      runInlineScript(sc.textContent || '');
    }
  }

  
/* ===== Table row stagger reveal (premium) ===== */
function animateTableRows() {
  if (prefersReducedMotion()) return;
  try {
    const tables = document.querySelectorAll('table');
    tables.forEach((t) => {
      const rows = t.querySelectorAll('tbody tr');
      rows.forEach((r, i) => {
        r.classList.remove('kmu-row-enter');
        // cap to keep it snappy
        const d = Math.min(240, i * 22);
        r.style.animationDelay = d + 'ms';
        r.classList.add('kmu-row-enter');
      });
    });
  } catch (e) {}
}

function reInitAfterSwap(urlStr) {
    try { window.CSRF_TOKEN = getCsrfTokenFromDom(); } catch (e) {}
    try { initReveals(); } catch (e) {}
    try { initEndlevel3D(); } catch (e) {}
    try { initTilt(); } catch (e) {}
    try { initDynamicLight(); } catch (e) {}
    try { initCursorGlow(); } catch (e) {}
    try { initPowerControls(); } catch (e) {}
    try { initMagnetic(); } catch (e) {}
    try { initKpiSparklines(); } catch (e) {}
    try { initKpiHeatGlow(); } catch (e) {}
    try { initTableRowExpand(); } catch (e) {}
    try { initPasswordHelpers(); } catch (e) {}
    try { initFormValidationFx(); } catch (e) {}
    try { initSharedElements(); } catch (e) {}
    try { tableFilterInit(); } catch (e) {}
    try { springViewEnter(); } catch (e) {}
    try { scanCountUps(); } catch (e) {}
    try { animateTableRows(); } catch (e) {}
    try { initRoutePreload(); } catch (e) {}
    try { initTablePro(); } catch (e) {}
    try { initSfx(); } catch (e) {}
    try { initProductTour(); } catch (e) {}


    // Notify page scripts
    try {
      window.dispatchEvent(new CustomEvent('kmu:page', { detail: { url: urlStr } }));
    } catch (e) {}
  }

  async function fetchAndSwap(urlStr, opts) {
    opts = opts || {};
    const push = (opts.push !== false);
    const scrollTop = (opts.scrollTop !== false);
    const dir = (opts.dir === 'back') ? 'back' : 'forward';
    try { document.documentElement.dataset.navdir = dir; } catch (e) {}

    if (!shellEnabled()) {
      window.location.href = urlStr;
      return;
    }

    // Abort previous navigation
    if (window.__kmuShellAbort) {
      try { window.__kmuShellAbort.abort(); } catch (e) {}
    }
    const ac = new AbortController();
    window.__kmuShellAbort = ac;

    // Visual feedback
    try { playSfx('nav'); } catch (e) {}
    showSkeleton();
    setProgress(12, true);
    setProgress(74, false);

    let doc = null;
    let html = null;
    let fromCache = false;

    const cachedHtml = getCachedHtml(urlStr);
    if (cachedHtml) {
      fromCache = true;
      html = cachedHtml;
      doc = new DOMParser().parseFromString(html, 'text/html');
    } else {
      let resp;
      try {
        resp = await fetch(urlStr, {
          method: 'GET',
          headers: {
            'X-KMU-AppShell': '1',
            'X-Requested-With': 'kmu-appshell'
          },
          signal: ac.signal
        });
      } catch (e) {
        // Fallback
        window.location.href = urlStr;
        return;
      }

      // Non-HTML (download/export) -> fall back to native
      const ctype = (resp.headers.get('content-type') || '').toLowerCase();
      if (!ctype.includes('text/html')) {
        window.location.href = urlStr;
        return;
      }

      // Redirects / auth changes -> native
      if (resp.redirected) {
        window.location.href = resp.url;
        return;
      }

      html = await resp.text();
      try { putCachedHtml(urlStr, html); } catch (e) {}
      doc = new DOMParser().parseFromString(html, 'text/html');
    }

    const nextView = doc.getElementById('kmuShellView');
    const curView = document.getElementById('kmuShellView');

    if (!nextView || !curView) {
      window.location.href = urlStr;
      return;
    }

    const doSwapSync = () => {
      // Update title
      if (doc && doc.title) document.title = doc.title;

      // Swap main content
      curView.innerHTML = nextView.innerHTML;

      // Update page identity from fetched document (enables per-page 3D morph)
      try {
        const nb = (doc && doc.querySelector) ? doc.querySelector('body') : null;
        const dp = nb ? (nb.getAttribute('data-page') || '') : '';
        if (dp) document.body.setAttribute('data-page', dp);
      } catch (e) {}

      // Update active nav states in the persistent shell
      setActiveNavByUrl(urlStr);

      // Reset leaving state
      document.body.classList.remove('is-leaving');
      document.body.classList.add('is-ready');

      // Scroll to top (unless hash)
      if (scrollTop) {
        try {
          const u = new URL(urlStr, window.location.href);
          if (u.hash) {
            const el = document.querySelector(u.hash);
            if (el) el.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
          } else {
            window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
          }
        } catch (e) {
          window.scrollTo({ top: 0 });
        }
      }
    };

    // Use ViewTransition for SPA swaps (Chrome/Edge)
    if ('startViewTransition' in document && !prefersReducedMotion()) {
      try {
        await document.startViewTransition(() => { doSwapSync(); try { initSharedElements(); } catch (e) {} try { initKpiHeatGlow(); } catch (e) {} }).finished;
      } catch (e) {
        doSwapSync();
        try { initSharedElements(); } catch (e2) {}
        try { initKpiHeatGlow(); } catch (e2) {}
      }
    } else {
      doSwapSync();
      try { initSharedElements(); } catch (e) {}
      try { initKpiHeatGlow(); } catch (e) {}
    }

    // Update URL
    if (push) {
      try { history.pushState({ url: urlStr }, '', urlStr); } catch (e) {}
    }

    // Ensure CSRF token from new DOM (forms)
    try { window.CSRF_TOKEN = getCsrfTokenFromDom(); } catch (e) {}

    // Replace & run page scripts (dashboard.js / inline blocks)
    try { await replacePageScripts(doc); } catch (e) {}

    // Re-init UI bindings after swap
    reInitAfterSwap(urlStr);

    // Progress end
    setProgress(100, false);
    window.setTimeout(() => {
      setProgress(0, true);
      hideSkeleton();
    try { initReveals(); } catch (e) {}
    }, 120);
  }

  // Public API
  window.KMU_SHELL_NAVIGATE = (urlStr, opts) => fetchAndSwap(urlStr, opts);

  // Click interception (App Shell)
  document.addEventListener('click', (e) => {
    const a = e.target && e.target.closest ? e.target.closest('a') : null;
    if (!a) return;
    if (e.defaultPrevented) return;
    if (a.hasAttribute('download')) return;
    if (a.getAttribute('target') && a.getAttribute('target') !== '_self') return;
    if (a.dataset && (a.dataset.noShell === '1' || a.dataset.noTransition === '1')) return;

    // Modifiers -> let browser handle (new tab etc.)
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;

    const href = a.getAttribute('href') || '';
    if (!href || href.startsWith('#') || href.startsWith('mailto:') || href.startsWith('tel:')) return;

    // Resolve URL and ensure same origin
    let url;
    try { url = new URL(href, window.location.href); } catch (err) { return; }
    if (url.origin !== window.location.origin) return;

    // Same-page hash -> keep default
    if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return;

    // Only for GET navigations
    if ((a.getAttribute('data-method') || '').toLowerCase() === 'post') return;

    // Skip non-html paths (downloads/exports)
    if (!isHtmlLikePath(url)) return;

    // Avoid useless work
    if (sameUrl(url.toString(), window.location.href)) return;

    // Shell not ready -> fallback to native navigation, but keep leave fx
    if (!shellEnabled()) return;

    e.preventDefault();
    fetchAndSwap(url.toString(), { push: true, scrollTop: true, dir: 'forward' });
  }, { capture: true });

  // Back/forward
  window.addEventListener('popstate', (e) => {
    if (!shellEnabled()) return;
    fetchAndSwap(window.location.href, { push: false, scrollTop: true, dir: 'back' });
  }, { passive: true });
}

/* ===== 3D tilt (no libs) ===== */
function isLowPowerDevice() {
  try {
    const cores = navigator.hardwareConcurrency || 8;
    const mem = navigator.deviceMemory || 8;
    const coarse = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
    return coarse || cores <= 4 || mem <= 4;
  } catch (e) {
    return false;
  }
}

function initPerfMode() {
  // User preference can override auto detection.
  const pref = normalizePowerPref(getSaved(POWER_KEY, 'auto'));
  applyPowerPref(pref, false);
}

function normalizePowerPref(v){
  const s = (v || '').toLowerCase();
  return (s === 'low' || s === 'high' || s === 'max') ? s : 'auto';
}

function applyPowerPref(pref, persist){
  const p = normalizePowerPref(pref);
  let mode = p;
  if (p === 'auto') {
    const heavy = (function(){
      try { return document.body && document.body.dataset && document.body.dataset.pageWeight === 'heavy'; }
      catch (e) { return false; }
    })();
    // Auto: on data-heavy pages prefer smoothness over GPU background FX.
    mode = heavy ? 'low' : ((prefersReducedMotion() || isLowPowerDevice()) ? 'low' : 'high');
  }
  try {
    document.body.dataset.power = mode;
    document.body.dataset.powerPref = p;
  } catch (e) {}

  if (persist !== false) {
    try { localStorage.setItem(POWER_KEY, p); } catch (e) {}
  }

  syncPowerButtons(p);
  try { window.dispatchEvent(new CustomEvent('kmu:powerchange', { detail: { pref: p, mode } })); } catch (e) {}
}

function syncPowerButtons(pref){
  try {
    document.querySelectorAll('.power-option').forEach(btn => {
      const v = (btn.getAttribute('data-power') || 'auto').toLowerCase();
      const on = (v === pref);
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-current', on ? 'true' : 'false');
    });
  } catch (e) {}
}

function initPowerControls(){
  try {
    const pref = normalizePowerPref(getSaved(POWER_KEY, 'auto'));
    syncPowerButtons(pref);

    if (window.__kmuPowerFxBound !== '1') {
      window.__kmuPowerFxBound = '1';
      window.addEventListener('kmu:powerchange', () => {
        try { initDynamicLight(); } catch (e) {}
        try { initCursorGlow(); } catch (e) {}
        try { initMagnetic(); } catch (e) {}
        try { initKpiSparklines(); } catch (e) {}
      }, { passive: true });
    }

    document.querySelectorAll('.power-option').forEach(btn => {
      if (btn.dataset.powerBound === '1') return;
      btn.dataset.powerBound = '1';
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        const p = (btn.getAttribute('data-power') || 'auto').toLowerCase();
        applyPowerPref(p, true);
      });
    });
  } catch (e) {}
}

/* ===== Skeleton loader (premium feel) ===== */
function buildSkeletonLayer() {
  const layer = document.createElement('div');
  layer.className = 'skeleton-layer';
  layer.id = 'skeletonLayer';
  layer.setAttribute('aria-hidden', 'true');

  const card = document.createElement('div');
  card.className = 'skeleton-card dyn-light';
  const stack = document.createElement('div');
  stack.className = 'skeleton-stack';

  const title = document.createElement('div'); title.className = 'sk sk-title';
  const sub = document.createElement('div'); sub.className = 'sk sk-sub';
  const line1 = document.createElement('div'); line1.className = 'sk sk-line';
  const line2 = document.createElement('div'); line2.className = 'sk sk-line w80';
  const block = document.createElement('div'); block.className = 'sk sk-block';

  stack.appendChild(title);
  stack.appendChild(sub);
  stack.appendChild(line1);
  stack.appendChild(line2);
  stack.appendChild(block);

  card.appendChild(stack);
  layer.appendChild(card);
  return layer;
}

function initSkeleton() {
  if (prefersReducedMotion()) return;

  // Inject once
  if (document.getElementById('skeletonLayer')) return;

  const container = document.getElementById('mainCard') || document.getElementById('pageRoot') || document.body;
  // Ensure positioning context
  const style = window.getComputedStyle(container);
  if (style.position === 'static') {
    container.style.position = 'relative';
  }
  container.appendChild(buildSkeletonLayer());
}

function showSkeleton() {
  document.body.classList.add('show-skeleton');
}

function hideSkeleton() {
  document.body.classList.remove('show-skeleton');
}

function prefersReducedMotion() {
  try {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch (e) {
    return false;
  }
}


function initReveals() {
  try {
    // Disconnect old observer if any
    if (window.__kmuRevealObs && typeof window.__kmuRevealObs.disconnect === 'function') {
      try { window.__kmuRevealObs.disconnect(); } catch (e) {}
    }
    const els = Array.from(document.querySelectorAll('.reveal'));
    if (!els.length) return;

    // Reduced motion: show everything immediately
    if (prefersReducedMotion()) {
      els.forEach(el => el.classList.add('is-visible'));
      return;
    }

    // Fallback: ensure no blank pages even if observer fails
    const failsafe = window.setTimeout(() => {
      try {
        document.querySelectorAll('.reveal:not(.is-visible)').forEach(el => el.classList.add('is-visible'));
      } catch (e) {}
    }, 900);

    if (!('IntersectionObserver' in window)) {
      els.forEach(el => el.classList.add('is-visible'));
      window.clearTimeout(failsafe);
      return;
    }

    const obs = new IntersectionObserver((entries) => {
      entries.forEach((ent) => {
        if (ent.isIntersecting) {
          try { ent.target.classList.add('is-visible'); } catch (e) {}
          try { obs.unobserve(ent.target); } catch (e) {}
        }
      });
    }, { root: null, rootMargin: '0px 0px -8% 0px', threshold: 0.12 });

    window.__kmuRevealObs = obs;

    els.forEach((el) => {
      // Avoid re-observing already visible
      if (el.classList.contains('is-visible')) return;
      obs.observe(el);
    });

    // If everything becomes visible quickly, cancel failsafe
    window.setTimeout(() => {
      try {
        const remaining = document.querySelectorAll('.reveal:not(.is-visible)').length;
        if (!remaining) window.clearTimeout(failsafe);
      } catch (e) {}
    }, 350);
  } catch (e) {
    try { document.querySelectorAll('.reveal').forEach(el => el.classList.add('is-visible')); } catch (e2) {}
  }
}

window.KMU_INIT_REVEALS = initReveals;
function initTilt() {
  if (prefersReducedMotion()) return;
  try { if (document.body && document.body.dataset && document.body.dataset.power === 'low') return; } catch (e) {}
  try { if (isLowPowerDevice()) return; } catch (e) {}

  const els = document.querySelectorAll('[data-tilt]');
  if (!els.length) return;

  els.forEach((el) => {
    if (el.dataset.tiltBound === '1') return;
    el.dataset.tiltBound = '1';

    const max = Number(el.getAttribute('data-tilt-max') || 8);

    function setVars(rx, ry, px, py) {
      el.style.setProperty('--rx', rx.toFixed(2) + 'deg');
      el.style.setProperty('--ry', ry.toFixed(2) + 'deg');
      if (typeof px === 'number') el.style.setProperty('--mx', (px * 100).toFixed(1) + '%');
      if (typeof py === 'number') el.style.setProperty('--my', (py * 100).toFixed(1) + '%');
    }

    function onMove(ev) {
      if (ev.pointerType && ev.pointerType !== 'mouse') return; // keep scrolling on touch
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const px = (ev.clientX - r.left) / r.width;
      const py = (ev.clientY - r.top) / r.height;
      const dx = (px - 0.5) * 2;
      const dy = (py - 0.5) * 2;
      const ry = dx * max;
      const rx = -dy * max;
      setVars(rx, ry, px, py);
    }

    function onEnter(ev) {
      if (ev.pointerType && ev.pointerType !== 'mouse') return;
      el.classList.add('is-tilting');
    }

    function onLeave() {
      setVars(0, 0, 0.5, 0.35);
      el.classList.remove('is-tilting');
    }

    // Init defaults
    setVars(0, 0, 0.5, 0.35);

    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerenter', onEnter);
    el.addEventListener('pointerleave', onLeave);
  });
}

/* ===== Cursor glow (desktop pointer) ===== */
/* ===== Dynamic light source (mouse-follow) ===== */
function initDynamicLight() {
  // Skip on low power devices
  if (prefersReducedMotion()) return;
  if (document.body.dataset.power === 'low') return;

  const targets = new Set();
  document.querySelectorAll('.main-card-3d, [data-vt="auth"], .feature-card, .tilt-card').forEach(el => {
  el.classList.add('dyn-light');
  // For generic cards: add a sheen overlay (main-card already has its own ::after)
  if (!el.classList.contains('main-card-3d') && !el.classList.contains('skeleton-card')) {
    el.classList.add('dyn-sheen');
  }
  targets.add(el);
});

  targets.forEach(el => {
    if (el.dataset.dynLightBound === '1') return;
    el.dataset.dynLightBound = '1';
    let raf = 0;
    let last = null;

    const update = () => {
      raf = 0;
      if (document.body?.dataset?.power === 'low') return;
      if (!last) return;
      const r = el.getBoundingClientRect();
      const x = (last.clientX - r.left) / Math.max(1, r.width);
      const y = (last.clientY - r.top) / Math.max(1, r.height);
      const lx = Math.round(x * 1000) / 10;
      const ly = Math.round(y * 1000) / 10;
      el.style.setProperty('--lx', lx + '%');
      el.style.setProperty('--ly', ly + '%');
    };

    const onMove = (e) => {
      last = e;
      if (raf) return;
      raf = requestAnimationFrame(update);
    };

    const onLeave = () => {
      el.style.removeProperty('--lx');
      el.style.removeProperty('--ly');
      last = null;
    };

    el.addEventListener('pointermove', onMove, { passive: true });
    el.addEventListener('pointerleave', onLeave, { passive: true });
  });
}

/* ===== Endlevel 3D auto-enhancer (adds tilt + depth to most panels) ===== */
function initEndlevel3D(){
  try {
    if (!document.body) return;
    document.body.classList.add('endlevel-3d');

    const root = document.getElementById('pageRoot') || document;
    const items = root.querySelectorAll('.card, .kpi-tile, .ring-card, .pricing-card, .feature-card, .app-mock, .mock-card, .mock-kpi, .mini-panel');

    const canTilt = !prefersReducedMotion()
      && !(document.body.dataset && document.body.dataset.power === 'low')
      && !isLowPowerDevice()
      && (window.matchMedia ? window.matchMedia('(pointer:fine)').matches : true);

    items.forEach((el) => {
      if (!el) return;
      if (el.classList.contains('no-3d')) return;
      // Skip overlay UIs (they have their own motion rules)
      if (el.closest && (el.closest('#cmdk') || el.closest('#kmuHud') || el.closest('#kmuDemo') || el.closest('.modal'))) return;

      el.classList.add('kmu-3d');

      if (canTilt) {
        // Enable tilt system
        if (!el.classList.contains('tilt-card')) el.classList.add('tilt-card');

        // Depth preset
        if (!el.classList.contains('depth-md') && !el.classList.contains('depth-lg')) {
          el.classList.add(el.classList.contains('kpi-tile') ? 'depth-md' : 'depth-lg');
        }

        // Data attributes for initTilt()
        if (!el.hasAttribute('data-tilt')) el.setAttribute('data-tilt', '');

        if (!el.getAttribute('data-tilt-max')) {
          const hasTable = !!el.querySelector && !!el.querySelector('table');
          const hasCanvas = !!el.querySelector && !!el.querySelector('canvas');
          const max = hasTable ? 4 : (hasCanvas ? 5 : (el.classList.contains('kpi-tile') ? 6 : 7));
          el.setAttribute('data-tilt-max', String(max));
        }
      }
    });

    // Make page content itself a 3D stage for transitions
    const view = document.getElementById('kmuShellView');
    if (view) view.classList.add('kmu-3d-stage');
  } catch (e) {}
}

/* ===== Subtle cursor parallax for the whole UI (sets CSS vars) ===== */
function initParallax3D(){
  try {
    if (!document.body) return;
    if (prefersReducedMotion()) return;
    if (document.body.dataset && document.body.dataset.power === 'low') return;
    if (isLowPowerDevice()) return;
    if (window.matchMedia && !window.matchMedia('(pointer:fine)').matches) return;

    if (window.__kmuParallaxBound) return;
    window.__kmuParallaxBound = true;

    let raf = 0;
    let tx = 0, ty = 0;
    let cx = 0, cy = 0;

    const setVars = () => {
      raf = 0;
      cx += (tx - cx) * 0.12;
      cy += (ty - cy) * 0.12;

      const x1 = Math.round(cx * 10) / 10;
      const y1 = Math.round(cy * 10) / 10;

      document.documentElement.style.setProperty('--par-x', x1 + 'px');
      document.documentElement.style.setProperty('--par-y', y1 + 'px');
      document.documentElement.style.setProperty('--par-x2', (x1 * 0.55) + 'px');
      document.documentElement.style.setProperty('--par-y2', (y1 * 0.55) + 'px');
      document.documentElement.style.setProperty('--par-x3', (x1 * 0.25) + 'px');
      document.documentElement.style.setProperty('--par-y3', (y1 * 0.25) + 'px');
    };

    window.addEventListener('pointermove', (e) => {
      if (document.body.dataset && document.body.dataset.power === 'low') return;

      const w = Math.max(1, window.innerWidth);
      const h = Math.max(1, window.innerHeight);
      const px = (e.clientX / w) - 0.5;
      const py = (e.clientY / h) - 0.5;

      tx = px * 22;
      ty = py * 18;

      if (!raf) raf = requestAnimationFrame(setVars);
    }, { passive: true });

    document.addEventListener('mouseleave', () => {
      tx = 0; ty = 0;
      if (!raf) raf = requestAnimationFrame(setVars);
    }, { passive: true });

    window.addEventListener('blur', () => {
      tx = 0; ty = 0;
      if (!raf) raf = requestAnimationFrame(setVars);
    }, { passive: true });

    requestAnimationFrame(setVars);
  } catch (e) {}
}

function initCursorGlow() {
  const el = document.getElementById('cursorGlow');
  if (!el) return;
  if (prefersReducedMotion()) return;
  if (document.body?.dataset?.power === 'low') return;
  if (window.__kmuCursorGlowBound === '1') return;
  window.__kmuCursorGlowBound = '1';
  try {
    if (window.matchMedia && !window.matchMedia('(pointer:fine)').matches) return;
  } catch (e) {}

  let raf = 0;
  let x = -9999, y = -9999;

  function draw() {
    raf = 0;
    const dx = x - 260;
    const dy = y - 260;
    el.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;
  }

  window.addEventListener('pointermove', (e) => {
    if (document.body?.dataset?.power === 'low') return;
    x = e.clientX;
    y = e.clientY;
    if (!raf) raf = requestAnimationFrame(draw);
  }, { passive: true });
}

/* ===== Magnetic UI (buttons/items slightly follow cursor) ===== */
function initMagnetic(){
  try {
    if (prefersReducedMotion()) return;
    if (document.body?.dataset?.power === 'low') return;
    if (window.matchMedia && !window.matchMedia('(pointer:fine)').matches) return;

    // Prefer the modern translate property so we don't fight CSS transforms.
    const supportsTranslate = (() => {
      try { return ('translate' in document.documentElement.style); } catch (e) { return false; }
    })();
    if (!supportsTranslate) return;

    const els = document.querySelectorAll('.btn, .navitem, .dropdown-item');
    els.forEach((el) => {
      if (!el || el.dataset.magBound === '1') return;
      if (el.classList.contains('no-magnet')) return;
      // Skip tiny controls
      const r0 = el.getBoundingClientRect();
      if (r0.width < 28 || r0.height < 18) return;

      el.dataset.magBound = '1';
      el.classList.add('magnetic');

      const strength = el.classList.contains('dropdown-item') ? 6 : (el.classList.contains('navitem') ? 7 : 9);
      let raf = 0;
      let last = null;

      const update = () => {
        raf = 0;
        if (!last) return;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        const x = (last.clientX - r.left) / r.width;
        const y = (last.clientY - r.top) / r.height;
        const dx = (x - 0.5) * 2;
        const dy = (y - 0.5) * 2;
        const mx = Math.max(-1, Math.min(1, dx)) * strength;
        const my = Math.max(-1, Math.min(1, dy)) * strength;
        el.style.translate = `${mx.toFixed(2)}px ${my.toFixed(2)}px`;
        el.style.setProperty('--mag-x', mx.toFixed(2) + 'px');
        el.style.setProperty('--mag-y', my.toFixed(2) + 'px');
        el.style.setProperty('--mx', (x * 100).toFixed(1) + '%');
        el.style.setProperty('--my', (y * 100).toFixed(1) + '%');
      };

      const onMove = (e) => {
        last = e;
        if (!raf) raf = requestAnimationFrame(update);
      };
      const onLeave = () => {
        last = null;
        el.style.translate = '0px 0px';
        el.style.removeProperty('--mag-x');
        el.style.removeProperty('--mag-y');
        el.style.removeProperty('--mx');
        el.style.removeProperty('--my');
      };

      el.addEventListener('pointermove', onMove, { passive: true });
      el.addEventListener('pointerleave', onLeave, { passive: true });
    });
  } catch (e) {}
}

/* ===== KPI Sparklines (tiny charts in KPI tiles) ===== */
function initKpiSparklines(){
  try {
    if (!document.querySelector('.kpi-tile')) return;

    window.KMU_SPARKLINES = window.KMU_SPARKLINES || (function(){
      const api = {
        tiles: [],
        series: null,
        init(){
          api.tiles = [];
          const tiles = document.querySelectorAll('.kpi-tile');
          tiles.forEach((tile) => {
            if (!tile || tile.dataset.sparkBound === '1') {
              // Still track existing canvas if present
              const c0 = tile && tile.querySelector ? tile.querySelector('canvas.kpi-sparkline') : null;
              if (tile && c0) api.tiles.push({ tile, canvas: c0, key: tile.dataset.sparkKey || guessKey(tile) });
              return;
            }
            tile.dataset.sparkBound = '1';
            tile.classList.add('has-spark');
            const key = guessKey(tile);
            tile.dataset.sparkKey = key;
            let canvas = tile.querySelector('canvas.kpi-sparkline');
            if (!canvas) {
              canvas = document.createElement('canvas');
              canvas.className = 'kpi-sparkline';
              canvas.setAttribute('aria-hidden', 'true');
              tile.appendChild(canvas);
            }
            api.tiles.push({ tile, canvas, key });
          });
        },
        render(map){
          api.series = map || api.series || null;
          api.tiles.forEach(({canvas, key}) => {
            const arr = (api.series && Array.isArray(api.series[key])) ? api.series[key] : null;
            drawSpark(canvas, arr || makeSeries(key), key);
          });
        }
      };

      function guessKey(tile){
        try {
          if (tile.querySelector('#kpiMtdIncome')) return 'income';
          if (tile.querySelector('#kpiMtdExpense')) return 'expense';
          if (tile.querySelector('#kpiMtdNet')) return 'net';
          if (tile.querySelector('#kpiCash')) return 'cash';
          if (tile.querySelector('#kpiQuality')) return 'quality';
          if (tile.querySelector('#kpiUnmatched')) return 'unmatched';
          return (tile.querySelector('.kpi-label')?.textContent || 'kpi').toLowerCase().replace(/[^a-z0-9]+/g,'_');
        } catch (e) { return 'kpi'; }
      }

      function hashStr(s){
        let h = 2166136261;
        for (let i=0;i<s.length;i++){
          h ^= s.charCodeAt(i);
          h = Math.imul(h, 16777619);
        }
        return (h >>> 0);
      }

      function makeSeries(key){
        const n = 24;
        const out = new Array(n);
        let seed = hashStr(String(key));
        let v = 0.55;
        for (let i=0;i<n;i++){
          seed = (seed * 1664525 + 1013904223) >>> 0;
          const r = (seed / 0xffffffff) - 0.5;
          const drift = Math.sin(i*0.35) * 0.03;
          v += r * 0.09 + drift;
          v = Math.max(0.12, Math.min(0.95, v));
          out[i] = v;
        }
        return out;
      }

      function cssVar(name, fallback){
        try {
          const v = getComputedStyle(document.body).getPropertyValue(name);
          return (v && v.trim()) ? v.trim() : fallback;
        } catch(e){ return fallback; }
      }

      function resizeCanvas(canvas){
        const dpr = window.devicePixelRatio || 1;
        const rect = canvas.getBoundingClientRect();
        const w = Math.max(1, Math.floor(rect.width * dpr));
        const h = Math.max(1, Math.floor(rect.height * dpr));
        if (canvas.width !== w || canvas.height !== h){
          canvas.width = w;
          canvas.height = h;
        }
      }

      function drawSpark(canvas, series, key){
        try {
          const ctx = canvas.getContext('2d');
          if (!ctx) return;
          resizeCanvas(canvas);
          const w = canvas.width, h = canvas.height;
          ctx.clearRect(0,0,w,h);
          if (!series || series.length < 2) return;

          const accent = cssVar('--accent', '#e31b23');
          const accent2 = cssVar('--accent2', '#8aa2ff');

          // Choose color per KPI
          const cA = (key === 'expense') ? accent : (key === 'income' ? accent2 : accent);
          const cB = (key === 'net') ? accent2 : (key === 'cash' ? accent2 : cA);

          // Normalize series to [0..1]
          let min = Infinity, max = -Infinity;
          for (const v of series){
            const n = Number(v);
            if (!Number.isFinite(n)) continue;
            min = Math.min(min, n);
            max = Math.max(max, n);
          }
          if (!Number.isFinite(min) || !Number.isFinite(max) || max === min){
            min = 0; max = 1;
          }

          const pad = Math.max(6, Math.floor(w * 0.06));
          const X = (i) => pad + (i/(series.length-1))*(w - pad*2);
          const Y = (v) => {
            const t = (Number(v) - min) / (max - min);
            return (h - pad) - t * (h - pad*2);
          };

          // Underfill
          ctx.beginPath();
          for (let i=0;i<series.length;i++){
            const x = X(i);
            const y = Y(series[i]);
            if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
          }
          ctx.lineTo(X(series.length-1), h - pad);
          ctx.lineTo(X(0), h - pad);
          ctx.closePath();

          const g = ctx.createLinearGradient(0,0,w,0);
          g.addColorStop(0, cA);
          g.addColorStop(1, cB);
          const fill = ctx.createLinearGradient(0,0,0,h);
          fill.addColorStop(0, 'rgba(255,255,255,0.14)');
          fill.addColorStop(1, 'rgba(255,255,255,0.00)');

          ctx.globalAlpha = 0.18;
          ctx.fillStyle = g;
          ctx.fill();
          ctx.globalAlpha = 0.10;
          ctx.fillStyle = fill;
          ctx.fill();

          // Stroke
          ctx.globalAlpha = 0.92;
          ctx.strokeStyle = g;
          ctx.lineWidth = Math.max(1, Math.floor(w * 0.03));
          ctx.lineJoin = 'round';
          ctx.lineCap = 'round';
          ctx.beginPath();
          for (let i=0;i<series.length;i++){
            const x = X(i);
            const y = Y(series[i]);
            if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
          }
          ctx.stroke();

          // Glow pass (skip in performance mode)
          if (document.body?.dataset?.power !== 'low' && !prefersReducedMotion()){
            ctx.globalCompositeOperation = 'lighter';
            ctx.globalAlpha = 0.16;
            ctx.lineWidth = Math.max(2, Math.floor(w * 0.06));
            ctx.stroke();
            ctx.globalCompositeOperation = 'source-over';
          }
          ctx.globalAlpha = 1;
        } catch (e) {}
      }

      return api;
    })();

    window.KMU_SPARKLINES.init();
    // Render with latest known data if available.
    window.KMU_SPARKLINES.render(window.__kmuDashSpark || null);
  } catch (e) {}
}

/* ===== Table Row Expand (click row to reveal details) ===== */

/* ===== KPI Heat Glow (value‑based) ===== */
function initKpiHeatGlow(){
  try {
    const strip = document.querySelector('.kpi-strip');
    if (!strip) return;

    window.KMU_KPI_HEAT = window.KMU_KPI_HEAT || {};
    const api = window.KMU_KPI_HEAT;

    function parseNumberFromText(txt){
      try {
        const s = String(txt || '').replace(/\u00a0/g,' ').trim();
        // Keep minus sign; remove currency and thousands separators
        const cleaned = s
          .replace(/€/g,'')
          .replace(/[^\d,.\-]/g,'')
          .replace(/\.(?=\d{3}(\D|$))/g,'')   // remove thousands dots (de-DE)
          .replace(/,(?=\d{1,2}(\D|$))/g,'.'); // comma decimal -> dot
        const m = cleaned.match(/-?\d+(\.\d+)?/);
        if (!m) return NaN;
        return Number(m[0]);
      } catch (e) { return NaN; }
    }

    function apply(){
      const tiles = Array.from(document.querySelectorAll('.kpi-strip .kpi-tile'));
      if (!tiles.length) return;

      // Collect magnitudes for normalization
      const mags = [];
      tiles.forEach((tile) => {
        const vEl = tile.querySelector('.kpi-value');
        const n = parseNumberFromText(vEl ? vEl.textContent : '');
        if (Number.isFinite(n)) mags.push(Math.abs(n));
      });
      const maxAbs = mags.length ? Math.max.apply(null, mags) : 0;

      tiles.forEach((tile) => {
        const label = (tile.querySelector('.kpi-label')?.textContent || '').toLowerCase();
        const vEl = tile.querySelector('.kpi-value');
        const n = parseNumberFromText(vEl ? vEl.textContent : '');
        let heat = 0;

        // Special: percentages (Quality)
        if (label.includes('quality') || label.includes('qualität') || label.includes('data')) {
          const pct = Math.max(0, Math.min(100, parseNumberFromText(vEl ? vEl.textContent : '0')));
          heat = Math.pow((pct / 100), 0.75);
        } else if (Number.isFinite(n) && maxAbs > 0) {
          heat = Math.pow(Math.min(1, Math.abs(n) / maxAbs), 0.65);
        } else {
          heat = 0.18;
        }

        // Choose heat color (expenses/negative lean to accent2)
        let heatColor = 'var(--accent)';
        if (label.includes('kosten') || label.includes('ausgaben') || label.includes('expense') || label.includes('abgleich')) {
          heatColor = 'var(--accent2)';
        }
        if (Number.isFinite(n) && n < 0) heatColor = 'var(--accent2)';

        tile.style.setProperty('--heat', String(Math.max(0, Math.min(1, heat))));
        tile.style.setProperty('--heat-color', heatColor);
        tile.classList.toggle('is-heat', heat > 0.02);
        tile.classList.toggle('is-negative', heatColor.indexOf('accent2') >= 0);
      });
    }

    api.apply = apply;

    // Debounced observer for live countups / async updates
    if (!strip.dataset.heatBound) {
      strip.dataset.heatBound = '1';
      let t = 0;
      const schedule = () => {
        if (document.body?.dataset?.power === 'low') return; // keep light on perf mode
        if (t) return;
        t = window.setTimeout(() => { t = 0; apply(); }, 120);
      };
      try {
        const mo = new MutationObserver(schedule);
        mo.observe(strip, { subtree: true, characterData: true, childList: true });
      } catch (e) {}
      window.addEventListener('kmu:themechange', () => setTimeout(apply, 120), { passive: true });
      window.addEventListener('kmu:modechange', () => setTimeout(apply, 120), { passive: true });
      window.addEventListener('kmu:powerchange', () => setTimeout(apply, 120), { passive: true });
    }

    // Initial apply + after countup finishes
    apply();
    setTimeout(apply, 950);
  } catch (e) {}
}


function initTableRowExpand(){
  try {
    const tables = document.querySelectorAll('table#dataTable, table[data-expand="1"], table.table-expand');
    if (!tables.length) return;

    tables.forEach((table) => {
      if (!table) return;
      table.classList.add('table-expandable');

      const headCells = Array.from(table.querySelectorAll('thead th')).map(th => (th.textContent || '').trim());
      const rows = table.querySelectorAll('tbody tr');
      rows.forEach((tr) => {
        if (!tr || tr.dataset.expandBound === '1') return;
        tr.dataset.expandBound = '1';
        tr.classList.add('row-expand');
        tr.tabIndex = 0;
        tr.setAttribute('role', 'button');
        tr.setAttribute('aria-expanded', 'false');

        // caret icon in first cell
        const first = tr.querySelector('td');
        if (first && !first.querySelector('.row-caret')){
          const c = document.createElement('span');
          c.className = 'row-caret';
          c.innerHTML = '<i class="bi bi-chevron-right"></i>';
          first.prepend(c);
        }

        const toggle = () => {
          const expanded = tr.dataset.expanded === '1';
          if (expanded){
            // collapse
            const next = tr.nextElementSibling;
            if (next && next.classList.contains('table-detail-row')) next.remove();
            tr.dataset.expanded = '0';
            tr.setAttribute('aria-expanded', 'false');
            tr.classList.remove('is-expanded');
            return;
          }

          // expand
          const tds = Array.from(tr.querySelectorAll('td'));
          const cols = Math.max(1, headCells.length || tds.length);

          const detailRow = document.createElement('tr');
          detailRow.className = 'table-detail-row';
          const td = document.createElement('td');
          td.colSpan = cols;
          const card = document.createElement('div');
          card.className = 'row-detail-card';
          const grid = document.createElement('div');
          grid.className = 'row-detail-grid';

          for (let i=0;i<tds.length;i++){
            const header = headCells[i] || `Feld ${i+1}`;
            const val = (tds[i].innerText || '').trim();
            // Skip action-only columns
            const isAction = /aktion|action|löschen|delete/i.test(header);
            if (isAction) continue;
            if (!val) continue;

            const item = document.createElement('div');
            item.className = 'row-detail-item';
            item.innerHTML = `<div class="row-detail-k">${escapeHtml(header)}</div><div class="row-detail-v">${escapeHtml(val)}</div>`;
            grid.appendChild(item);
          }

          if (!grid.children.length){
            grid.innerHTML = '<div class="text-muted small">Keine Details verfügbar.</div>';
          }

          card.appendChild(grid);
          td.appendChild(card);
          detailRow.appendChild(td);

          tr.insertAdjacentElement('afterend', detailRow);
          tr.dataset.expanded = '1';
          tr.setAttribute('aria-expanded', 'true');
          tr.classList.add('is-expanded');
        };

        tr.addEventListener('click', (e) => {
          // Don't toggle when user clicks an interactive control.
          const t = e.target;
          if (!t) return;
          if (t.closest('a, button, input, select, textarea, label, .dropdown, .btn')) return;
          toggle();
        });

        tr.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            toggle();
          }
        });
      });
    });
  } catch (e) {}
}

/* ===== Table Pro Mode: heatmap + smart sticky top ===== */
function parseDeNumber(raw){
  if (raw == null) return NaN;
  let s = String(raw).trim();
  if (!s) return NaN;
  // remove currency and non-numeric
  s = s.replace(/€/g, '').replace(/\s/g, '');
  // de-DE: 1.234,56
  s = s.replace(/\./g, '').replace(/,/g, '.');
  // remove remaining letters
  s = s.replace(/[^\d\.\-]/g, '');
  const n = parseFloat(s);
  return Number.isFinite(n) ? n : NaN;
}

function updateStickyTopVar(){
  try {
    const nav = document.querySelector('.navbar.sticky-top');
    const h = nav ? nav.getBoundingClientRect().height : 64;
    const top = Math.round(h + 10);
    document.body.style.setProperty('--sticky-top', top + 'px');
  } catch (e) {}
}

function applyHeatmap(table){
  try {
    if (!table) return;
    // Skip if already done
    if (table.dataset.heatDone === '1') return;
    table.dataset.heatDone = '1';

    const rows = Array.from(table.querySelectorAll('tbody tr')).filter(tr => tr && tr.children && tr.children.length);
    if (rows.length < 4) return;

    const colCount = Math.max(0, rows[0].children.length);
    if (colCount < 2) return;

    // For each column, collect numeric values
    const cols = [];
    for (let ci = 0; ci < colCount; ci++){
      const vals = [];
      rows.forEach(tr => {
        const td = tr.children[ci];
        if (!td) return;
        const n = parseDeNumber(td.textContent);
        if (Number.isFinite(n)) vals.push(n);
      });
      if (vals.length >= Math.max(4, Math.floor(rows.length * 0.5))){
        const min = Math.min(...vals);
        const max = Math.max(...vals);
        if (max - min > 0.0001){
          cols.push({ ci, min, max });
        }
      }
    }

    if (!cols.length) return;

    // Apply per cell
    cols.forEach(c => {
      rows.forEach(tr => {
        const td = tr.children[c.ci];
        if (!td) return;
        const n = parseDeNumber(td.textContent);
        if (!Number.isFinite(n)) return;
        const t = (n - c.min) / (c.max - c.min);
        const heat = Math.max(0, Math.min(1, 0.12 + t * 0.55));
        td.classList.add('heat-cell');
        td.style.setProperty('--heat', heat.toFixed(3));
      });
    });
  } catch (e) {}
}

function initTablePro(){
  try {
    updateStickyTopVar();
    const tables = document.querySelectorAll('table.table');
    tables.forEach(t => {
      if (!t) return;
      if (t.dataset.proBound === '1') { 
        // still apply heatmap if new rows inserted
        applyHeatmap(t);
        return; 
      }
      t.dataset.proBound = '1';
      t.classList.add('table-pro');
      applyHeatmap(t);
    });
  } catch (e) {}
}

/* ===== Product Tour (lightweight, no dependencies) ===== */
function buildTourTooltip(){
  const el = document.createElement('div');
  el.className = 'tour-tooltip';
  el.innerHTML = `
    <div class="tour-title" id="tourTitle"></div>
    <div class="tour-body" id="tourBody"></div>
    <div class="tour-cta">
      <button class="btn btn-sm btn-neo-outline" type="button" id="tourPrev"><i class="bi bi-arrow-left me-1"></i>Zurück</button>
      <button class="btn btn-sm btn-neo" type="button" id="tourNext">Weiter<i class="bi bi-arrow-right ms-1"></i></button>
      <button class="btn btn-sm btn-outline-secondary" type="button" id="tourDone">Fertig</button>
    </div>
  `;
  return el;
}

function positionTourTooltip(tip, target){
  try {
    if (!tip || !target) return;
    const r = target.getBoundingClientRect();
    // Start right of target
    let x = r.right + 14;
    let y = r.top;
    // Measure tip
    const w = tip.offsetWidth || 360;
    const h = tip.offsetHeight || 160;

    if (x + w > window.innerWidth - 12) x = r.left - w - 14;
    if (x < 12) x = 12;

    // Keep on-screen vertically
    y = Math.max(12, Math.min(window.innerHeight - h - 12, y));
    tip.style.left = Math.round(x) + 'px';
    tip.style.top = Math.round(y) + 'px';
  } catch (e) {}
}

function startProductTour(force){
  try {
    if (!force && getSaved(TOUR_DONE_KEY, '') === '1') return;
    if (prefersReducedMotion() && !force) return;

    const steps = [
      { title: "Navigation", body: "Sidebar + Top‑Nav: schnelle Sprünge zwischen Dashboard, Umsatz, Geld, Kunden & Ausgaben.", sel: ".sidebar .navstack, .navbar" },
      { title: "Design & Performance", body: "Theme, Presets, Akzent & Performance‑Modus (Ultra/Performance) werden lokal gespeichert.", sel: ".glass-menu, .dropdown .nav-link.dropdown-toggle, .power-option" },
      { title: "Suche", body: "Global Search (/) für Inhalte & Shortcuts. Command Palette: Ctrl+K.", sel: ".searchbar, #openCmdk, #globalSearch" },
      { title: "Tabellen Pro", body: "Sticky Header + Spotlight + Heat‑Map helfen beim schnellen Lesen großer Listen.", sel: "table.table" },
      { title: "Exporte", body: "CSV/GoBD/DATEV‑Exports findest du in den jeweiligen Modulen (Buttons oben rechts).", sel: "a.btn[href*='export'], a.btn[href*='gobd'], a.btn[href*='csv'], .btn[href*='export']" }
    ];

    let i = 0;
    const tip = buildTourTooltip();
    document.body.appendChild(tip);

    const titleEl = tip.querySelector('#tourTitle');
    const bodyEl = tip.querySelector('#tourBody');
    const prevBtn = tip.querySelector('#tourPrev');
    const nextBtn = tip.querySelector('#tourNext');
    const doneBtn = tip.querySelector('#tourDone');

    function cleanup(){
      try {
        document.querySelectorAll('.tour-target').forEach(n => n.classList.remove('tour-target'));
        tip.remove();
      } catch (e) {}
      try { localStorage.setItem(TOUR_DONE_KEY, '1'); } catch (e) {}
    }

    function pickTarget(sel){
      if (!sel) return null;
      const candidates = document.querySelectorAll(sel);
      for (const c of candidates){
        const r = c.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return c;
      }
      return null;
    }

    function render(){
      // Clear old
      document.querySelectorAll('.tour-target').forEach(n => n.classList.remove('tour-target'));

      // Find next valid step target
      let s = steps[i];
      let tgt = pickTarget(s.sel);
      let guard = 0;
      while (!tgt && guard < steps.length){
        i = (i + 1) % steps.length;
        s = steps[i];
        tgt = pickTarget(s.sel);
        guard++;
      }

      if (!tgt) { cleanup(); return; }

      tgt.classList.add('tour-target');
      titleEl.textContent = s.title;
      bodyEl.textContent = s.body;

      prevBtn.disabled = (i === 0);
      nextBtn.textContent = (i === steps.length - 1) ? "Finish" : "Weiter";

      // Scroll into view if needed
      try { tgt.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' }); } catch (e) {}

      // Position tooltip after layout
      setTimeout(() => positionTourTooltip(tip, tgt), 30);
    }

    prevBtn.addEventListener('click', () => { i = Math.max(0, i - 1); playSfx('click'); render(); });
    nextBtn.addEventListener('click', () => {
      playSfx('click');
      if (i >= steps.length - 1) { cleanup(); return; }
      i = Math.min(steps.length - 1, i + 1);
      render();
    });
    doneBtn.addEventListener('click', () => { playSfx('close'); cleanup(); });

    // Click outside tooltip ends tour
    tip.addEventListener('click', (e) => e.stopPropagation());
    document.addEventListener('click', (e) => {
      const isTip = e.target && e.target.closest && e.target.closest('.tour-tooltip');
      if (isTip) return;
      cleanup();
    }, { once: true });

    window.addEventListener('resize', () => {
      const tgt = document.querySelector('.tour-target');
      if (tgt) positionTourTooltip(tip, tgt);
    }, { passive: true });

    playSfx('open');
    render();
  } catch (e) {}
}

function initProductTour(){
  try {
    if (window.__kmuTourBound) return;
    window.__kmuTourBound = true;

    // Expose for Command Palette actions
    window.KMU_START_TOUR = () => startProductTour(true);

    document.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('.tour-start') : null;
      if (!btn) return;
      e.preventDefault();
      startProductTour(true);
    }, true);

    // "What's new" / first-run: only once per UI version
    const seenVer = getSaved(UI_VERSION_KEY, '');
    if (seenVer !== UI_VERSION) {
      try { localStorage.setItem(UI_VERSION_KEY, UI_VERSION); } catch (e) {}
      // Auto tour on first time of this UI version (only if user hasn't finished)
      if (getSaved(TOUR_DONE_KEY, '') !== '1' && document.body && document.body.dataset && document.body.dataset.appShell === '1' && document.querySelector('.sidebar')) {
        setTimeout(() => startProductTour(false), 900);
      }
    }
  } catch (e) {}
}


/* ===== Keyboard shortcuts ===== */
function initShortcuts() {
  const search = document.getElementById("globalSearch");
  window.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
    const typing = tag === "input" || tag === "textarea" || (e.target && e.target.isContentEditable);

    // "/" focuses global search
    if (!typing && e.key === "/" && search) {
      e.preventDefault();
      search.focus();
      search.select();
      return;
    }

    // Ctrl+K / Cmd+K opens Command Palette (falls vorhanden)
    if (!typing && (e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "k")) {
      e.preventDefault();
      if (window.KMU_CMDK && typeof window.KMU_CMDK.open === "function") {
        window.KMU_CMDK.open();
      } else if (search) {
        search.focus();
        search.select();
      }
    }
  });
}

/* ===== Command Palette (Ctrl+K) ===== */
function initCmdk() {
  const root = document.getElementById("cmdk");
  const input = document.getElementById("cmdkInput");
  const list = document.getElementById("cmdkList");
  if (!root || !input || !list) return;

  const commands = Array.isArray(window.KMU_COMMANDS) ? window.KMU_COMMANDS : [];
  let open = false;
  let active = 0;
  let shown = [];

  function scoreItem(item, q) {
    const hay = `${item.title || ""} ${item.hint || ""} ${item.keywords || ""}`.toLowerCase();
    if (!q) return 1;
    if (hay.includes(q)) return 10;
    // Soft match: all tokens
    const toks = q.split(/\s+/).filter(Boolean);
    return toks.every(t => hay.includes(t)) ? 6 : 0;
  }

  function runCommand(cmd){
    try {
      if (!cmd) return;
      if (cmd.action && typeof window[cmd.action] === 'function') {
        try { playSfx('click'); } catch (e) {}
        window[cmd.action]();
        doClose();
        return;
      }
      if (cmd.href) {
        try { playSfx('click'); } catch (e) {}
        window.location.href = cmd.href;
        doClose();
      }
    } catch (e) {}
  }

  function render(q) {
    const query = (q || "").trim().toLowerCase();
    const ranked = commands
      .map((c) => ({ c, s: scoreItem(c, query) }))
      .filter(x => x.s > 0)
      .sort((a,b) => b.s - a.s)
      .slice(0, 10)
      .map(x => x.c);

    shown = ranked;
    if (active >= shown.length) active = 0;

    if (!shown.length) {
      list.innerHTML = '<div class="cmdk-empty">Keine Treffer</div>';
      return;
    }

    list.innerHTML = shown.map((c, idx) => {
      const isActive = idx === active;
      return `
        <button class="cmdk-item ${isActive ? "active" : ""}" type="button" role="option" data-idx="${idx}">
          <div class="cmdk-item-title">${escapeHtml(c.title || "")}</div>
          <div class="cmdk-item-hint">${escapeHtml(c.hint || "")}</div>
        </button>
      `;
    }).join("");

    list.querySelectorAll(".cmdk-item").forEach(btn => {
      btn.addEventListener("click", () => {
        const i = Number(btn.getAttribute("data-idx") || 0);
        const cmd = shown[i];
        runCommand(cmd);
      });
    });
  }

  function doOpen() {
    try { playSfx('open'); } catch (e) {}
    open = true;
    root.classList.add("is-open");
    root.setAttribute("aria-hidden", "false");
    document.body.classList.add("cmdk-open");
    input.value = "";
    active = 0;
    render("");
    setTimeout(() => { input.focus(); }, 0);
  }

  function doClose() {
    try { playSfx('close'); } catch (e) {}
    open = false;
    root.classList.remove("is-open");
    root.setAttribute("aria-hidden", "true");
    document.body.classList.remove("cmdk-open");
  }

  function isOpen() { return open; }

  input.addEventListener("input", () => render(input.value));

  // Keyboard navigation inside palette
  window.addEventListener("keydown", (e) => {
    if (!open) return;
    if (e.key === "Escape") {
      e.preventDefault();
      doClose();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      active = Math.min(shown.length - 1, active + 1);
      render(input.value);
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      active = Math.max(0, active - 1);
      render(input.value);
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      const cmd = shown[active];
      runCommand(cmd);
      return;
    }
  });

  // Click outside closes
  root.querySelectorAll("[data-cmdk-close]").forEach(el => {
    el.addEventListener("click", () => doClose());
  });

  window.KMU_CMDK = {
    open: doOpen,
    close: doClose,
    toggle: () => (open ? doClose() : doOpen()),
    isOpen
  };
}

/* ===== Auth polish: password toggle + capslock hint + invalid shake ===== */
function initPasswordHelpers() {
  // Toggle visibility
  document.querySelectorAll('[data-pw-toggle]').forEach(btn => {
    btn.addEventListener('click', () => {
      const sel = btn.getAttribute('data-pw-toggle');
      const input = sel ? document.querySelector(sel) : null;
      if (!input) return;
      const isPw = (input.getAttribute('type') || 'password') === 'password';
      input.setAttribute('type', isPw ? 'text' : 'password');
      const icon = btn.querySelector('i');
      if (icon) icon.className = 'bi ' + (isPw ? 'bi-eye-slash' : 'bi-eye');
      btn.setAttribute('aria-label', isPw ? 'Passwort verbergen' : 'Passwort anzeigen');
    });
  });

  // Caps lock hint
  document.querySelectorAll('[data-caps-hint]').forEach(hint => {
    const sel = hint.getAttribute('data-caps-hint');
    const input = sel ? document.querySelector(sel) : null;
    if (!input) return;

    function update(ev) {
      try {
        const on = ev && typeof ev.getModifierState === 'function' ? ev.getModifierState('CapsLock') : false;
        hint.hidden = !on;
      } catch (e) {
        hint.hidden = true;
      }
    }
    input.addEventListener('keyup', update);
    input.addEventListener('keydown', update);
    input.addEventListener('blur', () => { hint.hidden = true; });
  });
}

function initFormValidationFx() {
  document.querySelectorAll('form').forEach(form => {
    if (form.dataset.fxBound === '1') return;
    form.dataset.fxBound = '1';

    form.addEventListener('submit', (e) => {
      if (typeof form.checkValidity === 'function' && !form.checkValidity()) {
        // Let browser show native messages, but add a quick shake on the card
        const host = form.closest('.auth-card-primary') || form.closest('.card') || form;
        if (host) {
          host.classList.remove('shake');
          // reflow
          void host.offsetWidth;
          host.classList.add('shake');
          setTimeout(() => host.classList.remove('shake'), 500);
        }
      }
    }, { capture: true });
  });
}



/* ===== Ultra 3D: Canvas Starfield (WebGL with 2D fallback) ===== */
function parseCssColorToRgb(css) {
  const s = (css || '').trim();
  // Hex
  if (s.startsWith('#')) {
    let h = s.slice(1);
    if (h.length === 3) h = h.split('').map(ch => ch + ch).join('');
    if (h.length === 6) {
      const n = parseInt(h, 16);
      return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
    }
  }
  // rgb(a)
  const m = s.match(/rgba?\(([^)]+)\)/i);
  if (m) {
    const parts = m[1].split(',').map(x => parseFloat(x.trim()));
    if (parts.length >= 3) return [parts[0] / 255, parts[1] / 255, parts[2] / 255];
  }
  return [1, 1, 1];
}

function getAccentRgb() {
  const cs = getComputedStyle(document.body);
  const c1 = parseCssColorToRgb(cs.getPropertyValue('--accent'));
  const c2 = parseCssColorToRgb(cs.getPropertyValue('--accent2'));
  return { c1, c2 };
}

function fitCanvasToParent(canvas) {
  const parent = canvas.parentElement;
  if (!parent) return { w: 0, h: 0, dpr: 1 };
  const r = parent.getBoundingClientRect();
  const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
  const w = Math.max(1, Math.floor(r.width * dpr));
  const h = Math.max(1, Math.floor(r.height * dpr));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  canvas.style.width = r.width + 'px';
  canvas.style.height = r.height + 'px';
  return { w, h, dpr };
}

function createShader(gl, type, src) {
  const sh = gl.createShader(type);
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    const err = gl.getShaderInfoLog(sh);
    gl.deleteShader(sh);
    throw new Error(err || 'Shader compile failed');
  }
  return sh;
}

function createProgram(gl, vsSrc, fsSrc) {
  const vs = createShader(gl, gl.VERTEX_SHADER, vsSrc);
  const fs = createShader(gl, gl.FRAGMENT_SHADER, fsSrc);
  const prog = gl.createProgram();
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    const err = gl.getProgramInfoLog(prog);
    gl.deleteProgram(prog);
    throw new Error(err || 'Program link failed');
  }
  return prog;
}

function startStarfieldWebGL(canvas, density) {
  const gl = canvas.getContext('webgl', { alpha: true, antialias: true, premultipliedAlpha: true })
          || canvas.getContext('experimental-webgl');
  if (!gl) return null;

  const vsSrc = `\n  attribute vec3 a_pos;\n  uniform vec2 u_mouse;\n  uniform float u_ps;\n  void main(){\n    vec3 p = a_pos;\n    // subtle parallax\n    p.xy += (u_mouse - vec2(0.5)) * 0.22 * (1.0 - p.z);\n    float z = p.z;\n    float scale = 1.0 / (0.35 + z*1.55);\n    vec2 clip = p.xy * scale;\n    gl_Position = vec4(clip, 0.0, 1.0);\n    gl_PointSize = u_ps * scale;\n  }\n  `;

  const fsSrc = `\n  precision mediump float;\n  uniform vec3 u_c1;\n  uniform vec3 u_c2;\n  void main(){\n    vec2 uv = gl_PointCoord - vec2(0.5);\n    float d = length(uv);\n    float a = smoothstep(0.52, 0.0, d);\n    vec3 col = mix(u_c1, u_c2, gl_PointCoord.x);\n    // extra core\n    a *= 0.85 + 0.35 * smoothstep(0.26, 0.0, d);\n    gl_FragColor = vec4(col, a);\n  }\n  `;

  let prog;
  try { prog = createProgram(gl, vsSrc, fsSrc); } catch (e) { return null; }

  const aPos = gl.getAttribLocation(prog, 'a_pos');
  const uMouse = gl.getUniformLocation(prog, 'u_mouse');
  const uPs = gl.getUniformLocation(prog, 'u_ps');
  const uC1 = gl.getUniformLocation(prog, 'u_c1');
  const uC2 = gl.getUniformLocation(prog, 'u_c2');

  const buf = gl.createBuffer();

  let { w, h } = fitCanvasToParent(canvas);
  gl.viewport(0, 0, w, h);

  const count = Math.max(320, Math.floor((w * h) * density));
  const pos = new Float32Array(count * 3);
  const speed = new Float32Array(count);

  function rand(a, b) { return a + Math.random() * (b - a); }

  for (let i = 0; i < count; i++) {
    pos[i*3+0] = rand(-1, 1);
    pos[i*3+1] = rand(-1, 1);
    pos[i*3+2] = rand(0, 1);
    speed[i] = rand(0.0022, 0.0075);
  }

  gl.clearColor(0, 0, 0, 0);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.enableVertexAttribArray(aPos);
  gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);

  let mouse = { x: 0.5, y: 0.5 };
  function onMove(ev) {
    const r = canvas.getBoundingClientRect();
    mouse.x = (ev.clientX - r.left) / Math.max(1, r.width);
    mouse.y = (ev.clientY - r.top) / Math.max(1, r.height);
  }
  canvas.addEventListener('pointermove', onMove, { passive: true });

  let running = true;
  let last = performance.now();

  function updateColors() {
    const { c1, c2 } = getAccentRgb();
    gl.uniform3fv(uC1, new Float32Array(c1));
    gl.uniform3fv(uC2, new Float32Array(c2));
  }

  updateColors();

  function frame(now) {
    if (!running) return;
    const dt = Math.min(32, now - last);
    last = now;

    const fit = fitCanvasToParent(canvas);
    if (fit.w && (fit.w !== w || fit.h !== h)) {
      w = fit.w; h = fit.h;
      gl.viewport(0, 0, w, h);
    }

    const k = dt / 16.67;
    for (let i = 0; i < count; i++) {
      const iz = i*3+2;
      pos[iz] -= speed[i] * k;
      if (pos[iz] < 0.0) {
        pos[i*3+0] = rand(-1, 1);
        pos[i*3+1] = rand(-1, 1);
        pos[iz] = 1.0;
        speed[i] = rand(0.0022, 0.0075);
      }
    }

    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(uMouse, mouse.x, 1.0 - mouse.y);
    gl.uniform1f(uPs, Math.max(1.8, Math.min(3.8, (w + h) / 900)));

    gl.bufferData(gl.ARRAY_BUFFER, pos, gl.DYNAMIC_DRAW);
    gl.drawArrays(gl.POINTS, 0, count);

    requestAnimationFrame(frame);
  }

  const onTheme = () => updateColors();
  window.addEventListener('kmu:themechange', onTheme);
  window.addEventListener('kmu:modechange', onTheme);

  requestAnimationFrame(frame);

  return {
    stop: () => {
      running = false;
      window.removeEventListener('kmu:themechange', onTheme);
      window.removeEventListener('kmu:modechange', onTheme);
      try { canvas.removeEventListener('pointermove', onMove); } catch (e) {}
    }
  };
}

function startStarfield2D(canvas, density) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  let { w, h, dpr } = fitCanvasToParent(canvas);
  const count = Math.max(220, Math.floor((w * h) * density * 0.65));

  function rand(a, b) { return a + Math.random() * (b - a); }
  const stars = Array.from({ length: count }, () => ({
    x: rand(-1, 1),
    y: rand(-1, 1),
    z: rand(0, 1),
    s: rand(0.002, 0.007)
  }));

  let mouse = { x: 0.5, y: 0.5 };
  function onMove(ev) {
    const r = canvas.getBoundingClientRect();
    mouse.x = (ev.clientX - r.left) / Math.max(1, r.width);
    mouse.y = (ev.clientY - r.top) / Math.max(1, r.height);
  }
  canvas.addEventListener('pointermove', onMove, { passive: true });

  let running = true;
  let last = performance.now();

  function frame(now) {
    if (!running) return;
    const dt = Math.min(32, now - last);
    last = now;

    const fit = fitCanvasToParent(canvas);
    if (fit.w && (fit.w !== w || fit.h !== h)) {
      w = fit.w; h = fit.h; dpr = fit.dpr;
    }

    const { c1, c2 } = getAccentRgb();
    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = 'lighter';

    const k = dt / 16.67;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const mx = (mouse.x - 0.5) * 0.26;
    const my = (mouse.y - 0.5) * 0.26;

    for (const st of stars) {
      st.z -= st.s * k;
      if (st.z < 0) { st.x = rand(-1, 1); st.y = rand(-1, 1); st.z = 1; st.s = rand(0.002, 0.007); }
      const scale = 1 / (0.35 + st.z * 1.55);
      const x = cx + (st.x + mx) * scale * cx;
      const y = cy + (st.y - my) * scale * cy;
      const r = Math.max(0.6, 2.2 * scale) * dpr;
      const t = (st.x + 1) * 0.5;
      const col = [c1[0] + (c2[0]-c1[0])*t, c1[1] + (c2[1]-c1[1])*t, c1[2] + (c2[2]-c1[2])*t];
      ctx.fillStyle = `rgba(${Math.floor(col[0]*255)},${Math.floor(col[1]*255)},${Math.floor(col[2]*255)},0.65)`;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI*2);
      ctx.fill();
    }

    ctx.globalCompositeOperation = 'source-over';
    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);

  return {
    stop: () => {
      running = false;
      try { canvas.removeEventListener('pointermove', onMove); } catch (e) {}
    }
  };
}

// Static, ultra-light starfield (no RAF loop) — used for reduced motion and low power.
function renderStarfieldStatic2D(canvas, density) {
  try {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const fit = fitCanvasToParent(canvas);
    const w = fit.w, h = fit.h, dpr = fit.dpr;
    const count = Math.max(80, Math.floor((w * h) * density * 0.22));

    function rand(a, b) { return a + Math.random() * (b - a); }
    const { c1, c2 } = getAccentRgb();

    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = 'lighter';

    for (let i = 0; i < count; i++) {
      const x = rand(0, w);
      const y = rand(0, h);
      const r = rand(0.6, 1.8) * dpr;
      const t = rand(0, 1);
      const col = [c1[0] + (c2[0]-c1[0])*t, c1[1] + (c2[1]-c1[1])*t, c1[2] + (c2[2]-c1[2])*t];
      ctx.fillStyle = `rgba(${Math.floor(col[0]*255)},${Math.floor(col[1]*255)},${Math.floor(col[2]*255)},0.55)`;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalCompositeOperation = 'source-over';
  } catch (e) {}
}

function initStarfields() {
  const canvases = document.querySelectorAll('canvas[data-starfield]');
  if (!canvases.length) return;

  canvases.forEach((c) => {
    // Avoid double-init
    if (c.dataset.bound === '1') return;
    c.dataset.bound = '1';

    const type = c.getAttribute('data-starfield') || 'hero';
    const density = (type === 'auth') ? 0.00011 : 0.00016;

    // Low-power devices: static layer only (no RAF loops)
    try {
      if (document.body?.dataset?.power === 'low') {
        renderStarfieldStatic2D(c, density * 0.30);
        return;
      }
    } catch (e) {}

    // Reduce motion: render a very light static layer (2D)
    if (prefersReducedMotion()) {
      renderStarfieldStatic2D(c, density * 0.28);
      return;
    }

    const inst = startStarfieldWebGL(c, density) || startStarfield2D(c, density);
    // Pause when not visible (saves CPU/GPU)
    if (inst && 'IntersectionObserver' in window) {
      const io = new IntersectionObserver((entries) => {
        entries.forEach(en => {
          if (!en.isIntersecting) {
            try { inst.stop(); } catch (e) {}
            io.disconnect();
          }
        });
      }, { threshold: 0.01 });
      io.observe(c);
    }
  });
}

/* ===== Ultra 3D Hero (Three.js) =====
   Loads only on pages that have <canvas data-three="hero">.
   Gracefully falls back if CDN is blocked/offline.
*/
function loadScriptOnce(src, id) {
  return new Promise((resolve, reject) => {
    if (id && document.getElementById(id)) return resolve(true);
    const s = document.createElement('script');
    if (id) s.id = id;
    s.src = src;
    s.async = true;
    s.onload = () => resolve(true);
    s.onerror = () => reject(new Error('failed to load ' + src));
    document.head.appendChild(s);
  });
}

function cssVarToThreeColor(varName, fallback) {
  const cs = getComputedStyle(document.body);
  const v = cs.getPropertyValue(varName).trim() || fallback;
  const rgb = parseCssColorToRgb(v);
  // parseCssColorToRgb returns 0..1 floats
  if (window.THREE && window.THREE.Color) {
    return new window.THREE.Color(rgb[0], rgb[1], rgb[2]);
  }
  return null;
}

async function initThreeHero() {
  const canvas = document.querySelector('canvas[data-three="hero"]');
  if (!canvas) return;
  if (prefersReducedMotion()) return;
  try { if (document.body?.dataset?.power === 'low') return; } catch (e) {}

  // Avoid double-init
  if (canvas.dataset.boundThree === '1') return;
  canvas.dataset.boundThree = '1';

  // Try to load THREE from CDN if not present
  try {
    if (!window.THREE) {
      await loadScriptOnce('https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js', 'threejs-cdn');
    }
  } catch (e) {
    return; // offline / blocked
  }

  if (!window.THREE) return;
  const THREE = window.THREE;

  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'high-performance' });
  const pwr = (() => { try { return document.body?.dataset?.power || 'high'; } catch(e){ return 'high'; } })();
  const cap = (pwr === 'max') ? 2.0 : 1.5;
  renderer.setPixelRatio(Math.max(1, Math.min(cap, window.devicePixelRatio || 1)));
  renderer.setClearColor(0x000000, 0);

  const scene = new THREE.Scene();
  scene.fog = new THREE.FogExp2(0x000000, 0.12);

  const camera = new THREE.PerspectiveCamera(45, 1, 0.01, 50);
  camera.position.set(0, 0.2, 3.2);

  const group = new THREE.Group();
  scene.add(group);

  const lightA = new THREE.DirectionalLight(0xffffff, 1.1);
  lightA.position.set(2, 2, 3);
  scene.add(lightA);
  const lightB = new THREE.DirectionalLight(0xffffff, 0.65);
  lightB.position.set(-2, -1, 2);
  scene.add(lightB);
  scene.add(new THREE.AmbientLight(0xffffff, 0.25));

  // Grid
  const grid = new THREE.GridHelper(10, 30, 0x00ffff, 0xff00ff);
  grid.position.y = -1.05;
  grid.material.opacity = 0.18;
  grid.material.transparent = true;
  grid.material.depthWrite = false;
  group.add(grid);

  // Core object (wireframe + emissive shell)
  const geo = new THREE.TorusKnotGeometry(0.55, 0.18, 180, 28);
  const matShell = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    metalness: 0.55,
    roughness: 0.18,
    transparent: true,
    opacity: 0.42,
    emissive: 0x000000,
    emissiveIntensity: 1.0
  });
  const shell = new THREE.Mesh(geo, matShell);
  shell.position.set(0.15, 0.15, 0);
  group.add(shell);

  const matWire = new THREE.MeshBasicMaterial({ color: 0xffffff, wireframe: true, transparent: true, opacity: 0.65 });
  const wire = new THREE.Mesh(geo, matWire);
  wire.position.copy(shell.position);
  group.add(wire);

  // Accent rings
  const ringGeo = new THREE.TorusGeometry(0.95, 0.014, 12, 220);
  const ringMat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.45 });
  const ring1 = new THREE.Mesh(ringGeo, ringMat);
  ring1.rotation.x = Math.PI * 0.35;
  ring1.rotation.y = Math.PI * 0.12;
  ring1.position.set(0.05, 0.05, -0.25);
  group.add(ring1);

  const ring2 = new THREE.Mesh(ringGeo, ringMat.clone());
  ring2.rotation.x = Math.PI * 0.62;
  ring2.rotation.y = -Math.PI * 0.18;
  ring2.position.set(0.18, 0.02, 0.18);
  group.add(ring2);

  let mouse = { x: 0, y: 0 };
  function onMove(ev) {
    const r = canvas.getBoundingClientRect();
    const px = (ev.clientX - r.left) / Math.max(1, r.width);
    const py = (ev.clientY - r.top) / Math.max(1, r.height);
    mouse.x = (px - 0.5) * 2;
    mouse.y = (py - 0.5) * 2;
  }
  window.addEventListener('pointermove', onMove, { passive: true });

  function resize() {
    const parent = canvas.parentElement || canvas;
    const r = parent.getBoundingClientRect();
    const w = Math.max(1, Math.floor(r.width));
    const h = Math.max(1, Math.floor(r.height));
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(1, h);
    camera.updateProjectionMatrix();
  }

  function applyThemeColors() {
    const c1 = cssVarToThreeColor('--accent', '#ffffff') || new THREE.Color(0xffffff);
    const c2 = cssVarToThreeColor('--accent2', '#ffffff') || new THREE.Color(0xffffff);

    // Grid uses fixed colors; make them match accents
    try {
      grid.material.color.set(c1);
      grid.material.vertexColors = false;
      grid.material.needsUpdate = true;
    } catch (e) {}

    matWire.color.set(c1);
    matShell.emissive.set(c2);
    ringMat.color.set(c2);
    ring2.material.color.set(c1);
  }

  resize();
  applyThemeColors();

  const onTheme = () => applyThemeColors();
  window.addEventListener('kmu:themechange', onTheme);
  window.addEventListener('kmu:modechange', onTheme);
  window.addEventListener('kmu:accentchange', onTheme);
  window.addEventListener('resize', resize);

  let raf = 0;
  let last = performance.now();
  function frame(now) {
    const dt = Math.min(40, now - last);
    last = now;

    const k = dt / 16.67;
    group.rotation.y += 0.0045 * k;
    group.rotation.x += 0.0018 * k;
    shell.rotation.x += 0.005 * k;
    wire.rotation.y -= 0.0035 * k;
    ring1.rotation.z += 0.003 * k;
    ring2.rotation.z -= 0.0022 * k;

    // Mouse parallax
    const tx = mouse.y * 0.12;
    const ty = mouse.x * 0.14;
    group.rotation.x += (tx - group.rotation.x) * 0.06;
    group.rotation.y += (ty - group.rotation.y) * 0.05;

    renderer.render(scene, camera);
    raf = requestAnimationFrame(frame);
  }
  raf = requestAnimationFrame(frame);

  // Stop rendering when tab is hidden
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      cancelAnimationFrame(raf);
    } else {
      last = performance.now();
      raf = requestAnimationFrame(frame);
    }
  });
}


function initSharedElements() {
  // Mark the first visible H1 as a shared element for View Transitions
  const h1 = document.querySelector('#mainCard h1, .page-root h1, main h1');
  if (h1 && !h1.classList.contains('page-title')) {
    h1.classList.add('page-title');
  }


  // Tag common "page header" structure so View Transitions can morph naturally.
  try {
    const view = document.getElementById('kmuShellView');
    if (view) {
      const first = view.firstElementChild;
      if (first && first.querySelector && first.querySelector('h1')) {
        first.classList.add('page-head');
        // Find an actions container inside the header (buttons/links), but not the title row.
        const candidates = Array.from(first.querySelectorAll('div'))
          .filter(d => d && d.querySelector && (d.querySelector('a.btn, button.btn') || d.classList.contains('btn-group')))
          .filter(d => !d.querySelector('h1'));
        const actions = candidates.length ? candidates[candidates.length - 1] : null;
        if (actions) actions.classList.add('page-actions');
      }

      // KPI strip morph
      const kpis = view.querySelector('.kpi-strip');
      if (kpis) kpis.classList.add('vt-kpis');

      // First table morph (common across list pages)
      const t = view.querySelector('table');
      if (t) t.classList.add('vt-table');
    }
  } catch (e) {}


  const hl = document.getElementById('navHighlighter');
  const stack = document.querySelector('.navstack');
  if (!hl || !stack) return;

  const update = () => {
    const active = stack.querySelector('a.navitem.active');
    if (!active) {
      hl.style.opacity = '0';
      return;
    }
    try {
      const r = active.getBoundingClientRect();
      const sr = stack.getBoundingClientRect();
      const y = Math.max(0, r.top - sr.top);
      const prevY = Number(hl.dataset.y || '0');
      const prevH = Number(hl.dataset.h || r.height);
      hl.dataset.y = String(y);
      hl.dataset.h = String(r.height);
      if (hl.animate && !prefersReducedMotion()) {
        try {
          hl.animate([
            { transform: `translateY(${prevY}px)`, height: prevH + 'px', opacity: 1 },
            { transform: `translateY(${y}px)`, height: r.height + 'px', opacity: 1 }
          ], { duration: 520, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'both' });
        } catch (e) {
          hl.style.height = r.height + 'px';
          hl.style.transform = `translateY(${y}px)`;
        }
      } else {
        hl.style.height = r.height + 'px';
        hl.style.transform = `translateY(${y}px)`;
      }
      hl.style.opacity = '1';
    } catch (e) {
      hl.style.opacity = '0';
    }
  };

  // Expose updater so App Shell can re-run it after swaps
  window.KMU_UPDATE_NAV_HL = update;

  // Bind global listeners once
  if (!window.__kmuNavHlBound) {
    window.__kmuNavHlBound = true;
    window.addEventListener('resize', () => requestAnimationFrame(update), { passive: true });

    // If fonts load late, reflow once
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => requestAnimationFrame(update)).catch(() => {});
    }
  }

  // Ensure layout has settled
  requestAnimationFrame(update);
}


function registerServiceWorker() {
  try {
    if (!('serviceWorker' in navigator)) return;
    // Don’t register on file://
    if (location.protocol === 'file:') return;

    // Dev safeguard (localhost / Flask debug): avoid stale caches + refresh loops.
    // Also clean up previously registered KMU SWs on localhost.
    var host = (location.hostname || '').toLowerCase();
    var isLocalDev = (host === 'localhost' || host === '127.0.0.1' || host === '::1');
    if (isLocalDev) {
      navigator.serviceWorker.getRegistrations().then(function(regs){
        (regs || []).forEach(function(reg){
          try {
            var url = (reg && reg.active && reg.active.scriptURL) || (reg && reg.installing && reg.installing.scriptURL) || '';
            if (!url || url.indexOf('/sw.js') !== -1) reg.unregister();
          } catch (e) {}
        });
      }).catch(function(){});
      try {
        if (window.caches && caches.keys) {
          caches.keys().then(function(keys){
            (keys || []).forEach(function(k){ if (String(k).indexOf('kmu-saas-pwa-') === 0) caches.delete(k); });
          }).catch(function(){});
        }
      } catch (e) {}
      return;
    }

    navigator.serviceWorker.register('/sw.js').catch(() => {});
  } catch (e) {}
}

document.addEventListener("DOMContentLoaded", () => {
  try { document.body.classList.add("is-ready"); } catch (e) {}
  initTheme();
  // 3D Space (mode3d) should not run the heavy 2D App init pipeline.
  try { if (document.body && document.body.classList && document.body.classList.contains("mode3d")) { return; } } catch (e) {}
  initSfx();
  initReveals();
  initPerfMode();
  initPowerControls();
  initSkeleton();
  initStarfields();
  initThreeHero();
  initPageTransitions();
  initEndlevel3D();
  initParallax3D();
  initTilt();
  initCursorGlow();
  initDynamicLight();
  initMagnetic();
  initShortcuts();
  initCmdk();
  initWorkspaceSwitcher();
  initPasswordHelpers();
  initFormValidationFx();
  initSharedElements();
  tableFilterInit();
  springViewEnter();
  scanCountUps();
	  // Defensive: some pages (e.g. embedded 3D iframes) may not ship every helper.
	  try { if (typeof animateTableRows === 'function') animateTableRows(); } catch (e) {}
  initKpiSparklines();
  initKpiHeatGlow();
  initTableRowExpand();
  initTablePro();
  // initRoutePreload is executed inside initPageTransitions(); keep this call defensive.
  try { if (!window.__kmuRoutePreloadBoot && typeof initRoutePreload === 'function') { window.__kmuRoutePreloadBoot = true; initRoutePreload(); } } catch (e) {}
  initProductTour();
  registerServiceWorker();

});


/* -------- Form UX unification (auto labels + helper text) -------- */
function titleizeLabel(raw) {
  if (!raw) return "";
  let s = String(raw).trim();
  s = s.replace(/\s*\*\s*$/g, "");
  s = s.replace(/\(optional\)/ig, "").trim();
  s = s.replace(/_/g, " ").replace(/\s+/g, " ").trim();
  // keep common abbreviations
  s = s.replace(/ust/ig, "USt");
  s = s.replace(/id/ig, "ID");
  // sentence-case
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function autoEnhanceForms() {
  const forms = document.querySelectorAll("form.form-autolabel");
  let counter = 0;

  forms.forEach(form => {
    const fields = form.querySelectorAll("input, select, textarea");
    fields.forEach(el => {
      const type = (el.getAttribute("type") || "").toLowerCase();
      if (type === "hidden" || type === "checkbox" || type === "radio" || type === "file" || type === "submit" || type === "button") return;
      if (el.closest(".form-floating")) return;
      if (el.closest(".input-group")) return;

      // skip if already has a label nearby
      const parent = el.parentElement;
      if (!parent) return;
      const existingLabel = parent.querySelector(`label[for="${el.id}"]`) || parent.querySelector("label.form-label");
      if (existingLabel) return;

      const placeholder = el.getAttribute("placeholder") || "";
      const name = el.getAttribute("name") || "";
      let text = titleizeLabel(placeholder || name);
      if (!text) return;

      // ensure id
      if (!el.id) {
        counter += 1;
        const safe = (name || "field").replace(/[^a-zA-Z0-9_-]/g, "_");
        el.id = `fld_${safe}_${counter}`;
      }

      const required = el.required || /\*/.test(placeholder);

      const label = document.createElement("label");
      label.className = "form-label small text-muted mb-1";
      label.setAttribute("for", el.id);
      label.textContent = text;

      if (required) {
        const star = document.createElement("span");
        star.className = "text-danger";
        star.textContent = " *";
        label.appendChild(star);
      }

      parent.insertBefore(label, el);

      // helper text from data-help
      const help = el.getAttribute("data-help");
      if (help && !parent.querySelector(".form-text")) {
        const ft = document.createElement("div");
        ft.className = "form-text";
        ft.textContent = help;
        parent.appendChild(ft);
      }

      // a11y: if placeholder-only, ensure aria-label exists
      if (!el.getAttribute("aria-label")) {
        el.setAttribute("aria-label", text);
      }
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  try { autoEnhanceForms(); } catch (e) {}
});
