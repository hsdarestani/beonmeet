import io,os,tempfile,unittest,subprocess
from pathlib import Path
tmp=tempfile.TemporaryDirectory()
os.environ.update(KHAABAN_DATA=tmp.name,KHAABAN_ORIGIN='https://sleep.smarbiz.sbs')
from server import app,connect,ORIGIN,DB
class Api(unittest.TestCase):
 def setUp(self):
    self.c=app.test_client()
    self.h={'Origin':ORIGIN,'X-Khaaban':'1'}
    self.a={'name':'test_'+self._testMethodName,'password':os.urandom(18).hex()}
 def post(self,path,data,c=None):
    return (c or self.c).post('/api/'+path,json=data,headers=self.h,base_url=ORIGIN)
 def get(self,path,c=None):
    return (c or self.c).get('/api/'+path,base_url=ORIGIN)
 def test_accounts(self):
    a=self.a
    self.assertEqual(self.c.post('/api/join',json=a).status_code,403)
    r=self.post('join',a)
    self.assertEqual(r.status_code,200)
    for k in ['HttpOnly','Secure','SameSite=Strict']:self.assertIn(k,r.headers['Set-Cookie'])
    self.assertEqual(self.get('admin/list').status_code,403)
    self.assertEqual(self.post('sync',dict(name=a['name'],state={'logs':{'note':'x'}},version=0)).status_code,400)
    save=dict(name=a['name'],state={'logs':{'2026-03-01':{'q':4}}},version=0)
    self.assertEqual(self.post('sync',save).status_code,200)
    self.assertEqual(self.post('sync',save).status_code,409)
    b=app.test_client()
    self.assertEqual(self.get('me',b).status_code,401)
    self.assertEqual(self.post('join',{**a,'name':'different'},b).status_code,200)
    self.assertEqual(self.get('me',b).json['state'],{})
    self.assertEqual(self.post('sync',save,b).status_code,409)
    self.assertGreater(self.post('demo',dict(name=a['name'],activate=True)).json['plus'],0)
    self.assertEqual(self.post('demo',dict(name=a['name'],activate=False)).json['plus'],0)
    self.post('logout',{})
    self.assertEqual(self.post('login',a).json['state'],save['state'])
    self.assertEqual(self.post('erase',a).status_code,200)
    self.assertEqual(self.get('me').status_code,401)
    self.assertEqual(self.post('login',a).status_code,401)
 def test_cms(self):
    a=self.a
    self.post('join',a)
    with connect() as db:db.execute('update users set admin=1 where name=?',(a['name'],))
    self.assertEqual(self.get('admin/list').status_code,200)
    self.assertEqual(self.post('admin/grant',{'name':a['name'],'days':14}).status_code,200)
    data={'key':'config','value':{'price':99000},'mode':'draft'}
    self.assertEqual(self.post('admin/save',data).status_code,200)
    self.assertNotIn('config',self.get('catalog').json)
    v=self.get('admin/list').json['config']['updated']
    self.assertEqual(self.post('admin/save',dict(data,mode='publish',version=v)).status_code,200)
    self.assertEqual(self.get('catalog').json['config']['price'],99000)
    f=subprocess.check_output(['ffmpeg','-loglevel','error','-f','lavfi','-i','anullsrc','-t','2','-f','mp3','-'])
    r=self.c.post('/api/admin/upload',data={'file':(io.BytesIO(f),'test.mp3')},headers=self.h,base_url=ORIGIN)
    self.assertAlmostEqual(r.json['seconds'],2,delta=.2)
    self.assertEqual(app.test_client().get(r.json['path']).status_code,404)
    item={'key':'track-test','value':{'title':'آزمون','audio':r.json['path'],'kind':'story','credit':'test'},'mode':'publish'}
    self.assertEqual(self.post('admin/save',item).status_code,200)
    with app.test_client().get(r.json['path']) as live:self.assertEqual(live.status_code,200)
    self.assertEqual(self.post('event',dict(visitor='1'*32,event='visit')).status_code,200)
    self.assertGreaterEqual(self.get('admin/metrics').json['events']['visit'],1)
if __name__=='__main__':unittest.main()
