// MeshCare: guarda la pantalla del doctor para abrirla sin conexión. Los datos (/api) no se tocan aquí: los guarda la página.
const C = "mc-shell-1", PAGES = ["/doctor", "/login"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(C).then(c => c.addAll(["/pwa/manifest.webmanifest", "/pwa/icon.svg", "/pwa/icon-192.png"]).catch(() => {})).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== C).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  if (r.mode === "navigate" && PAGES.includes(u.pathname)) {
    e.respondWith(fetch(r).then(res => {
      if (res.ok && !res.redirected) { const cp = res.clone(); caches.open(C).then(c => c.put(u.pathname, cp)); }
      return res;
    }).catch(async () => (await caches.match(u.pathname)) || (await caches.match("/doctor")) || Response.error()));
  } else if (u.pathname.startsWith("/pwa/")) {
    e.respondWith(caches.match(r).then(x => x || fetch(r).then(res => { const cp = res.clone(); caches.open(C).then(c => c.put(r, cp)); return res; })));
  }
});
