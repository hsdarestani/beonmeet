import {I} from './icons.js'
import {fa,clock,jalali,day,num,esc as E,issues,scenes} from './core.js'
import {d,me,plus,read,get,art,tracks,track,lessons,cfg,kinds,resumeKey,privateList,plans,conflict} from './store.js'
import {ui,$,btn,icon,primary,field,chip,row,rec,details,favorites,section,fav,cover,lesson,checkin,trackRow,labels} from './views.js'
import {state as s,elapsed,position} from './audio.js'
const range=(key,v,l)=>`<input type="range" dir="ltr" data-level="${key}" aria-label="${E(l)}" min="0" max="100" value="${v}">`
const sliders=()=>[['master',s.master,'صدای کلی'],...(s.voice?[['narration',s.narration,'روایت']]:[]),...Object.entries(s.levels).map(([id,v])=>[id,v,track(id)?.title])].map(([key,v,l])=>`<label class="level">${E(l)}${range(key,v,l)}</label>`).join('')
const maxi=(k,t,i)=>btn(k,I(i,29),'bigplay',t)
export function player(){
 const t=get(s.voice),playing=s.playing?'pause':'play',stop=s.playing?'مکث':'پخش',a=scenes[s.scene]?.[1]??0
 const orb=`<div class="orb ${s.playing?'run':''}"><span id="breath">به‌آرامی</span></div>`
 if(s.rescue)return `<main class="night ${ui.low?'low':''}"><div class="head">${icon('finish','x','خروج')+icon('low','moon','نور کمتر')}</div>
 <div class="centered">${orb}<h2>همین‌جا استراحت کن</h2><p>نفس را آزاد بگذار. نیازی به شمردن نیست.</p></div>
 <div class="nightButtons">${icon('nightVoice',s.voice?'volume-2':'volume-x','تغییر راهنمای صوتی')+maxi('toggle',stop,playing)+icon('layer:b0','cloud-rain','باران',s.levels.b0?'lit':'')}<small>${s.voice?'راهنمای صوتی':'بدون راهنما'}${s.levels.b0?' · باران':''} · پایان تدریجی</small></div></main>`
 const sceneOnly=!t&&Object.keys(s.levels).length
 const breath=s.kind==='silent'||s.kind==='breath'
 return `<main class="player" style="--focus:${Number(t?.art??a)===3?'68%':Number(t?.art??a)===0?'23%':'50%'};--image:url('${E(art(t?.art??a))}')">
 <div class="head">${icon('minimize','chevron-down','کوچک کردن')}<span>${breath?'تنفس آرام':E(kinds[s.kind])}</span>${icon('finish','x','پایان جلسه')}</div>
 <div class="artspace">${breath?orb:''}</div>
 <section class="deck"><div class="head"><div class="grow"><h1>${E(s.title)}</h1><p>${t?E(t.title)+' · '+(t.credit?'روایت':'صدای مصنوعی'):sceneOnly?E(Object.keys(s.levels).map(id=>track(id)?.title).join(' و ')):'در حد راحتی نفس بکش. هر وقت خواستی توقف کن.'}</p></div>${t?fav(t.id):icon('mixName','bookmark','ذخیرهٔ جلسه')}</div>
 ${t?`<input aria-label="موقعیت پخش" id="seek" dir="ltr" type="range" value="${position()}" step=".1" max="${t.seconds}"><div dir="ltr" class="head times"><bdi id="pos">${clock(position())}</bdi><bdi>${clock(t.seconds)}</bdi></div>`:'<progress id="remaining" value="'+elapsed()+'" max="'+s.limit+'"></progress>'}
 <div class="transport">${t?icon('seek:-15','rotate-ccw','۱۵ ثانیه عقب'):icon('layer:b0','cloud-rain','باران',s.levels.b0?'lit':'')}${maxi('toggle',stop,playing)}${t?icon('seek:15','rotate-cw','۱۵ ثانیه جلو'):icon('mixer','sliders-horizontal','تنظیم صدا')}</div>
 <div class="playerOpts">${btn('timer',I('timer')+'<bdi id="left">'+clock((s.limit-elapsed())/1000)+'</bdi>','chip')+icon('mixer','sliders-horizontal','میکس و بلندی صدا')+(cfg.downloads&&(t||sceneOnly)?icon('getAudio:current','download','دانلود صداهای جلسه'):'')+icon('more','ellipsis','گزینه‌های بیشتر')}</div>
 </section></main>`
}
const taskNames=['نوشتن کارهای فردا','کم کردن نور','تنفس آرام','شنیدن داستان','مرور بدن','یک دقیقه سکوت']
export function routine(){
 let r=d.routines[ui.routine||0]
 const done=d.done[day()]||[]
 return `<div class="rail">${d.routines.map((r,i)=>chip('rSelect:'+i,fa(r.time),i===(ui.routine||0))).join('')}${btn('rAdd',I('plus',18)+'روال دیگر','chip')}</div>
 ${ui.editRoutine?field('شروع','rTime','time',r.time)+taskNames.map((x,i)=>`<label class="line"><input type="checkbox" value="${i}" class="rt" ${r.items.includes(i)?'checked':''}>${x}</label>`).join('')+primary('rSave','ذخیرهٔ روال')+(d.routines.length>1?btn('rDelete','حذف این روال','danger'):''):r.items.map(i=>`<div class="head"><label class="line"><input type="checkbox" data-done="${i}" ${done.includes(i)?'checked':''}>${taskNames[i]}</label>${btn(['mind','dim','breathe','tab:listen','track:s0','breathe'][i],'شروع','link')}</div>`).join('')+row('rEdit','pencil','تغییر گام‌ها')+row('remind','calendar-plus','یادآور روزانه','افزودن به تقویم دستگاه · '+fa(r.time))}`
}
const words=['لیوان سفالی','یک برگ توت','کلاف کاموا','صدف کوچک','در چوبی','تکه‌ای ابر','مداد زرد','دانهٔ برف','پاروی قایق','پنجرهٔ باز']
function mind(){
 let m=ui.mind
 return [
 `<p>فکرها را هر طور که می‌آیند، خط به خط بنویس. نوشته‌ات فقط در همین مرورگر می‌ماند.</p><textarea id="thought" maxlength="5000" rows="5" placeholder="الان به چی فکر می‌کنم؟">${E(m.body)}</textarea>${primary('thought','مرتب کردن فکرها','feather')+btn('shuffle','ترجیح می‌دم ننویسم','subtle centered')+row('journal','book-open','یادداشت‌های خصوصی')+row('track:g5','leaf','رهاسازی مرحله‌ای بدن')}`,
 `<p>مهم‌ترین فکر الان از کدام دسته است؟</p>${['کاری برای فردا','خانه و رابطه‌ها','کار و درس','چیز دیگری'].map((t,i)=>row('topic:'+i,['calendar-days','heart','notebook-pen','cloudy'][i],t)).join('')}`,
 `<p>کاری هرچند کوچک از دستت برمی‌آید؟</p>${row('control:1','check','آره، یک قدم هست')+row('control:0','cloudy','الان دست من نیست')}`,
 `${m.action?field('کوچک‌ترین قدم فردا چیه؟','nextTask','text',m.next,'maxlength="240" placeholder="مثلاً یک تماس کوتاه"'):'<p>فقط اسم این نگرانی را به خاطر بسپار. لازم نیست امشب حلش کنی.</p>'}
 ${field('زمان برگشتن به این فکر · اختیاری','wTime','time',m.time)}<small>اگر خواستی، برای فردا یک یادآور بی‌نام به تقویم اضافه کن.</small>
 <label class="line"><input type="checkbox" id="keep">روی این دستگاه نگه دار</label>${primary('closeMind','بستن دفتر','book-marked')}`,
 `<div class="empty">${I('feather',38)}<h2>برای امشب همین کافی‌ست</h2><p>دست‌هایت را رها کن. بگذار توجهت به یک صدای آشنا برگردد.</p></div>${m.time?row('wRemind','calendar-plus','یادآور فردا · '+fa(m.time)):''}${primary('shuffle','بازی تصویرهای پراکنده')+btn('close','پایان','subtle centered')}`
 ][m.step]
}
function account(){
 return me?`<p>${E(me.name)} · حساب شخصی</p><p>دفتر خواب، ترجیح‌ها و جلسه‌های این حساب همگام می‌شوند. نوشته‌های خصوصی فقط در همین مرورگرند.</p>${conflict?'<p>دو نسخهٔ متفاوت وجود دارد. پیش از انتخاب، خروجی بگیر.</p>'+primary('resolve:0','نسخهٔ حساب را نگه دار')+btn('resolve:1','نسخهٔ این دستگاه را جایگزین کن','danger'):''}
 ${row('sync','refresh-cw','همگام‌سازی')+row('export','download','خروجی شخصی')+(me.admin?'<a class="link" href="/admin.html">پنل مدیریت</a>':'')+row('logout','log-out','خروج')+btn('erase','حذف حساب','danger')}`:
 `<form id="auth"><p>بدون حساب هم می‌توانی ادامه بدهی. برای نگه داشتن سابقه روی چند دستگاه، حساب اختیاری بساز.</p>
 ${field('نام کاربری انگلیسی · ۴ تا ۴۰ نویسه','user','text','','pattern="[a-zA-Z0-9._\\-]{4,40}" dir="ltr" autocapitalize="off" autocomplete="username" required')+field('رمز شخصی · دست‌کم ۱۲ نویسه','pass','password','','minlength="12" maxlength="128" dir="ltr" autocomplete="'+(ui.join?'new-password':'current-password')+'" required')}
 ${ui.join?'<label class="line"><input type="checkbox" id="import">سابقه و تنظیمات مهمان را هم به حساب ببر</label><small>یادداشت‌ها روی دستگاه باقی می‌مانند. راه بازیابی رمز نداریم، آن را امن نگه دار.</small>':''}
 <button class="primary">${ui.join?'ساخت حساب':'ورود'}</button>${btn('joinMode',ui.join?'حساب دارم':'ساخت حساب تازه','link centered')}</form>`
}
const cost=p=>num(p.price)+' تومان / '+fa(p.days)+' روز'
function offer(){
 if(plus())return `<p>اشتراک نمایشی فعاله. تمدید خودکار و پرداخت بانکی نداریم.</p>${btn('cancelPlan','لغو اشتراک نمایشی','danger')}`
 return `<p>هفت شب اول، ثبت خواب، تمرین‌های پایه و بیداری نیمه‌شب رایگان می‌مانند.</p>
 ${plans.map((p,i)=>`<div class="wash"><h2>${E(p.title)}</h2><p>${E(p.features||'ادامهٔ مسیر ۳۰ شب، گزارش شخصی، همهٔ روایت‌ها، روال‌های بیشتر و ذخیرهٔ ترکیب‌های دلخواه')}</p><b>${cost(p)}</b>${primary('checkout:'+i,'بررسی اشتراک نمایشی')}</div>`).join('')}
 <small>پرداخت شبیه‌سازی شده است. هیچ مبلغی دریافت نمی‌شود.</small>`
}
function mixer(){
 let beds=tracks.filter(t=>t.kind==='bed')
 return `<p>هر صدا را لمس کن تا به فضا اضافه یا از آن کم شود.</p><div class="layers">${beds.map(t=>chip('layer:'+t.id,I(['cloud-rain','waves','flame','train-front','trees','wind','fan','music-2'][+t.id.slice(1)]||'music-2')+E(t.title),t.id in s.levels)).join('')}</div>
 ${sliders()}${primary('mixName','ذخیرهٔ جلسه','bookmark')}${btn('close','برگشت به پخش','link centered')}`
}
export function panel(){
 let a=ui.arg,r=rec(),t=get(a),l=lessons[+a],p=plans[ui.plan]||plans[0]
 switch(ui.modal){
 case 'why':case 'pick':return [ui.modal==='why'?'چرا این پیشنهاد؟':issues[r.issue][0],`<div class="banner">${cover(scenes[r.scene][1])}<b>${E(r.title)}</b></div><p>${E(r.reason)}</p><small>${E(details(r))}</small>${primary('start','شروع جلسه','play')}${row('duration','timer','زمان جلسه',fa(r.minutes)+' دقیقه')}
 ${[0,1].includes(r.issue)?row('mind','feather','اول بنویسم'):r.issue===4?row('mixer','sliders-horizontal','ترکیب صدا'):r.issue===5?row('routine','list-checks','تنظیم روال شبانه'):r.issue===2?row('track:g0','leaf','رها کردن شانه‌ها'):row('breathe','wind','یک دقیقه تنفس بی‌صدا')}`]
 case 'duration':case 'timer':return ['زمان برای استراحت',`<div class="rail">${[5,10,15,20,30,45,60,90].map(n=>chip('minutes:'+n,fa(n)+' دقیقه',r.minutes===n)).join('')}</div>${field('زمان دلخواه به دقیقه','mins','number',Math.round(r.minutes),'min="1" max="240" inputmode="numeric"')}${s&&ui.modal==='timer'?field('پایان تدریجی به ثانیه','fade','number',s.fade,'min="2" max="120"'):''}${primary('setTime','تنظیم زمان')}`]
 case 'track':return [E(t.title),`<div class="banner">${cover(t.art)}${fav(t.id)}</div><p>${E(kinds[t.kind])} · ${t.audio?clock(t.seconds)+(t.credit?'':' · روایت مصنوعی فارسی'):'نسخهٔ خواندنی'}</p>
 ${t.audio?primary('playTrack:'+a,'شروع پخش','play'):''}${t.audio&&cfg.downloads?row('getAudio:'+a,'download',ui.down.includes(a)?'حذف دانلود':'دریافت برای آفلاین',fa((t.bytes/1048576).toFixed(1))+' مگابایت'):''}
 ${t.text?'<details><summary>خواندن متن</summary><article>'+E(t.text)+'</article></details>':''}${t.credit?'<small>'+E(t.credit)+'</small>':''}`]
 case 'mixer':return ['فضای من',mixer()]
 case 'mixName':return ['ذخیرهٔ جلسه','<p>'+E(details({...s,minutes:Math.ceil(s.limit/60000)}))+'</p><small>بلندی هر صدا و زمان محوشدن هم ذخیره می‌شود.</small>'+field('یک اسم آشنا','name','text','','maxlength="48" placeholder="باران خانهٔ من"')+primary('saveMix','ذخیره')]
 case 'more':return ['جلسهٔ من',row('mixName','bookmark','ذخیرهٔ جلسه','صداها، بلندی و زمان')+sliders()+`<label class="line"><input type="checkbox" id="chain" ${d.chain?'checked':''}>پخش پیوستهٔ داستان‌ها تا پایان زمان</label>${row('timer','timer','تغییر زمان و محو صدا')+row('dim','moon','تغییر نور شب')+(get(s.voice)?.text?'<details><summary>متن</summary><article>'+E(get(s.voice).text)+'</article></details>':'')}`]
 case 'mind':return ['خلوت ذهن',mind()]
 case 'shuffle':return ['از تصویری به تصویر دیگر',`<p>هر تصویر را چند لحظه در خیال ببین. نیازی به پیدا کردن رابطه‌ای بین آن‌ها نیست.</p><div class="banner">${cover(ui.shuffle%4)}<h2>${words[ui.shuffle%words.length]}</h2></div>${primary('word','تصویر بعدی')+btn('breathe','پایان با تنفس کوتاه','link centered')}`]
 case 'journal':return ['دفتر خصوصی','<p>فقط در این مرورگر ذخیره می‌شود. هرکس که به این نمایهٔ مرورگر دسترسی دارد می‌تواند آن را ببیند.</p>'+btn('mind','یادداشت تازه','link')+(privateList().map((n,i)=>`<article class="wash"><small>${n.legacy?'از نسخهٔ قبل':jalali(day(0,n.at))} ${E(n.time||'')}</small>${E(n.body)}${n.next?'<p>قدم بعدی · '+E(n.next)+'</p>':''}${btn('delNote:'+i,'حذف','danger')}</article>`).join('')||'<p>یادداشتی نداری.</p>')]
 case 'checkin':return ['صبح چطور بود؟',checkin(a||day())]
 case 'routine':return ['روال شبانه',routine()]
 case 'lesson':return ['شب '+fa(+a+1)+' · '+E(l.title),lesson(+a)]
 case 'feedback':return ['این جلسه کمکت کرد؟',`<p>${E(d.sessions.at(-1)?.kind)} · ${clock(d.sessions.at(-1)?.duration)} دقیقه پخش</p>${row('rate:1','heart','آره، مفید بود')+row('rate:0','moon','مطمئن نیستم')+row('rate:-1','wind','دفعهٔ بعد یک روش دیگه')+btn('close','بعداً','subtle centered')}`]
 case 'settings':return ['خوابان من',
 row('account','user-round',me?.name||'ورود یا ساخت حساب',me?'حساب شخصی':'در حال استفاده به‌عنوان مهمان')+
 row('edit','sliders-horizontal','نمایهٔ خواب',labels[d.profile.goal]||'پاسخ به چند سؤال کوتاه')+
 row('dim','moon','حالت خیلی تاریک',d.dim?'روشن':'خاموش')+
 row('offer','sparkles',plus()?'مدیریت اشتراک نمایشی':'خوابان پلاس','پرداخت صرفاً نمایشی')+row('routine','list-checks','روال شبانه و یادآور')+
 row('journal','notebook-pen','دفتر خصوصی')+row('storage','download','مدیریت دانلودها')+
 row('privacy','shield-check','حریم خصوصی و داده‌ها')+row('about','circle-help','راهنما و منابع')+row('refresh','refresh-cw','بررسی نسخهٔ تازه')]
 case 'privacy':return ['داده‌های تو',`<p>متن خلوت ذهن را به سرور نمی‌فرستیم. خروجی شخصی شامل این نوشته‌هاست. نام جلسه‌ها در حساب همگام می‌شود. دفتر مهمان روی دستگاه می‌ماند. با حساب، پاسخ‌ها و سابقهٔ خواب روی سرور ذخیره می‌شوند. نسخه‌های پشتیبان تا ۱۴ نوبت نگه داشته می‌شوند.</p>
 <label class="line"><input type="checkbox" id="analytics" ${read('kh:allow')?'checked':''}>مشارکت اختیاری در آمار استفاده</label><small>با یک شناسهٔ تصادفی بازدید، نوع تمرین، بازخورد و مراحل اشتراک نمایشی ثبت می‌شود. بدون متن، نام و اطلاعات خواب. سابقهٔ شناسه تا ۹۰ روز نگه داشته می‌شود.</small>
 ${row('export','download','خروجی شخصی با نوشته‌ها')+row('reset','refresh-cw','شروع دوبارهٔ پیشنهادها','دفتر خواب و سابقه باقی می‌مانند')+btn(me?'erase':'wipe',me?'حذف حساب':'پاک کردن اطلاعات مهمان','danger')}`]
 case 'storage':return ['صداهای روی دستگاه',`<p>${fa(ui.down.length)} فایل · ${fa((ui.down.reduce((n,id)=>n+(get(id)?.bytes||0),0)/1048576).toFixed(1))} مگابایت</p>${ui.down.map(id=>get(id)?row('getAudio:'+id,'trash-2',get(id).title,'حذف دانلود'):'').join('')}${ui.down.length?btn('clearDownloads','پاک کردن همهٔ دانلودها','danger'):'<small>از صفحهٔ هر قصه یا پخش‌کننده، صدا را دانلود کن.</small>'}${row('tab:listen','headphones','انتخاب صدا')}`]
 case 'about':return ['دربارهٔ خوابان',`<article>خوابان ابزار تندرستی برای بزرگسالان است. برای مشکل مداوم خواب، خواب‌آلودگی آزاردهنده یا وقفهٔ تنفسی با پزشک صحبت کن. هنگام رانندگی استفاده نکن. تمرینی که ناراحتت می‌کند متوقف کن.

برای نصب، در منوی مرورگر «افزودن به صفحهٔ اصلی» را بزن. برای استفادهٔ بدون اینترنت، صداها را از قبل دریافت کن. پخش با صفحهٔ قفل به دستگاه بستگی دارد.

روایت‌های اصلی با صدای مصنوعی ساخته شده‌اند. <a href="/credits.html">منابع، مجوزها و شناسنامهٔ صدا</a></article>`]
 case 'account':return ['حساب شخصی',account()]
 case 'offer':return ['خوابان پلاس',offer()]
 case 'checkout':return ['بررسی اشتراک نمایشی',`<p>${E(p.title)} · ${cost(p)}</p><p>این خرید آزمایشی است. نیازی به کارت نیست. تمدید خودکار ندارد و هر وقت بخواهی می‌توانی لغوش کنی.</p><h2>قابل پرداخت · صفر تومان</h2>${primary('activate','فعال‌سازی نمایشی')}`]
 case 'faves':return ['دلخواه‌های من',favorites()]
 case 'confirm':return ['مطمئنی؟','<p>این کار قابل بازگشت نیست.</p>'+(a==='erase'?field('رمز حساب برای تأیید','confirmPass','password'):'')+btn('confirm:'+a,'تأیید','danger')+btn('close','برگشت','subtle')]
 }
}
