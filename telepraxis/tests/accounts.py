import os,re,sys
from playwright.sync_api import sync_playwright
from wait_state import wait_until
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
 def open_account():
  p=b.new_page(reduced_motion='reduce')
  p.set_default_timeout(6500)
  p.goto(sys.argv[1])
  click(p,'Profil')
  return p
 def click(p,name):p.get_by_role('button',name=name,exact=True).click()
 def enter(p,name,secret):
  p.locator('#alias').fill(name);p.locator('#secret').fill(secret)
 def credentials(p):
  result=p.locator('#accountResult')
  result.filter(has_text='Ersatzcode').wait_for()
  return re.findall(r'(?:Kennung|Testpasswort|Ersatzcode) ([\w-]+)',result.inner_text())
 a=open_account()
 a.locator('[data-key=account] summary').click()
 click(a,'Code anfordern')
 a.locator('#code_account input').fill(a.locator('#code_account p').inner_text()[-6:])
 click(a,'Code prüfen');wait_until(a,'data.flow.account===2')
 click(a,'Testkonto verwalten');click(a,'Zugang erstellen');wait_until(a,'data.account?.status==="active"')
 name,password,code=credentials(a)
 assert a.evaluate('data.account.identifier')==name
 saved=a.evaluate('revision')
 a.reload()
 wait_until(a,'data.account?.status==="active"')
 assert a.evaluate('data.account.identifier')==name and a.evaluate('revision')==saved
 click(a,'Profil');click(a,'Testkonto verwalten')
 g=open_account()
 click(g,'Testkonto verwalten');g.locator('dialog summary').click()
 enter(g,name,'invalidpassword');click(g,'Anmelden')
 g.get_by_text('Zugangsdaten prüfen').wait_for()
 enter(g,name,code);click(g,'Passwort erneuern')
 alias,secret,recovery=credentials(g)
 assert alias==name and recovery!=code and secret!=password
 enter(g,name,secret)
 with g.expect_navigation(wait_until='domcontentloaded'):
  click(g,'Anmelden')
 wait_until(g,'!owner && revision>=0 && data.flow.account===2')
 assert g.locator('header select').count()==0
 assert g.evaluate('data.account.identifier')==name
 click(a,'Aktive Geräte')
 a.locator('dialog').get_by_role('button',name='Abmelden').click()
 g.get_by_text('Sitzung beendet').wait_for()
 print('Two contexts: negative login, recovery, scoped login and remote revocation passed')
