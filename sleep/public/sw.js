const SHELL='khaab-shell-v2',AUDIO='khaab-tracks-v1',assets=['/','/library.js','/fa.woff2','/bold.woff2','/moon.webp','/tales.webp','/sleep192.png','/sleep512.png','/app.webmanifest'];
self.addEventListener('install',e=>e.waitUntil(caches.open(SHELL).then(c=>c.addAll(assets)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
 const req=e.request,u=new URL(req.url);
 if(req.method!=='GET'||u.origin!==location.origin)return;
 if(/^\/(s\d+|v\d+)\.mp3$/.test(u.pathname)){
  e.respondWith(track(req,u));return;
 }
 if(assets.includes(u.pathname))e.respondWith(shell(req,u.pathname));
});
async function shell(req,key){
 const cache=await caches.open(SHELL);
 if(key!=='/'){const hit=await cache.match(key);if(hit)return hit}
 try{const r=await fetch(req);if(r.ok)await cache.put(key,r.clone());return r}
 catch{ return (await cache.match(key))||Response.error() }
}
async function track(req,u){
 const c=await caches.open(AUDIO),hit=await c.match(u.pathname);
 if(!hit)return fetch(req);
 const range=req.headers.get('Range');
 if(!range)return hit;
 const m=range.match(/^bytes=(\d+)-(\d*)$/i);
 if(!m)return fetch(req);
 const buf=await hit.arrayBuffer(),n=buf.byteLength,start=+m[1],end=m[2]?Math.min(+m[2],n-1):n-1;
 if(start>end)return new Response(null,{status:416,headers:{'Content-Range':'bytes */'+n}});
 return new Response(buf.slice(start,end+1),{status:206,headers:{'Content-Range':'bytes '+start+'-'+end+'/'+n,'Content-Type':'audio/mpeg','Content-Length':String(end-start+1),'Accept-Ranges':'bytes'}});
}
