/* Service worker: caches the app shell only.
   Photos and API responses bypass the cache on purpose: the wardrobe changes,
   and a stale suggestion is worse than none. */

// The server replaces the placeholder with a hash of the app files, so any
// change to them installs a new worker and drops the old cache.
const SHELL = "idress-shell-__SHELL_VERSION__";
const ASSETS = [
  "/",
  "/static/app.css",
  "/static/js/app.js",
  "/static/js/core.js",
  "/static/js/collage.js",
  "/static/js/check.js",
  "/static/js/basics.js",
  "/static/js/overlay.js",
  "/static/js/nav.js",
  "/static/js/today.js",
  "/static/js/wardrobe.js",
  "/static/js/sheet.js",
  "/static/js/scan.js",
  "/static/js/settings.js",
  "/static/js/setup.js",
  "/static/i18n.js",
  "/static/manifest.webmanifest",
  "/static/icon-192.png",
  "/static/icon-512.png",
  "/static/fonts/fraunces.woff2",
  "/static/fonts/manrope.woff2",
];

self.addEventListener("install", (event) => {
  // "reload" bypasses the HTTP cache, so a new worker never stores stale files.
  const fresh = ASSETS.map((url) => new Request(url, { cache: "reload" }));
  event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(fresh)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== SHELL).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.pathname.startsWith("/api/")) return;

  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok && ASSETS.includes(url.pathname)) {
          const copy = response.clone();
          caches.open(SHELL).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(() => caches.match(event.request).then((hit) => hit || caches.match("/")))
  );
});

/* Web Push: the server sends {title, body, url}. */
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = { body: event.data?.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || "iDress", {
    body: data.body || "",
    icon: "/static/icon-192.png",
    badge: "/static/icon-192.png",
    tag: "idress-morning",  // a newer suggestion replaces the older one
    renotify: true,         // and still alerts when the older one is unread
    data: { url: data.url || "/#today", worn: data.worn },
    // Shown on Android and desktop; iOS has no notification buttons.
    actions: data.worn ? [{ action: "worn", title: data.worn_label }] : [],
  }));
});

/* "Worn it": record without opening the app. False if that did not work, for
   example when the login has expired. */
async function markWorn({ person_id, date, garment_ids }) {
  try {
    const response = await fetch("/api/suggestions/feedback", {
      method: "POST",
      redirect: "manual",
      headers: { "Content-Type": "application/json", "X-Person": String(person_id) },
      body: JSON.stringify({ date, garment_ids, decision: "worn" }),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/* Tapping the notification focuses an open window or opens a new one. */
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/#today", self.location.origin);
  event.waitUntil((async () => {
    const worn = event.notification.data?.worn;
    // If recording fails, open the app so that it can be done there.
    if (event.action === "worn" && worn && await markWorn(worn)) return undefined;
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === target.origin) {
        // navigate() rejects for a window this worker does not control yet.
        const navigated = await client.navigate(target.href).catch(() => null);
        if (navigated) return navigated.focus();
      }
    }
    return self.clients.openWindow(target.href);
  })());
});
