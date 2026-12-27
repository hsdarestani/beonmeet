"""Use ordinary product controls. Prove draft restoration across full reloads."""
import os,sys
from playwright.sync_api import sync_playwright
from wait_state import wait_until
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
    p=browser.new_page(viewport=dict(width=390,height=844),reduced_motion='reduce')
    p.set_default_timeout(10000)
    errors=[]
    p.on('pageerror',lambda e: errors.append(str(e)))
    def ready():
        wait_until(p,'revision>=0&&!busy')
        assert not errors,errors
    def click(text):
        p.get_by_role('button',name=text,exact=True).first.click()
        ready()
    def role(n):
        p.locator('header select').select_option(str(n))
        wait_until(p,f'role==={n}&&!busy')
    p.goto(sys.argv[1])
    ready()
    click('Termin buchen')
    click('Kopfschmerzen')
    click('Entwurf speichern')
    p.reload()
    ready()
    click('Anfrage fortsetzen')
    assert p.get_by_role('button',name='Kopfschmerzen').get_attribute('aria-pressed')=='true'
    click('Weiter')
    click('09:00')
    click('Weiter')
    p.check('#agree')
    click('Termin anfragen')
    assert p.evaluate('!data.intakeDraft')
    role(1)
    click('Annehmen')
    role(0)
    click('Termine')
    click('Wartezimmer')
    role(1)
    click('Behandlung starten')
    click('Bestätigen und starten')
    p.get_by_label('Dokumentation',exact=True).select_option('2')
    p.locator('main input[type=checkbox]').first.check()
    click('Entwurf speichern')
    wait_until(p,'data.visits[0].draftVersion===1')
    p.reload()
    ready()
    assert p.evaluate('!data.visits[0].draftAt && !data.visits[0].note')
    role(1)
    click('Raum öffnen')
    assert p.get_by_label('Dokumentation',exact=True).input_value()=='2'
    assert p.locator('main input[type=checkbox]').first.is_checked()
    click('Behandlung abschließen')
    click('Signieren und freigeben')
    role(0)
    assert p.evaluate('data.visits[0].signed&&data.visits[0].note===2')
    assert not errors,errors
    print('Browser restored intake and clinician drafts after reload and released only the confirmed version')
    browser.close()
