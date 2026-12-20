"""Khaaban. Same-origin API. State writes are opt-in and versioned."""
import collections, hashlib, json, os, re, secrets, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path
from flask import Flask, request, g, abort, jsonify, send_from_directory, make_response
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import HTTPException

ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get("KHAABAN_DATA",ROOT.parent/".local"))
DATA.mkdir(parents=True,exist_ok=True)
MEDIA=DATA/'uploads'
MEDIA.mkdir(exist_ok=True)
DB=DATA/'db.sqlite'
ORIGIN=os.environ.get('KHAABAN_ORIGIN','https://sleep.smarbiz.sbs')
SECURE=ORIGIN.startswith('https:')
COOKIE='__Host-khaaban' if SECURE else 'test-khaaban'
app=Flask(__name__,static_folder=None)
app.config['MAX_CONTENT_LENGTH']=68*1024*1024
def connect():
    db=sqlite3.connect(DB,timeout=8)
    db.row_factory=sqlite3.Row
    db.execute('pragma foreign_keys=on')
    return db
with connect() as db:
    db.executescript((ROOT/'schema.sql').read_text())
db.close()

def query(sql,*params):
    return g.db.execute(sql,params)
def one(sql,*params):
    return query(sql,*params).fetchone()
def now():
    return int(time.time())
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def require(cond,code=400):
    if not cond:abort(code)
def obj():
    v=request.get_json()
    require(isinstance(v,dict))
    return v
def string(v,limit=120):
    require(isinstance(v,str) and len(v)<=limit)
    return v.strip()

rates={}
mutex=threading.Lock()
def limit(ip,bucket,n):
    minute=now()//60
    with mutex:
        if len(rates)>3000:
            for k in list(rates):
                if k[0]!=minute:rates.pop(k)
        key=(minute,ip,bucket)
        rates[key]=rates.get(key,0)+1
        require(rates[key]<=n,429)
@app.before_request
def guard():
    if not request.path.startswith('/api/'):return
    ip=request.headers.get('X-Real-IP',request.remote_addr) if SECURE else request.remote_addr
    auth=request.path in ('/api/join','/api/login')
    limit(ip,'auth' if auth else 'all',12 if auth else 240)
    if request.method not in ('HEAD','GET'):
        require(request.headers.get('Origin')==ORIGIN and request.headers.get('X-Khaaban')=='1',403)
        if request.path!='/api/admin/upload':
            require(0<(request.content_length or 0)<=1024*1024,413)
            require(request.is_json,415)
    g.db=connect()
    g.token=digest(request.cookies.get(COOKIE,''))
    g.user=one('select users.* from users join sessions on users.id=sessions.owner where token=? and expires>?',g.token,now())
    if request.path.startswith('/api/admin/'):
        require(g.user and g.user['admin'],403)
@app.after_request
def finalize(resp):
    if not request.path.startswith('/api/'):return resp
    if g.get('db'):
        if resp.status_code<400:g.db.commit()
        else:g.db.rollback()
    resp.headers['Cache-Control']='no-store'
    resp.headers['X-Content-Type-Options']='nosniff'
    resp.headers['Content-Security-Policy']="default-src 'none'; frame-ancestors 'none'"
    return resp
@app.teardown_request
def close(_):
    if g.get('db'):g.db.close()
@app.errorhandler(HTTPException)
def error(e):return jsonify(error=e.code),e.code
@app.errorhandler(Exception)
def server_error(e):
    app.logger.error("Operation failed (%s)",type(e).__name__)
    return jsonify(error=500),500
def user():
    require(g.user,401)
    return g.user
def identity(r):
    scope=one('select scope from scopes where owner=?',r['id'])[0]
    return dict(scope=scope,name=r['name'],admin=bool(r['admin']),plus=r['plus'],version=r['updated'],state=json.loads(r['state']))
@app.get('/api/health')
def health():
    return jsonify(ok=one("select max(version) v from schema_versions")["v"]>=1)
@app.post('/api/join')
@app.post('/api/login')
def login():
    d=obj()
    name=string(d.get('name')).lower()
    pwd=d.get('password')
    require(re.fullmatch('[a-z0-9._-]{4,40}',name) and isinstance(pwd,str) and 12<=len(pwd)<=128)
    if request.path.endswith('/join'):
        try:
            query('insert into users(name,password) values (?,?)',name,generate_password_hash(pwd,method='scrypt:65536:8:2'))
            query('insert into scopes values (last_insert_rowid(),?)',secrets.token_hex(16))
        except sqlite3.IntegrityError:abort(409)
    row=one('select * from users where name=?',name)
    if not request.path.endswith('/join'):
        if not row:
            generate_password_hash(pwd,method='scrypt:65536:8:2')
            abort(401)
        require(check_password_hash(row['password'],pwd),401)
    key=secrets.token_urlsafe(36)
    age=30*86400
    query("delete from sessions where token=? or expires<=?",g.token,now())
    query("insert into sessions values(?,?,?)",digest(key),row['id'],now()+age)
    resp=make_response(jsonify(identity(row)))
    resp.set_cookie(COOKIE,key,secure=SECURE,httponly=True,samesite='Strict',max_age=age,path='/')
    return resp
@app.get('/api/me')
def me():return jsonify(identity(user()))
@app.post('/api/logout')
@app.post('/api/erase')
def logout():
    if request.path.endswith('/erase'):
        r=user()
        pwd=obj().get('password')
        require(isinstance(pwd,str) and 12<=len(pwd)<=128 and check_password_hash(r['password'],pwd),403)
        query('delete from users where id=?',r['id'])
    query('delete from sessions where token=?',g.token)
    res=make_response(jsonify(ok=True))
    res.delete_cookie(COOKIE,secure=SECURE,httponly=True,samesite='Strict',path='/')
    return res

# Allow structured sleep attributes only. Free text and journal keys are not accepted.
STATE_KEYS=set('profile logs sessions fav mixes routines done nights started onboarded dim resetAt volume chain'.split())
PRIVATE=re.compile('note|journal|task|worrytext|thought|secret|password|entry|memo|private|draft',re.I)
def validate(v,lev=0):
    require(lev<9)
    if type(v)==dict:
        for k,x in v.items():
            require(k not in ('__proto__','prototype','constructor'))
            require(re.fullmatch(r'[A-Za-z0-9_-]{1,60}',k) and not PRIVATE.search(k))
            validate(x,lev+1)
    elif type(v)==list:
        require(len(v)<=3000)
        for x in v:validate(x,lev+1)
    elif isinstance(v,str):string(v,100)
    elif type(v) in (float,int):require(abs(v)<1e16)
    else:require(v is None or type(v)==bool)
@app.post('/api/sync')
def sync():
    r=user()
    d=obj()
    require(d.get('name')==r['name'],409)
    state=d.get('state')
    require(type(state)==dict and not set(state)-STATE_KEYS)
    validate(state)
    require(type(d.get('version'))==int)
    c=query('update users set state=?, updated=updated+1 where id=? and updated=?',json.dumps(state,ensure_ascii=False,allow_nan=False),r['id'],d['version'])
    require(c.rowcount,409)
    return jsonify(version=d['version']+1)
@app.post('/api/demo')
def demo():
    r=user()
    d=obj()
    require(d.get('name')==r['name'] and type(d.get('activate'))==bool)
    plan=string(d.get('plan','base'),48)
    require(re.fullmatch('[a-zA-Z0-9_-]+',plan))
    item=one('select live from cms where key=? and live is not null','config' if plan=='base' else 'plan-'+plan)
    require(plan=='base' or item)
    v=json.loads(item[0]) if item else {}
    require(not v.get('disabled'))
    until=now()+min(v.get('days',30),3650)*86400 if d['activate'] else 0
    query('update users set plus=? where id=?',until,r['id'])
    return jsonify(plus=until)

@app.get('/api/catalog')
def catalog():
    return jsonify({r['key']:json.loads(r['live']) for r in query('select key,live from cms where live is not null')})
@app.get('/api/admin/list')
def admin_list():
    return jsonify({r['key']:dict(draft=json.loads(r['draft']),published=r['live']==r['draft'],updated=r['updated']) for r in query('select * from cms')})
@app.post('/api/admin/save')
def admin_save():
    d=obj()
    key=string(d.get('key'),48)
    require(re.fullmatch(r'config|(?:lesson|track|category|plan)-[A-Za-z0-9_-]{1,38}',key))
    v=d.get('value')
    require(type(v)==dict)
    clean={}
    for k in ['title','kind','action','category','text','voice','credit','label','art','audio','question','activity','features']:
        if k in v:clean[k]=string(v[k],45000 if k=='text' else 500)
    for k in ['price','days']:
        if k in v:
            require(type(v[k])==int and 0<v[k]<=100000000)
            clean[k]=v[k]
    if 'days' in clean:require(clean['days']<=3650)
    if key.startswith('lesson-'):require(clean.get('title') and clean.get('text') and clean.get('activity') and clean.get('question') and clean.get('action'))
    if key.startswith('plan-') or key=='config':require(clean.get('price'))
    for k in ['pro','hidden','disabled','program','downloads','analytics']:
        if k in v:clean[k]=v[k] is True
    if key.startswith('track-') and not clean.get('hidden'):
        require(clean.get('title') and clean.get('kind') in ['relax','night','mind','scan','breath','story','bed'])
        require(clean.get('audio') or clean.get('text'))
        if clean['kind']=='bed':require(clean.get('audio'))
    for field in ['audio','art']:
        path=clean.get(field)
        if not path:continue
        if path.startswith('/api/media/'):
            require(re.fullmatch('/api/media/[0-9a-f]{32}'+(r'\.mp3' if field=='audio' else r'\.webp'),path))
            f=MEDIA/Path(path).name
            require(f.exists() and clean.get('credit'))
            if field=='audio':
                clean.update(seconds=probe(f),bytes=f.stat().st_size)
        elif field=='art':require(re.fullmatch('[0-9]|1[0-2]',path))
        else:
            require(re.fullmatch(r'/sound/[a-z]+\d+\.mp3',path))
            orig=json.loads((ROOT.parent/'public/catalog.json').read_text())
            item=next((x for x in orig if x['audio']==path),None)
            require(item)
            clean.update(seconds=item['seconds'],bytes=item['bytes'])
    val=json.dumps(clean,ensure_ascii=False)
    require(d.get('mode') in ('publish','draft','unpublish'))
    query('begin immediate')
    prev=one('select * from cms where key=?',key)
    require(d.get('version',0)==(prev['updated'] if prev else 0),409)
    live=val if d['mode']=='publish' else prev['live'] if prev and d['mode']=='draft' else None
    query('insert or replace into cms values(?,?,?,?)',key,val,live,time.time_ns()//1000)
    return jsonify(ok=True)
@app.post('/api/admin/grant')
def grant():
    d=obj()
    days=d.get('days')
    require(type(days)==int and 0<=days<=3650)
    q=query('update users set plus=? where name=?',now()+days*86400 if days else 0,string(d.get('name')))
    require(q.rowcount,404)
    return jsonify(ok=True)
def probe(f):
    cmd=['ffprobe','-v','error','-protocol_whitelist','file','-f','mp3','-show_entries','format=duration','-of','csv=p=0',str(f)]
    return float(subprocess.check_output(cmd,stderr=subprocess.DEVNULL,timeout=20))
@app.post('/api/admin/upload')
def upload():
    require('file' in request.files)
    f=request.files['file']
    audio=f.filename.lower().endswith('.mp3')
    require(audio or f.filename.lower().endswith(('.png','.jpg','.jpeg','.webp')))
    name=secrets.token_hex(16)+('.mp3' if audio else '.webp')
    out=MEDIA/name
    with tempfile.TemporaryDirectory(dir=MEDIA) as tmp:
        path=Path(tmp)/'input'
        f.save(path)
        typ='mp3' if audio else 'image2pipe'
        flags=['-map','0:a:0','-vn','-c:a','libmp3lame','-b:a','112k'] if audio else ['-frames:v','1','-vf',r'scale=min(1440\,iw):-2','-c:v','libwebp']
        cmd=['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file','-f',typ,'-i',str(path),'-map_metadata','-1',*flags,str(Path(tmp)/name)]
        try:
            subprocess.run(cmd,check=True,timeout=100,stderr=subprocess.DEVNULL)
            fields={'seconds':probe(Path(tmp)/name)} if audio else {}
            (Path(tmp)/name).rename(out)
        except (ValueError,OSError,subprocess.SubprocessError):abort(422)
    return jsonify(path='/api/media/'+name,**fields)
@app.get('/api/media/<name>')
def media(name):
    require(re.fullmatch(r'[0-9a-f]{32}\.(webp|mp3)',name),404)
    if not (g.user and g.user['admin']):
        require(one('select 1 from cms where instr(live,?)>0',name),404)
    return send_from_directory(MEDIA,name,conditional=True)

EVENTS='visit onboard start finish helpful neutral unhelpful offer checkout demo'.split()
@app.post('/api/event')
def event():
    d=obj()
    v=string(d.get('visitor'))
    require(re.fullmatch('[0-9a-f]{32}',v))
    visitor=digest(v)
    if d.get('event')=='forget':
        query('delete from activity where visitor=?',visitor)
        return jsonify(ok=True)
    name=string(d.get('event'))
    tool=string(d.get('tool',''))
    require(name in EVENTS and tool in ['','bed','story','breath','scan','night','mind','relax','silent'])
    day=(now()+12600)//86400
    changed=query('insert or ignore into activity values(?,?,?,?)',visitor,day,name,tool).rowcount
    if changed or name not in ('visit','onboard'):
        query('insert into counters values(?,?,?,1) on conflict(day,event,tool) do update set n=n+1',day,name,tool)
    query('delete from activity where day<?',day-90)
    return jsonify(ok=True)
@app.get('/api/admin/metrics')
def metrics():
    day=(now()+12600)//86400
    results={r[0]:r[1] for r in query('select event,sum(n) from counters where day>=? group by event',day-29)}
    counts={r[0]:r[1] for r in query('select tool,sum(n) from counters where day>=? and event="start" group by tool',day-29)}
    rows=collections.defaultdict(set)
    for key,d in query("select visitor,day from activity where event='visit'"):
        rows[key].add(d)
    retention={}
    for n in (1,7,30):
        eligible=[dd for dd in rows.values() if day-60<=min(dd)<=day-n]
        retention[n]=[sum(min(dd)+n in dd for dd in eligible),len(eligible)]
    first={k:one("select count(*) from (select visitor from activity where event=? group by visitor having min(day)>=?)",k,day-29)[0] for k in ('start','finish')}
    return jsonify(events=results,tools=counts,retention=retention,first=first,returns=sum(len(dd)>1 and max(dd)>=day-29 for dd in rows.values()))

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='promote':
        # No preconfigured admin. Only an operator with shell access can grant this role.
        with connect() as db:
            row=db.execute('select id,password from users where name=?',(sys.argv[2],)).fetchone()
            import getpass
            if not row or not check_password_hash(row['password'],getpass.getpass('Account password: ')):sys.exit(1)
            db.execute('update users set admin=1 where id=?',(row['id'],))
            db.execute('delete from sessions where owner=?',(row['id'],))
    elif len(sys.argv)>1 and sys.argv[1]=='backup':
        import tarfile
        backups=DATA/'backups'
        backups.mkdir(mode=0o700,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=backups) as tmp:
            dst=Path(tmp)/'db.sqlite'
            with connect() as db,sqlite3.connect(dst) as target:
                db.backup(target)
                if target.execute('pragma integrity_check').fetchone()[0]!='ok':sys.exit(1)
            name=time.strftime('%Y%m%d-%H%M%S')+'.tar.gz'
            with tarfile.open(Path(tmp)/name,'w:gz') as tar:
                tar.add(dst,arcname='db.sqlite')
                for f in MEDIA.glob('*.*'):
                    if f.is_file():tar.add(f,arcname='uploads/'+f.name)
            (Path(tmp)/name).rename(backups/name)
        for f in sorted(backups.glob('*.tar.gz'))[:-14]:f.unlink()
    elif SECURE:
        from waitress import serve
        serve(app,unix_socket='/run/khaaban/api.sock',unix_socket_perms='660',threads=4,ident='Khaaban',max_request_body_size=71303168)
    else:
        @app.get('/')
        @app.get('/<path:file>')
        def static_test(file='index.html'):
            return send_from_directory(ROOT.parent/'public',file)
        app.run('127.0.0.1',int(ORIGIN.rsplit(':',1)[1]),threaded=True)

