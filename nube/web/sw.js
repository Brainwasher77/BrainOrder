// La app abre sin internet: sus archivos quedan guardados en el celular. Lo de /api/ nunca se guarda aquí.
const V = 'brainorder-5', FILES = ['/', 'app.css', 'app.js', 'vista.js', 'nube.js', 'spotify.js', 'chacha.js', 'elegir.js', 'inicio.js', 'manifest.webmanifest', 'manifest-ios.webmanifest', 'icono-192.png', 'icono-512.png'];
self.addEventListener('install', (e) => e.waitUntil(caches.open(V).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: 'reload' })))).then(() => self.skipWaiting())));
self.addEventListener('activate', (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;
  // con internet, la versión de hoy; sin internet (o si tarda), la guardada
  e.respondWith((async () => {
    const c = await caches.open(V), key = e.request.mode === 'navigate' ? '/' : e.request, old = await c.match(key);
    const net = fetch(e.request).then((r) => { if (r.ok) c.put(key, r.clone()); return r; });
    if (!old) return net;
    net.catch(() => {});
    return Promise.race([net.catch(() => old), new Promise((ok) => setTimeout(() => ok(old), 1500))]);
  })());
});
