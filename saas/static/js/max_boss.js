/* =====================================================
   MAX BOSS Pack (UI-only)
   - Enables .endboss-max (only if not reduced-motion / not low power)
   - Triggers scan-burst on navigation/page swaps (App Shell + full load)
   Safe: no backend calls, no feature changes.
   ===================================================== */

(function(){
  'use strict';

  // Lightweight embed mode (iframes in 3D cockpit): skip cinematic effects.
  try {
    if (window.KMU_EMBED || (document.body && document.body.dataset && document.body.dataset.embed === '1')) return;
  } catch (e) {}

  function prefersReducedMotion(){
    try { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch(e){ return false; }
  }

  function canRun(){
    try {
      const body = document.body;
      if (!body) return false;
      if (prefersReducedMotion()) return false;
      if (body.dataset && body.dataset.power === 'low') return false;
      return true;
    } catch(e){
      return false;
    }
  }

  function enable(){
    try {
      const body = document.body;
      if (!body) return;
      if (canRun()) body.classList.add('endboss-max');
      else body.classList.remove('endboss-max');
    } catch(e) {}
  }

  let scanTimer = 0;
  function scanBurst(){
    try {
      const body = document.body;
      if (!body) return;
      if (!canRun()) return;

      body.classList.add('scan-burst');
      if (scanTimer) window.clearTimeout(scanTimer);
      scanTimer = window.setTimeout(() => {
        try { body.classList.remove('scan-burst'); } catch(e) {}
      }, 760);
    } catch(e) {}
  }

  function bind(){
    if (window.__kmuMaxBossBound) return;
    window.__kmuMaxBossBound = true;

    // Initial
    enable();
    // Kick one scan on first ready (small, cinematic)
    window.setTimeout(scanBurst, 120);

    // Re-enable on power changes
    try {
      window.addEventListener('kmu:powerchange', () => {
        enable();
        scanBurst();
      }, { passive: true });
    } catch(e) {}

    // Re-scan on page swaps (App Shell)
    try {
      window.addEventListener('kmu:page', () => {
        enable();
        scanBurst();
      }, { passive: true });
    } catch(e) {}

    // If user changes theme/accent, re-trigger (feels like a live system)
    try {
      window.addEventListener('kmu:themechange', scanBurst, { passive: true });
      window.addEventListener('kmu:accentchange', scanBurst, { passive: true });
    } catch(e) {}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bind, { once: true });
  } else {
    bind();
  }
})();
