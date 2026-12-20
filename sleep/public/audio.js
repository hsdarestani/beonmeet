import {track,notice,write,read,resumeKey,event,kinds,tracks,plus,d,save} from './store.js'
import {scenes} from './core.js'
export const cache='kh-audio-v3'
const AudioGraph=window.AudioContext||window.webkitAudioContext
let ctx,tickId
export let state=null
const volumeOf=(s,id)=>s.master/100*(id===s.voice?s.narration:s.levels[id])/100
function output(s,id,level){
 const line=s.lines[id]
 if(!line)return
 const value=Math.min(1,Math.max(0,level))
 if(line.gain&&ctx.state==='running')line.gain.gain.setTargetAtTime(value,ctx.currentTime,.065)
 else line.el.volume=value
}
function line(s,id,loop){
 const t=track(id)
 if(!t?.audio)return
 const el=new Audio(t.audio)
 el.preload='auto'
 el.loop=loop
 let gain
 if(ctx){
  try{gain=ctx.createGain();gain.gain.value=0;ctx.createMediaElementSource(el).connect(gain).connect(ctx.destination)}catch{gain=null}
 }
 el.onerror=()=>{if(s===state&&s.lines[id])notice(navigator.onLine?'صدا در دسترس نیست. دوباره امتحان کن.':'این صدا روی دستگاه ذخیره نشده است.')}
 el.onpause=()=>{if(s===state&&s.playing&&!el.ended&&s.lines[id]?.el===el)pause()}
 s.lines[id]={el,gain}
 return el
}
function media(){
 const s=state,m=navigator.mediaSession
 if(!m)return
 try{
 if(!s){m.metadata=null;m.playbackState='none';return}
 m.metadata=new MediaMetadata({title:s.rescue?'آرامش شب':s.title,artist:'خوابان',artwork:[{src:'/icon512.png',sizes:'512x512',type:'image/png'}]})
 m.playbackState=s.playing?'playing':'paused'
 for(const [k,f] of Object.entries({play:play,pause:pause,stop:()=>finish(false),seekto:e=>seek(e.seekTime),seekbackward:()=>seek(position()-15),seekforward:()=>seek(position()+15)}))try{m.setActionHandler(k,f)}catch{}
 }catch{}
}
const fire=(name)=>document.dispatchEvent(new CustomEvent('kh:'+name))
export function position(){let s=state;return s?.lines[s.voice]?.el.currentTime||0}
export function elapsed(s=state){return s?s.spent+(s.playing?Date.now()-s.began:0):0}
export function seek(n){
 const s=state,a=s?.lines[s.voice]?.el
 if(a&&isFinite(a.duration)){a.currentTime=Math.max(0,Math.min(n,a.duration-.15));snapshot()}
}
export function preset(s=state){
 return {voice:s.voice,scene:s.scene,levels:{...s.levels},issue:s.issue??7,pref:s.pref,
  minutes:Math.ceil(s.limit/60000),master:s.master,narration:s.narration,fade:s.fade}
}
export function snapshot(){
 const s=state
 if(!s)return
 s.item.duration=Math.floor(elapsed()/1000)
 s.item.levels={...s.levels}
 s.item.sounds=Object.keys(s.levels).map(id=>track(id)?.title).join(' و ').slice(0,96)
 write(resumeKey(),{...preset(s),rescue:!!s.rescue,title:s.title,minutes:s.minutes,pos:position(),spent:elapsed(),night:s.night})
 save()
}
function adjust(s){
 let f=Math.min(1,(Date.now()-s.fadeIn)/1300,Math.max(0,s.limit-elapsed(s))/Math.min(s.fade*1000,s.limit/3))
 for(const id in s.lines)output(s,id,volumeOf(s,id)*f)
}
function tick(){
 const s=state
 if(!s||!s.playing)return
 if(elapsed()>=s.limit)return finish(true)
 adjust(s)
 if(Date.now()-s.last>10000){snapshot();s.last=Date.now()}
 fire('tick')
}
function mute(s){
 for(let l of Object.values(s.lines)){l.el.onpause=null;l.el.pause();l.gain?.disconnect();l.el.removeAttribute('src');l.el.load()}
 s.lines={}
}
function retire(s){
 for(const k in s.lines)output(s,k,0)
 clearTimeout(s.cleanup);s.cleanup=setTimeout(()=>mute(s),380)
}
export function pause(){
 const s=state
 if(!s||!s.playing)return
 s.spent=elapsed(s);s.playing=false
 for(const l of Object.values(s.lines))l.el.pause()
 snapshot();media();fire('change')
}
export async function play(){
 const s=state
 if(!s||s.playing)return
 if(elapsed(s)>=s.limit){s.spent=0}
 ctx?.resume().catch(()=>{})
 s.began=s.fadeIn=Date.now();s.playing=true
 adjust(s)
 const tasks=Object.values(s.lines).map(l=>l.el.play())
 media();fire('change')
 const result=await Promise.allSettled(tasks)
 if(state!==s||!s.playing)return
 if(tasks.length&&result.every(r=>r.status==='rejected')){pause();notice('پخش نشد. اتصال یا دانلود صدا را بررسی کن.')}
}
function bindVoice(s){
 const a=line(s,s.voice,false)
 if(!a)return
 if(s.pos)a.addEventListener('loadedmetadata',()=>{if(s===state)seek(s.pos)},{once:true})
 a.onended=()=>{
 if(state!==s||a!==s.lines[s.voice]?.el)return
 if(d.chain&&s.kind==='story'&&s.playing){
  const next=tracks.filter(t=>t.kind==='story'&&t.audio&&(!t.pro||plus()))
  const after=next[next.findIndex(t=>t.id===s.voice)+1]
  if(after&&s.limit-elapsed()>1000){
   delete s.lines[s.voice];s.voice=after.id;s.pos=0;s.title=after.title
   s.item.complete=true;s.item.duration=Math.floor(elapsed()/1000);event('finish','story')
   s.item={...s.item,voice:s.voice,start:Date.now(),complete:false,duration:0}
   d.sessions.push(s.item);event('start','story');save()
   bindVoice(s).play().catch(()=>pause());media();fire('change');return
  }
 }
 s.item.voiceDone=true
 if(!Object.keys(s.levels).length)return finish(true)
 fire('change')
 }
 return a
}
export function start(opts){
 if(state){snapshot();retire(state)}
 if(!ctx&&AudioGraph)try{
   ctx=new AudioGraph()
   ctx.onstatechange=()=>{if(ctx.state==='interrupted')pause()}
 }catch{}
 if(navigator.audioSession)try{navigator.audioSession.type='playback'}catch{}
 const {issue,voice='',minutes=12,scene=0,pref='auto',night}=opts
 const levels={...opts.levels}
 const kind=track(voice)?.kind||(Object.keys(levels).length?'bed':'silent')
 const item={start:Date.now(),issue:issue??7,levels,minutes,voice,scene,kind:kinds[kind],pref,narrator:track(voice)?.voice||'',complete:false,duration:0}
 d.sessions.push(item)
 d.sessions=d.sessions.slice(-1000)
 const s=state={...opts,scene,voice,levels,kind,item,minutes,spent:opts.spent||0,lines:{},limit:minutes*60000,master:opts.master??d.volume??65,narration:opts.narration??95,fade:opts.rescue?50:(opts.fade??25),playing:false,last:Date.now()}
 for(const id of Object.keys(s.levels))line(s,id,true)
 if(voice)bindVoice(s)
 clearInterval(tickId);tickId=setInterval(tick,250)
 play();event('start',kind);save()
}
export function add(id){
 const s=state
 if(!s)return
 if(id in s.levels){
  const l=s.lines[id]
  if(l){output(s,id,0);setTimeout(()=>{l.el.onpause=null;l.el.pause();l.gain?.disconnect()},260)}
  delete s.levels[id];delete s.lines[id]
 }else{
  s.levels[id]=38
  const a=line(s,id,true)
  if(s.playing&&a)a.play().catch(()=>notice('این لایه پخش نشد.'))
 }
 snapshot();fire('change')
}
export function timer(m){
 const s=state
 s.limit=elapsed()+m*60000;s.minutes=s.limit/60000;s.item.minutes=s.minutes;snapshot();fire('tick')
}
export function volume(id,v){
 const s=state
 if(id==='master'){s.master=v;d.volume=v}
 else if(id==='narration')s.narration=v
 else s.levels[id]=v
 if(s.playing)adjust(s)
}
export function finish(done=false){
 const s=state;if(!s)return
 clearInterval(tickId);snapshot();s.playing=false;state=null;retire(s);media()
 if(s.rescue||s.item.duration<1&&!(s.lines[s.voice]?.el.currentTime>4))write(resumeKey(),null)
 if(done){
  write(resumeKey(),null);s.item.complete=true;event('finish',s.kind)
 }
 save()
 document.dispatchEvent(new CustomEvent('kh:finish',{detail:{done,s}}))
}
export async function download(id){
 const t=track(id)
 if(!t?.audio||!('caches' in window))throw Error('ذخیرهٔ آفلاین در این مرورگر در دسترس نیست.')
 const c=await caches.open(cache),res=await fetch(t.audio+"?download=1",{cache:"no-store"})
 if(!res.ok||res.status===206)throw Error('دریافت صدا کامل نشد.')
 const data=await res.blob()
 if(!data.size||t.bytes&&data.size!==t.bytes)throw Error('فایل کامل دریافت نشد. دوباره امتحان کن.')
 await c.put(t.audio,new Response(data,{headers:{'Content-Type':'audio/mpeg','Content-Length':String(data.size)}}))
}
addEventListener('pagehide',snapshot)
document.addEventListener('visibilitychange',()=>{if(document.hidden)snapshot();else tick()})
