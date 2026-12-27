"""Browser acceptance for the maturity surface and responsive shell."""
import os,sys
from playwright.sync_api import sync_playwright
from wait_state import wait_until

def run(url):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
        for width in (320,390,768,1280):
            page=browser.new_page(viewport={'width':width,'height':900},reduced_motion='reduce')
            page.goto(url);page.locator('nav').wait_for();wait_until(page,'!busy')
            page.evaluate("document.fonts.ready")
            assert page.evaluate("Array.from(document.fonts).some(f=>f.family.includes('Manrope')&&f.status==='loaded')")
            assert page.locator('.integration-card').count()==0
            page.locator('header select').select_option('2')
            wait_until(page,'!busy && role===2')
            page.get_by_text('System',exact=True).click();wait_until(page,'!busy')
            page.locator('.integration-grid').wait_for()
            assert page.locator('.integration-card').count()==18
            assert page.get_by_text('Keine Live-Verbindung aktiviert',exact=True).count()==1
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.get_by_role('button',name='Simulator prüfen').first.click();wait_until(page,'!busy')
            assert page.get_by_text('Simulator geprüft',exact=True).count()>=1
            assert page.locator('.integration-status.is-healthy').count()>=1
            page.locator('select[aria-label="Nach Kategorie"]').select_option('Video')
            assert page.locator('.integration-card:not([hidden])').count()==1
            page.close()
        browser.close()
    print('Integration Center role isolation, 18-card registry, health action and responsive overflow checks passed')

if __name__=='__main__':run(sys.argv[1])
