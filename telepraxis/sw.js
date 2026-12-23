self.addEventListener('install',()=>self.skipWaiting())
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()))
self.addEventListener('fetch',e=>{
 if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>new Response('<html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Telepraxis</title><h1>Telepraxis</h1><p>Keine Verbindung.</p><a href="/">Erneut versuchen</a></html>',{headers:{'Content-Type':'text/html'}})))
})
