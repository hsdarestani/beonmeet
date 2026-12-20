import {defaults,migrate,ids} from './core.js'
import {nights} from './program.js'
export const read=(k,f=null)=>{try{return JSON.parse(localStorage.getItem(k))??f}catch{return f}}
export function write(k,v){try{if(v===null)localStorage.removeItem(k);else localStorage.setItem(k,JSON.stringify(v));return true}catch{notice('فضای ذخیره‌سازی در دسترس نیست. از داده‌ها خروجی بگیر.');return false}}
let tip
export function notice(s){const el=document.querySelector('#toast');if(!el)return;const parent=document.querySelector('dialog')||document.body;if(el.parentElement!==parent)parent.appendChild(el);el.textContent=s;el.hidden=false;clearTimeout(tip);tip=setTimeout(()=>el.hidden=true,4200)}
export async function api(path,body){
 const controller=new AbortController()
 const expiry=(!body||path==='event')&&setTimeout(()=>controller.abort(),path==='catalog'?2600:path==='event'?2000:4500)
 const res=await fetch('/api/'+path,body?{method:'POST',signal:controller.signal,headers:{'X-Khaaban':'1',...(body instanceof FormData?{}:{'Content-Type':'application/json'})},body:body instanceof FormData?body:JSON.stringify(body)}:{cache:'no-store',signal:controller.signal}).finally(()=>clearTimeout(expiry))
 if(!res.ok)throw Object.assign(new Error(({401:'نام کاربری یا رمز درست نیست. دوباره وارد شو.',403:'دسترسی مجاز نیست.',404:'مورد پیدا نشد.',409:'داده تغییر کرده یا این نام قبلاً استفاده شده.',413:'حجم داده زیاد است.',422:'فایل خوانده نشد.',429:'تعداد درخواست‌ها زیاد است. یک دقیقه صبر کن.'})[res.status]||'اطلاعات را دوباره بررسی کن.'),{status:res.status})
 return res.json()
}
export const kinds={story:'داستان',relax:'آرام‌سازی',scan:'مرور بدن',breath:'تنفس',night:'نیمه‌شب',mind:'رهایی فکر',bed:'صدای محیط',silent:'سکوت'}
export const cfg={title:'خوابان پلاس',price:149000,days:30,program:true,downloads:true,analytics:true}
export let tracks=[],lessons=[],plans=[],categories={}
export const get=id=>tracks.find(t=>t.id===id)
export const art=n=>String(n).startsWith('/api/media/')?n:'/art/'+(Number(n)||0)+'.webp'
export const oldNames='باران نرم|موج دریا|باد دره|باران ریز|صدای دور موتور|نویز سفید|نویز بم|چشمه|نسیم|قطره‌ها|مه|افق|شبنم|ماهتاب|یاس|نیلوفر|بلور|آبی|ستاره|سپیده'.split('|')
export function track(id){return get(id)||(/^old([0-9]|1[0-9])$/.test(id)?{id,kind:'bed',title:oldNames[+id.slice(3)],audio:'/s'+id.slice(3)+'.mp3'}:null)}
export async function library(){
 const [base,live]=await Promise.all([fetch('/catalog.json').then(r=>r.json()),api('catalog').then(x=>{write('kh:catalog',x);return x}).catch(()=>read('kh:catalog',{}))])
 tracks=base.map(t=>t.kind==='story'?{...t,art:[4,5,6,1,10,8,4,6,11,9][+t.id.slice(1)]}:t)
 lessons=nights.map(n=>({...n}))
 for(const [key,val] of Object.entries(live)){
    const [type,id]=key.split(/-(.*)/)
    if(key==='config')Object.assign(cfg,val)
    if(type==='category')categories[id]=val.title
    if(type==='plan'&&!val.disabled)plans.push({...val,id})
    if(type==='lesson'&&lessons[id])Object.assign(lessons[id],val)
    if(type==='track'){
      tracks=tracks.filter(t=>t.id!==id)
      if(!val.hidden)tracks.unshift({...val,id})
    }
 }
 plans.unshift({...cfg,id:'base'})
}
export const guestKey='kh:guest'
const old=read('khaab1')
if(old&&!read(guestKey)){
 write(guestKey,migrate(old))
 if(old.pro)write('kh:plus',Math.floor(Date.now()/1000)+2592000)
 if(old.note)write('kh:j:guest',[{body:old.note,legacy:true}])
}
export let d=Object.assign(defaults(),read(guestKey,{})),me=null,conflict=null
export const plus=()=> (me?me.plus:read('kh:plus',0))>Date.now()/1000
export const journalKey=()=>'kh:j:'+(me?'u:'+me.scope:'guest')
export const privateList=()=>read(journalKey(),[])
export const resumeKey=()=>'kh:resume:'+(me?'u:'+me.scope:'guest')
let dirty=false,inflight=false,timer,changes=0
export function save(){
 if(!me)return write(guestKey,d)
 changes++;dirty=true
 write('kh:pending:'+me.scope,{version:me.version,state:d})
 clearTimeout(timer);timer=setTimeout(sync,550)
}
export async function sync(){
 if(!me||conflict||inflight||!dirty)return
 const account=me,rev=changes
 inflight=true
 try{
  const result=await api('sync',{state:d,version:account.version,name:account.name})
  if(account!==me)return
  me.version=result.version;dirty=rev!==changes
  write('kh:pending:'+me.scope,dirty?{version:me.version,state:d}:null)
  if(dirty)timer=setTimeout(sync,100)
 }catch(e){
  if(e.status===409&&account===me){conflict=await api('me').catch(()=>null);notice('اطلاعات تازه‌ای روی حساب هست. از بخش حساب نسخه را انتخاب کن.')}
  else notice('تغییرها روی دستگاه ماند. بعد از اتصال، همگام می‌شود.')
 }finally{inflight=false}
}
export function attach(account){
 me=account;dirty=false;conflict=null
 const pending=read('kh:pending:'+account.scope)
 d=Object.assign(defaults(),pending?.state||me.state)
 if(pending){if(me.version!==pending.version)conflict=account;else save()}
}
export async function restore(){
 if(read('kh:account'))try{attach(await api('me'))}catch(e){if(e.status===401)write('kh:account',null);else notice('حالت مهمان فعال است. پس از اتصال حساب را باز کن.')}
}
export function resolve(local){
 if(!conflict||me.scope!==conflict.scope)return
 const latest=conflict;conflict=null;me=latest
 if(local)save()
 else{dirty=false;d=Object.assign(defaults(),latest.state);write('kh:pending:'+me.scope,null)}
}
export async function leave(password){
 let name=me.scope
 if(!password){await sync();if(inflight||dirty||conflict)throw Error('پیش از خروج همگام‌سازی را کامل کن.')}
 await api(password?'erase':'logout',password?{password}:{})
 if(password){write(journalKey(),null);write(resumeKey(),null);write('kh:pending:'+name,null)}
 write('kh:account',null);me=null;dirty=false;conflict=null;d=Object.assign(defaults(),read(guestKey,{}))
}
export function resetGuest(){
 for(let k of ['khaab1',guestKey,'kh:j:guest','kh:plus','kh:resume:guest','kh:vis','kh:allow'])write(k,null)
 d=defaults()
}
export async function demo(activate,plan){
 if(me)me.plus=(await api('demo',{activate,name:me.name,plan:plan.id})).plus
 else write('kh:plus',activate?Math.floor(Date.now()/1000)+86400*plan.days:0)
}
export function event(event,tool=''){
 const yes=read('kh:allow')
 if(!cfg.analytics||(!yes&&event!=='forget')||!navigator.onLine||event==='forget'&&!read('kh:vis'))return
 let visitor=read('kh:vis')||ids()
 write('kh:vis',event==='forget'?null:visitor)
 return api('event',{visitor,event,tool}).catch(()=>{})
}
addEventListener('online',sync)
addEventListener('pagehide',sync)
