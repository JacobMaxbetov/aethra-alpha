/* Aethra Service Worker — Web Push + minimal offline shell */
// Bump CACHE on every shell/CSP change so clients drop stale index.html
const CACHE = 'aethra-shell-v3';
const SHELL = ['/manifest.webmanifest', '/static/favicon.ico'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL).catch(() => {})).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  // Never cache HTML / app.js / CSS from SW — always network for shell updates
  if (
    event.request.mode === 'navigate' ||
    url.pathname === '/' ||
    url.pathname === '/index.html' ||
    url.pathname.endsWith('/static/app.js') ||
    url.pathname.endsWith('/static/aethra-app.css') ||
    url.pathname.endsWith('/static/aethra-tailwind.css') ||
    url.pathname === '/sw.js'
  ) {
    event.respondWith(
      fetch(event.request).catch(() => caches.match(event.request))
    );
    return;
  }
});

function sameOriginUrl(raw, fallback) {
  try {
    const u = new URL(String(raw || fallback || '/'), self.location.origin);
    if (u.origin !== self.location.origin) return new URL('/', self.location.origin).href;
    if (u.protocol !== 'https:' && u.protocol !== 'http:') {
      return new URL('/', self.location.origin).href;
    }
    return u.href;
  } catch (_) {
    return new URL('/', self.location.origin).href;
  }
}

self.addEventListener('push', (event) => {
  let data = { title: 'Aethra', body: 'Новое сообщение', url: '/' };
  try {
    if (event.data) data = { ...data, ...event.data.json() };
  } catch (_) {
    try {
      data.body = event.data ? event.data.text() : data.body;
    } catch (_) {}
  }
  const title = typeof data.title === 'string' ? data.title.slice(0, 80) : 'Aethra';
  const body = typeof data.body === 'string' ? data.body.slice(0, 140) : 'Новое сообщение';
  const url = sameOriginUrl(data.url || (data.chat_id != null ? `/?chat=${data.chat_id}` : '/'), '/');
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: '/static/favicon.ico',
      badge: '/static/favicon.ico',
      tag: data.chat_id != null ? `chat-${data.chat_id}` : 'aethra',
      renotify: true,
      data: { url, chat_id: data.chat_id },
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = sameOriginUrl(
    (event.notification.data && event.notification.data.url) || '/',
    '/'
  );
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        if (c.url.includes(self.location.origin) && 'focus' in c) {
          c.postMessage({ type: 'notification_click', chat_id: event.notification.data?.chat_id });
          return c.focus();
        }
      }
      if (self.clients.openWindow) return self.clients.openWindow(target);
    })
  );
});
