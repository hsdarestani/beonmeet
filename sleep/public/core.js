export const fa=n=>String(n).replace(/\d/g,x=>'۰۱۲۳۴۵۶۷۸۹'[+x])
export const num=n=>Number(n).toLocaleString('fa-IR')
export function day(offset=0,when=Date.now()){
 const d=new Date(when);d.setDate(d.getDate()-offset)
 return [d.getFullYear(),('0'+(d.getMonth()+1)).slice(-2),('0'+d.getDate()).slice(-2)].join('-')
}
export const jalali=(s=day(),short=false)=>new Intl.DateTimeFormat('fa-IR',short?{day:'numeric',month:'short'}:{weekday:'long',day:'numeric',month:'long'}).format(new Date(s+'T12:00'))
export const clock=s=>fa(Math.floor(Math.max(0,s)/60)+':'+String(Math.floor(Math.max(0,s))%60).padStart(2,'0'))
export const esc=x=>String(x??'').replace(/[<>"'&]/g,k=>'&#'+k.charCodeAt(0)+';')
export const ids=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
export const scenes=[
 ['باران پشت پنجره',1,{b0:52,b5:15}],['جنگل‌های شمال',4,{b4:34,b5:18}],['موج‌های خزر',3,{b1:49,b5:12}],['کلبه در برف',9,{b2:45,b5:17}],['قطار شبانه',5,{b3:38,b0:17}],['شب کویر',2,{b5:24,b7:19}],['کولر تابستانی',6,{b6:43}],['شومینه و باران',8,{b0:40,b2:27}]]
export const issues=[
 ['ذهنم خاموش نمی‌شه','cloudy','m1',0,'تصویرهای پراکنده','چند تصویر ساده را بدون دنبال کردن یک داستان امتحان کن.'],
 ['استرس فردا رو دارم','notebook-pen','m0',1,'فردا روی کاغذ','کار فردا را می‌توانی همین‌جا بنویسی و به بعد بسپاری.'],
 ['خسته‌ام، ولی خوابم نمی‌بره','bed','s0',2,'رها شدن از سر تا پا','توجهت را از فکرها به جایی که بدنت تکیه دارد برگردان.'],
 ['نصف شب بیدار شدم','moon-star','n0',5,'بازگشت به خواب','نیازی به نگاه کردن به ساعت نیست.'],
 ['سروصدا نمی‌ذاره بخوابم','ear','',6,'پشت صدای آرام','صدا را ملایم نگه دار تا هشدارهای مهم را بشنوی.'],
 ['ساعت خوابم به هم ریخته','sunset','g7',3,'پایان آرام روز','همین تمرین کوتاه می‌تواند نشانهٔ پایان روزت باشد.'],
 ['احساس تنهایی می‌کنم','heart-handshake','t0',0,'یک قصهٔ آشنا','چند دقیقه روی یک ایوان در گیلان مهمان باش.'],
 ['فقط می‌خوام آروم بشم','wind','breathe0',0,'آرامش کنار باران','با چند نفس راحت و صدای ملایم باران شروع کن.']]
export const defaults=()=>({profile:{},sessions:[],logs:{},fav:[],mixes:[],routines:[{time:'22:30',items:[0,1,2]}],done:{},nights:[],volume:65})
export function migrate(v){
 let d=defaults()
 if(!v||typeof v!=='object')return d
 d.onboarded=true
 d.logs=v.logs||{}
 d.fav=(v.fav||[]).map(i=>i<10?'t'+i:['breathe0','g5','s0','m0','n0'][i-10]).filter(Boolean)
 d.mixes=(v.mixes||[]).filter(m=>m.o).map(m=>({name:String(m.name).slice(0,60),levels:Object.fromEntries(Object.entries(m.o).filter(([i])=>/^\d{1,2}$/.test(i)).map(([i,n])=>['old'+i,+n]))}))
 if(v.r?.items)d.routines=[v.r]
 d.done=v.done||{}
 d.volume=Math.round((v.volume??.62)*100)
 d.chain=!!v.chain
 return d
}
export function recommend(d,{issue,minutes,now=Date.now(),lesson,pro=false,tracks=[]}={}){
 const p=d.profile,h=new Date(now).getHours()
 const recent=d.sessions.filter(s=>s.start>(d.resetAt||0)&&s.start>now-30*86400000)
 const logs=Object.entries(d.logs).filter(([k,v])=>k>=day(6,now)&&k<=day(0,now)&&(!d.resetAt||k>day(0,d.resetAt)||v?.recorded>d.resetAt)).map(([,v])=>v)
 const awake=logs.filter(l=>l.wakes>=2).length
 const last=recent.at(-1)
 const night=h>=1&&h<5&&!p.shift
 const i=issue??(night&&p.awaken>0&&!lesson?3:p.issue??(p.race?0:p.noise?4:p.shift?5:p.goal===1||awake>=3?3:p.goal===2?5:p.goal===3?2:7))
 const [, ,base,sc,title,why]=issues[i]||issues[7]
 const short=last?.help===-1||logs.filter(x=>x.q>0&&x.q<=2).length>=3||logs.filter(x=>x.energy<=2&&x.energy>0).length>=3
 let time=minutes||(i===3?5:short||p.latency===0?8:p.latency>=2?20:12)
 if(!minutes&&p.wake&&!p.shift){let [a,b]=p.wake.split(':').map(Number),left=(a*60+b-h*60-new Date(now).getMinutes()+1440)%1440;if(left<45)time=5}
 let voice=lesson?.action??base
 let scene=sc,reason=why,levels
 if(p.shift&&i===5)reason='برای شیفت متغیر، این گام کوتاه را به پایان کارت وصل کن.'
 const allowed=id=>!id||tracks.some(t=>t.id===id&&t.audio&&(!t.pro||pro)&&(!p.narrator||!t.voice||t.voice===p.narrator))
 const options=recent.filter(s=>s.issue===i && s.pref===(p.pref||'auto')&&allowed(s.voice)&&s.levels&&!Object.keys(s.levels).some(k=>k.startsWith('old')||!allowed(k)))
 const ranked=new Map()
 for(const s of options){
   const key=s.voice+JSON.stringify(s.levels)
   const prev=ranked.get(key)
   ranked.set(key,{s,score:(prev?.score||0)+(s.help===1?4:s.help===-1?-5:0)+(s.complete ? .25 : 0),positive:s.help===1||!!prev?.positive})
 }
 const best=[...ranked.values()].filter(o=>o.positive&&o.score>1&&o.s.help!==-1).sort((a,b)=>b.score-a.score)[0]?.s
 if(best&&i!==3&&(!lesson||best.voice===lesson.action)){
   voice=best.voice;scene=best.scene??sc;levels={...best.levels}
   reason='قبلاً این ترکیب را برای همین حال مفید دانستی.'
   if(!minutes&&time!==5&&best.complete&&best.minutes&&!short)time=Math.round(best.minutes)
 }else if(last?.issue===i&&last?.help===-1&&i!==3){
   scene=(sc+2)%8;voice=lesson?lesson.action:i===0?'m0':i===4?'':'g1'
   reason='دفعهٔ قبل این تمرین کمکت نکرد. این بار یک راه دیگر را امتحان کن.'
 }else if(lesson)reason='تمرین امشب با درس «'+lesson.title+'» هماهنگ شده.'
 else if(i===3&&awake>=3)reason=fa(awake)+' بار در هفت روز گذشته، دست‌کم دو بیداری ثبت کردی.'
 if(p.pref==='music'&&!best)scene=5
 if(['nature','music','silent'].includes(p.pref))voice=''
 if(voice&&!allowed(voice))voice=tracks.find(t=>t.kind==='relax'&&allowed(t.id))?.id||''
 if(!levels)levels={...scenes[scene][2]}
 if(p.pref==='silent'){levels={};reason='سکوت را انتخاب کردی. راهنما روی صفحه همراهت می‌ماند.'}
 if(p.pref==='music'&&!best)levels={b7:42}
 if(p.pref==='nature')delete levels.b7
 for(const id of Object.keys(levels))if(!allowed(id))delete levels[id]
 if(!voice&&p.pref!=='silent'&&!best&&i!==4)reason=p.narrator==='f'&&(!p.pref||p.pref==='spoken')?'برای این تمرین هنوز صدای دلخواهت را نداریم. امشب با صدای محیط شروع کن.':'صدای بدون گفتار را امتحان کن. می‌توانی ترکیبش را تغییر بدهی.'
 const same=recent.filter(s=>s.issue===i&&(s.duration>=4||s.complete)&&day(0,s.start)>=day(6,now))
 const nights=new Set(same.map(s=>day(0,s.start))).size
 if(nights>=3&&!lesson&&!best&&i!==3&&p.pref!=='silent')reason='در هفت روز گذشته، در '+fa(nights)+' روز این حالت را انتخاب کردی. '+reason
 const track=tracks.find(t=>t.id===voice)
 if(track?.kind==='story'&&!minutes&&time>5)time=Math.max(time,Math.ceil(track.seconds/60))
 const display=voice&&voice!==base?track?.title:best&&voice?track?.title:lesson&&voice?track?.title:!voice&&p.pref!=='silent'?(p.pref==='music'?'موسیقی شب':scenes[scene][0]):title
 return {issue:i,scene,voice,levels,title:display||title,minutes:time,reason,pref:p.pref||'auto'}
}
export function stats(d,n){
 const rows=Object.entries(d.logs).filter(([k])=>k>=day(n-1)&&k<=day()).sort(([a],[b])=>a.localeCompare(b))
 const avg=a=>a.length?a.reduce((a,b)=>a+b,0)/a.length:null
 const good=rows.map(([,r])=>r)
 const times=good.filter(r=>r.bed).map(r=>{let [h,m]=r.bed.split(':').map(Number);return ((h+12)%24)*60+m})
 const dist=(a,b)=>Math.min(Math.abs(a-b),1440-Math.abs(a-b))
 const spread=times.length>=3?Math.round(avg(times.slice(1).map((v,i)=>dist(v,times[i])))):null
 let info=[]
 if(good.length>=5){
  const coffee=good.filter(x=>x.coffee===true),no=good.filter(x=>x.coffee===false)
  if(coffee.length>=3&&no.length>=3)info.push(`میانگین کیفیت در ${fa(coffee.length)} شب با کافئین عصرگاهی ${fa(avg(coffee.map(x=>x.q)).toFixed(1))} و در ${fa(no.length)} شب بدون آن ${fa(avg(no.map(x=>x.q)).toFixed(1))} از ۵ بود. این مقایسه علت را نشان نمی‌دهد.`)
 }
 const rated=d.sessions.filter(s=>day(0,s.start)>=day(n-1)&&s.help!=null)
 for(const key of ['kind','sounds']){
  const groups={}
  for(const s of rated){if(s[key])(groups[s[key]]??=[]).push(s.help)}
  const list=Object.entries(groups).filter(([,v])=>v.length>=2).sort((a,b)=>b[1].length-a[1].length)
  if(list.length){let [k,v]=list[0];info.push(`از ${fa(v.length)} نوبت «${k}» که ارزیابی کردی، ${fa(v.filter(x=>x===1).length)} بار برات مفید بود.`)}
 }
 const values=k=>good.map(r=>r[k]).filter(Number.isFinite)
 const sample=k=>{const a=values(k);return a.length>=3?{avg:avg(a),n:a.length}:null}
 const trend=[]
 for(const [k,l] of [['onset','تا خواب'],['wakes','بیداری شبانه'],['energy','انرژی صبح']]){
   const entry=sample(k)
   if(entry)trend.push({label:l,n:entry.n,value:fa(k==='onset'?Math.round(entry.avg):entry.avg.toFixed(1))+(k==='onset'?' دقیقه':k==='wakes'?' بار':' از ۵')})
 }
 const previous=Object.entries(d.logs).filter(([k])=>k>=day(2*n-1)&&k<day(n-1)).map(([,v])=>v.q).filter(Number.isFinite)
 if(previous.length>=3&&values('q').length>=3)info.unshift('میانگین کیفیت در این دوره با '+fa(values('q').length)+' ثبت، '+fa(avg(values('q')).toFixed(1))+' از ۵ بود. در '+fa(n)+' روز قبل با '+fa(previous.length)+' ثبت، '+fa(avg(previous).toFixed(1))+' بود.')
 return {rows,avg:avg(good.map(r=>r.minutes)),quality:avg(good.map(r=>r.q)),spread,info,trend}
}
