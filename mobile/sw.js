// Без связи открывается сама программа. Данные студии (/api, /files) в телефоне не хранятся.
const CACHE = "studio-shell";
const SHELL = ["./", "app.css", "app.js", "excerpts.js", "manifest.json", "icon-192.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("push", e => {
  let m = {};
  try { m = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(m.title || "Steppe Studio", {
    body: m.body || "Откройте студию", tag: m.tag || "studio", renotify: true, icon: "/m/icon-192.png", badge: "/m/badge.png", data: {url: m.url || "/m/"},
  }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL(e.notification.data.url, location.origin);
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then(async all => {
    const open = all.find(c => new URL(c.url).pathname.startsWith("/m/"));
    if (!open) return self.clients.openWindow(url.href);
    open.postMessage({go: url.hash});
    return open.focus();
  }));
});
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
