/* Home Quick Navigation
   - Floating menu to jump between sections without scrolling back to the top.
   - Uses smooth scroll with sticky navbar offset.
*/
(function () {
  'use strict';

  const root = document.querySelector('[data-home-quicknav]');
  if (!root) return;
  const panel = root.querySelector('.quicknav-panel');
  const openBtn = root.querySelector('[data-quicknav-open]');
  const closeBtn = root.querySelector('[data-quicknav-close]');
  const scrim = document.querySelector('[data-quicknav-scrim]');
  const menubar = document.querySelector('[data-home-menubar]');

  if (!panel || !openBtn || !scrim) return;

  const prefersReducedMotion = () => {
    try {
      return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch (e) {
      return false;
    }
  };

  function stickyOffset() {
    try {
      const nav = document.querySelector('.navbar.sticky-top');
      const h = nav ? nav.getBoundingClientRect().height : 64;
      return Math.round(h + 12);
    } catch (e) {
      return 76;
    }
  }

  function scrollToTarget(sel) {
    try {
      const id = (sel || '').trim();
      if (!id) return;
      const el = document.querySelector(id);
      if (!el) return;

      const y = window.scrollY + el.getBoundingClientRect().top - stickyOffset();
      window.scrollTo({ top: Math.max(0, y), behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
      try { history.replaceState({}, '', id); } catch (e) {}
    } catch (e) {}
  }

  function setActive(sel){
    try{
      if (menubar){
        menubar.querySelectorAll('[data-home-jump]').forEach((a) => {
          const s = a.getAttribute('data-home-jump') || '';
          a.classList.toggle('active', s === sel);
        });
      }
      panel.querySelectorAll('[data-quicknav-link]').forEach((a) => {
        const s = a.getAttribute('data-quicknav-link') || '';
        a.classList.toggle('active', s === sel);
      });
    }catch(e){}
  }

  function open() {
    root.classList.add('is-open');
    scrim.classList.add('is-open');
    panel.setAttribute('aria-hidden', 'false');
    // Focus first link
    setTimeout(() => {
      try {
        const a = panel.querySelector('a.quicknav-item');
        if (a) a.focus({ preventScroll: true });
      } catch (e) {}
    }, 50);
  }

  function close() {
    root.classList.remove('is-open');
    scrim.classList.remove('is-open');
    panel.setAttribute('aria-hidden', 'true');
    try { openBtn.focus({ preventScroll: true }); } catch (e) {}
  }

  openBtn.addEventListener('click', () => {
    if (root.classList.contains('is-open')) close();
    else open();
  });

  if (closeBtn) closeBtn.addEventListener('click', close);
  scrim.addEventListener('click', close);

  document.addEventListener('keydown', (e) => {
    if (!root.classList.contains('is-open')) return;
    if (e.key === 'Escape') close();
  });

  panel.querySelectorAll('[data-quicknav-link]').forEach((a) => {
    a.addEventListener('click', (e) => {
      const sel = a.getAttribute('data-quicknav-link') || '';
      // Let middle-click / cmd-click behave normally
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      close();
      setTimeout(() => scrollToTarget(sel), prefersReducedMotion() ? 0 : 60);
    });
  });

  // Sticky menubar smooth scroll
  if (menubar){
    menubar.querySelectorAll('[data-home-jump]').forEach((a) => {
      a.addEventListener('click', (e) => {
        const sel = a.getAttribute('data-home-jump') || '';
        if (!sel) return;
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        scrollToTarget(sel);
      });
    });
  }

  // Scroll-spy: highlight current section
  (function initSpy(){
    if (!('IntersectionObserver' in window)) return;
    const targets = ['#produkt','#features','#sicherheit','#faq','#cta']
      .map(id => document.querySelector(id))
      .filter(Boolean);
    if (!targets.length) return;

    let cur = '';
    const io = new IntersectionObserver((entries) => {
      // Pick the most visible entry
      let best = null;
      for (const en of entries){
        if (!en.isIntersecting) continue;
        if (!best || en.intersectionRatio > best.intersectionRatio) best = en;
      }
      if (!best || !best.target || !best.target.id) return;
      const sel = '#' + best.target.id;
      if (sel !== cur){
        cur = sel;
        setActive(sel);
      }
    }, { root: null, threshold: [0.25, 0.4, 0.55] });

    targets.forEach(t => io.observe(t));

    // initial
    try {
      const h = (location.hash || '').trim();
      if (h) setActive(h);
      else setActive('#produkt');
    } catch(e) {}
  })();

  // Also handle navbar anchor clicks for nicer offset when already on home.
  document.querySelectorAll('.navbar a.nav-link[href^="/"]').forEach((a) => {
    a.addEventListener('click', (e) => {
      try {
        const href = a.getAttribute('href') || '';
        if (!href.includes('#')) return;
        const u = new URL(href, window.location.href);
        if (u.pathname !== window.location.pathname) return;
        const hash = u.hash;
        if (!hash) return;
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        scrollToTarget(hash);
      } catch (err) {}
    }, { passive: false });
  });
})();
