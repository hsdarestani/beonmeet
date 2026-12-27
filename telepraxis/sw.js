self.addEventListener('install',e=>e.waitUntil(caches.open('telepraxis-shell-v2').then(c=>c.addAll(['/','/index.html','/manifest.webmanifest','/icon.svg','/icon-192.png','/icon-512.png'])).catch(()=>{}).then(()=>self.skipWaiting())))
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!=='telepraxis-shell-v2').map(k=>caches.delete(k)))).then(()=>self.clients.claim())))
self.addEventListener('fetch',e=>{
 if(e.request.method!=='GET'||new URL(e.request.url).origin!==self.location.origin)return
 e.respondWith(fetch(e.request).then(response=>{let copy=response.clone();caches.open('telepraxis-shell-v2').then(c=>c.put(e.request,copy));return response}).catch(()=>caches.match(e.request).then(cached=>cached||caches.match('/').then(c=>c||new Response('<html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Telepraxis</title><h1>Telepraxis</h1><p>Keine Verbindung.</p><a href="/">Erneut versuchen</a></html>',{headers:{'Content-Type':'text/html'}})))))
})
