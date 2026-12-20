"""Accelerate 30 check-ins only in an empty local guest browser."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright
url=os.environ['KHAABAN_ORIGIN']
if url!='http://127.0.0.1:8085' or os.environ.get('KHAABAN_FIXTURE')!='1':raise RuntimeError('Run tests/local.sh in isolation')
out=Path(os.environ['SHOTS'])/'journey-local'
out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ["CHROME"],args=['--no-sandbox','--disable-gpu'])
 c=b.new_context(locale='fa-IR',timezone_id='Asia/Tehran',viewport={'width':390,'height':844},has_touch=True,is_mobile=True,reduced_motion='reduce')
 p=c.new_page()
 p.set_default_timeout(6000)
 errors=[]
 p.on('pageerror',lambda e: errors.append(e.message))
 def btn(a):
  prefix='dialog ' if p.locator('dialog').count() else ''
  return p.locator(prefix+'[data-a="'+a+'"]:visible').first
 def click(a):btn(a).click()
 def visit(tab='journey'):
  p.goto(url+'/#'+tab,wait_until='domcontentloaded')
  p.reload(wait_until='domcontentloaded')
  p.wait_for_selector('.main')
 p.goto(url)
 click('skip')
 click('settings');click('offer');click('checkout:0');click('activate')
 for i in range(30):
  visit()
  click('lesson:'+str(i))
  assert btn('practice:'+str(i)).count()
  click('practice:'+str(i))
  p.wait_for_selector('.player')
  click('finish')
  if btn('rate:1').count():click('rate:1')
  # Move just this exercise to the preceding night, and record a distinct wake date.
  date=p.evaluate("""async n=>{
   const {day}=await import('/core.js'),state=JSON.parse(localStorage['kh:guest'])
   if(state.started.i!==n)throw Error('wrong night')
   const night=new Date();night.setDate(night.getDate()-(30-n))
   state.started.at=night.valueOf()
   localStorage['kh:guest']=JSON.stringify(state)
   return day(29-n)
  }""",i)
  visit('diary');click('checkin')
  if i!=29:p.locator('form details summary').click();p.fill('#date',date)
  p.fill('#onset',str(10+i%6));p.fill('#wakes',str(i%3))
  p.locator('input[name=q][value="'+str(3+i%3)+'"]').check()
  p.locator('input[name=energy][value="'+str(2+i%4)+'"]').check()
  p.locator('form .primary').click()
  assert p.evaluate("JSON.parse(localStorage['kh:guest']).nights.length")==i+1
 visit('diary');click('days:30')
 assert p.locator('.summary .head').count()==3
 assert p.locator('.report .bar i').count()==60
 p.screenshot(path=str(out/'estimated-month-fixture.png'),full_page=True)
 visit()
 assert p.locator('progress').get_attribute('value')=='30'
 assert 'راه خودت را پیدا کردی' in p.locator('body').inner_text()
 p.screenshot(path=str(out/'complete-fixture.png'))
 assert not errors,errors
 print('All 30 lessons, distinct morning records, report sample thresholds and completion passed')
 b.close()
