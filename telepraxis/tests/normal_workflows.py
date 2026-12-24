"""Normal-product acceptance: no scenario URL, fixture launcher or direct state mutation."""
import os,sys
from pathlib import Path
from playwright.sync_api import sync_playwright
import time

def wait_until(page, expression, timeout=10000):
 deadline=time.monotonic()+timeout/1000
 while time.monotonic()<deadline:
  if page.evaluate(expression):return
  page.wait_for_timeout(50)
 raise AssertionError("Timed out waiting for: "+expression)

# Each stage names the product section in which that actor performs it.
journeys={
 'coverage':[(0,'Profil'),(1,'Übersicht')],
 'family':[(0,'Profil'),(2,'Team')],
 'benefits':[(2,'Versicherungen'),(0,'Profil'),(2,'Versicherungen')],
 'consent':[(0,'Profil'),(2,'System'),(0,'Profil')],
 'pharmacy':[(0,'Start'),(1,'Übersicht'),(0,'Start')],
 'triageCase':[(0,'Start'),(1,'Übersicht')],
 'region':[(2,'Versicherungen'),(1,'Kalender'),(0,'Start')],
 'staffing':[(2,'Übersicht'),(1,'Kalender'),(2,'Übersicht')],
 'incidentCase':[(2,'Übersicht'),(2,'Übersicht'),(2,'Übersicht')],
 'practice':[(2,'Team'),(1,'Praxis'),(2,'Team')],
 'accessReview':[(1,'Praxis'),(2,'Team'),(2,'Team')],
 'connector':[(2,'System'),(2,'System'),(2,'System')],
 'clinicInvite':[(1,'Patienten'),(0,'Termine')],
 'medicine':[(0,'Termine'),(1,'Übersicht'),(0,'Termine')],
 'lab':[(1,'Patienten'),(0,'Termine'),(1,'Patienten'),(1,'Patienten')],
 'catalogue':[(2,'Team'),(1,'Praxis'),(2,'Team')],
}
def run(browser,width):
 p=browser.new_page(viewport={'width':width,'height':920},reduced_motion='reduce')
 errors=[]
 p.on('pageerror',lambda e: errors.append(str(e)))
 p.set_default_timeout(10000)
 p.goto(sys.argv[1])
 wait_until(p,'revision>=0&&!busy')
 def check():
  wait_until(p,'!busy')
  assert not errors,errors
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),p.locator('main').inner_text()[:100]
  assert not p.locator('.exampleBar').count()
  assert not p.get_by_role('button',name='Alle Funktionen',exact=True).count()
  assert not p.evaluate('!!exampleToken')
 def choose_role(actor):
  p.locator('header select').select_option(str(actor))
  wait_until(p,'!busy && role==='+str(actor))
 def navigate(section):
  target=p.locator('#nav .nav-item').get_by_text(section,exact=True)
  if not target.is_visible():
   p.locator('.nav-more').click()
  target.click();check()
 def click(text):
  loc=p.locator('main').get_by_text(text,exact=True)
  target=next((loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()),loc.first)
  target.click();check()
 def snap(name):
  if width in (390,768,1440):
   Path('screens').mkdir(exist_ok=True)
   p.screenshot(path=f'screens/{name}-{width}.png',full_page=True)
 for actor, name in enumerate(('Patient','Doctor','Administration')):
  choose_role(actor)
  assert p.locator('#nav .nav-list').first.locator('button').count()==4
  nav=p.locator('#nav').bounding_box()
  if width<768:assert nav['y']+nav['height']>=919 and nav['height']<110
  else:assert nav['x']==0 and nav['height']>=919
  for section in (('Start','Termine','Dokumente','Profil'),('Übersicht','Kalender','Patienten','Praxis'),('Übersicht','Team','Finanzen','System'))[actor]:
   navigate(section)
  navigate(('Start','Übersicht','Übersicht')[actor]);snap(name+'-normal')
 # Test all role transitions and persistent contextual case navigation independently of the inbox.
 for kind, stages in journeys.items():
  for idx,(actor,section) in enumerate(stages):
   choose_role(actor);navigate(section)
   button=p.locator('.context-workflows button[onclick^="openTask(\''+kind+'\'"]').first
   button.click();check()
   assert p.evaluate('page===22 && selectedKey=== '+repr(kind))
   if idx==0 and kind=='coverage':
    p.locator('.top-back').click();wait_until(p,'page===3')
    button.click();check()
   assert p.locator('main button.primary').count()==1
   snap('case-'+kind) if width==390 and idx==0 else None
   p.locator('main button.primary').click();check()
   wait_until(p,'entries().some(x=>x.kind==='+repr(kind)+' && x.steps.length==='+str(idx+1)+')')
   assert p.evaluate('page===22')
  assert p.evaluate('entries().some(x=>x.kind==='+repr(kind)+'&&x.closed&&!x.denied)'),kind
  print(width,'normal case',kind,'passed',flush=True)
 # Eligibility, document search, availability, service filter and page history survive ordinary navigation.
 choose_role(0);navigate('Start')
 p.get_by_label('Leistungen suchen').fill('Rezept')
 assert p.locator('.tile:visible').count()==1
 p.get_by_label('Leistungen suchen').fill('')
 click('Termin buchen');snap('intake')
 click('Weiter');snap('calendar')
 p.locator('.top-back').click();wait_until(p,'page===4')
 click('Weiter')
 p.get_by_text('09:00',exact=True).first.click();click('Weiter')
 assert p.locator('#next').is_disabled()
 p.check('#agree');snap('confirmation');click('Termin anfragen')
 check()
 choose_role(1);navigate('Übersicht');click('Prüfen');snap('appointment-review')
 click('Annehmen')
 choose_role(0);navigate('Termine');click('Wartezimmer');snap('waiting-room')
 choose_role(1);navigate('Übersicht');click('Behandlung starten');click('Bestätigen und starten')
 snap('consultation')
 p.locator('main input[type=checkbox]').first.check();click('Behandlung abschließen');snap('release')
 click('Signieren und freigeben');click('An MEDICAL OFFICE senden')
 choose_role(0);navigate('Dokumente');click('Öffnen');snap('document')
 assert p.evaluate('page===19')
 with p.expect_download() as downloaded:click('Herunterladen')
 assert 'UNGÜLTIG' in downloaded.value.path().read_text(encoding='utf-8')
 p.locator('.top-back').click();wait_until(p,'page===2');check()
 choose_role(2);navigate('System');p.locator('[data-key=portability] summary').click();click('FHIR prüfen')
 assert p.evaluate("data.jobs['3'].status==='success'")
 navigate('Finanzen');snap('finance')
 print(width,'ordinary booking, clinical release, handoff, download, adapter, history passed',flush=True)
 p.close()

with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
 for width in (390,768,1440):run(b,width)
 b.close()
