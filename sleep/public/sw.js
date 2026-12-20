// Release marker is replaced by the deployer. A complete asset set must install before activation.
const VERSION='kh-shell-__RELEASE__', AUDIO='kh-audio-v3'
const shell=['/','/app.webmanifest','/style.css','/mark.svg','/icon192.png','/icon512.png','/mask.png','/catalog.json','/fa.woff2','/bold.woff2','/credits.html','/lucide.txt','/OFL.txt',...['app','icons','store','core','program','views','audio','panels'].map(k=>'/'+k+'.js'),...Array.from({length:13},(_,i)=>i).map(k=>'/art/'+k+'.webp')]
self.addEventListener('install',e=>e.waitUntil((async()=>{
 const c=await caches.open(VERSION)
 await c.addAll(shell.map(x=>new Request(x,{cache:'reload'})))
 await self.skipWaiting()
})()))
self.addEventListener('activate',e=>e.waitUntil((async()=>{
 for(const key of await caches.keys())if((key.startsWith('kh-shell-')||key.startsWith('khaab-shell-'))&&key!==VERSION)await caches.delete(key)
 const audioCache=await caches.open(AUDIO)
 const index=await (await caches.open(VERSION)).match('/catalog.json')
 const current=new Set((await index.json()).map(t=>t.audio))
 for(const request of await audioCache.keys()){
   const path=new URL(request.url).pathname
   if(path.startsWith('/sound/')&&!current.has(path))await audioCache.delete(request)
 }
 await self.clients.claim()
})()))
self.addEventListener('fetch',e=>{
 const r=e.request,u=new URL(r.url)
 if(r.method!=='GET'||u.origin!==location.origin)return
 if(shell.includes(u.pathname))e.respondWith((async()=>{
   const c=await caches.open(VERSION)
   const hit=await c.match(u.pathname)
   return hit||fetch(r)
 })())
 else if(u.pathname.endsWith('.mp3'))e.respondWith(audio(r,u))
})
async function audio(req,u){
 const c=await caches.open(AUDIO)
 let res=await c.match(u.pathname)
 if(!res&&/^\/s\d+\.mp3$/.test(u.pathname))res=await caches.match(u.pathname,{cacheName:'khaab-tracks-v1'})
 if(!res)return fetch(req)
 const range=req.headers.get('Range')
 if(!range)return res
 const m=/^bytes=(\d*)-(\d*)$/.exec(range)
 const b=await res.blob(),n=b.size
 if(!m)return new Response(null,{status:416})
 const start=m[1]?+m[1]:Math.max(0,n-Number(m[2])),end=m[1]&&m[2]?Math.min(+m[2],n-1):n-1
 if(start>end)return new Response(null,{status:416,headers:{'Content-Range':'bytes */'+n}})
 return new Response(b.slice(start,end+1),{status:206,headers:{'Content-Type':'audio/mpeg','Content-Length':String(end-start+1),'Content-Range':'bytes '+start+'-'+end+'/'+n,'Accept-Ranges':'bytes'}})
}
