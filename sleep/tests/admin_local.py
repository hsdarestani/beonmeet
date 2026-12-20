import os,sqlite3,secrets,tempfile,time,subprocess,tarfile,json
from pathlib import Path
from playwright.sync_api import sync_playwright
url=os.environ['KHAABAN_ORIGIN']
if url!='http://127.0.0.1:8085' or os.environ.get('KHAABAN_FIXTURE')!='1':raise RuntimeError('Run tests/local.sh using a fresh local database only')
base=Path(os.environ['KHAABAN_DATA'])
key='qa_'+secrets.token_hex(5)
pwd=secrets.token_urlsafe(24)
out=Path(os.environ['SHOTS'])/'admin-local'
out.mkdir(parents=True,exist_ok=True)
def expected(name):
 return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0','public/sound/'+name+'.mp3']))
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ["CHROME"],args=['--no-sandbox','--disable-gpu'])
 ctx=b.new_context(locale='fa-IR',timezone_id='Asia/Tehran',viewport={'width':1366,'height':940})
 p=ctx.new_page()
 p.set_default_timeout(8000)
 errors=[]
 p.on('pageerror',lambda e: errors.append(e.message))
 def take(name):
  p.evaluate("document.fonts.ready")
  if p.locator('#toast:visible').count():p.locator('#toast').wait_for(state='hidden')
  p.screenshot(path=str(out/(name+'.png')))
 def click(n):p.locator('[data-a="'+n+'"]').click()
 def get():return ctx.request.get(url+'/api/catalog').json()
 h={'Origin':url,'X-Khaaban':'1'}
 assert ctx.request.post(url+'/api/join',data=dict(name=key,password=pwd),headers=h).ok
 with sqlite3.connect(base/'db.sqlite') as db:db.execute('update users set admin=1 where name=?',(key,))
 p.goto(url+'/admin.html')
 p.locator('.stats').wait_for();take('01-dashboard')
 click('page:track');click('edit:new');p.fill('#id','sample');p.fill('#title','تمرین آزمایشی')
 p.fill('#credit','آزمون محلی بازنشر محتوای خوابان')
 p.select_option('#kind','night')
 def upload(k,path):
  p.locator('[data-upload='+k+']').set_input_files(path)
  p.wait_for_function("args=>document.querySelector('#'+args[0]).value.startsWith('/api/media/')&&document.querySelector('#'+args[0]).value!==args[1]",arg=[k,old.get(k,'')])
  old[k]=p.input_value('#'+k)
 old={}
 upload('audio','public/sound/n0.mp3');upload('art','public/art/2.webp')
 take('02-editor')
 p.click('button[value=draft]');p.locator('[data-a="edit:track-sample"]').wait_for()
 assert 'track-sample' not in get()
 click('edit:track-sample');p.click('button[value=publish]');p.locator('[data-a="edit:track-sample"]').wait_for()
 first=get()['track-sample']
 assert abs(first['seconds']-expected('n0'))<0.15 and first['art'].endswith('.webp')
 click('edit:track-sample');upload('audio','public/sound/n1.mp3');p.click('button[value=publish]');p.locator('[data-a="edit:track-sample"]').wait_for()
 second=get()['track-sample']
 assert abs(second['seconds']-expected('n1'))<0.15 and first['audio']!=second['audio']
 click('edit:track-sample');p.click('button[value=unpublish]');p.locator('[data-a="edit:track-sample"]').wait_for()
 assert 'track-sample' not in get()
 click('page:lesson');click('edit:lesson-0');take('03-lesson')
 click('page:config');take('04-config')
 p.fill('#price','89000');p.click('button[value=publish]')
 p.wait_for_timeout(500);assert get()['config']['price']==89000
 assert not errors,errors
 print('CMS local authenticated UI, draft, publish, replace, unpublish, art, config passed',first['seconds'],second['seconds'])
 b.close()
subprocess.run(['python3','api/server.py','backup'],check=True)
f=next((base/'backups').glob('*.tar.gz'))
with tempfile.TemporaryDirectory() as temp:
 with tarfile.open(f) as t:t.extractall(temp,filter='data')
 with sqlite3.connect(Path(temp)/'db.sqlite') as r:
  assert r.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  assert json.loads(r.execute("select live from cms where key='config'").fetchone()[0])['price']==89000
 for k in ['art','audio']:
  assert (Path(temp)/'uploads'/Path(second[k]).name).read_bytes()==(base/'uploads'/Path(second[k]).name).read_bytes()
print('SQLite archive including media restored in isolation')
