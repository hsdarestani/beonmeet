"""Public verification in fresh, synthetic browser contexts only."""
import os,sys
from playwright.sync_api import sync_playwright
url=sys.argv[1]
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
 for width in (390,768,1440):
  p=b.new_page(viewport=dict(width=width,height=920),reduced_motion='reduce')
  p.set_default_timeout(12000)
  errors=[]
  p.on('pageerror',lambda e: errors.append(str(e)))
  def click(name):
   p.get_by_role('button',name=name,exact=True).click()
  def check():
   assert not errors,errors
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
  p.goto(url+'/?presenter=1')
  click('Alle Funktionen')
  assert p.locator('.examples button').count()==69
  click('P26 Erstattung anfordern')
  click('Erstattung anfordern')
  click('Erstattung prüfen')
  click('Erstatten')
  p.get_by_text('Erstattet',exact=True).wait_for()
  check()
  click('Alle Funktionen')
  click('D14 Praxisübergabe')
  click('An MEDICAL OFFICE senden')
  p.get_by_text('Praxis bestätigt',exact=True).wait_for()
  check()
  click('Beenden')
  click('Termin buchen')
  p.locator('.decision').nth(2).locator('button').nth(1).click()
  click('Weiter')
  p.locator('.week button').nth(1).click()
  click('09:00');click('Weiter')
  p.check('#agree');click('Termin anfragen')
  p.get_by_text('Angefragt',exact=True).first.wait_for()
  check()
  print(width,'live directory, refund, handoff and patient booking passed')
  p.close()
