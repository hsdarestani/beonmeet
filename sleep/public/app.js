import {day,fa,clock,esc as E,scenes,issues,defaults} from './core.js'
import {d,me,plus,read,write,get,track,tracks,library,lessons,cfg,kinds,resumeKey,privateList,journalKey,plans,save,notice,api,event,attach,leave,demo,resolve,resetGuest,sync,restore} from './store.js'
import {ui,$,btn,icon,primary,shell,onboarding,rec,morning} from './views.js'
import {panel,player} from './panels.js'
import * as A from './audio.js'
const app=$('#app')
let started=false,loading=false
const val=k=>$('#'+k)?.value||''
const checked=k=>$('#'+k)?.checked
const prettyError=e=>notice(e.message==='Failed to fetch'?'اتصال برقرار نشد. دوباره تلاش کن.':e.message)
const modal=(name,a='')=>{
 if(!ui.modal)history.pushState({layer:true},'')
 ui.modal=name;ui.arg=a;render()
}
function close(){
 if(ui.modal==='mind')ui.mind={step:0}
 if(ui.modal&&history.state?.layer)history.replaceState(null,'')
 ui.modal='';ui.arg='';render()
}
function render(){
 const old=document.querySelector('dialog'),scroll=old?.scrollTop||0,prev=old?.dataset.panel
 if(old?.querySelector('#toast'))document.body.appendChild($('#toast'));old?.close()
 document.body.className=(d.dim?'dim ':'')+(ui.modal||ui.player?'fixed':'')
 app.innerHTML=ui.player&&A.state?player():!d.onboarded||ui.edit?onboarding():shell()
 if(ui.modal){
   const [title,content]=panel()
   app.insertAdjacentHTML('beforeend',`<dialog data-panel="${ui.modal}" aria-labelledby="modalTitle"><div class="head sheetTitle"><h2 id="modalTitle">${title}</h2>${icon('close','x','بستن')}</div><div class="sheet">${content}</div></dialog>`)
   const dlg=$('dialog')
   dlg.showModal()
   if(prev===ui.modal)dlg.scrollTop=scroll
   dlg.oncancel=e=>{e.preventDefault();close()}
   dlg.onclick=e=>{if(e.target===dlg&&e.clientY<dlg.getBoundingClientRect().top)close()}
   if(ui.modal==='checkin')estimate()
 }
 if(ui.player)tick()
}
function tab(p,remember=true){
 if(!d.onboarded)d.onboarded=true
 if(remember&&p!==ui.page)history.pushState({page:p},'','#'+p)
 ui.page=p;ui.modal='';ui.player=false;ui.edit=false;render();scrollTo(0,0)
}
addEventListener('popstate',e=>{
 if(ui.modal){if(ui.modal==='mind')ui.mind={step:0};ui.modal='';render();return}
 if(ui.player){if(A.state?.rescue){A.finish();return}ui.player=false;render();return}
 if(ui.edit){ui.edit=false;render();return}
 if(d.onboarded)tab(e.state?.page||'home',false)
})
function begin(o){
 if(o.voice&&!get(o.voice)?.audio)return notice('این روایت فعلاً در دسترس نیست.')
 const layers=Object.keys(o.levels||{})
 if(layers.some(id=>!track(id)?.audio))return notice('یکی از صداهای این ترکیب فعلاً در دسترس نیست.')
 if(!o.rescue&&!plus()&&(get(o.voice)?.pro||layers.some(id=>track(id)?.pro)))return offer()
 if(!navigator.onLine&&[o.voice,...layers].some(id=>id&&!ui.down.includes(id))){
  if(o.rescue||o.voice?.startsWith('breathe')){o={...o,levels:{},voice:''};notice('راهنما بدون صدا ادامه دارد.')}
  else{notice('صدا را قبلاً دانلود نکردی. تنفس بی‌صدا همیشه در دسترس است.');return modal('storage')}
 }
 ui.modal='';ui.low=false;ui.player=true
 if(!history.state?.player)history.pushState({player:true},'')
 A.start(o);render();scrollTo(0,0)
}
function rescue(){
 begin({issue:3,scene:0,rescue:true,title:'بازگشت به استراحت',voice:['silent','nature','music'].includes(d.profile.pref)||d.profile.narrator==='f'?'':'n0',minutes:5,levels:['silent'].includes(d.profile.pref)?{}:{b0:17}})
}
function tick(){
 const s=A.state
 if(!s||!ui.player)return
 if($('#seek')&&!$('#seek').matches(':active'))$('#seek').value=A.position()
 if($('#pos'))$('#pos').textContent=clock(A.position())
 if($('#left'))$('#left').textContent=clock((s.limit-A.elapsed())/1000)
 if($('#remaining')){$('#remaining').max=s.limit;$('#remaining').value=A.elapsed()}
 if($('#breath')){
   $('#breath').textContent=s.playing?(A.elapsed()%10000<4000?'دَم':'بازدم'):'مکث'
   if(s.rescue&&s.playing&&A.elapsed()>30000&&!ui.awake&&!ui.low){ui.low=true;$('.night')?.classList.add('low')}
 }
}
document.addEventListener('kh:tick',tick)
document.addEventListener('kh:change',()=>{if(started)render()})
document.addEventListener('kh:finish',({detail:{s,done}})=>{
 ui.player=false;ui.modal=''
 if(s.rescue&&done){app.innerHTML='<main class="night end">'+btn('close','بازگشت','subtle')+'</main>';return}
 if(!s.rescue&&s.item.duration>4&&document.visibilityState==='visible')modal('feedback')
 else render()
})
function setup(first=false){
 d.profile={...ui.p};d.onboarded=true;ui.edit=false;ui.step=0;ui.issue=null;save();event('onboard')
 if(first){const o=rec();o.issue===3?rescue():begin(o)}else tab('home')
}
function offer(){event('offer');modal('offer')}
function downloadFile(name,data,type='application/json'){
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob([data],{type}));a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
function remind(t,once){
 if(!t)return
 const k=new Date();k.setDate(k.getDate()+(once?1:0));k.setHours(...t.split(':').map(Number),0,0)
 if(k<Date.now())k.setDate(k.getDate()+1)
 const fmt=d=>d.toISOString().replaceAll(/[-:]/g,'').slice(0,15)+'Z'
 downloadFile('Khaaban.ics',['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Khaaban//FA','BEGIN:VEVENT','UID:'+Date.now()+'@sleep.smarbiz.sbs','DTSTAMP:'+fmt(new Date()),'DTSTART:'+fmt(k),'DURATION:PT10M',...(!once?['RRULE:FREQ=DAILY']:[]),'SUMMARY:چند دقیقه برای خودم','BEGIN:VALARM','TRIGGER:PT0S','ACTION:DISPLAY','DESCRIPTION:چند دقیقه برای خودم','END:VALARM','END:VEVENT','END:VCALENDAR',''].join('\r\n'),'text/calendar')
 notice('برای فعال شدن، فایل را در تقویم باز کن.')
}
async function downloads(){
 if(!window.caches)return
 const c=await caches.open(A.cache),keys=new Set((await c.keys()).map(x=>new URL(x.url).pathname))
 ui.down=tracks.filter(t=>keys.has(t.audio)).map(t=>t.id)
}
async function getAudio(a){
 if(loading)return
 let ids=a==='current'?[A.state.voice,...Object.keys(A.state.levels)].filter(Boolean):[a]
 if(!cfg.downloads)return notice('دانلود فعلاً غیرفعال است.')
 if(!ids.length)return notice('صدایی در این ترکیب نیست.')
 if(!window.caches)return notice('دانلود در این مرورگر در دسترس نیست.')
 const c=await caches.open(A.cache),remove=ids.every(id=>ui.down.includes(id))
 if(!remove&&!plus()&&new Set(ui.down.concat(ids)).size>3)return notice('سه دانلود رایگان داری. ابتدا یکی را از مدیریت دانلودها بردار.')
 if(a==='current'&&remove)return notice('همهٔ صداهای این جلسه روی دستگاهت هستند.')
 loading=true
 try{
  notice(remove?'در حال حذف…':'در حال دریافت صدا…')
  for(const id of ids){
    if(!track(id)?.audio)continue
    if(remove)await c.delete(track(id).audio)
    else if(!ui.down.includes(id))await A.download(id)
  }
  await downloads();render();notice(remove?'دانلود پاک شد.':'برای آفلاین ذخیره شد.')
 }finally{loading=false}
}
function minutes(t){return +t.slice(0,2)*60 + +t.slice(3)}
function estimate(){
 const value=(minutes(val('wake'))-minutes(val('bed'))+1440)%1440-Number(val('awake'))
 if($('#estimate'))$('#estimate').textContent=value>0?'خواب تخمینی · '+fa(Math.floor(value/60))+' ساعت و '+fa(value%60)+' دقیقه':'زمان‌ها را بررسی کن.'
 return value
}
function rate(item,value){
 item.help=value;event(value>0?'helpful':value===0?'neutral':'unhelpful',Object.keys(kinds).find(k=>kinds[k]===item.kind))
}
function record(f){
 const k=val('date'),len=estimate(),help=$('#help')
 if(len<=0||k>day()||!k)return notice('زمان و تاریخ را بررسی کن.')
 const form=new FormData(f)
 d.logs[k]={recorded:Date.now(),bed:val('bed'),wake:val('wake'),awake:+val('awake'),minutes:len,onset:+val('onset'),wakes:+val('wakes'),q:+form.get('q'),energy:+form.get('energy'),coffee:val('coffee')===''?null:!!+val('coffee'),exercise:checked('exercise')}
 if(help&&help.value!==''){
  const recent=d.sessions.find(s=>s.start===+help.dataset.at)
  if(recent&&recent.help!==+help.value)rate(recent,+help.value)
 }
 if(d.started&&morning()&&k>=day(0,d.started.at)&&d.started.i===d.nights.length&&!d.nights.some(n=>n.day===k)){
   d.nights.push({i:d.started.i,day:k,energy:d.logs[k].energy});delete d.started
 }
 save();tab('diary');notice('خواب ثبت شد.')
}
async function auth(){
 const guest=d,migrate=checked('import')
 const account=await api(ui.join?'join':'login',{name:val('user').toLowerCase(),password:val('pass')})
 if(A.state)A.finish()
 ui.mind={step:0};ui.issue=null;attach(account);write('kh:account',true)
 if(ui.join&&migrate)Object.assign(d,guest)
 d.onboarded=true;save();tab('home');notice('وارد حساب شدی.')
}
window.addEventListener('storage',e=>{if(e.key==='kh:account'){if(A.state)A.pause();location.reload()}})
document.addEventListener('submit',async e=>{
 e.preventDefault();let f=e.target,b=f.querySelector('button.primary')
 if(b)b.disabled=true
 try{if(f.id==='morning')record(f);if(f.id==='auth')await auth()}catch(e){prettyError(e)}finally{if(b)b.disabled=false}
})
document.addEventListener('input',e=>{
 const el=e.target
 if(el.dataset.level)A.volume(el.dataset.level,+el.value)
 if(el.id==='seek')A.seek(+el.value)
 if($('#morning'))estimate()
 if(ui.step===3&&!ui.modal&&['bed','wake'].includes(el.id))ui.p[el.id]=el.value
})
document.addEventListener('change',e=>{
 const el=e.target
 if(el.id==='date'&&el.value&&el.validity.valid)return modal('checkin',el.value)
 if(el.id==='chain'){d.chain=el.checked;save()}
 if(el.id==='analytics'){write('kh:allow',el.checked);event(el.checked?'visit':'forget')}
 if(el.dataset.done!=null){
   let id=+el.dataset.done,list=d.done[day()]||[]
   d.done[day()]=el.checked?[...new Set([...list,id])]:list.filter(t=>t!==id);save()
 }
})
async function handle(action){
 const [k,a,b]=action.split(':'),s=A.state,t=get(a),r=d.routines[ui.routine||0]
 const m=ui.mind
 switch(k){
 case 'close':return close()
 case 'reload':return location.reload()
 case 'tab':return tab(a)
 case 'answer':ui.p[a]=b!==''&&!isNaN(b)?+b:b;break
 case 'omit':case 'next':ui.step++;scrollTo(0,0);break
 case 'stepback':ui.step=Math.max(0,ui.step-1);scrollTo(0,0);break
 case 'skip':if(ui.edit){ui.edit=false;return tab('home')}return setup()
 case 'done':case 'first':return setup(k==='first')
 case 'edit':ui.p={...d.profile};ui.step=0;ui.edit=true;ui.modal='';ui.player=false;scrollTo(0,0);break
 case 'pick':ui.issue=+a;return modal('pick',a)
 case 'start':if(rec().issue===3)return rescue();return begin(rec())
 case 'rescue':ui.awake=false;return rescue()
 case 'low':ui.low=!ui.low;ui.awake=true;break
 case 'nightVoice':{
  const voice=s.voice?'':'n0';return begin({issue:3,rescue:true,voice,levels:{...s.levels},title:s.title,minutes:Math.max(1,(s.limit-A.elapsed())/60000)})
 }
 case 'breathe':return begin({issue:7,title:'یک دقیقه برای تو',minutes:1,levels:{},voice:''})
 case 'resume':{const v=read(resumeKey());if(v)return v.rescue?rescue():begin(v);return}
 case 'player':ui.player=true;break
 case 'minimize':ui.player=false;break
 case 'finish':return A.finish()
 case 'toggle':return s.playing?A.pause():A.play()
 case 'seek':return A.seek(A.position()+Number(a))
 case 'layer':if(!track(a)?.audio)return notice('صدا در دسترس نیست.');if(track(a).pro&&!plus()&&!s.rescue)return notice('این لایه برای اعضای پلاس است.');return A.add(a)
 case 'mixer':if(!s)begin({title:'ترکیب من',minutes:20,levels:{b0:40},voice:''});if(!A.state)return;return modal('mixer')
 case 'mixName':if(!plus()&&d.mixes.length)return notice('یک جلسهٔ رایگان ذخیره کردی. برای ذخیرهٔ بیشتر بعد از جلسه، بخش پلاس را ببین.');return modal('mixName')
 case 'saveMix':{
  const name=val('name').trim();if(!name)return notice('یک نام انتخاب کن.')
  d.mixes.push({name,...A.preset()});save();notice('جلسه در دلخواه‌ها ذخیره شد.');return close()
 }
 case 'mix':{const m=d.mixes[a];return begin({minutes:20,...m,title:m.name})}
 case 'scene':return begin({title:scenes[a][0],scene:+a,minutes:ui.mins||20,levels:scenes[a][2]})
 case 'setTime':case 'minutes':{
  const n=+(a||val('mins'))
  if(!Number.isInteger(n)||n<1||n>240)return notice('بین ۱ تا ۲۴۰ دقیقه وارد کن.')
  if(ui.modal==='timer'){s.fade=Math.max(2,Math.min(120,+val('fade')||25));A.timer(n);return close()}
  ui.mins=n;return modal('why')
 }
 case 'cat':ui.category=a;break
 case 'fav':d.fav=d.fav.includes(a)?d.fav.filter(x=>x!==a):[...d.fav,a];save();break
 case 'track':if(t?.pro&&!plus())return offer();if(!t)return notice('این تمرین در دسترس نیست.');return modal('track',a)
 case 'playTrack':return begin({title:t.title,voice:a,scene:0,levels:{},minutes:ui.mins||Math.max(d.chain&&t.kind==='story'?30:1,Math.ceil(t.seconds/60)),issue:ui.issue??d.profile.issue??7})
 case 'getAudio':return getAudio(a)
 case 'storage':await downloads();return modal(k)
 case 'mind':ui.mind={step:0};return modal('mind')
 case 'thought':m.body=val('thought').trim();if(!m.body)return notice('یک خط بنویس یا تمرین بی‌نوشتن را انتخاب کن.');m.step++;break
 case 'topic':m.topic=+a;m.step++;break
 case 'control':m.action=!!+a;m.step++;break
 case 'closeMind':
  m.next=val('nextTask');m.time=val('wTime')
  if(m.action&&!m.next.trim())return notice('یک قدم کوچک بنویس.')
  if(checked('keep'))write(journalKey(),[{...m,at:Date.now()},...privateList()])
  ui.mind={time:m.time,step:4};break
 case 'wRemind':return remind(m.time,true)
 case 'word':ui.shuffle++;break
 case 'shuffle':ui.shuffle=Math.floor(Math.random()*10);ui.mind={step:0};return modal('shuffle')
 case 'rate':rate(d.sessions.at(-1),+a);save();notice('بازخوردت برای دفعهٔ بعد ثبت شد.');return close()
 case 'days':if(+a===30&&!plus())return offer();ui.days=+a;break
 case 'lesson':if(+a>=7&&!plus())return offer();return modal(k,a)
 case 'practice':{
  if(+a>=7&&!plus())return offer()
  if(+a>d.nights.length)return
  const lesson=lessons[+a],o=rec({lesson,issue:d.profile.issue??7})
  if(+a===d.nights.length){
   d.started={at:Date.now(),i:+a};save()
  }
  return begin({...o,night:+a})
 }
 case 'rEdit':ui.editRoutine=true;break
 case 'rSelect':ui.editRoutine=false;ui.routine=+a;break
 case 'rAdd':if(!plus())return offer();d.routines.push({time:'22:00',items:[1,2]});ui.routine=d.routines.length-1;ui.editRoutine=true;save();break
 case 'rSave':{
  const list=[...document.querySelectorAll('.rt:checked')].map(e=>+e.value)
  if(!list.length||!val('rTime'))return notice('زمان و دست‌کم یک گام انتخاب کن.')
  r.time=val('rTime');r.items=list;ui.editRoutine=false;save();break
 }
 case 'rDelete':d.routines.splice(ui.routine||0,1);ui.editRoutine=false;ui.routine=0;save();break
 case 'routine':ui.routine=0;ui.editRoutine=false;return modal(k)
 case 'remind':return remind(r.time,false)
 case 'dim':d.dim=!d.dim;save();break
 case 'offer':return offer()
 case 'checkout':ui.plan=+a;event('checkout');return modal(k)
 case 'activate':await demo(true,plans[ui.plan]);event('demo');notice('اشتراک نمایشی فعال شد.');return close()
 case 'account':ui.join=false;return modal('account')
 case 'joinMode':ui.join=!ui.join;break
 case 'sync':await sync();return modal('account')
 case 'resolve':resolve(!!+a);return modal('account')
 case 'export':return downloadFile('khaaban-'+day()+'.json',JSON.stringify({name:me?.name,records:d,journal:privateList(),resume:read(resumeKey()),demoUntil:me?.plus||read('kh:plus')},null,2))
 case 'logout':if(s)A.finish();await leave();ui.mind={step:0};ui.issue=null;ui.p={};ui.step=0;ui.days=7;ui.modal='';break
 case 'refresh':{
  const reg=await navigator.serviceWorker?.getRegistration()
  if(reg)await reg.update()
  return location.reload()
 }
 case 'wipe':case 'erase':case 'reset':case 'removeLog':case 'delNote':case 'delmix':case 'cancelPlan':case 'clearDownloads':return modal('confirm',action)
 case 'confirm':{
  if(a==='cancelPlan'){await demo(false,plans[0]);ui.days=7;notice('اشتراک نمایشی لغو شد.')}
  if(a==='delNote'){let notes=privateList();notes.splice(+b,1);write(journalKey(),notes);if(!me){let v=read('khaab1');if(v){delete v.note;write('khaab1',v)}}}
  if(a==='delmix')d.mixes.splice(+b,1)
  if(a==='removeLog')delete d.logs[b]
  if(a==='reset'){d.resetAt=Date.now();d.profile={};ui.issue=null;ui.mins=null;notice('پیشنهادها از نو شروع می‌شوند.')}
  if(a==='clearDownloads'||a==='wipe'){await window.caches?.delete(A.cache);await window.caches?.delete('khaab-tracks-v1');ui.down=[]}
  if(a==='erase'||a==='wipe'){
   if(s)A.finish()
   if(a==='erase'){if(!val('confirmPass'))return notice('رمز حساب لازم است.');await leave(val('confirmPass'))}
   else {await event('forget');resetGuest()}
   if(a==='erase')await event('forget')
   write('kh:allow',null);return location.reload()
  }
  save();return close()
 }
 default:return modal(k,a||'')
 }
 render()
 if(k==='cat')$('.rail .on')?.scrollIntoView({block:'nearest',inline:'center'})
}
document.addEventListener('click',e=>{
 const el=e.target.closest('button[data-a]')
 if(!el||el.disabled)return
 el.disabled=true
 handle(el.dataset.a).catch(prettyError).finally(()=>el.disabled=false)
})
async function boot(){
 if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'}).catch(()=>notice('امکان آماده‌سازی آفلاین نیست.'))
 try{
  await Promise.all([library(),restore()])
  await downloads().catch(()=>{})
  ui.p={...d.profile}
  if(['home','listen','journey','diary'].includes(location.hash.slice(1)))ui.page=location.hash.slice(1)
  started=true;event('visit');render()
 }catch(e){app.innerHTML='<div class="opening"><h2>دریافت برنامه کامل نشد</h2>'+primary('reload','تلاش دوباره')+'</div>';console.error(e.name)}
}
boot()
