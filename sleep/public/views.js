import {fa,clock,jalali,day,num,esc as E,issues,scenes,recommend,stats} from './core.js'
import {d,me,plus,read,get,art,tracks,track,lessons,cfg,kinds,resumeKey,privateList,categories,plans,conflict} from './store.js'
import {I} from './icons.js'
import {state as s,elapsed,position} from './audio.js'
export let ui={page:'home',modal:'',arg:'',step:0,p:{},category:'story',days:7,issue:null,mins:null,down:[],mind:{step:0},journal:0,shuffle:0,plan:0}
export const $=q=>document.querySelector(q)
export const btn=(a,t,c='',label='',extra='')=>`<button type="button" class="${c}" data-a="${E(a)}" ${label?'aria-label="'+E(label)+'"':''} ${extra}>${t}</button>`
export const icon=(a,i,label,c='')=>btn(a,I(i),'icon '+c,label)
export const row=(a,i,t,n='',end=I('chevron-left',18),c='')=>btn(a,`<i>${I(i)}</i><span class="grow">${E(t)}${n?`<small>${E(n)}</small>`:''}</span>${end}`,'row '+c)
export const primary=(a,t,i='')=>btn(a,(i?I(i,20):'')+t,'primary')
export const chip=(a,t,on)=>btn(a,t,'chip '+(on?'on':''),'','aria-pressed="'+!!on+'"')
export const field=(title,key,type='text',v='',attrs='')=>`<label class="field">${title}<input type="${type}" id="${key}" value="${E(v)}" ${attrs}></label>`
export const section=(t,action='')=>`<div class="sect"><h2>${t}</h2>${action}</div>`
export const brand=`<div class="brand"><img alt="" src="/mark.svg">خوابان</div>`
export const fav=id=>icon('fav:'+id,'heart',d.fav.includes(id)?'حذف از دلخواه':'افزودن به دلخواه',d.fav.includes(id)?'liked':'')
const lock=on=>on&&!plus()?I('lock-keyhole',15):''
export const rec=(opt={})=>recommend(d,{issue:ui.issue,minutes:ui.mins,pro:plus(),tracks,...opt})
export const labels=['زودتر خوابم ببره','آروم‌تر به خواب برگردم','خوابم منظم‌تر بشه','صبح سرحال‌تر باشم']
const prefs=['صدای طبیعت','با روایت','سکوت','موسیقی']
const questions=[
 ['از خوابان چی می‌خوای؟','از یک تغییر کوچک شروع کنیم.',[['goal','',labels]]],
 ['بیشتر چی بیدارت نگه می‌داره؟','نزدیک‌ترین گزینه به این روزهات رو انتخاب کن.',[['issue','',issues.map(t=>t[0])]]],
 ['شب‌هات چطور می‌گذره؟','حدس خودت کافیه. هر سؤال رو خواستی رد کن.',[['latency','چقدر طول می‌کشه خوابت ببره؟',['زیر ۱۵ دقیقه','۱۵ تا ۳۰','۳۰ تا ۶۰','بیشتر']],['awaken','بین خواب بیدار می‌شی؟',['به ندرت','یک بار','چند بار']],['race','موقع خواب فکرها رهایت نمی‌کنند؟',['نه','گاهی','اغلب']],['noise','صداهای اطراف مزاحمت می‌شن؟',['نه','گاهی','اغلب']]]],
 ['ریتم روزت چطوره؟','زمان‌های تقریبی به تنظیم پیشنهاد شب کمک می‌کنن.',[['shift','شیفت نامنظم داری؟',['نه','آره']]]],
 ['چی دوست داری بشنوی؟','هر زمان بخوای می‌تونی عوضش کنی.',[['pref','',prefs,['nature','spoken','silent','music']],['narrator','اگر امکان انتخاب صدا باشه',['فرقی نداره','زن','مرد'],['','f','m']]]]
]
export function onboarding(){
 const {step:j,p}=ui
 const [title,sub,q]=questions[j]||[]
 const r=recommend({...d,profile:p},{tracks,pro:plus()})
 const icons=j===0?['moon','cloud-moon','sunset','sun']:j===1?issues.map(x=>x[1]):['waves','headphones','volume-x','music-2']
 return `<main class="welcome ${j===0||j===5?'intro':''}">
 <div class="postcard"></div>
 <div class="welcomeForm"><div class="head">${j===0?brand:icon('stepback','arrow-right','مرحلهٔ قبل')}${btn('skip',d.onboarded?'بستن':'فعلاً رد می‌کنم','subtle')}</div>
 <div class="wizard">
 ${j<5?`<div class="bars" aria-label="مرحله ${fa(j+1)} از ۵">${questions.map((_,i)=>`<em class="${i<=j?'now':''}"></em>`).join('')}</div>
 <h1>${title}</h1><p>${sub}</p>
 ${q.map(([k,label,options,keys])=>`<div class="choices ${label?'compact':''}">${label?`<h3>${label}</h3>`:''}${options.map((name,i)=>{
 const yes=p[k]===(keys?keys[i]:i)
 return label?chip('answer:'+k+':'+(keys?keys[i]:i),name,yes):row('answer:'+k+':'+(keys?keys[i]:i),icons[i],name,'',`<span class="radio">${yes?I('check',15):''}</span>`,yes?'selected':'')
 }).join('')}</div>`).join('')}
 ${j===3?`<div class="pair">${field('معمولاً کی می‌خوابی؟','bed','time',p.bed)}${field('کی بیدار می‌شی؟','wake','time',p.wake)}</div>`:''}
 ${j===4?'<small>فعلاً روایت‌های مجموعه با صدای مصنوعی مردانه‌اند. با انتخاب صدای زن، تا اضافه شدن راوی، صدای محیط پیشنهاد می‌شود.</small>':''}
 <div class="next">${primary('next',j===4?'دیدن پیشنهاد من':'ادامه','chevron-left')}</div>
 ${!j?btn('rescue',I('moon-star',18)+'نیمه‌شب بیدار شدم','quickRescue'):btn('omit','رد کردن این مرحله','subtle centered')}
 ${!j?btn('account','قبلاً حساب ساختم','subtle centered'):''}`:`<span class="kicker">${I('sparkles',18)}پیشنهاد مخصوص تو</span><h1>${E(r.title)}</h1>
 <p>${p.goal!=null?'گفتی «'+labels[p.goal]+'». ':''}${E(r.reason)}</p><p>${E(details(r))}</p>
 ${p.issue!=null||p.pref||p.shift!=null?`<div class="summary"><span>نمایهٔ امشب تو</span><p>${[issues[p.issue]?.[0],p.shift?'شیفت متغیر':p.bed&&p.wake?fa(p.bed)+' تا '+fa(p.wake):'',({spoken:'با روایت',music:'موسیقی',nature:'صدای طبیعت',silent:'سکوت'})[p.pref]].filter(Boolean).map(E).join(' · ')||'قابل تغییر در تنظیمات'}</p></div>`:''}
 ${primary('first',d.onboarded?'شروع جلسه':'شروع اولین جلسه','play')}${btn('done','رفتن به امشب','subtle centered')}<small>این پیشنهاد تشخیص پزشکی نیست. پاسخ‌ها در نمایه قابل تغییرند.</small>`}
 </div></div></main>`
}
export function details(r){
 const names=Object.keys(r.levels).map(k=>track(k)?.title).filter(Boolean)
 return [get(r.voice)?kinds[get(r.voice).kind]:'',names.length?names.slice(0,2).join(' و '):!r.voice?'تمرین بی‌صدا':'',fa(Math.round(r.minutes))+' دقیقه'].filter(Boolean).join('  ·  ')
}
const top=t=>`<div class="head">${t?'<h1>'+t+'</h1>':brand}<div class="inline">${icon('faves','heart','دلخواه‌ها')}${icon('settings','circle-user-round','حساب و تنظیمات')}</div></div>`
const tabs=[['home','moon-star','امشب'],['listen','audio-lines','شنیدنی‌ها'],['journey','route','مسیر من'],['diary','notebook-tabs','دفتر خواب']]
export const shell=()=>`<div class="desktop">${brand}<small>همراه شب‌های تو</small></div>
 <nav aria-label="بخش‌ها">${tabs.map(([a,i,t])=>btn('tab:'+a,I(i,23)+'<span>'+t+'</span>',ui.page===a?'active':'','',ui.page===a?'aria-current="page"':'')).join('')}</nav>
 <main class="main ${ui.page}">${({home,listen,diary,journey})[ui.page]()}</main>
 ${s&&!ui.player?`<div class="mini">${btn('player',I('audio-lines')+'<span>'+E(s.title)+'</span>','grow')+icon('toggle',s.playing?'pause':'play',s.playing?'مکث':'پخش')+icon('finish','x','پایان')}</div>`:''}`
export const activeNight=()=>d.nights.length
export const morning=()=>d.started&&day(0,d.started.at)!==day()||d.started&&Date.now()-d.started.at>10800000
function home(){
 const r=rec(),last=read(resumeKey()),prev=d.sessions.at(-1),idx=activeNight()
 const wantCheck=(!d.logs[day()]&&prev&&Date.now()-prev.start>3*3600000&&Date.now()-prev.start<24*3600000)||morning()
 return `<div class="split">
 <section>
 <div class="vista">${top()}<div class="propose">
 ${btn('why',I('sparkles',17)+'پیشنهاد امشب'+I('chevron-left',14),'kicker')}
 <div class="head"><div class="grow"><h1>${E(r.title)}</h1>
 ${btn('duration',E(details(r))+I('chevron-down',16),'details')}</div>
 ${btn('start',I('play',29),'bigplay','شروع پیشنهاد امشب')}</div></div></div>
 <div class="inset">
 <div class="shortcuts">${btn('rescue',I('moon-star',21)+'بیداری نیمه‌شب')+btn('mind',I('feather',20)+'خلوت ذهن')}</div>
 ${wantCheck?row('checkin','sun','صبح چطور بیدار شدی؟','ثبت یک دقیقه‌ای خواب'):''}
 ${(last?.spent>4000||last?.pos>4)&&!s?row('resume','history','ادامهٔ '+last.title,clock(last.pos||last.spent/1000)+' پخش شده'):''}
 ${!navigator.onLine?row('storage','download','آفلاین هستی','صداهای ذخیره‌شده را ببین'):''}
 <div class="onlyWide">${section('کارهای کوچک امشب')+row('routine','list-checks','روال شبانه',fa(d.routines[0].items.length)+' گام')+row('breathe','wind','یک دقیقه تنفس')+row('checkin','sun','ثبت خواب')}</div></div></section>
 <section class="inset situations">
 ${section('امشب چی نمی‌ذاره بخوابی؟')}
 <div class="issueList">${issues.map(([t,i],n)=>row(n===3?'rescue':'pick:'+n,i,t,'',n===ui.issue?I('check'):I('chevron-left',17),n===ui.issue?'chosen':'')).join('')}</div>
 ${cfg.program&&idx<30?row('tab:journey','route','شب '+fa(idx+1)+' از ۳۰  ·  '+lessons[idx].title,'مسیر خواب من',I('chevron-left'),'highlight'):''}
 <div class="mobileOnly">${row('routine','list-checks','روال شبانه')+row('breathe','wind','یک دقیقه تنفس')}</div>
 </section></div>`
}
export const cover=(a,c='')=>`<img class="cover ${c}" src="${E(art(a))}" alt="" loading="lazy">`
export const trackRow=t=>`<div class="trackrow">${btn('track:'+t.id,cover(t.art,t.kind==='story'?'storyCover':'')+`<span class="grow">${E(t.title)} ${lock(t.pro)}<small>${E(categories[t.category]||kinds[t.kind])} · ${t.audio?'<bdi>'+clock(t.seconds)+'</bdi>':'فقط متن'}${ui.down.includes(t.id)?' · ذخیره شده':''}</small></span>`,'grow')+fav(t.id)}</div>`
const mixRows=()=>d.mixes.map((m,i)=>`<div class="inline">${row('mix:'+i,'sliders-horizontal',m.name,[get(m.voice)?.title,...Object.keys(m.levels).map(k=>track(k)?.title),m.minutes&&fa(m.minutes)+' دقیقه'].filter(Boolean).join(' · '),I('play',18))+icon('delmix:'+i,'trash-2','پاک کردن ترکیب')}</div>`).join('')
const landscapes=()=>`<div class="landscapes">${scenes.map(([title,a,o],i)=>`<div class="scene">${btn('scene:'+i,cover(a)+`<strong>${title}</strong><i>${I('play',16)}</i>`)+fav('scene'+i)}</div>`).join('')}</div>`
export function favorites(){
 const list=d.fav.map(id=>get(id)?trackRow(get(id)):id.startsWith('scene')?row('scene:'+id.slice(5),'heart',scenes[+id.slice(5)][0],'',I('play')):'').join('')+mixRows()
 return list||'<p>هنوز چیزی اینجا نیست. با زدن قلب کنار هر صدا یا قصه، پیدایش کن.</p>'+primary('tab:listen','دیدن شنیدنی‌ها')
}
function listen(){
 const cat=ui.category
 const list=tracks.filter(t=>cat.startsWith('@')?t.category===cat.slice(1):t.kind===cat).sort((a,b)=>a.pro-b.pro||a.id.localeCompare(b.id))
 const cats={story:'داستان',bed:'فضای صوتی',relax:'آرام‌سازی',scan:'مرور بدن',breath:'تنفس',night:'نیمه‌شب',mind:'رهایی فکر',fav:'دلخواه‌ها',...Object.fromEntries(Object.entries(categories).map(([id,t])=>['@'+id,t]))}
 return `<div class="inset">${top('شنیدنی‌ها')}<div class="rail">${Object.entries(cats).map(([k,t])=>chip('cat:'+k,E(t),k===cat)).join('')}</div>
 ${cat==='fav'?favorites():cat==='bed'?section('فضای خودت را بساز',btn('mixer',I('sliders-horizontal',18)+'ترکیب تازه','link'))+landscapes()+section('جلسه‌های من')+(mixRows()||'<p>برای شروع، یکی از فضاها را پخش و صدایش را تنظیم کن.</p>'):`
 ${cat==='story'?`<div class="feature"><img src="/art/0.webp" alt=""><div><small>${I('book-open',17)} قصه‌های ایران</small><h2>${E(list[0]?.title||'داستان‌های شب')}</h2>${list.length?btn('track:'+list[0].id,I('play',18)+'شنیدن قصه','light'):''}</div></div>`:''}
 ${section(E(cats[cat]),btn('storage',I('download',16)+'دانلودها','link'))}<div class="tracklist">${list.map(trackRow).join('')||'<p>هنوز اثری منتشر نشده.</p>'}</div>`}</div>`
}
function journey(){
 const j=activeNight(),l=lessons[j],cur=d.started
 return `<div class="inset">${top('مسیر من')}${!cfg.program?'<p>برنامه موقتاً بسته است.</p>':`<div class="feature course">${cover(2)}<div>
 <small>${j===30?'سی شب همراهی':fa(j)+' شب از ۳۰ شب'} · ${l?.phase||'پایان مسیر'}</small><h1>${E(l?.title||'راه خودت را پیدا کردی')}</h1>
 <progress max="30" value="${j}"></progress>${primary(l?cur?'checkin':'lesson:'+j:'tab:diary',l?cur?'بازخورد صبح':'دیدن شب '+fa(j+1):'مرور دفتر خواب','chevron-left')}</div></div>
 <div class="path">${lessons.map((n,i)=>(i%7===0?section(n.phase):'')+row('lesson:'+i,i<j?'check':i===j?'moon-star':'moon',fa(i+1)+'  ·  '+n.title,i===j?'گام بعدی':'',i<j?I('book-open',18):i>j?lock(i>=7):I('chevron-left'),i===j?'chosen':'')).join('')}</div>`}</div>`
}
export function lesson(i){
 const l=lessons[i],j=activeNight(),r=rec({lesson:l,issue:d.profile.issue??7})
 return `<p>${E(l.text)}</p><h3>تمرین امشب</h3><p>${E(l.activity)}</p>
 ${i>=7&&i<14?btn('mind',I('feather')+'باز کردن خلوت ذهن','link'):i===1||i===23?btn('edit','تنظیم ساعت‌ها','link'):i===6||i===28?btn('tab:diary','مرور گزارش','link'):i>=24?btn('routine','روال شبانه','link'):''}
 <small>صبح از خودت بپرس</small><p>${E(l.question)}</p>
 ${i>j?'<p>بعد از ثبت صبح شب قبل، این گام باز می‌شود.</p>':i===j&&d.started?primary('checkin','ثبت بازخورد صبح'):`<div class="wash"><b>${E(r.title)}</b><p>${E(r.reason)}</p>${primary('practice:'+i,i<j?'مرور تمرین':'شروع تمرین','play')}</div>`}`
}
function diary(){
 const {rows,avg,quality,spread,info,trend}=stats(d,ui.days),advanced=plus()
 return `<div class="inset">${top('دفتر خواب')}<div class="head date"><span>${jalali()}</span>${primary('checkin',d.logs[day()]?'ویرایش امروز':'ثبت خواب','plus')}</div>
 <div class="inline">${chip('days:7','هفت روز',ui.days===7)+chip('days:30','سی روز '+lock(true),ui.days===30)}</div>
 ${!rows.length?`<div class="empty">${I('chart-no-axes-column',48)}<h2>صبح‌ها از همین‌جا شروع کن</h2><p>با اولین ثبت، نمودار خوابت شکل می‌گیرد. ساعت‌ها تخمینی‌اند و خودت واردشان می‌کنی.</p></div>`:`
 <div class="report"><small>میانگین خواب تخمینی · ${fa(rows.length)} شب ثبت‌شده</small><h1>${fa(Math.floor(Math.round(avg)/60))} ساعت و ${fa(Math.round(avg)%60)} دقیقه</h1>
 ${chart('minutes',12*60)}<p>کیفیت از نگاه تو · ${fa(quality.toFixed(1))} از ۵</p>${chart('q',5)}
 <small>فقط شب‌های ثبت‌شده در میانگین حساب شده‌اند. ستون خالی یعنی ثبت نشده.</small></div>
 ${advanced?`<h2>از شب‌هات چه می‌دونی؟</h2>
 ${trend.length?'<div class="summary"><span>میانگین ثبت‌ها</span>'+trend.map(x=>'<div class="head"><div>'+x.label+' <small>· '+fa(x.n)+' شب</small></div><b>'+x.value+'</b></div>').join('')+'</div>':''}
 <p>${spread==null?'برای بررسی نظم خواب، ساعت خواب دست‌کم سه شب را وارد کن.':'میانگین جابه‌جایی زمان خواب بین ثبت‌ها '+fa(spread)+' دقیقه بود.'}</p>${info.map(x=>'<p>'+E(x)+'</p>').join('')||'<p>بعد از دو بازخورد برای یک روش، اینجا نتیجه‌اش را می‌بینی.</p>'}`:row('offer','chart-no-axes-column','گزارش شخصی و نظم خواب','مقایسه عادت‌ها و جلسه‌های مفید',lock(true))}
 ${section('شب‌های ثبت‌شده')}${rows.reverse().map(([k,r])=>row('checkin:'+k,'moon',jalali(k),fa(Math.floor(r.minutes/60))+' ساعت و '+fa(r.minutes%60)+' دقیقه · کیفیت '+fa(r.q)+' از ۵',I('pencil',17))).join('')}`}
 ${row('tab:journey','route','مسیر سی شب',fa(activeNight())+' شب کامل شده')}</div>`
}
function chart(key,max){
 return `<div class="chart">${Array.from({length:ui.days},(_,i)=>{
 const k=day(ui.days-1-i),r=d.logs[k],x=r?.[key],t=jalali(k,true)
 return `<div class="bar" title="${t} · ${fa(x??'ثبت نشده')}">${x?`<i style="height:${Math.min(100,x*100/max)}%"></i>`:''}${ui.days===7||i%7===0?'<small>'+t.split(' ')[0]+'</small>':''}</div>`
 }).join('')}</div>`
}
export function checkin(k=day()){
 const a=d.logs[k]||{},recent=d.sessions.findLast(s=>day(0,s.start)<=k&&day(-1,s.start)>=k&&((s.duration||0)>=4||s.complete))
 const select=(title,id,list,val)=>`<label class="field">${title}<select id="${id}" required><option value="">انتخاب کن</option>${list.map(([n,v])=>`<option value="${n}" ${val===n?'selected':''}>${v}</option>`).join('')}</select></label>`
 const rating=(title,key)=>`<fieldset><legend>${title}</legend><div class="scale">${[1,2,3,4,5].map((n,i)=>`<label><input required type="radio" name="${key}" value="${n}" ${a[key]===n?'checked':''}><span>${['خیلی کم','کم','متوسط','خوب','عالی'][i]}</span></label>`).join('')}</div></fieldset>`
 return `<form id="morning"><p>${jalali(k)} · برآورد خودت کافی است.</p>${d.started&&morning()?'<p>'+E(lessons[d.started.i].question)+'</p>':''}
 <div class="pair">${field('کی خوابت برد؟','bed','time',a.bed||d.profile.bed||'23:00','required')+field('بیدار شدن','wake','time',a.wake||d.profile.wake||'07:00','required')}
 ${field('تا خواب چند دقیقه؟','onset','number',a.onset??'','min="0" max="720" inputmode="numeric" placeholder="حدودی" required')+field('چند بار بیدار شدی؟','wakes','number',a.wakes??'','required min="0" max="99" inputmode="numeric"')}</div>
 ${field('جمع دقایق بیداری بعد از خوابیدن','awake','number',a.awake??0,'min="0" max="1439" required inputmode="numeric"')}
 <small id="estimate"></small>
 ${rating('کیفیت خوابت چطور بود؟','q')+rating('با چه انرژی بیدار شدی؟','energy')}
 ${recent?select('«'+E(recent.kind)+'» بهت کمک کرد؟','help',[[1,'آره'],[0,'مطمئن نیستم'],[-1,'نه']],recent.help).replace('required','data-at="'+recent.start+'"'):''}
 <details><summary>تاریخ و عادت‌ها · اختیاری</summary>${field('تاریخ بیداری','date','date',k,'required max="'+day()+'"')}${select('کافئین در عصر','coffee',[[1,'داشتم'],[0,'نداشتم']],a.coffee==null?null:+a.coffee).replace('required','')}
 <label><input type="checkbox" id="exercise" ${a.exercise?'checked':''}>امروز فعالیت بدنی داشتم</label></details>
 <button class="primary">ثبت در دفتر خواب</button>${a.q?btn('removeLog:'+k,'پاک کردن این شب','danger'):''}</form>`
}
