/* KMU SaaS — Service Worker (PWA) */
// Bump this to force clients to refresh cached static assets.
const VERSION = 'kmu-saas-pwa-v6-ultra-20260303';
const STATIC_CACHE = VERSION + ':static';
const PAGE_CACHE = VERSION + ':pages';

const CORE_ASSETS = [
  '/static/css/styles.css',
  '/static/js/app.js',
  '/static/js/design_studio.js',
  '/static/js/mode3d.js',
  '/static/js/ultra_pp.js',
  '/static/js/dashboard.js',
  '/static/js/vc_ready.js',
  '/static/manifest.webmanifest',
  '/static/img/icon-192.png',
  '/static/img/icon-512.png',
  '/static/img/noise.png',
  '/static/offline.html'
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(STATIC_CACHE);
    await cache.addAll(CORE_ASSETS.map(u => new Request(u, { cache: 'reload' })));
    self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.map(k => {
      if (!k.startsWith(VERSION)) return caches.delete(k);
    }));
    self.clients.claim();
  })());
});

function isStatic(reqUrl) {
  return reqUrl.pathname.startsWith('/static/');
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // Only same-origin
  if (url.origin !== self.location.origin) return;

  // Static: cache-first
  if (isStatic(url)) {
    event.respondWith((async () => {
      const cache = await caches.open(STATIC_CACHE);
      const cached = await cache.match(req, { ignoreSearch: true });
      if (cached) return cached;
      const fresh = await fetch(req);
      if (fresh && fresh.ok) {
        cache.put(req, fresh.clone());
      }
      return fresh;
    })());
    return;
  }

  // Navigations: network-first, then cache, then offline page
  const accept = req.headers.get('accept') || '';
  const isNav = req.mode === 'navigate' || accept.includes('text/html');

  if (isNav) {
    event.respondWith((async () => {
      const cache = await caches.open(PAGE_CACHE);
      try {
        const fresh = await fetch(req);
        // Avoid caching auth-protected pages (privacy)
        const path = url.pathname || '';
        if (fresh && fresh.ok && (path === '/' || path === '/pricing' || path.startsWith('/login') || path.startsWith('/register'))) {
          cache.put(req, fresh.clone());
        }
        return fresh;
      } catch (e) {
        const cached = await cache.match(req, { ignoreSearch: true });
        if (cached) return cached;
        const offline = await caches.open(STATIC_CACHE).then(c => c.match('/static/offline.html', { ignoreSearch: true }));
        return offline || new Response('Offline', { status: 503, headers: { 'content-type': 'text/plain' } });
      }
    })());
  }
});
