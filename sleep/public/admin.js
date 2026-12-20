import {api,kinds,notice} from './store.js'
import {esc as E,num,fa,clock} from './core.js'
import {nights} from './program.js'
import {btn,chip,field,$} from './views.js'
const root=$('main')
let page='metrics',all={},drafts={},stats={},current=''
const menu={metrics:'گزارش استفاده',track:'روایت و صدا',category:'دسته‌ها',lesson:'درس‌ها',config:'تنظیمات',plan:'طرح‌ها',grant:'دسترسی ویژه'}
const names={visit:'روزهای بازدید کاربران',onboard:'تکمیل آشنایی',start:'شروع جلسه',finish:'پایان خودکار',helpful:'بازخورد مفید',neutral:'نامشخص',unhelpful:'غیرمفید',offer:'نمایش اشتراک',checkout:'ورود به شبیه‌ساز',demo:'فعال‌سازی نمایشی'}
const check=(k,t,v)=>`<label class="line"><input id="${k}" type="checkbox" ${v?'checked':''}>${t}</label>`
const sel=(k,t,opt,v)=>`<label class="field">${t}<select id="${k}">${Object.entries(opt).map(([id,title])=>`<option value="${E(id)}" ${id==v?'selected':''}>${E(title)}</option>`).join('')}</select></label>`
async function init(){
 try{
  const account=await api('me')
  if(!account.admin)throw Error()
  const [list,base,data]=await Promise.all([api('admin/list'),fetch('/catalog.json').then(r=>r.json()),api('admin/metrics')])
  all={config:{title:'خوابان پلاس',price:149000,days:30,program:true,downloads:true,analytics:true}}
  for(const item of base)all['track-'+item.id]=item.kind==='story'?{...item,art:[4,5,6,1,10,8,4,6,11,9][+item.id.slice(1)]}:item
  nights.forEach((v,i)=>all['lesson-'+i]=v)
  drafts=list
  for(const [k,v] of Object.entries(list))all[k]=v.draft
  stats=data;render()
 }catch{
  root.innerHTML=`<h1>ورود مدیر</h1><p>فقط حسابی که روی سرور دسترسی مدیریت گرفته می‌تواند این صفحه را باز کند.</p>
  <form id="login">${field('نام کاربری','name','text','','autocomplete="username" required')+field('رمز حساب','password','password','','autocomplete="current-password" required')}<button class="primary">ورود</button></form>`
 }
}
function dashboard(){
 let cards={...Object.fromEntries(Object.keys(names).map(k=>[names[k],stats.events[k]||0])),'اولین شروع':stats.first.start,'اولین تکمیل':stats.first.finish,'مراجعهٔ دوباره':stats.returns}
 return `<h1>۳۰ روز گذشته</h1><p>فقط دستگاه‌های موافق آمارگیری محاسبه می‌شوند. هر شناسه نمایندهٔ یک مرورگر است. همهٔ پرداخت‌ها آزمایشی‌اند.</p><dl class="stats">${Object.entries(cards).map(([k,v])=>`<div><dt>${k}</dt><dd>${num(v)}</dd></div>`).join('')}</dl>
 <h2>بازگشت در روز مشخص</h2><p>از شناسه‌های مشاهده‌شده در ۶۰ روز اخیر که به آن روز رسیده‌اند. سابقهٔ مشاهده محدود به ۹۰ روز است.</p>${Object.entries(stats.retention).map(([n,[a,b]])=>`<div class="row"><b>روز ${fa(n)}</b><span>${b?num(a)+' از '+num(b)+' · '+num(Math.round(100*a/b))+'٪':'هنوز داده‌ای نیست'}</span></div>`).join('')}
 <h2 class="sect">ابزارهای پرکاربرد</h2>${Object.entries(stats.tools).sort((a,b)=>b[1]-a[1]).map(([k,n])=>`<div class="row">${E(kinds[k]||'سایر')}<b>${num(n)}</b></div>`).join('')||'<p>هنوز رویدادی ثبت نشده.</p>'}`
}
function edit(){
 const v=all[current]||{},status=drafts[current],isNew=!all[current]
 const f=(t,k,type='text')=>field(t,k,type,v[k]??'')
 let html=`<h2>${E(v.title||'ایجاد مورد جدید')}</h2>`+(status?'<p>'+(status.published?'منتشر شده':'پیش‌نویس')+'</p>':'')
 if(isNew)html+=field('شناسهٔ انگلیسی یکتا','id','text','','required dir="ltr" pattern="[a-z][a-z0-9_]{1,30}"')
 html+=field('عنوان','title','text',v.title||'','required maxlength="95"')
 if(page==='track'){
  const categories={'':'بدون دسته'}
  Object.keys(all).filter(k=>k.startsWith('category-')).forEach(k=>categories[k.slice(9)]=all[k].title)
  html+=sel('kind','نوع',Object.fromEntries(Object.entries(kinds).filter(([id])=>id!=='silent')),v.kind)+sel('category','دسته',categories,v.category)+sel('voice','راوی',{'':'بدون ترجیح',m:'مرد',f:'زن'},v.voice)
  html+=check('pro','فقط ویژه',v.pro)+check('hidden','پنهان از فهرست',v.hidden)
  for(const [k,l,accept] of [['audio','فایل صوتی','audio/mpeg'],['art','تصویر جلد','image/jpeg,image/png,image/webp']]){
    html+=`<label class="field">${l} · حداکثر ۶۴ مگابایت<input type="file" data-upload="${k}" accept="${accept}"></label>
    <input type="hidden" id="${k}" value="${E(v[k]??'')}"><div id="${k}View">${k==='audio'&&v.audio?`<audio src="${E(v.audio)}" controls preload="metadata"></audio> <bdi>${clock(v.seconds)}</bdi>`:k==='art'?`<img width="130" alt="جلد" src="${E(String(v.art).startsWith('/')?v.art:'/art/'+(v.art||0)+'.webp')}">`:''}</div>`
  }
  html+=field('پدیدآورنده و مجوز انتشار هر دو فایل','credit','text',v.credit||'','maxlength="500"')
 }
 if(page==='track'||page==='lesson')html+=`<label class="field">متن<textarea id="text" rows="8" maxlength="45000">${E(v.text)}</textarea></label>`
 if(page==='lesson')html+=f('فعالیت','activity')+f('سؤال صبح','question')+sel('action','تمرین',Object.fromEntries(Object.entries(all).filter(([id,o])=>id.startsWith('track-')&&o.audio&&o.kind!=='bed').map(([id,o])=>[id.slice(6),o.title])),v.action)
 if(['config','plan'].includes(page))html+=f('توضیح مزایا','features')+field('قیمت به تومان','price','number',v.price||149000,'min="1" required')+field('روزهای دسترسی','days','number',v.days||30,'min="1" max="3650" required')+(page==='config'?check('program','برنامهٔ سی شب',v.program)+check('downloads','امکان دانلود',v.downloads)+check('analytics','آمار اختیاری',v.analytics):check('disabled','غیرفعال',v.disabled))
 return `<form id="editor">${html}<div id="actions"><button class="primary" value="publish">ذخیره و انتشار</button><button class="chip" value="draft">ذخیرهٔ پیش‌نویس</button>${status?'<button value="unpublish" class="danger">برداشتن تغییر منتشرشده</button>':''}</div></form>`
}
function render(){
 let html=''
 if(page==='metrics')html=dashboard()
 else if(page==='grant')html=`<form id="grant">${field('نام کاربری دقیق','name','text','','required')+field('روزهای دسترسی · صفر برای لغو','days','number',30,'min="0" max="3650" required')}<button class="primary">اعمال دسترسی نمایشی</button></form>`
 else if(current)html=edit()
 else html=(!['lesson','config'].includes(page)?btn('edit:new','افزودن','light'):'')+Object.entries(all).filter(([k])=>k.startsWith(page+'-')).map(([k,v])=>btn('edit:'+k,`<span>${E(v.title)}</span><small>${drafts[k]?.published?'منتشر شده':drafts[k]?'پیش‌نویس':'پایه'}</small>`,'row')).join('')
 root.innerHTML='<div class="rail">'+Object.entries(menu).map(([k,t])=>chip('page:'+k,t,page===k)).join('')+btn('logout','خروج','subtle')+'</div>'+html
}
root.onclick=async e=>{
 const a=e.target.closest('[data-a]')?.dataset.a
 if(!a)return
 const [k,v]=a.split(':')
 if(k==='logout'){await api('logout',{});return location.reload()}
 if(k==='page'){page=v;current=page==='config'?'config':''}
 if(k==='edit')current=v
 render();scrollTo(0,0)
}
let uploading=0
root.onchange=async e=>{
 const el=e.target,k=el.dataset.upload
 if(!k||!el.files.length)return
 const f=el.files[0],fd=new FormData(),view=$('#'+k+'View'),dest=$('#'+k)
 if(f.size>64*1048576){el.value='';return notice('فایل زیادی بزرگ است.')}
 uploading++;fd.append('file',f);view.textContent='بارگذاری و بررسی فایل…'
 try{
  const r=await api('admin/upload',fd)
  dest.value=r.path;view.innerHTML=k==='audio'?`<audio controls src="${E(r.path)}"></audio> <bdi>${clock(r.seconds)}</bdi>`:`<img src="${E(r.path)}" width="130" alt="جلد">`
 }catch(e){view.textContent='بارگذاری نشد. '+e.message}finally{uploading--}
}
root.onsubmit=async e=>{
 e.preventDefault()
 if(uploading)return notice('منتظر پایان بارگذاری بمان.')
 const val=k=>$('#'+k)?.value
 try{
  if(e.target.id==='login'){
    const r=await api('login',{name:val('name'),password:val('password')})
    if(!r.admin){await api('logout',{});return notice('دسترسی مدیریت نداری.')}
  }else if(e.target.id==='grant'){
    await api('admin/grant',{name:val('name'),days:+val('days')});notice('ذخیره شد.')
  }else{
    const key=current==='new'?page+'-'+val('id'):current,value={}
    if(current==='new'&&all[key])return notice('این شناسه تکراری است.')
    for(const input of e.target.querySelectorAll('[id]')){
     if(['actions','artView','audioView','id'].includes(input.id))continue
     value[input.id]=input.type==='checkbox'?input.checked:input.type==='number'?+input.value:input.value
    }
    await api('admin/save',{key,version:drafts[key]?.updated||0,mode:e.submitter.value,value})
    notice('ثبت شد.');current=page==='config'?'config':''
  }
  await init()
 }catch(e){notice(e.message)}
}
init()
