"""Isolated synthetic practice sessions. Never accept real healthcare records."""
import os, json, sqlite3, secrets, hashlib, time, datetime as dt
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from zoneinfo import ZoneInfo
from contextlib import closing

DB=os.getenv('TP_DB','practice.db')
zone=ZoneInfo('Europe/Berlin')
slots=['09:00','10:15','11:30','13:00','14:30','16:00']
def day(n=0):
    return str(dt.datetime.now(zone).date()+dt.timedelta(days=n))
def init():
    with closing(sqlite3.connect(DB)) as c:
        c.executescript("""
        pragma journal_mode=WAL;
        create table if not exists practices(id text primary key,revision integer,body text,expires integer);
        create table if not exists sessions(token text primary key,practice text,role integer,expires integer);
        create table if not exists invites(token text primary key,practice text,role integer,expires integer);
        create table if not exists events(practice text,revision integer,stamp integer,role integer,op text,visit text,primary key(practice,revision));
        create table if not exists receipts(practice text,rid text,primary key(practice,rid));
        """)
class Reject(Exception):pass
def require(cond,code=422):
    if not cond: raise Reject(code)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def uid():return secrets.token_hex(12)
def fresh():
    v=dict(type=0,ins=0,sym=0,dur=0,spec=0,time='10:15',plan=0)
    return dict(visits=[dict(v,uid=uid(),day=day(1),state=1,docs=[]),dict(v,uid=uid(),day=day(-8),state=4,docs=[3],version=1)],open=True,off=[],flow={},ins=0,events=[])
def number(x,limit):
    require(type(x) is int and 0<=x<=limit)
    return x
def permit(role,*allowed):require(role in allowed,403)
def apply(d,r,m):
    op=m['op']; f=d['flow']; visits=d['visits']
    v=next((x for x in visits if x['uid']==m.get('uid')),None)
    if op=='book':
        permit(r,0)
        require(d['open'] and len(visits)<80,409)
        b=m['booking']
        a={k:number(b.get(k,0),n) for k,n in dict(type=3,ins=2,sym=3,dur=2,spec=2,question=2,answer=2,file=2).items()}
        require(not f.get('catalog') or not a['type'])
        require(b.get('consent') is True)
        require(a['question']==f.get('question',0) and (not a['question'] or a['answer']),409)
        require(not b.get('child') or f.get('guardian')==2)
        a.update(child=bool(b.get('child')),instant=bool(b.get('instant')),state=0,docs=[],plan=0,consent=True,created=int(time.time()),qversion=f.get('qversion',1))
        a['async']=bool(b.get('async'))
        if a['instant']:
            require(not a['async'] or a['type']==1)
            require(sum(1 for x in visits if x.get('instant') and x['state']<4)<8,409)
            a.update(day=day(),time='Schriftlich' if a['async'] else 'Sofort')
        else:
            require(b['day'] in [day(n) for n in range(1,8)] and b['time'] in slots and b['time'] not in d['off'])
            require(not any(x!=v and x['state']<4 and x['day']==b['day'] and x['time']==b['time'] for x in visits),409)
            a.update(day=b['day'],time=b['time'])
        if m.get('uid'):
            require(v and v['state'] in (0,1) and v['ins']==a['ins'] and bool(v.get('child'))==a['child'],409)
            v.update(a)
        else:
            v=dict(a,uid=uid());visits.insert(0,v)
    elif op=='availability':
        permit(r,1,2)
        require(type(m['open']) is bool and type(m['off']) is list and all(t in slots for t in m['off']))
        d.update(open=m['open'],off=sorted(set(m['off'])))
    elif op=='profile':
        permit(r,0);d['ins']=number(m['ins'],2)
    elif op=='setting':
        k=m['key']; p=number(m['value'],10)
        allow=['account access proof guardian benefit reminder assist triage asyncRx privacy city topic','credentials mfa invite lab','group staff policy kv incident rota adapter retry question catalog connection0 connection1 connection2 connection3']
        if k=='ticket':
            require((r,f.get(k,0),p) in [(0,0,1),(2,1,2),(2,2,3),(0,3,0)],403)
        else:
            require(k in allow[r].split(),403)
            if k in ['question','catalog','city','topic']:number(p,1 if k in ['catalog','city'] else 2)
            else:require(p==f.get(k,0)+1,409)
        if k=='question':f['qversion']=f.get('qversion',1)+1
        f[k]=p
    else:
        require(v,404);s=v['state']
        if op=='transition':
            t=number(m['target'],5)
            allowed=[{(0,5),(1,5),(1,2),(2,1)},{(0,1),(0,5),(2,3)},set()][r]
            if v.get('async') and r==1:allowed.add((1,3))
            require((s,t) in allowed,403)
            if t==3:
                require(v.get('checked') or m.get('verified') is True)
                v.update(checked=True,proof=number(m.get('proof',0),2))
            if t==1 and s==0 and v.get('instant'):
                require(not any(x.get('instant') and x['state']==0 and x['spec']==v['spec'] and x['created']<v['created'] for x in visits),409)
            v['state']=t
        elif op=='verify':
            permit(r,1);require(s in [0,1,2]);v['checked']=True
        elif op=='requeue':
            permit(r,1);require(s==0);v.update(alt=not v.get('alt'),reason=number(m.get('reason',0),1))
        elif op=='message':
            permit(r,0,1);require(s in (2,3))
            chat=v.setdefault('chat',[]);require(len(chat)<120);chat.append([r,number(m['phrase'],3)])
        elif op=='release':
            permit(r,1);require(s==3 and v.get('checked'))
            doc=m['docs'];require(type(doc) is list and 3 in doc and len(doc)<=4)
            v.update({k:number(m.get(k,0),n) for k,n in dict(note=2,plan=2,finding=2,code=1).items()})
            v.update(docs=sorted(set(number(i,3) for i in doc)),state=4,signed=True,version=1,sent=False)
        elif op=='revoke':
            permit(r,1);require(s==4 and not v.get('revoked') and v.get('signed'))
            v.update(revoked=True,docs=[],sent=False)
        elif op in ['correct','handoff']:
            permit(r,1);require(s==4 and not v.get('revoked'))
            if op=='correct':
                v.setdefault('history',[]).append([v.get('version',1),v.get('note',0)])
                v.update(note=number(m['note'],2),version=v.get('version',1)+1,sent=False)
            else:require(not v.get('sent'),409);v['sent']=True
        elif op=='payment':
            p=number(m['value'],3)
            require(v['ins'] and (r,v.get('pay',0),p) in [(0,0,1),(0,1,2),(2,2,3)] and ((s==5)==(p!=1)),403)
            v['pay']=p
        elif op=='redeem':
            permit(r,0);require(s==4 and 0 in v['docs'] and not v.get('redeemed'))
            v.update(redeemed=True,route=number(m['route'],1))
        else:raise Reject(422)
    return v['uid'] if v else ''
def project(d,r):
    out=json.loads(json.dumps(d))
    for x in out['visits']:
        if r==2:
            for k in list(x):
                if k not in 'uid day time state ins pay sent instant type'.split():del x[k]
        elif r==0:
            for k in ['history','reason','proof','code']:x.pop(k,None)
        else:x.pop('pay',None)
    if r==2:out.pop('ins',None)
    else:out['events']=[]
    return out
def transact(c,token,m):
    now=int(time.time());op=m['op'];new=None
    session=c.execute('select practice,role from sessions where token=? and expires>?',(digest(token),now)).fetchone()
    if op=='join':
        invite=digest(m['invite'])
        session=c.execute('select practice,role from invites where token=? and expires>?',(invite,now)).fetchone()
        require(session,403);c.execute('delete from invites where token=?',(invite,));new=secrets.token_urlsafe(32)
    elif op=='start' and not session:
        for table in ('sessions','invites','practices'):
            c.execute('delete from '+table+' where expires<=?',(now,))
        for table in ('events','receipts'):
            c.execute('delete from '+table+' where practice not in(select id from practices)')
        require(c.execute('select count(*) from practices').fetchone()[0]<2000,429)
        session=(uid(),-1);new=secrets.token_urlsafe(32)
        c.execute('insert into practices values(?,?,?,?)',(session[0],0,json.dumps(fresh()),now+86400))
    require(session,401)
    pid,scope=session
    if new:c.execute('insert into sessions values(?,?,?,?)',(digest(new),pid,scope,now+86400))
    row=c.execute('select revision,body from practices where id=? and expires>?',(pid,now)).fetchone()
    require(row,401)
    rev,body=row;d=json.loads(body);role=number(m.get('role',0),2) if scope==-1 else scope
    if op=='invite':
        require(scope==-1,403)
        k=secrets.token_urlsafe(32)
        c.execute('delete from invites where practice=? and role=?',(pid,role))
        c.execute('insert into invites values(?,?,?,?)',(digest(k),pid,role,now+600))
        return dict(invite=k),None
    if op=='poll' and m.get('rev')==rev:return dict(same=True),None
    if op not in ('start','join','poll'):
        rid=m['rid'];require(type(rid) is str and 16<=len(rid)<=64)
        if not c.execute('select 1 from receipts where practice=? and rid=?',(pid,rid)).fetchone():
            require(rev==m['rev'],409)
            if op in ['reset','disconnect']:
                require(scope==-1,403)
                c.execute('delete from sessions where practice=? and role>=0',(pid,))
                c.execute('delete from invites where practice=?',(pid,))
                if op=='reset':d=fresh()
                vid=''
            else:vid=apply(d,role,m)
            rev+=1
            d['events']=([dt.datetime.now(zone).strftime('%H:%M')+' · '+['Patientin','Arzt','Verwaltung'][role]+' · '+dict(book='Buchung',setting='Einstellung',message='Nachricht',transition='Terminstatus',payment='Zahlung',release='Freigabe',handoff='Übertragung',verify='Identität',requeue='Zuweisung',correct='Korrektur',revoke='Widerruf',profile='Profil',availability='Verfügbarkeit',redeem='Einlösung',reset='Neustart',disconnect='Geräte getrennt')[op]]+d['events'])[:60]
            c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev,now,role,op,vid))
            c.execute('insert into receipts values(?,?)',(pid,rid))
            c.execute('update practices set revision=?,body=? where id=?',(rev,json.dumps(d),pid))
    return dict(data=project(d,role),role=role,owner=scope==-1,rev=rev),new
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        try:
            require(self.path=='/api' and self.headers.get('Origin')==os.environ['TP_ORIGIN'] and self.headers.get_content_type()=='application/json',403)
            length=int(self.headers.get('Content-Length',0));require(0<length<=8192,413)
            cookie=SimpleCookie(self.headers.get('Cookie','')).get('__Host-tp')
            m=json.loads(self.rfile.read(length));require(type(m) is dict)
            with closing(sqlite3.connect(DB)) as c, c:
                c.execute('begin immediate')
                result,new=transact(c,cookie.value if cookie else '',m)
            status=200
        except Reject as e:result,new,status={},None,e.args[0]
        except (ValueError,TypeError,KeyError,RecursionError):result,new,status={},None,400
        except sqlite3.Error:result,new,status={},None,503
        body=json.dumps(result).encode()
        self.send_response(status)
        if new:self.send_header('Set-Cookie','__Host-tp='+new+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=86400')
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)
if __name__=='__main__':
    if os.getenv('TP_MODE')!='synthetic' or not os.getenv('TP_ORIGIN'):raise SystemExit('Synthetic environment only')
    init()
    ThreadingHTTPServer(('127.0.0.1',int(os.getenv('TP_PORT',18746))),Handler).serve_forever()
