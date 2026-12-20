"""Black-box browser exercises. Always use an empty context, no analytics consent or actual payments."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json,secrets,sys,time,datetime
URL=os.getenv('SITE','http://127.0.0.1:8085').rstrip('/')
OUT=Path(os.getenv('SHOTS','qa-shots'))
OUT.mkdir(parents=True,exist_ok=True)
LIVE=URL.startswith('https:')
widths=[320,360,375,390,412,430,768,1024,1440]
log=[]
with sync_playwright() as pw:
 opts=dict(executable_path=os.environ.get('CHROME','/usr/bin/google-chrome'),args=['--no-sandbox','--disable-gpu'])
 if os.getenv('QA_PROXY'):opts.update(proxy={'server':os.environ['HTTPS_PROXY']})
 webkit=os.getenv('KHAABAN_WEBKIT')
 if webkit:
  if LIVE or os.environ.get('KHAABAN_FIXTURE')!='1' or URL!='http://127.0.0.1:8085':raise RuntimeError('WebKit isolation requires local fixture')
  b=pw.webkit.launch(executable_path=webkit)
 else:b=pw.chromium.launch(**opts)
 def offline(value):
  if not webkit:return p.context.set_offline(value)
  # Playwright's built-in network emulation bypasses the WPE service worker.
  import signal
  pid=int(os.environ['KHAABAN_TEST_SERVER'])
  parent=next(x for x in Path('/proc/'+str(pid)+'/status').read_text().splitlines() if x.startswith('PPid:'))
  if pid<=1 or int(parent.split()[1])!=os.getppid():raise RuntimeError('not fixture')
  os.kill(pid,signal.SIGSTOP if value else signal.SIGCONT)
 def context():
  ctx=b.new_context(ignore_https_errors=bool(os.getenv('QA_PROXY')),locale='fa-IR',timezone_id='Asia/Tehran',viewport={'width':390,'height':844},has_touch=True,is_mobile=True,reduced_motion='reduce')
  p=ctx.new_page()
  p.set_default_timeout(25000 if LIVE else 12000 if webkit else 5000)
  p.on('pageerror',lambda e:log.append(e.stack))
  p.on('console',lambda m:log.append(m.text[:130]) if m.type=='error' and '401' not in m.text and 'ERR_INTERNET_DISCONNECTED' not in m.text else None)
  return p
 p=context()
 def sel(a):
  if p.locator('dialog').count():return p.locator('dialog [data-a="'+a+'"]:visible').first
  return p.locator('[data-a="'+a+'"]:visible').first
 def click(a):
  try:sel(a).click()
  except Exception:
   print('On action',a,log,p.locator('body').inner_text()[-200:],flush=True)
   p.screenshot(path=str(OUT/'failed.png'))
   raise
 def shot(name):
  p.evaluate("document.fonts.ready")
  p.wait_for_timeout(120)
  if p.locator('#toast:visible').count():
   p.locator('#toast').wait_for(state='hidden',timeout=6500)
  p.screenshot(path=str(OUT/(name+'.png')))
 def local(key='kh:guest'):return p.evaluate('k=>JSON.parse(localStorage.getItem(k))',key)
 def wait(s):
  deadline=time.monotonic()+(35 if LIVE else 12 if webkit else 6)
  while time.monotonic()<deadline:
   if p.evaluate(s):return
   p.wait_for_timeout(120)
  if p.locator('.player').count():
   print('Media status',p.evaluate('''async()=>Object.values((await import('/audio.js')).state.lines).map(({el,gain})=>[el.currentTime,el.readyState,el.networkState,el.paused,el.error?.code,gain?.context.state])'''))
  raise AssertionError((s,log,p.locator('body').inner_text()[-150:]))
 def layout(screen,w):
  bad=p.evaluate("""()=>[document.documentElement.scrollWidth,document.body.scrollWidth, ...Array.from(document.querySelectorAll('dialog')).map(d=>d.scrollWidth-d.clientWidth+innerWidth)]""")
  assert max(bad)<=w+1,(screen,w,bad)
  assert p.evaluate("getComputedStyle(document.body).direction==='rtl'")
 def finish():
  click('finish')
  if sel('rate:1').count():click('rate:1')
 def goto(path='/'):
  p.goto(URL+path,wait_until='domcontentloaded',timeout=45000)
  if path=='/':p.wait_for_selector('.welcome,.main')
 goto()
 assert p.locator('.welcome').count()
 for w in widths:
  p.set_viewport_size(dict(width=w,height=844))
  layout('onboarding',w)
  if w in (320,768,1440):shot(str(w)+'-welcome')
 p.set_viewport_size(dict(width=390,height=844))
 shot('01-welcome')
 for n,answers in enumerate([['goal:0'],['issue:0'],['latency:1','awaken:0','noise:0','race:1'],['shift:0'],['pref:spoken','narrator:m']]):
  for ans in answers:click('answer:'+ans)
  if n==3:
   p.fill('#bed','23:30');p.fill('#wake','07:30')
  shot('02-profile-'+str(n))
  click('next')
 shot('03-profile')
 click('first')
 wait("document.querySelector('#pos')?.innerText!=='۰:۰۰'")
 wait("document.querySelector('#seek')?.valueAsNumber>.1")
 assert local()['profile']['issue']==0 and local()['profile']['wake']=='07:30'
 shot('04-player')
 # Switch tabs, then exercise the media interruption event independently of the UI.
 at=p.evaluate("document.querySelector('#seek').valueAsNumber")
 other=p.context.new_page()
 other.bring_to_front();other.wait_for_timeout(1450)
 p.bring_to_front();other.close()
 wait("document.querySelector('#seek').valueAsNumber>"+str(at+.25))
 p.evaluate("async()=>{let s=(await import('/audio.js')).state;s.lines[s.voice].el.pause()}")
 wait("document.querySelector('[data-a=toggle]').getAttribute('aria-label')==='پخش'")
 assert p.evaluate("async()=>Object.values((await import('/audio.js')).state.lines).every(l=>l.el.paused)")
 click('toggle')
 wait("document.querySelector('#seek').valueAsNumber>"+str(at+1))
 print(('WebKit' if webkit else 'Chrome')+' tab switch, interruption pause and resumption passed',flush=True)
 click('toggle')
 assert sel('toggle').get_attribute('aria-label')=='پخش'
 click('toggle');click('mixer');click('layer:b2')
 assert p.locator('[data-level=b2]').count()==1
 shot('05-mixer')
 p.locator('[data-level=narration]').focus();p.keyboard.press('ArrowLeft')
 click('mixName');shot('05-save-session');p.fill('#name','اتاق بارانی');click('saveMix')
 assert len(local()['mixes'])==1
 saved=local()['mixes'][0]
 assert saved['voice']=='m1' and saved['levels']['b2']==38 and saved['narration']==94
 assert saved['fade']==25 and saved['minutes']>0
 click('timer');p.fill('#mins','1');p.fill('#fade','4');shot('06-timer');click('setTime')
 assert p.locator('#left').inner_text().startswith(('۰:','۱:'))
 p.evaluate("""async()=>{const {state:s}=await import('/audio.js')
    window.qaAudio=s
    if(!Object.values(s.lines).every(l=>l.el.currentTime>=0))throw Error('audio')
    s.limit=3500;s.spent=2450;s.began=Date.now();s.fadeIn=Date.now()-4000}""")
 p.wait_for_timeout(550)
 assert p.evaluate("qaAudio.lines.b0.gain.gain.value<.32")
 wait("!document.querySelector('.player')")
 assert local()['sessions'][0]['complete']
 if sel('rate:1').count():click('rate:1')
 print('Onboarding, local profile, player position, pause, mix, saved combination, compressed timer/fade passed',flush=True)
 p.reload();p.wait_for_selector('.main')
 shot('07-home')
 click('rescue');assert not p.locator('#left').count()
 shot('08-rescue');click('low');click('layer:b0');click('toggle');click('toggle');finish()
 click('mind');shot('09-thoughts');p.fill('#thought','یک یادداشت ساختگی برای آزمون')
 click('thought');click('topic:0');click('control:1');p.fill('#nextTask','تهیه فهرست');p.fill('#wTime','15:00');p.check('#keep');click('closeMind')
 assert local('kh:j:guest')[0]['next']=='تهیه فهرست'
 click('shuffle');click('word');shot('10-shuffle');click('breathe');assert p.locator('.orb').count();finish()
 click('tab:listen');shot('11-library')
 click('fav:t0');click('track:t0');shot('12-story')
 click('getAudio:t0')
 wait("document.querySelector('dialog')?.innerText.includes('حذف دانلود')")
 click('playTrack:t0')
 wait("document.querySelector('#seek')?.valueAsNumber>.1")
 click('seek:15');wait("document.querySelector('#seek')?.valueAsNumber>14")
 shot('13-narration')
 click('minimize');click('player');finish()
 assert local('kh:resume:guest')['pos']>14
 click('tab:home');click('resume');wait("document.querySelector('#seek')?.valueAsNumber>14");finish()
 click('tab:listen');click('cat:bed');shot('14-scenes');click('scene:2')
 wait("document.querySelector('#remaining')?.value>250")
 click('getAudio:current');wait("async()=>{const c=await caches.open('kh-audio-v3');return !!(await c.match('/sound/b1.mp3')) && !!(await c.match('/sound/b5.mp3'))}")
 finish()
 click('cat:fav');shot('14-saved');click('mix:0')
 wait("async()=>{const s=(await import('/audio.js')).state;return s.voice==='m1'&&s.narration===94&&s.levels.b2===38&&s.lines.m1.el.currentTime>.1}")
 finish()
 print('Saved session replayed narration, custom volume and ambience together',flush=True)
 click('cat:story');click('track:t2');shot('15-offer');click('checkout:0');shot('16-simulated');click('activate')
 assert local('kh:plus')>int(time.time())
 click('track:t2');click('close')
 print('Rescue, personal notes, thought exercise, breathing, favorites, seek/resume, downloads, demo entitlement passed',flush=True)
 click('tab:journey');shot('17-program');click('lesson:0');shot('18-lesson');click('practice:0')
 assert local()['started']['i']==0
 finish()
 # Only accelerate this QA context, never modify production records.
 p.evaluate("""()=>{let x=JSON.parse(localStorage.getItem('kh:guest'));x.started.at-=86400000;localStorage.setItem('kh:guest',JSON.stringify(x))}""")
 p.reload();p.wait_for_selector('.main')
 click('tab:diary');shot('19-empty');click('checkin')
 p.fill('#onset','20');p.fill('#wakes','1');p.fill('#awake','30')
 p.locator('input[name=q][value="4"]').check();p.locator('input[name=energy][value="3"]').check()
 if p.locator('#help').count():p.select_option('#help','1')
 shot('20-checkin')
 p.locator('form .primary').click()
 assert list(local()['logs'].values())[-1]['minutes']==450
 assert len(local()['nights'])==1
 click('days:30');shot('21-report')
 assert not p.locator('.summary').count()
 click('settings');shot('22-settings');click('offer');click('cancelPlan');click('confirm:cancelPlan')
 assert not local('kh:plus')
 print('Program, morning advancement, diary duration, report, cancellation passed',flush=True)
 click('tab:home')
 for i in [0,1,2,4,5,6,7]:
  click('pick:'+str(i));assert sel('start').count();click('close')
 click('routine');p.check('[data-done="0"]');shot('23-routine');click('close')
 wait('navigator.serviceWorker.controller!==null')
 offline(True)
 p.reload(wait_until='domcontentloaded')
 click('tab:listen');click('track:t0');click('playTrack:t0')
 wait("document.querySelector('#seek')?.valueAsNumber>.1")
 click('seek:15');wait("document.querySelector('#seek')?.valueAsNumber>14")
 finish()
 click('cat:bed');click('scene:2')
 wait("async()=>{let s=(await import('/audio.js')).state;return s&&Object.keys(s.lines).length===2&&Object.values(s.lines).every(l=>l.el.currentTime>.1)}")
 finish();offline(False)
 print('Offline navigation, playback, range requests, two-track playback passed',flush=True)
 for w in widths:
  p.set_viewport_size(dict(width=w,height=880))
  for page in ['home','journey','diary','listen']:
   click('tab:'+page);layout(page,w)
   if w in [320,768,1440] or page=='home':shot(str(w)+'-'+page)
  for page in ['settings','faves']:
   click(page);layout(page,w);click('close')
  click('tab:diary');click('checkin');layout('form',w);click('close')
  click('tab:home');click('rescue');layout('rescue',w);finish()
  if w==1440:
   shot('24-desktop')
   click('tab:listen');click('cat:story');shot('26-desktop-library')
   click('track:t0');click('playTrack:t0');shot('27-desktop-player');finish()
   click('tab:home')
 print('9 viewports passed',flush=True)
 p.set_viewport_size(dict(width=390,height=844))
 if not os.getenv('NO_ACCOUNT'):
  username='qa_'+secrets.token_hex(7);password=secrets.token_urlsafe(24)
  click('settings');click('account');click('joinMode')
  p.fill('#user',username);p.fill('#pass',password);p.check('#import');p.locator('form .primary').click()
  wait("localStorage.getItem('kh:account')==='true'")
  try:
   wait("!Object.keys(localStorage).some(k=>k.startsWith('kh:pending:'))")
   assert p.evaluate("async()=>{let r=await(await fetch('/api/me')).json();return !JSON.stringify(r.state).includes('ساختگی')&&r.state.nights.length===1}")
   assert p.context.request.get(URL+'/api/admin/list').status==403
   click('settings');click('account');click('logout');wait("!localStorage.getItem('kh:account')")
   click('settings');click('account');p.fill('#user',username);p.fill('#pass',password);p.locator('form .primary').click()
   wait("localStorage.getItem('kh:account')==='true'")
   click('settings');click('account');click('erase');p.fill('#confirmPass',password)
   with p.expect_navigation(wait_until='domcontentloaded'):
    click('confirm:erase')
   wait("!localStorage.getItem('kh:account')")
   assert p.context.request.get(URL+'/api/me').status==401
  finally:
   auth={'Origin':URL,'X-Khaaban':'1'}
   if p.context.request.post(URL+'/api/login',data=dict(name=username,password=password),headers=auth).status==200:
    p.context.request.post(URL+'/api/erase',data=dict(password=password),headers=auth)
  print('Registration, explicit import, journal exclusion, admin denial, logout, login, account deletion passed',flush=True)
 p.context.close()
 p=context()
 p.add_init_script("""if(!localStorage.getItem('khaab1'))localStorage.setItem('khaab1',JSON.stringify({note:'آزمون',fav:[0],mixes:[{name:'قدیمی',o:{0:50}}],r:{time:'22:30',items:[0]},done:{},logs:{'2025-11-02':{minutes:400,q:3}}}))""")
 goto()
 assert local()['fav']==['t0'] and local('kh:j:guest')[0]['body']=='آزمون' and local()['logs']['2025-11-02']['minutes']==400
 assert local()['mixes'][0]['levels']['old0']==50 and local('khaab1')['note']=='آزمون'
 p.context.close()
 p=context();goto('/admin.html');p.wait_for_selector('form#login')
 assert not p.locator('#editor').count()
 shot('25-admin-gate')
 assert not log,log
 print('Legacy migration, guest admin gate, console checks passed',flush=True)
 b.close()
