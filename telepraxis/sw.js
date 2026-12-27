// Only the public application shell is safe to store offline. An invitation,
// example URL, revision marker or API response must always reach the server.
const version = 'telepraxis-shell-v3'
const shell = new Set(['/','/index.html','/manifest.webmanifest','/icon.svg','/icon-192.png','/icon-512.png','/manrope.woff2'])
self.addEventListener('install', event => event.waitUntil((async () => {
  const cache = await caches.open(version)
  await cache.addAll([...shell].map(path => new Request(path,{cache:'reload'})))
  await self.skipWaiting()
})()))
self.addEventListener('activate', event => event.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith('telepraxis-shell-') && key !== version) await caches.delete(key)
  }
  await self.clients.claim()
})()))
self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin ||
      url.search || !shell.has(url.pathname)) return
  event.respondWith((async () => {
    const cache = await caches.open(version)
    try {
      const response = await fetch(request)
      if (response.ok && !response.redirected && response.status === 200) {
        try { await cache.put(url.pathname,response.clone()) } catch (_) { /* cache quota */ }
      }
      return response
    } catch (error) {
      const cached = await cache.match(url.pathname)
      if (cached) return cached
      throw error
    }
  })())
})
