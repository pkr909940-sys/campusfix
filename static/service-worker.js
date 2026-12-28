const CACHE_NAME = "campusfix-shell-v2";
const SHELL = ["/static/campusfix-icon.svg", "/pwa-icon-192.png", "/pwa-icon-512.png"];
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  // Do not cache private account, complaint, staff, admin or API data.
  if (url.pathname.startsWith("/login") || url.pathname.startsWith("/register") ||
      url.pathname.startsWith("/complaint") || url.pathname.startsWith("/admin") ||
      url.pathname.startsWith("/staff") || url.pathname.startsWith("/api") ||
      url.pathname.startsWith("/logout") || url.pathname.startsWith("/export")) return;
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(caches.match(request).then(cached => cached || fetch(request).then(response => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE_NAME).then(cache => cache.put(request, copy));
      }
      return response;
    })));
  }
});
