"""Public release evidence from fresh synthetic practices and ordinary navigation."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from wait_state import wait_until

out = Path("screens")
sections = out / "sections"
sections.mkdir(parents=True, exist_ok=True)
roles = ("Patient", "Doctor", "Administration")
expected = json.loads((Path(__file__).parents[1] / "revision.json").read_text())["source_revision"]

def review(browser, width, height):
    p = browser.new_page(viewport=dict(width=width, height=height), reduced_motion="reduce")
    p.set_default_timeout(15000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.goto(sys.argv[1])
    wait_until(p, "revision>=0&&!busy", 15000)
    assert p.evaluate("async () => (await (await fetch('/revision.json', {cache:'no-store'})).json()).source_revision") == expected
    assert p.evaluate("owner && revision===0 && !data.account && !presenter && !exampleToken")
    results = []
    for role, name in enumerate(roles):
        p.locator("header select").select_option(str(role))
        wait_until(p, f"!busy && role==={role} && page===0", 15000)
        items = p.locator("#nav .nav-item")
        assert items.count() == (7, 5, 7)[role]
        for n in range(items.count()):
            item = items.nth(n)
            label = item.get_attribute("title")
            if not item.is_visible():
                p.locator(".nav-more").click()
            item.click()
            wait_until(p, "!busy")
            p.evaluate("document.fonts.ready")
            assert p.evaluate("Array.from(document.fonts).some(f => f.family.includes('Manrope') && f.status==='loaded')")
            assert p.locator("main").inner_text().strip() and not p.locator(".exampleBar").count()
            assert not p.get_by_role("button", name="Alle Funktionen", exact=True).count()
            metrics = p.evaluate("""() => ({
              width:document.documentElement.scrollWidth,
              height:document.documentElement.scrollHeight,
              overflow:[...document.querySelectorAll('main *')].filter(el=>el.clientWidth>0 &&
                el.scrollWidth>el.clientWidth+3 && getComputedStyle(el).overflowX==='visible').length,
              panels:[...document.querySelectorAll('main details[data-key]')].map(e=>e.dataset.key),
              actions:[...document.querySelectorAll('.context-workflows button')].map(e=>e.innerText.trim())
            })""")
            assert metrics["width"] <= width and not metrics["overflow"] and not errors, (width,name,label,metrics,errors)
            results.append(dict(role=name, section=label, **metrics))
            if n == 0:
                # The public workflow's previews contain the untouched synthetic home views only.
                assert p.evaluate("owner && revision===0 && !data.account && !location.search && !location.hash")
                stem = f"{name}-{width}"
                image = p.screenshot(path=str(out / (stem + ".jpg")), type="jpeg", quality=91, animations="disabled")
                data = base64.b64encode(image).decode()
                print("VIEW", stem, hashlib.sha256(image).hexdigest(), len(data))
                for offset in range(0, len(data), 4000):
                    print("PREVIEW", stem, offset, data[offset:offset+4000])
                path = out / (stem + ".png")
            else:
                path = sections / f"{name}-{width}-{n}.png"
            p.screenshot(path=str(path), full_page=True, animations="disabled")
            if label == "Profil":
                install = p.locator('button[onclick="installApp()"]')
                assert install.is_visible() and install.is_enabled()
                print(width, "PWA control:", install.inner_text())
            if label == "System":
                assert p.locator(".integration-card").count() == 18
                assert p.get_by_text("Keine Live-Verbindung aktiviert", exact=True).is_visible()
            if width == 1440:
                print("NAV", json.dumps(results[-1], ensure_ascii=False))
    assert len(results) == 19 and not errors
    (sections / f"report-{width}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(width, "all 19 normal sections, Manrope, role homes and overflow passed at", expected, flush=True)
    p.close()

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME"), args=["--no-sandbox"])
    for size in ((390,844), (768,1024), (1440,960)):
        review(browser, *size)
    browser.close()
