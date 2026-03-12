/* Auth Portal: 3D flip between Register/Login + micro UX (strength + loading)
   - Keeps old routes working (links still have href). JS only enhances.
*/
(function () {
  'use strict';

  const root = document.querySelector('[data-auth-portal]');
  if (!root) return;

  const flip = root.querySelector('[data-auth-flip]');
  const faceReg = root.querySelector('[data-auth-face="register"]');
  const faceLogin = root.querySelector('[data-auth-face="login"]');
  if (!flip || !faceReg || !faceLogin) return;

  const prefersReducedMotion = () => {
    try {
      return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch (e) {
      return false;
    }
  };

  const embedQuery = root.getAttribute('data-embed-query') || '';
  const loginUrl = root.getAttribute('data-login-url') || '/auth/login';
  const registerUrl = root.getAttribute('data-register-url') || '/auth/register';

  function setInert(el, on) {
    try {
      if ('inert' in el) el.inert = !!on;
    } catch (e) {}
  }

  function focusFirst(face) {
    try {
      const el = face.querySelector('input, select, textarea, button, a');
      if (el && typeof el.focus === 'function') el.focus({ preventScroll: true });
    } catch (e) {}
  }

  function urlForMode(mode) {
    const base = mode === 'login' ? loginUrl : registerUrl;
    return base + (embedQuery || '');
  }

  let currentMode = 'register';
  function applyMode(mode, opts) {
    const o = opts || {};
    if (mode !== 'login' && mode !== 'register') mode = 'register';
    currentMode = mode;

    const isLogin = mode === 'login';
    flip.classList.toggle('is-flipped', isLogin);

    faceReg.setAttribute('aria-hidden', isLogin ? 'true' : 'false');
    faceLogin.setAttribute('aria-hidden', isLogin ? 'false' : 'true');
    setInert(faceReg, isLogin);
    setInert(faceLogin, !isLogin);

    // Keep URL consistent (no reload)
    try {
      const url = urlForMode(mode);
      if (o.push) history.pushState({ authMode: mode }, '', url);
      else history.replaceState({ authMode: mode }, '', url);
    } catch (e) {}

    // Focus visible form
    if (!prefersReducedMotion()) {
      setTimeout(() => focusFirst(isLogin ? faceLogin : faceReg), 120);
    }
  }

  // Initial mode: data attribute OR current pathname.
  (function init() {
    let mode = (root.getAttribute('data-initial-mode') || '').toLowerCase();
    const p = (location.pathname || '').toLowerCase();
    if (p.endsWith('/login')) mode = 'login';
    if (p.endsWith('/register')) mode = 'register';
    if (mode !== 'login' && mode !== 'register') mode = 'register';
    applyMode(mode, { push: false });
  })()

  // Remember last used email + remember-me choice (pure UX, no backend dependency)
  (function rememberBasics(){
    try{
      const KEY_EMAIL = 'kmu_last_login_email';
      const KEY_REM = 'kmu_remember_me';
      const le = root.querySelector('#loginEmail');
      const re = root.querySelector('#regEmail');
      const rem = root.querySelector('#rememberMe');

      const savedEmail = (localStorage.getItem(KEY_EMAIL) || '').trim();
      if (savedEmail){
        if (le && !le.value) le.value = savedEmail;
        if (re && !re.value) re.value = savedEmail;
      }

      const savedRem = (localStorage.getItem(KEY_REM) || '').trim();
      if (rem){
        if (savedRem === '1') rem.checked = true;
        else if (savedRem === '0') rem.checked = false;
      }

      function storeEmail(v){
        try{
          const x = (v || '').trim();
          if (x) localStorage.setItem(KEY_EMAIL, x);
        }catch(e){}
      }

      if (le){
        le.addEventListener('change', () => storeEmail(le.value), { passive: true });
        le.addEventListener('blur', () => storeEmail(le.value), { passive: true });
      }
      if (re){
        re.addEventListener('change', () => storeEmail(re.value), { passive: true });
        re.addEventListener('blur', () => storeEmail(re.value), { passive: true });
      }
      if (rem){
        rem.addEventListener('change', () => {
          try{ localStorage.setItem(KEY_REM, rem.checked ? '1' : '0'); }catch(e){}
        }, { passive: true });
      }

      // Store on submit (covers quick submits without blur)
      root.querySelectorAll('form[data-auth-form]').forEach((form) => {
        form.addEventListener('submit', () => {
          try{ if (le && le.value) storeEmail(le.value); }catch(e){}
          try{ if (re && re.value) storeEmail(re.value); }catch(e){}
          try{ if (rem) localStorage.setItem(KEY_REM, rem.checked ? '1' : '0'); }catch(e){}
        }, { passive: true });
      });

    }catch(e){}
  })();
;

  // Switch handlers
  root.querySelectorAll('[data-auth-switch]').forEach((a) => {
    a.addEventListener('click', (e) => {
      // Allow normal navigation with modifiers or reduced motion.
      if (prefersReducedMotion()) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const mode = (a.getAttribute('data-auth-switch') || '').toLowerCase();
      if (mode !== 'login' && mode !== 'register') return;
      e.preventDefault();
      if (mode === currentMode) return;
      applyMode(mode, { push: true });
    });
  });

  // Back/forward support
  window.addEventListener('popstate', () => {
    try {
      const p = (location.pathname || '').toLowerCase();
      const mode = p.endsWith('/login') ? 'login' : (p.endsWith('/register') ? 'register' : currentMode);
      applyMode(mode, { push: false });
    } catch (e) {}
  });

  // Password strength (client-side hint only)
  function strengthScore(pw) {
    pw = String(pw || '');
    if (!pw) return 0;
    let s = 0;
    if (pw.length >= 6) s += 1;
    if (pw.length >= 10) s += 1;
    if (/[A-Z]/.test(pw)) s += 1;
    if (/[0-9]/.test(pw)) s += 1;
    if (/[^A-Za-z0-9]/.test(pw)) s += 1;
    // Cap at 5
    return Math.max(0, Math.min(5, s));
  }

  const regPw = root.querySelector('#regPw');
  const strengthWrap = root.querySelector('[data-auth-strength]');
  const strengthBar = strengthWrap ? strengthWrap.querySelector('.auth-strength-bar span') : null;
  const strengthText = strengthWrap ? strengthWrap.querySelector('[data-auth-strength-text]') : null;

  function renderStrength() {
    if (!regPw || !strengthWrap || !strengthBar || !strengthText) return;
    const score = strengthScore(regPw.value);
    const pct = Math.round((score / 5) * 100);
    strengthWrap.dataset.score = String(score);
    strengthBar.style.width = pct + '%';
    const label = ['—', 'schwach', 'okay', 'gut', 'stark', 'sehr stark'][score] || '—';
    strengthText.textContent = 'Passwort‑Stärke: ' + label;
  }
  if (regPw) {
    regPw.addEventListener('input', renderStrength, { passive: true });
    renderStrength();
  }

  // Submit loading (prevents double submit, feels premium)
  root.querySelectorAll('form[data-auth-form]').forEach((form) => {
    form.addEventListener('submit', () => {
      try {
        const btn = form.querySelector('[data-auth-submit]');
        if (!btn) return;
        btn.disabled = true;
        btn.classList.add('is-loading');
        // restore if navigation is prevented
        setTimeout(() => {
          try { btn.disabled = false; btn.classList.remove('is-loading'); } catch (e) {}
        }, 8000);
      } catch (e) {}
    });
  });


  // Magic Link (passwordless) mini panel
  (function initMagic(){
    const toggle = root.querySelector('[data-magic-toggle]');
    const panel = root.querySelector('[data-magic-panel]');
    const btn = root.querySelector('[data-magic-request]');
    const inp = root.querySelector('[data-magic-email]');
    const msg = root.querySelector('[data-magic-msg]');
    if (!toggle || !panel || !btn || !inp) return;

    function setMsg(t, ok){
      if (!msg) return;
      msg.textContent = t || '';
      msg.classList.remove('ok','bad');
      msg.classList.add(ok ? 'ok' : 'bad');
    }

    toggle.addEventListener('click', () => {
      const open = panel.hasAttribute('hidden');
      if (open){
        panel.removeAttribute('hidden');
        try {
          // prefill from login email
          const le = root.querySelector('#loginEmail');
          if (le && le.value && !inp.value) inp.value = le.value;
        } catch (e) {}
        try { inp.focus({ preventScroll:true }); } catch(e) {}
      } else {
        panel.setAttribute('hidden','');
      }
    });

    btn.addEventListener('click', async () => {
      try{
        setMsg('', true);
        const email = (inp.value || '').trim();
        if (!email){ setMsg('Bitte E‑Mail eingeben.', false); return; }

        const csrf = (document.getElementById('csrfTokenGlobal')?.value || '')
          || (root.querySelector('input[name="csrf_token"]')?.value || '');

        btn.disabled = true;
        btn.classList.add('is-loading');

        const fd = new FormData();
        fd.append('email', email);
        fd.append('csrf_token', csrf);

        const r = await fetch(btn.getAttribute('data-magic-url') || '/auth/magic-request', {
          method: 'POST',
          body: fd,
          credentials: 'same-origin'
        });

        let j = {};
        try { j = await r.json(); } catch (e) {}
        if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));

        setMsg('Wenn ein Account existiert, wurde ein Login‑Link verschickt.', true);
      }catch(e){
        setMsg(e?.message || 'Fehler', false);
      }finally{
        try{ btn.disabled = false; btn.classList.remove('is-loading'); }catch(e){}
      }
    });
  })();
})();
