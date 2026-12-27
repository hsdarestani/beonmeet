"""Normal product checks for documents, multiple payer routes, pharmacy, profile and administration."""
import os,sys,json
from pathlib import Path
from playwright.sync_api import sync_playwright
from wait_state import wait_until

with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
 p=b.new_page(viewport={'width':390,'height':920},reduced_motion='reduce')
 errors=[]
 p.on('pageerror',lambda e:errors.append(str(e)))
 p.set_default_timeout(10000);p.goto(sys.argv[1])
 wait_until(p,'revision>=0&&!busy')
 def check():
  wait_until(p,'!busy')
  assert not errors,errors
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
  assert not p.locator('.exampleBar').count()
  assert not p.evaluate('!!exampleToken')
 def role(r):
  p.locator('header select').select_option(str(r));wait_until(p,'!busy&&role==='+str(r));check()
 def nav(name):
  p.locator('#nav .nav-item').get_by_text(name,exact=True).click();check()
 def click(t):
  loc=p.locator('main').get_by_text(t,exact=True)
  next((loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()),loc.first).click();check()
 def section(key):
  el=p.locator('details[data-key="'+key+'"]')
  if not el.evaluate('e=>e.open'):el.locator('summary').click()
  check()
  return el
 def label(name,value):
  p.get_by_label(name,exact=True).select_option(str(value));check()
 def snap(name):
  Path('screens').mkdir(exist_ok=True)
  p.screenshot(path='screens/'+name+'-390.png',full_page=True)

 nav('Profil');label('Wohnort',1);section('contactSettings');label('Kontaktadresse',1);label('Versichertenkennung',1)
 assert p.evaluate('data.flow.city===1&&data.contact===1&&data.identifier===1')
 click('Größere Schrift');assert p.evaluate('data.large');click('Normale Schrift')
 with p.expect_download() as save:click('Datenauskunft')
 assert 'visits' in json.loads(save.value.path().read_text())
 role(1);nav('Praxis');section('mfa');click('Code anfordern')
 p.locator('#code_mfa input').fill(p.locator('#code_mfa p').inner_text()[-6:]);click('Code prüfen')
 wait_until(p,'data.flow.mfa===2')
 check()

 def consultation(private,slot):
  role(0);nav('Start');click('Rezept')
  p.locator('.decision').nth(1).locator('button').nth(1).click()
  p.locator('.decision').nth(4).locator('button').nth(private).click()
  if not private:
   section('sampleFile')
   file=p.locator('input[type=file]')
   file.set_input_files(dict(name='unbekannt.pdf',mimeType='application/pdf',buffer=b'invalid'))
   p.get_by_text('Nur der unveränderte Musterbefund ist zulässig').wait_for()
   with p.expect_download() as report:click('PDF speichern')
   payload=report.value.path().read_bytes()
   file.set_input_files(dict(name='Musterbefund.pdf',mimeType='application/pdf',buffer=payload))
   p.get_by_text('Musterbefund geprüft').wait_for()
   snap('attachment')
  click('Weiter');click(slot);click('Weiter')
  assert not p.locator('#next').is_enabled()
  p.check('#agree');click('Termin anfragen')
  assert p.evaluate('data.visits[0].spec===1 && data.visits[0].ins==='+str(private))
  role(1);nav('Übersicht');click('Prüfen')
  if not private:
   with p.expect_download() as original:click('Original speichern')
   assert original.value.path().read_bytes()==payload
  click('Annehmen');role(0);nav('Termine')
  # The newest request may be after the pre-existing appointment; target the actual booking.
  card=p.locator('main .box').filter(has_text=slot).filter(has_text='Rezept').first
  card.get_by_role('button',name='Wartezimmer',exact=True).click();check()
  role(1);nav('Übersicht');click('Behandlung starten');click('Bestätigen und starten')
  label('Dokumentation',1);label('Befund',1);label('Abrechnung',1)
  p.locator('#plan').select_option('1')
  for i in range(3):p.locator('main input[type=checkbox]').nth(i).check()
  label('Präparat',1);label('Zeitraum',1);label('Ziel der Überweisung',1)
  click('Behandlung abschließen');snap('all-documents-release')
  click('Signieren und freigeben');click('An MEDICAL OFFICE senden')
  assert p.evaluate('data.visits[0].signed&&data.visits[0].sent&&data.visits[0].docs.length===4')
  role(0);nav('Dokumente')
  for document in ('Rezept','AU','Überweisung','Arztbrief'):
   p.locator('#record-list .box').filter(has=p.get_by_role('heading',name=document,exact=True)).first.get_by_role('button',name='Öffnen',exact=True).click();check()
   assert p.get_by_text('Medizinisch ungültig',exact=True).count()
   if document=='Rezept':assert ('Privatrezept' if private else 'Kassenrezept') in p.locator('main').inner_text()
   with p.expect_download() as download:click('Herunterladen')
   assert 'UNGÜLTIG' in download.value.path().read_text(encoding='utf-8')
   p.locator('.top-back').click();wait_until(p,'page===2');check()
  el=section('rx0');el.get_by_label('Apotheke').select_option(str(private))
  el.get_by_role('button',name='Übermittlung erlauben',exact=True).click();check()
  assert p.evaluate('data.visits[0].redeemed&&data.visits[0].route==='+str(private)+'&&data.visits[0].fulfillment.version===data.visits[0].version')
  snap('pharmacy-'+str(private))
  if private:
   el=section('bill0');el.get_by_role('button',name='Mit Karte bezahlen',exact=True).click();check()
   assert p.evaluate('data.visits[0].pay===1')
   section('bill0')
   click('Rechnung prüfen lassen')
   assert p.evaluate("data.finance.disputes[0].status==='open'")

 consultation(0,'09:00');consultation(1,'11:30')
 role(2);nav('Finanzen')
 click('Rechnung ansehen')
 click('Rechnung bestätigen')
 assert p.evaluate("data.finance.disputes[0].status==='confirmed'")
 click('Einreichen');click('Ablehnen');click('Einreichen');click('Anerkennen');click('Ausgleichen')
 assert p.evaluate('data.visits[0].claim===4')
 click('Abrechnung abgleichen');assert p.evaluate("data.finance.settlements.at(-1).status==='reconciled'")
 snap('reconciliation')
 role(1);nav('Praxis')
 with p.expect_download() as csv:click('CSV herunterladen')
 assert 'Abrechnung' in csv.value.path().read_text(encoding='utf-8-sig')
 click('Pausieren');assert not p.evaluate('data.open')
 click('Freigeben');assert p.evaluate('data.open')
 role(2);nav('Team');section('staff');click('Einladen');click('Termine freigeben');click('Zugang entziehen')
 assert p.evaluate('data.flow.staff===3')
 section('editor');label('Angebot',1);assert p.evaluate('data.flow.catalog===1')
 nav('System')
 with p.expect_download() as logs:click('Aktivitäten exportieren')
 assert len(json.loads(logs.value.path().read_text()))>0
 role(0);nav('Start');assert p.locator('.tile:visible').count()==1
 click('Sofortsprechstunde');click('Warteliste prüfen');click('Angaben bestätigen und einreihen')
 role(2);nav('Übersicht')
 assert 'Warteliste · 1' in p.locator('main').inner_text()
 click('Angefragt')
 assert p.locator('#queue .queueRow').count()==1
 section('org');click('Inhalte veröffentlichen')
 assert p.evaluate('data.org.content.published')
 role(0)
 assert p.get_by_text('Testregion · Berlin und Brandenburg',exact=True).is_visible()
 assert not p.evaluate('!!data.org')
 p.reload()
 wait_until(p,'revision>=0&&!busy')
 assert p.evaluate("data.finance.disputes[0].status==='confirmed' && data.notice.version===1")
 print('Published regional notice and role-scoped invoice review persisted through reload')
 print('Normal product: profile, accessibility, MFA, PDF upload validation, two payer routes, four document types, pharmacy local/mail, payment, claim retry/reconciliation, CSV, staff, catalogue and audit passed')
 b.close()
