// Без связи открывается сама программа. Данные студии (/api, /files) в телефоне не хранятся.
const CACHE = "studio-shell";
const SHELL = ["./", "app.css", "app.js", "manifest.json", "icon-192.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || !url.pathname.startsWith("/m/")) return;
  const page = e.request.mode === "navigate";
  // Сначала сеть: после обновления студии телефон сразу получает новую версию
  e.respondWith(fetch(page ? "/m/" : e.request, {cache: "no-cache"}).then(r => {
    if (r.ok) { const copy = r.clone(); e.waitUntil(caches.open(CACHE).then(c => c.put(page ? "/m/" : e.request, copy))); }
    return r;
  }).catch(async () => (await caches.match(page ? "/m/" : e.request)) || Response.error()));
});
