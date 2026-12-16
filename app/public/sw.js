// Avisos do Jarbas: mostra a pergunta e, no toque, abre o app na barra "Entender" dela.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('push', (e) => {
  let d = {}
  try { d = e.data ? e.data.json() : {} } catch { d = { body: e.data?.text() } }
  e.waitUntil(self.registration.showNotification(d.title || 'Jarbas', {
    body: d.body || 'Uma sessão precisa de você.',
    tag: d.tag,
    renotify: true,
    icon: '/icon-192.png',
    badge: '/icon-192.png',
    data: { url: d.url || '/' },
  }))
})

self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = new URL(e.notification.data?.url || '/', self.location.origin)
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    const win = wins.find((w) => new URL(w.url).origin === url.origin)
    if (win) {
      win.postMessage({ open: url.searchParams.get('open'), hash: url.hash })
      return win.focus()
    }
    return self.clients.openWindow(url.href)
  })())
})
