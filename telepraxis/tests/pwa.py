"""Install a real worker, limit retained URLs and recover a session after a network loss."""
import os
import sys
from playwright.sync_api import sync_playwright
from wait_state import wait_until

with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get('CHROME'),args=['--no-sandbox'])
    p=b.new_page(viewport=dict(width=390,height=844),reduced_motion='reduce')
    p.goto(sys.argv[1])
    wait_until(p,'revision>=0&&!busy')
    prior=p.evaluate("draftScope")
    assert prior
    assert p.evaluate("""async () => {
        await navigator.serviceWorker.register('/sw.js')
        await navigator.serviceWorker.ready
        const info=await (await fetch('/manifest.webmanifest')).json()
        return info.display==='standalone' && info.start_url==='/' &&
          (await Promise.all([192,512].map(async size=>{
            const img=new Image()
            img.src=info.icons.find(icon=>icon.sizes===size+'x'+size).src
            await img.decode()
            return img.naturalWidth===size&&img.naturalHeight===size
          }))).every(Boolean)
    }""")
    wait_until(p,'!!navigator.serviceWorker.controller')
    saved=p.evaluate("""async () => {
      for(const path of ['/revision.json','/?demo=P01','/icon.svg?private=1']) {
        await fetch(path).catch(()=>{})
      }
      const urls=[]
      for(const key of await caches.keys()) {
        for(const entry of await (await caches.open(key)).keys()) {
          const u=new URL(entry.url)
          urls.push(u.pathname+u.search)
        }
      }
      return urls
    }""")
    assert set(saved)=={'/','/index.html','/manifest.webmanifest','/icon.svg','/icon-192.png','/icon-512.png','/manrope.woff2'},saved
    p.context.set_offline(True)
    p.reload(wait_until='domcontentloaded')
    p.get_by_text('Verbindung unterbrochen',exact=True).first.wait_for(timeout=10000)
    assert p.locator('nav button').count()==0
    assert p.evaluate("""async () => {
      try { await fetch('/revision.json',{cache:'no-store'}); return false } catch {return true}
    }""")
    p.context.set_offline(False)
    with p.expect_navigation():
        p.get_by_text('Erneut öffnen',exact=True).first.click()
    wait_until(p,'revision>=0&&!busy')
    assert p.evaluate("draftScope")==prior
    b.close()
    print("Worker cache allowlist, app icons, offline shell and authenticated reconnection passed")
