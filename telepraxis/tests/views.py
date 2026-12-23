import os,sys,base64
from playwright.sync_api import sync_playwright
os.makedirs('screens',exist_ok=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
 for width in (390,768,1440):
  p=b.new_page(viewport=dict(width=width,height=950),reduced_motion='reduce')
  p.goto(sys.argv[1]);p.wait_for_selector('nav')
  for i,name in enumerate(['Patient','Doctor','Administration']):
   p.locator('header select').select_option(str(i));p.locator('header:not([inert]) nav').get_by_text(['Termine','Kalender','Finanzen'][i],exact=True).wait_for()
   p.screenshot(path=f'screens/{name}-{width}.png',full_page=True)
   if width==(390 if i==0 else 1440):
    data=base64.b64encode(p.screenshot(type='jpeg',quality=72)).decode()
    for j in range(0,len(data),5000):print('PREVIEW'+name+' '+data[j:j+5000])
  p.close()
