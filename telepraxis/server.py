"""Isolated synthetic practice sessions. Never accept real healthcare records."""
import base64,struct,zlib
import os, json, sqlite3, secrets, hashlib, time, datetime as dt
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from zoneinfo import ZoneInfo
from contextlib import closing
# The service runs with python -I. Only trust the installed application
# directory for sibling modules, never the writable practice database cwd.
import sys
if sys.flags.isolated:
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from provider_contracts import init_shadow, meeting_event, merge_shadow, identifier, appointment_hint
from integration_runtime import (
    IntegrationRuntimeError, ProviderResponseError, ConfigurationError,
    reject_constant,
    RetryPolicy,
    WebhookVerificationError,
    idempotency_key,
    provider_public_status,
    validate_json_payload,
    verify_webhook_signature,
)

DB=os.getenv('TP_DB','practice.db')
zone=ZoneInfo('Europe/Berlin')
slots=['09:00','10:15','11:30','13:00','14:30','16:00']

# The registry is deliberately provider-neutral.  It describes the integration
# boundary that the product owns without implying that a vendor account,
# certificate, contract or regulated approval is available in this synthetic
# environment.
INTEGRATION_CATALOG=(
    ('pvs','MEDICAL OFFICE / PVS','INDAMED','PVS','Patient, encounter, document and billing handoff',('Vendor API or approved gateway','Test tenant','Data mapping')),
    ('hl7','HL7 v2','INDAMED','PVS','ADT, SIU, ORU and billing messages',('Message profiles','mTLS transport','ACK rules')),
    ('fhir','FHIR / REST','Provider to be selected','PVS','Optional structured resource exchange',('CapabilityStatement','OAuth scopes','Versioned mapping')),
    ('erezept','E-Rezept','gematik / approved PVS','Clinical','Clinician-approved prescription handoff',('Approved PVS module','TI access','Signing authority')),
    ('kim','eAU / KIM','Approved KIM provider','Clinical','Signed document delivery and status',('KIM mailbox','PVS workflow','ACK reconciliation')),
    ('egk','eGK / insurance','Practice and payer','Payer','Identity and insurance evidence route',('Approved evidence process','Manual fallback','Retention policy')),
    ('billing','GKV billing','Responsible KV / PVS','Payer','EBM export and reconciliation',('KV eligibility','Validated format','Acceptance test')),
    ('private-billing','PKV / self-pay','Billing provider to be selected','Payment','GOÄ invoice and settlement',('Fee model','Invoice contract','Refund rules')),
    ('video','Certified video','Provider to be selected','Video','Certified consultation room',('Certification scope','SDK or redirect','DPA and test account')),
    ('identity','Identity proofing','Provider to be selected','Identity','Optional identity and guardian proof',('Assurance level','EU hosting','Fallback procedure')),
    ('payment','Payment','PSP to be selected','Payment','Hosted payment, refund and settlement',('Merchant account','Signed webhooks','PCI scope')),
    ('notifications','Notifications','APNs / FCM / email / SMS','Notifications','Generic reminders and delivery status',('DPA','Opt-in rules','Retry policy')),
    ('pharmacy','Pharmacy','Contracted pharmacy partner','Partner','Patient-selected redemption or handoff',('Partner contract','Consent flow','Outcome callback')),
    ('insurance','Selective insurance','Contracted payer','Payer','Eligibility, enrollment and settlement',('Executed contract','Effective dates','Reconciliation')),
    ('assistance','Assisted telemedicine','Approved pharmacy partner','Partner','Assisted assessment and clinical handoff',('Approved workflow','Clinical owner','Partner settlement')),
    ('laboratory','Laboratory','Contracted laboratory','Partner','Order, result and follow-up',('Lab contract','Result format','Clinical follow-up')),
    ('regional','Regional partners','KV or regional partner','Partner','Region-specific service offering',('Written scope','Availability rota','Acceptance test')),
    ('hosting','Hosting and security','Germany / EU provider','Infrastructure','Residency, backups and recovery evidence',('DPA','Security evidence','Recovery drill')),
)

def integration_defaults():
    return {key:dict(
        id=key,name=name,provider=provider,category=category,purpose=purpose,
        mode='synthetic',status='Synthetic only',enabled=False,configured=False,
        prerequisites=list(prerequisites),lastCheck=None,lastSync=None,
        health='unknown',lastResult=None,failures=[],history=[],
        runtime=provider_public_status(key)
    ) for key,name,provider,category,purpose,prerequisites in INTEGRATION_CATALOG}

def day(n=0):
    return str(dt.datetime.now(zone).date()+dt.timedelta(days=n))
def init():
    with closing(sqlite3.connect(DB)) as c:
        c.executescript("""
        pragma journal_mode=WAL;
        create table if not exists deliveries(practice text,rid text,service integer,stamp integer,role integer,operation text,object_id text,state text,body text,primary key(practice,rid,service));
        create table if not exists accounts(practice text primary key,name text unique,password text,recovery text);
        create table if not exists media(room text primary key,call text,offer text,answer text,expires integer);
        create table if not exists codes(id text primary key,value text,expires integer,attempts integer,practice text);
        create table if not exists downloads(practice text,visit text,stamp integer,role integer,document integer);
        create table if not exists practices(id text primary key,revision integer,body text,expires integer);
        create table if not exists sessions(token text primary key,practice text,role integer,expires integer);
        create table if not exists invites(token text primary key,practice text,role integer,expires integer);
        create table if not exists events(practice text,revision integer,stamp integer,role integer,op text,visit text,primary key(practice,revision));
        create table if not exists request_bindings(practice text,rid text,fingerprint text,primary key(practice,rid));
        create table if not exists receipts(practice text,rid text,primary key(practice,rid));
        create table if not exists integration_outbox(
            practice text not null, request_id text not null, provider text not null,
            operation text not null, payload text not null, status text not null default 'queued',
            attempts integer not null default 0, available_at integer not null,
            last_error text, created_at integer not null, updated_at integer not null,
            primary key(practice,request_id));
        create table if not exists integration_webhook_receipts(
            practice text not null, provider text not null, request_id text not null,
            received_at integer not null, payload_hash text not null,
            primary key(practice,provider,request_id));
        create index if not exists pending_by_service on integration_outbox(practice,provider,status,available_at);
        create table if not exists integration_attempts(
            practice text, request_id text, attempt integer, stamp integer, result text,
            primary key(practice,request_id,attempt));
        """)
class Reject(Exception):pass
def require(cond,code=422):
    if not cond: raise Reject(code)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def uid():return secrets.token_hex(12)
def report_pdf():
    content=b'BT /F1 20 Tf 60 740 Td (Telepraxis   DEMO) Tj 0 -48 Td /F1 13 Tf (Vorbefund   /   Praxis am Park) Tj 0 -30 Td (Kontrolle vereinbart. Medizinisch ungueltig.) Tj ET'
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',
             b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
             b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
             b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
             b'<< /Length %d >>\nstream\n'%len(content)+content+b'\nendstream']
    pdf=b'%PDF-1.4\n'
    offsets=[]
    for i,body in enumerate(objects,1):
        offsets.append(len(pdf))
        pdf+=b'%d 0 obj\n'%i+body+b'\nendobj\n'
    start=len(pdf)
    pdf+=b'xref\n0 6\n0000000000 65535 f \n'+b''.join(b'%010d 00000 n \n'%n for n in offsets)
    return pdf+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%start

def sample_png():
    def chunk(tag,body):
        return struct.pack('>I',len(body))+tag+body+struct.pack('>I',zlib.crc32(tag+body))
    rows=bytearray()
    for y in range(120):
        rows.append(0)
        for x in range(200):
            radius=(x-105)**2+3*(y-62)**2
            rows.extend((180,97,82) if radius<750 else (221,154,128) if radius<1400 else (238,195,171))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',200,120,8,2,0,0,0))+
            chunk(b'tEXt',b'Description\0Telepraxis DEMO')+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b''))

samples={'txt':b'TELEPRAXIS DEMO | Vorbefund | Kontrolle vereinbart','pdf':report_pdf(),'png':sample_png()}

def encoded(kind):
    require(kind in samples)
    return base64.b64encode(samples[kind]).decode('ascii')

def fresh():
    v=dict(type=0,ins=0,sym=0,dur=0,spec=0,time='10:15',plan=0)
    return dict(visits=[dict(v,uid=uid(),day=day(1),state=1,docs=[]),dict(v,uid=uid(),day=day(-8),state=4,docs=[3],version=1)],open=True,off=[],flow={},ins=0,events=[],integrations=integration_defaults())
def number(x,limit):
    require(type(x) is int and 0<=x<=limit)
    return x
def permit(role,*allowed):require(role in allowed,403)

def queue_outbox(c, practice, provider, operation, payload, request_id, now, *, status='queued', attempts=0, error=None):
    """Persist a provider-neutral delivery without exposing credentials."""
    payload=validate_json_payload(payload)
    key=idempotency_key(provider,operation,request_id)
    body=json.dumps({'idempotencyKey':key,'payload':payload},ensure_ascii=False,separators=(',',':'))
    c.execute(
        'insert or ignore into integration_outbox values(?,?,?,?,?,?,?,?,?,?,?)',
        (practice,key,provider,operation,body,status,attempts,now,error,now,now),
    )
    existing=c.execute('select payload from integration_outbox where practice=? and request_id=?',(practice,key)).fetchone()
    require(existing and json.loads(existing[0])==json.loads(body),409)
    return key

def complete_outbox(c, practice, request_id, now, *, status, attempts=1, error=None):
    c.execute(
        'update integration_outbox set status=?,attempts=?,last_error=?,updated_at=? where practice=? and request_id=?',
        (status,attempts,error,now,practice,request_id),
    )

def retry_outbox(c, practice, request_id, now, *, retry_after=None, error=None, policy=None):
    """Schedule a bounded retry or move an exhausted delivery to dead letter."""
    policy=policy or RetryPolicy()
    row=c.execute(
        'select attempts,status from integration_outbox where practice=? and request_id=?',
        (practice,request_id),
    ).fetchone()
    require(row is not None,404)
    require(row[1] in ('failed','queued'),409)
    attempts=int(row[0])+1
    exhausted=attempts>=policy.max_attempts
    status='dead_letter' if exhausted else 'queued'
    available=now if exhausted else now+policy.delay(attempts,retry_after)
    c.execute(
        'update integration_outbox set status=?,attempts=?,available_at=?,last_error=?,updated_at=? where practice=? and request_id=?',
        (status,attempts,available,error,now,practice,request_id),
    )
    return status

def process_integration_webhook(c, practice, provider, request_id, timestamp, signature, raw_body, secret, now=None):
    """Verify and durably enqueue one provider webhook event.

    Routing to a real tenant is intentionally outside this synthetic server.
    The function is reusable by the protected provider endpoint once that
    tenant and callback contract are supplied.
    """
    now=int(time.time()) if now is None else int(now)
    if not isinstance(request_id,str) or not 1<=len(request_id)<=128 or not isinstance(raw_body,bytes) or len(raw_body)>256000:
        raise WebhookVerificationError("Invalid delivery")
    verify_webhook_signature(raw_body,timestamp,signature,secret,now=now)
    try:
        payload=json.loads(raw_body,parse_constant=reject_constant)
        validate_json_payload(payload)
    except (TypeError,ValueError,RecursionError,IntegrationRuntimeError) as exc:
        raise WebhookVerificationError('Invalid event') from exc
    body_hash=hashlib.sha256(raw_body).hexdigest()
    operation='webhook.event'
    if provider=='meetone' and 'occurred_at' in payload:
        if str(payload.get('event')).startswith('appointment.'):
            payload=appointment_hint(payload)
            operation='webhook.appointment'
        else:
            payload=meeting_event(payload)
    elif provider=='meetone':
        # Compatibility with the previous internal contract, never retain
        # credentials from an unversioned envelope.
        public_id=payload.get('payload',{}).get('public_id')
        if not isinstance(public_id,str) or not isinstance(payload.get('event'),str):
            raise WebhookVerificationError('Invalid envelope')
        payload=dict(event=payload['event'],public_id=public_id)
    inserted=c.execute(
        'insert or ignore into integration_webhook_receipts values(?,?,?,?,?)',
        (practice,provider,request_id,now,body_hash),
    )
    if not inserted.rowcount:raise WebhookVerificationError('Webhook delivery was already processed')
    outbox_request=f'webhook:{provider}:{request_id}'
    queue_outbox(c,practice,provider,operation,
                 {'requestId':request_id,'payload':payload},outbox_request,now)
    return {'accepted':True,'duplicate':False,'requestId':request_id}


def receive_meetone_event(c, scope, headers, body, secret, now=None):
    """Call inside a tenant-bound transaction. Identical retries are ACKed.
    The public synthetic server deliberately exposes no callback URL.
    """
    headers={k.lower():v for k,v in headers.items()}
    timestamp=headers.get('x-webhook-timestamp')
    sig=headers.get('x-webhook-signature-256')
    rid=headers.get('x-request-id')
    if not isinstance(body,bytes) or len(body)>256000:
        raise WebhookVerificationError('Invalid receipt')
    verify_webhook_signature(body,timestamp,sig,secret,now=now)
    try:rid=identifier(rid)
    except IntegrationRuntimeError as exc:raise WebhookVerificationError('Invalid receipt ID') from exc
    old=c.execute('select payload_hash from integration_webhook_receipts where practice=? and provider=? and request_id=?',
                  (scope,'meetone',rid)).fetchone()
    if old:
        if old[0]!=hashlib.sha256(body).hexdigest():raise WebhookVerificationError('Conflicting receipt')
        return dict(accepted=True,duplicate=True,requestId=rid)
    try:
        event=validate_json_payload(json.loads(body,parse_constant=reject_constant))
        if str(event.get('event')).startswith('appointment.'):appointment_hint(event)
        else:meeting_event(event)
    except (ValueError,RecursionError,IntegrationRuntimeError) as exc:
        raise WebhookVerificationError('Unsupported provider event') from exc
    return process_integration_webhook(c,scope,'meetone',rid,timestamp,sig,body,secret,now)


def sync_appointment_event(c, client, now):
    """Process a single hint on a dedicated connection. Keep I/O outside the
    transaction and recheck the attempt number before applying the snapshot.
    """
    require(not c.in_transaction,409)
    scope=client.scope
    row=c.execute("""select request_id,payload,attempts from integration_outbox
        where practice=? and provider='meetone' and operation='webhook.appointment'
        and status='queued' and available_at<=? order by available_at,rowid limit 1""",(scope,now)).fetchone()
    if not row:return 'idle'
    rid,raw,n=row
    item=None
    retry=False
    delay=None
    try:
        item=client.read_appointment(json.loads(raw)['payload']['payload']['id'])
    except ConfigurationError:
        raise
    except ProviderResponseError as error:
        retry=error.retryable
        delay=error.retry_after
    except (ValueError,TypeError,KeyError,IntegrationRuntimeError):
        pass
    with c:
        c.execute('begin immediate')
        current=c.execute("select attempts,status from integration_outbox where practice=? and request_id=?",
                          (scope,rid)).fetchone()
        if current!=(n,'queued'):return 'superseded'
        if retry:
            return retry_outbox(c,scope,rid,now,retry_after=delay,error='temporary_read_failure')
        init_shadow(c)
        if item is not None:
            try:merge_shadow(c,scope,'appointment',item)
            except IntegrationRuntimeError:item=None
        status='succeeded' if item is not None else 'needs_review'
        complete_outbox(c,scope,rid,now,status=status,attempts=n+1,
                        error=None if item is not None else 'unresolved_appointment')
        return status


def consume_room_events(c, scope, now, limit=50):
    """Process one bounded batch under BEGIN IMMEDIATE. No clinical side effects."""
    init_shadow(c)
    require(1<=limit<=100)
    rows=c.execute("""select request_id,payload,attempts from integration_outbox
        where practice=? and provider='meetone' and operation='webhook.event'
        and status='queued' and available_at<=? order by created_at,rowid limit ?""",(scope,now,limit)).fetchall()
    applied=0
    for rid,raw,n in rows:
        try:
            event=json.loads(raw)['payload']['payload']
            applied+=int(merge_shadow(c,scope,'room',event))
        except (KeyError,ValueError,TypeError,IntegrationRuntimeError):
            complete_outbox(c,scope,rid,now,status='needs_review',attempts=n+1,error='invalid_or_conflicting_event')
        else:
            complete_outbox(c,scope,rid,now,status='succeeded',attempts=n+1)
    return applied

# Roles: 0 patient, 1 physician, 2 practice operations.
# Each tuple defines an ordered chain of decisions with a fixed set of choices.
routes={
 'lab':[(1,3),(0,2),(1,3),(1,3)],
 'accessReview':[(1,3),(2,2),(2,2)],
 'coverage':[(0,3),(1,2)],
 'family':[(0,2),(2,2)],
 'benefits':[(2,3),(0,2),(2,2)],
 'consent':[(0,3),(2,3),(0,2)],
 'pharmacy':[(0,2),(1,3),(0,2)],
 'triageCase':[(0,3),(1,2)],
 'region':[(2,2),(1,2),(0,2)],
 'staffing':[(2,3),(1,2),(2,2)],
 'incidentCase':[(2,3),(2,3),(2,2)],
 'practice':[(2,2),(1,2),(2,2)],
 'connector':[(2,3),(2,2),(2,2)],
 'clinicInvite':[(1,2),(0,2)],
 'medicine':[(0,3),(1,3),(0,2)],
 'catalogue':[(2,3),(1,2),(2,2)]
}
def case_action(d,r,m):
    k=m['kind'];require(k in routes)
    rows=d.setdefault('cases',[])
    cid=m.get('case')
    if cid:
        case=next((x for x in rows if x['id']==cid and x['kind']==k),None)
        require(case and not case['closed'],409)
    else:
        require(len(rows)<150 and not any(x['kind']==k and not x['closed'] for x in rows),409)
        case=dict(kind=k,id=uid(),steps=[],closed=False)
    i=len(case['steps'])
    actor,count=routes[k][i];permit(r,actor)
    choice=number(m['choice'],count-1)
    if k=='coverage' and not cid:
        case.update(insurance=d['ins'],identifier=d.get('identifier',0))
        d['flow']['proof']=0
        d['flow'].pop('evidence',None)
    if k=='catalogue' and not cid:
        case['baseVersion']=d['flow'].get('qversion',1)
    if k=='benefits' and not cid:
        start=m.get('validFrom',day())
        end=m.get('validUntil',day(30))
        require(all(type(x) is str and len(x)==10 for x in (start,end)))
        try:
            require(all(str(dt.date.fromisoformat(x))==x for x in (start,end)))
        except ValueError:raise Reject(422)
        require(start<=end and end>=day())
        case.update(validFrom=start,validUntil=end)
    if not cid:rows.insert(0,case)
    case['steps'].append(dict(choice=choice,at=int(time.time()),actor=r))
    refused=(i,choice) in {'lab':[(1,1)],'family':[(1,1)],'benefits':[(1,1),(2,1)],'practice':[(1,1),(2,1)],'accessReview':[(1,1),(2,1)],'clinicInvite':[(1,1)],'catalogue':[(1,1),(2,1)],'region':[(1,1),(2,1)],'staffing':[(1,1),(2,1)],'coverage':[(1,1)],'pharmacy':[(2,1)],'medicine':[(1,2),(2,1)]}.get(k,[])
    if k=='benefits' and i and day()>case.get('validUntil',day()):
        refused=True
        case['expired']=True
    case['closed']=refused or len(case['steps'])==len(routes[k])
    case['denied']=refused
    choice0=case['steps'][0]['choice']
    f=d['flow']
    if case['closed']:
        if k=='family':
            f['guardian']=0 if refused else 2
            if not refused:d.setdefault('dependent',uid())
        if k=='coverage':
            f['proof']=0 if refused else 2
            f['evidence']=dict(route=choice0,state='review' if refused else 'confirmed',case=case['id'])
        if k=='practice' and (not refused or i==2):
            d.setdefault('org',{}).setdefault('memberships',{})['doctor']=dict(
                status='revoked' if refused else 'active',role=1,practice=choice0,at=int(time.time()))
        if k=='staffing':
            d.setdefault('org',{})['rota']=dict(status='escalated' if refused else 'covered',
                shift=['Frühdienst','Spätdienst','Nachtdienst'][choice0],at=int(time.time()))
        if k=='clinicInvite':
            case.update(invitation='declined' if refused else 'accepted')
        if k=='lab':
            case['result']='consent_denied' if refused else ['discussion','in_person','follow_up'][choice]
        if k=='consent':
            case['resolution']='appealed' if choice else ['export','correction','retention_review'][choice0]
            d.setdefault('org',{}).setdefault('privacy',[]).append(dict(
                id=case['id'],kind=choice0,status=case['resolution'],at=int(time.time())))
        if k=='accessReview':
            f['licence']=0 if refused else int(time.time())+86400
            f.pop('licensedSpec',None)
        if k=='benefits':
            f['enrolled']=0 if refused else choice0+1
            f['contract']={key:case.get(key,day()) for key in ('validFrom','validUntil')}
        if k=='catalogue' and not refused:
            require(case.get('baseVersion',1)==f.get('qversion',1),409)
            publish(d,choice0)
        if k=='connector':f['connection'+str(choice0)]=1 if choice==0 else 0
        if k=='incidentCase':f['interrupted']=0 if choice==0 else choice0+1
    elif k=='incidentCase':f['interrupted']=choice0+1
    return case['id']

def calendar_action(d,m):
    date=m['day'];require(date in [day(n) for n in range(1,8)])
    start,end=number(m['start'],47),number(m['end'],48)
    require(start<end and 0<end-start<=32)
    values=['%02d:%02d'%divmod(360+t*15,60) for t in range(start,end)]
    booked={v['time'] for v in d['visits'] if v['day']==date and v['state']<4}
    existing=set(d.setdefault('schedule',{}).get(date,slots))
    if m['mode']=='close':
        require(not booked.intersection(values),409)
        existing.difference_update(values)
    else:
        require(m['mode']=='open')
        existing.update(values)
    d['schedule'][date]=sorted(existing)

def verified_date(value):
    require(type(value) is str and len(value)==10)
    try: require(str(dt.date.fromisoformat(value))==value)
    except ValueError: raise Reject(422)
    return value

def finance_state(d):
    fin=d.setdefault('finance',{})
    for k in ('contracts','ledger','disputes','settlements'):
        fin.setdefault(k,[])
    fin.setdefault('prices',{'0':0,'1':2400,'2':0,'3':3500})
    fin.setdefault('eligibility',{})
    return fin

def reconcile_payments(d, fin, actor):
    # Rebuild from immutable event references, including pre-migration visits.
    # A payment request has no cash effect until an actual capture or refund.
    known={e['ref']:e for e in fin['ledger'] if e.get('action')=='payment'}
    refs=set()
    total=0
    discrepancies=set()
    for visit in d['visits']:
        entries=visit.get('entries',[])
        paid=visit.get('pay',0)
        if [x['stage'] for x in entries]!=list(range(1,paid+1)):
            discrepancies.add(visit['uid'])
        for event in entries:
            ref=event['ref']
            expected={1:1,2:0,3:-1}[event['stage']]*visit.get('amount',3500)
            if ref in refs or event['cents']!=expected:
                discrepancies.add(visit['uid'])
                continue
            refs.add(ref)
            row=dict(action='payment',uid=visit['uid'],**event)
            if ref in known and known[ref]!=row:
                discrepancies.add(visit['uid'])
                continue
            if ref not in known:fin['ledger'].append(row)
            total+=event['cents']
    for ref,entry in known.items():
        if ref not in refs:discrepancies.add(entry['uid'])
    snapshot=dict(total=total,status='mismatch' if discrepancies else 'reconciled',
                  entries=len(refs),issues=len(discrepancies),
                  checkpoint=digest(json.dumps([sorted(refs),total,sorted(discrepancies)])))
    if not fin['settlements'] or fin['settlements'][-1].get('checkpoint')!=snapshot['checkpoint']:
        fin['settlements'].append(dict(snapshot,id=uid(),at=int(time.time()),actor=actor))

def doctor_blocked(d):
    return d.get('org',{}).get('memberships',{}).get('doctor',{}).get('status')=='revoked'

def apply(d,r,m,check=True):
    op=m['op']; f=d['flow']; visits=d['visits']
    if r==1:require(not doctor_blocked(d),403)
    if op=='integration':
        # Integration operations are administration-only and never accept raw
        # credentials.  They operate on synthetic health probes and durable
        # registry metadata so the same UI contract can later be backed by a
        # verified provider adapter.
        permit(r,2)
        key=m.get('integration'); action=m.get('action')
        registry=d.setdefault('integrations',integration_defaults())
        require(type(key) is str and key in registry,404)
        require(action in ('test','enable','disable','retry','reconcile'),422)
        item=registry[key]; now=int(time.time())
        index=next(i for i,entry in enumerate(INTEGRATION_CATALOG) if entry[0]==key)
        adapter=adapters[index]
        if action in ('test','retry','reconcile'):
            status=d.get('jobs',{}).get(str(index+1),{}).get('status','success')
            outcome=adapter.execute({adapter.field:adapter.values[0]},status,{},uid(),now)
            ok=outcome['status']=='success'
            item.update(lastCheck=now,probeOK=ok,health='healthy' if ok else 'degraded',
                        lastResult='Synthetic contract probe passed' if ok else status,
                        status='Synthetic verified' if ok else 'Degraded')
            if action=='reconcile' and ok:
                item.update(lastSync=now,lastResult='Synthetic reconciliation completed')
            item.setdefault('history',[]).insert(0,dict(action=action,at=now,result=outcome['status']))
        else:
            if action=='enable':require(item['mode']=='synthetic' and item.get('probeOK') and item.get('lastCheck'),409)
            item['enabled']=action=='enable'
            item.setdefault('history',[]).insert(0,dict(action=action,at=now,result='synthetic-only' if item['enabled'] else 'disabled'))
        item['history']=item.get('history',[])[:20]
        return ''
    if op=='org':
        action=m.get('action')
        require(isinstance(action,str) and len(action)<=40)
        org=d.setdefault('org',{})
        admin_actions={'membership_grant','membership_revoke','retention_policy','incident','content','rota','metrics','tenant_verify','audit_export'}
        doctor_actions={'credential_review','mfa_enroll','patient_invite','availability'}
        patient_actions={'retention_request'}
        if action in admin_actions: permit(r,2)
        elif action in doctor_actions: permit(r,1,2)
        elif action in patient_actions: permit(r,0)
        else: raise Reject(422)
        now=int(time.time())
        if action in ('membership_grant','membership_revoke'):
            require(m.get('member','doctor')=='doctor' and m.get('memberRole',1)==1)
        if action=='membership_grant':
            org.setdefault('memberships',{})[str(m.get('member','doctor'))]=dict(role=number(m.get('memberRole',1),2),status='active',at=now)
        elif action=='membership_revoke':
            member=str(m.get('member','doctor')); org.setdefault('memberships',{}).setdefault(member,{})['status']='revoked'
        elif action=='tenant_verify':
            org.update(verified=bool(m.get('verified',True)),name=str(m.get('name','Praxis am Park'))[:100])
        elif action=='credential_review':
            permit(r,2)
            require(type(m.get('approved',True)) is bool and type(m.get('kv',True)) is bool)
            specialty=m.get('scope','Allgemeinmedizin')
            specialties=['Allgemeinmedizin','Dermatologie','Innere Medizin']
            require(specialty in specialties)
            f['licensedSpec']=specialties.index(specialty)
            f['licence']=now+86400 if m.get('approved',True) and m.get('kv',True) else 0
            org.setdefault('credentials',[]).append(dict(scope=str(m.get('scope','Allgemeinmedizin'))[:80],kv=bool(m.get('kv',True)),status='verified' if m.get('approved',True) else 'rejected',at=now))
        elif action=='mfa_enroll':
            permit(r,1)
            require(f.get('mfa')==2,403)
            org['mfa']=dict(status='verified',method='synthetic-code',at=now)
        elif action=='patient_invite':
            org.setdefault('patientInvites',[]).append(dict(id=uid(),status='issued',patient=str(m.get('patient','synthetic'))[:80],at=now))
        elif action=='retention_request':
            req=dict(id=uid(),kind=str(m.get('kind','export'))[:20],status='queued' if m.get('kind')=='erase' else 'ready',retention='required' if m.get('kind')=='erase' else 'none',at=now)
            org.setdefault('privacy',[]).append(req); f['privacyRequest']=req
        elif action=='retention_policy':
            days=number(m.get('days',3650),36500); require(days>=30); org['retention']=dict(days=days,immutable=True,at=now)
        elif action=='incident':
            status=str(m.get('status','contained')); require(status in ('open','contained','communicated','recovered'))
            prior=org.get('incident',{}).get('status')
            require(status in {None:('open','contained'),'open':('contained',),'contained':('communicated','recovered'),
                               'communicated':('recovered',),'recovered':('open','contained')}.get(prior,()),409)
            org.setdefault('incidentHistory',[]).append(dict(status=status,at=now))
            org['incident']=dict(status=status,summary=str(m.get('summary','Synthetic service event'))[:160],at=now)
            f['interrupted']=0 if status=='recovered' else 1
            f['incidentNotice']=int(status=='communicated')
        elif action=='content':
            regions=m.get('regions',['BE','BB'])
            require(type(regions) is list and 0<len(regions)<=2 and all(x in ('BE','BB') for x in regions))
            require('claims' not in m and type(m.get('published',True)) is bool)
            version=org.get('content',{}).get('version',0)+1
            org['content']=dict(version=version,language='de',regions=[code for code in ('BE','BB') if code in regions],
                                published=m.get('published',True),at=now)
            org.setdefault('contentHistory',[]).append(dict(org['content']))
            org['contentHistory']=org['contentHistory'][-30:]
        elif action=='rota':
            status=str(m.get('status','assigned')); require(status in ('assigned','escalated','covered','uncovered'))
            org['rota']=dict(status=status,shift=str(m.get('shift','day'))[:20],slaMinutes=number(m.get('slaMinutes',30),1440),at=now)
        elif action=='metrics':
            org['metrics']=dict(open=sum(x.get('state',0)<4 for x in visits),completed=sum(x.get('state',0)==4 for x in visits),cancelled=sum(x.get('state',0)==5 for x in visits),at=now)
        elif action=='audit_export':
            org['auditExport']=dict(reference=uid(),at=now,records=len(d.get('events',[])))
        return ''
    v=next((x for x in visits if x['uid']==m.get('uid')),None)
    if op=='attachment':
        permit(r,0)
        kind=m.get('kind','txt')
        raw=m.get('content')
        if raw is None and m.get('sample')==samples['txt'].decode():raw=encoded('txt')
        require(type(kind) is str and raw==encoded(kind))
        d['pendingFile']=dict(kind=kind,content=raw)
        d['flow']['attachment']=uid()
        return ''
    if op=='provider':
        require(d.get('example'),403)
        k=str(m['service'])
        jobs=d.setdefault('jobs',{})
        jobs[k]=provider.submit(m['service'],m['outcome'],jobs.get(k,{}),m)
        return ''
    if op=='clinical':
        action=m.get('action')
        require(action in ('review','amend','dispatch','pharmacy','laboratory','assessment','adapter'),422)
        if action in ('review','amend','dispatch','adapter'): permit(r,1,2)
        else: permit(r,0,1)
        now=int(time.time()); clinical=d.setdefault('clinical',[])
        if action=='adapter':
            require(r==2,403); service=number(m.get('service',18),18); require(service in (2,3,18),422)
            jobs=d.setdefault('jobs',{}); jobs[str(service)]=provider.submit(service,m.get('outcome','success'),jobs.get(str(service),{}),m)
            clinical.append(dict(action=action,service=service,status=jobs[str(service)]['status'],at=now,ref=jobs[str(service)]['reference'])); return ''
        require(v and not v.get('revoked'),404)
        if r==0 and v.get('child'):require(f.get('guardian')==2,403)
        if r==1:require(f.get('licence',now+1)>now,403)
        if action=='review':
            require(r==1 and v['state'] in (2,3,4) and v.get('checked'),403)
            eligible=bool(v.get('ins') in (0,1,2) and v.get('consent'))
            v['eligibility']=dict(eligible=eligible,route=('GKV' if v.get('ins')==0 else ('PKV' if v.get('ins')==1 else 'Selbstzahler')),checkedAt=now,reason='synthetische Regelprüfung')
            clinical.append(dict(action=action,uid=v['uid'],eligible=eligible,at=now)); return v['uid']
        if action=='amend':
            require(r==1 and v['state']==4 and v.get('signed') and not v.get('redeemed'),409)
            old=v.get('version',1);v.setdefault('history',[]).append(dict(version=old,note=v.get('note',0),at=now))
            v['note']=number(m.get('note',v.get('note',0)),2);v['version']=old+1;v['sent']=False;v['claim']=0
            v['signature']=dict(reference=uid(),at=now,version=v['version'])
            clinical.append(dict(action=action,uid=v['uid'],fromVersion=old,toVersion=v['version'],at=now)); return v['uid']
        if action=='dispatch':
            require(r==1 and v['state']==4 and v.get('signed') and not v.get('revoked'),409)
            service=number(m.get('service',1),18); status=m.get('status','success'); require(status in ('success','pending','rejected','error','timeout'),422)
            job=provider.submit(service,status,d.setdefault('jobs',{}).get(str(service),{}),m); d['jobs'][str(service)]=job
            v['dispatch']=dict(service=service,status=status,at=now,reference=job['reference'],attempt=job['attempt']); v['sent']=status=='success'; v['reconciliation']='confirmed' if status=='success' else 'action_required'
            clinical.append(dict(action=action,uid=v['uid'],status=status,at=now,ref=job['reference']))
            if status!='success': require(False,{'pending':425,'rejected':424,'error':502,'timeout':504}[status])
            return v['uid']
        if action=='pharmacy':
            require(r==0 and v['state']==4 and v.get('signed') and not v.get('revoked'),403); require(m.get('consent') is True and m.get('route') in (0,1),409)
            require(0 in v['docs'] and not v.get('redeemed') and v.get('rxExpires',now+1)>now,409)
            require(m.get('version',v.get('version'))==v.get('version'),409)
            v['fulfillment']=dict(ref=uid(),route=m['route'],state=0,accepted=now,events=[[0,now]],version=v.get('version',1)); v['redeemed']=True; v['route']=m['route']; clinical.append(dict(action=action,uid=v['uid'],route=m['route'],at=now)); return v['uid']
        if action=='laboratory':
            require(v['state'] in (1,2,3,4),409)
            if r==0: require(m.get('consent') is True,409)
            if r==1 and v['state']>=2: require(v.get('checked') is True,403)
            status=m.get('status','ordered'); require(status in ('ordered','received','rejected'),422)
            items=v.setdefault('laboratory',[])
            prior=items[-1] if items else {}
            if status=='ordered':
                require(prior.get('status')!='ordered',409)
                require(m.get('consent') is True,409)
                order=uid()
            else:
                permit(r,1)
                require(prior.get('status')=='ordered' and m.get('order',prior['order'])==prior['order'],409)
                order=prior['order']
            items.append(dict(status=status,order=order,at=now,result='synthetic' if status=='received' else None)); clinical.append(dict(action=action,uid=v['uid'],status=status,at=now)); return v['uid']
        if action=='assessment':
            require(v.get('async') and v['state'] in (0,1,2,3),409)
            if r==0: require(m.get('consent') is True,409)
            status=m.get('status','pending')
            require(status in ('pending','accepted','declined','in_person'))
            if status!='pending':permit(r,1)
            require(v.get('assessment',{}).get('status','pending')=='pending',409)
            v['assessment']=dict(status=status,at=now,decision='physician review'); clinical.append(dict(action=action,uid=v['uid'],status=v['assessment']['status'],at=now)); return v['uid']
    if check and d.get('example'):
        for service in provider.dependencies(m):
            status=d.get('jobs',{}).get(str(service),{}).get('status','success')
            require(status=='success',{'pending':425,'rejected':424,'error':502}.get(status,422))
    if op=='finance':
            action=m.get('action')
            require(action in ('price','eligibility','contract','reconcile','dispute','resolve','settlement'),422)
            permit(r,0,1,2)
            fin=finance_state(d)
            if action=='price':
                route=number(m.get('route',d.get('ins',0)),2); service=number(m.get('service',0),3)
                amount=(3500,2400,2900,3200)[service] if route else 0
                fin['prices'][str(route)]=amount; fin['ledger'].append(dict(action='price',route=route,amount=amount,at=int(time.time()),actor=r))
            elif action=='eligibility':
                route=number(m.get('route',d.get('ins',0)),2)
                eligible=route in (0,1)
                prior=fin['eligibility'].get(str(route))
                if r!=2 and prior and prior.get('actor')==2:return ''
                if r==2 and 'eligible' in m:
                    require(type(m['eligible']) is bool)
                    eligible=m['eligible']
                effective=verified_date(m.get('effective',day()))
                fin['eligibility'][str(route)]={'eligible':eligible,'effective':effective,'reason':m.get('reason','synthetic check'),'at':int(time.time()),'actor':r}
            elif action=='contract':
                permit(r,2);start,end=m.get('validFrom',day()),m.get('validUntil',day(30))
                require(verified_date(start)<=verified_date(end) and end>=day(),422)
                require(m.get('name','Selektivvertrag Demo')=='Selektivvertrag Demo' and m.get('status','approved')=='approved')
                require(not any(x['validFrom']<=end and x['validUntil']>=start for x in fin['contracts']),409)
                fin['contracts'].append({'id':uid(),'name':m.get('name','Selektivvertrag Demo'),'validFrom':start,'validUntil':end,'status':m.get('status','approved'),'at':int(time.time()),'actor':r})
            elif action=='reconcile':
                permit(r,2);uidv=m.get('uid');visit=next((x for x in d['visits'] if x.get('uid')==uidv),None);require(visit is not None,404)
                status=m.get('status','matched');require(status in ('matched','mismatch','reversed'),422)
                visit['reconciliation']={'status':status,'reference':m.get('reference',visit.get('invoice',uid())),'at':int(time.time())}
                fin['ledger'].append({'action':'reconcile','uid':uidv,'status':status,'at':int(time.time()),'actor':r})
            elif action=='dispute':
                permit(r,0,2)
                require(v and v.get('pay') and (r or not v.get('child') or f.get('guardian')==2),403)
                require(not any(x['uid']==v['uid'] for x in fin['disputes']),409)
                category=m.get('category','amount')
                require(category in ('amount','duplicate','refund'))
                now=int(time.time())
                fin['disputes'].append(dict(id=uid(),uid=v['uid'],category=category,
                    status='open',at=now,actor=r,history=[dict(status='open',at=now,actor=r)]))
            elif action=='resolve':
                permit(r,2)
                case=next((x for x in fin['disputes'] if x['id']==m.get('dispute')),None)
                require(v and case and case['uid']==v['uid'] and case['status']=='open',409)
                decision=m.get('decision')
                require(decision in ('confirmed','refund_requested'))
                if decision=='refund_requested':
                    require(v['state']==5 and v.get('pay')==1,409)
                    # Queue a request only. A separate payment command approves it.
                    v['pay']=2
                    event=dict(stage=2,cents=0,at=int(time.time()),ref=uid())
                    v.setdefault('entries',[]).append(event)
                    fin['ledger'].append(dict(action='payment',uid=v['uid'],**event))
                case['status']=decision
                case.setdefault('history',[]).append(dict(status=decision,at=int(time.time()),actor=r))
            elif action=='settlement':
                permit(r,1,2)
                reconcile_payments(d,fin,r)
            return ''
    if op=='case':return case_action(d,r,m)
    if op=='schedule':
        permit(r,1,2);calendar_action(d,m);return ''
    if op=='intakeDraft':
        permit(r,0)
        b=m['booking']
        require(type(b) is dict and b.get('qversion')==f.get('qversion',1),409)
        fields={k:number(b.get(k,0),n) for k,n in dict(type=3,ins=2,sym=3,dur=2,spec=2,question=2,answer=2,file=2).items()}
        require(fields['question']==f.get('question',0),409)
        require(not b.get('child') or f.get('guardian')==2,403)
        if b.get('receipt'):
            require(b['receipt']==f.get('attachment') and 'pendingFile' in d,409)
            fields['receipt']=b['receipt']
        d['intakeDraft']=dict(fields,child=bool(b.get('child')),express=bool(b.get('express')),
                              qversion=b['qversion'],day=day(1),time='',docs=[],state=0,at=int(time.time()))
        d['intakeDraft']['async']=bool(b.get('async'))
        return ''
    if op=='discardIntake':
        permit(r,0)
        d.pop('intakeDraft',None)
        d.pop('pendingFile',None)
        f.pop('attachment',None)
        return ''
    if op=='book':
        require(f.get('licence',int(time.time())+1)>time.time(),409)
        require(not doctor_blocked(d) and f.get('interrupted')!=1,409)
        require(m['booking'].get('qversion',1)==f.get('qversion',1),409)
        permit(r,0)
        require(d['open'] and len(visits)<80,409)
        b=m['booking']
        a={k:number(b.get(k,0),n) for k,n in dict(type=3,ins=2,sym=3,dur=2,spec=2,question=2,answer=2,file=2).items()}
        require(not f.get('catalog') or not a['type'])
        require(f.get('licensedSpec',a['spec'])==a['spec'],409)
        if a['ins']!=2:
            evidence=d.get('finance',{}).get('eligibility',{}).get(str(a['ins']))
            if evidence and evidence.get('actor')==2 and evidence.get('effective','')<=day():
                require(evidence['eligible'],409)
        require(b.get('consent') is True)
        require(a['question']==f.get('question',0) and (not a['question'] or a['answer']),409)
        require(not b.get('child') or f.get('guardian')==2)
        if b.get('receipt'):
            require(b['receipt']==f.get('attachment') and 'pendingFile' in d,409)
            require(a['file']==(2 if d['pendingFile']['kind']=='png' else 1))
            a['upload']=d.pop('pendingFile')
            a['receipt']=f.pop('attachment')
        a.update(child=bool(b.get('child')),instant=bool(b.get('instant')),state=0,docs=[],plan=0,consent=True,created=int(time.time()),sequence=max((x.get('sequence',0) for x in visits),default=0)+1,qversion=f.get('qversion',1))
        a['async']=bool(b.get('async'))
        if a['child']:a['member']=d.setdefault('dependent',uid())
        else:a['member']=d.setdefault('primaryId',uid())
        a['amount']=(3500,2400,2900,3200)[a['type']] if a['ins'] else 0
        if a['amount']:a['invoice']=v.get('invoice') if v and v.get('invoice') else uid()
        if a['instant']:
            require(not a['async'] or a['type']==1)
            require(sum(1 for x in visits if x.get('instant') and x['state']<4)<8,409)
            a.update(day=day(),time='Schriftlich' if a['async'] else 'Sofort')
        else:
            require(b['day'] in [day(n) for n in range(1,8)] and b['time'] in d.get('schedule',{}).get(b['day'],slots) and b['time'] not in d['off'])
            require(not any(x!=v and x['state']<4 and x['day']==b['day'] and x['time']==b['time'] for x in visits),409)
            a.update(day=b['day'],time=b['time'])
        if m.get('uid'):
            require(v and v['state'] in (0,1) and v['ins']==a['ins'] and bool(v.get('child'))==a['child'],409)
            require(not v.get('pay') or a['amount']==v.get('amount',3500),409)
            v.update(a)
            v.setdefault('timeline',[]).append([0,int(time.time())])
        else:
            d.pop('intakeDraft',None)
            v=dict(a,uid=uid(),timeline=[[0,int(time.time())]]);visits.insert(0,v)
    elif op=='availability':
        permit(r,1,2)
        require(type(m['open']) is bool and type(m['off']) is list and all(t in slots for t in m['off']))
        d.update(open=m['open'],off=sorted(set(m['off'])))
    elif op=='profile':
        permit(r,0)
        insurance=number(m['ins'],2)
        contact=number(m.get('contact',d.get('contact',0)),1)
        identifier=number(m.get('identifier',d.get('identifier',0)),1)
        if insurance!=d['ins'] or identifier!=d.get('identifier',0):
            require(not any(x['kind']=='coverage' and not x['closed'] for x in d.get('cases',[])),409)
            f.pop('evidence',None)
            f['proof']=0
        master=d.setdefault('primaryId',uid())
        aliases=d.setdefault('aliases',{'0':master})
        require(aliases.get(str(identifier),master)==master,409)
        aliases[str(identifier)]=master
        for item in visits:
            if not item.get('child'):item['member']=master
        d.update(ins=insurance,contact=contact,identifier=identifier)
    elif op=='setting':
        k=m['key']; p=number(m['value'],10)
        allow=['reminder asyncRx city topic','','staff incident retry catalog connection0 connection1 connection2 connection3']
        if k=='ticket':
            require((r,f.get(k,0),p) in [(0,0,1),(2,1,2),(2,2,3),(0,3,0)],403)
            tickets=d.setdefault('tickets',[])
            if p==1:
                require(len(tickets)<100,429)
                f['topic']=number(m.get('topic',0),2)
                tickets.insert(0,dict(number=101+len(tickets),topic=f['topic'],steps=[]))
            elif not tickets:
                tickets.append(dict(number=100,topic=f.get('topic',0),steps=[]))
            tickets[0]['steps'].append(dict(status=p,actor=r,stamp=int(time.time())))
        else:
            require(k in allow[r].split(),403)
            if k in ['question','catalog','city','topic']:number(p,1 if k in ['catalog','city'] else 2)
            elif k=='reminder':require(p in (0,1))
            elif k=='staff':require((f.get(k,0),p) in [(0,1),(1,2),(2,3),(3,1)],409)
            else:require(p==f.get(k,0)+1,409)

        f[k]=p
    else:
        require(v,404);s=v['state']
        if r==0 and v.get('child'):require(f.get('guardian')==2,403)
        if op=='encounterDraft':
            permit(r,1)
            require(s==3 and v.get('checked') and f.get('licence',int(time.time())+1)>time.time(),403)
            require(m.get('draftVersion',0)==v.get('draftVersion',0),409)
            fields={k:number(m.get(k,0),n) for k,n in dict(note=2,plan=2,finding=2,code=1,rx=2,leave=2,referral=2).items()}
            docs=m.get('docs',[])
            require(type(docs) is list and len(docs)<=3)
            fields['docs']=sorted(set(number(i,2) for i in docs))
            v.update(draft=fields,draftVersion=v.get('draftVersion',0)+1,draftAt=int(time.time()))
        elif op=='claim':
            permit(r,2);require(s==4 and not v.get('revoked') and v.get('sent'))
            stage=number(m['stage'],4)
            require((v.get('claim',0),stage) in ((0,1),(1,2),(1,3),(3,1),(2,4)),409)
            v['claim']=stage
            v.setdefault('journal',[]).append([stage,int(time.time())])
        elif op=='transition':
            if m.get('target') in (1,3) and r==1:
                require(f.get('licence',int(time.time())+1)>time.time(),403)
            t=number(m['target'],5)
            allowed=[{(0,5),(1,5),(1,2),(2,1)},{(0,1),(0,5),(2,3)},set()][r]
            if v.get('async') and r==1:allowed.add((1,3))
            require((s,t) in allowed,403)
            if t==5 and r==1:v['decline']=number(m.get('decline'),2)
            if t==3:
                require(f.get('licensedSpec',v.get('spec',0))==v.get('spec',0),403)
                require(f.get('interrupted')!=2 or v.get('async'),409)
                require(v.get('checked') or m.get('verified') is True)
                v.update(checked=True,proof=number(m.get('proof',0),2))
            if t==1 and s==0:
                require(f.get('licence',int(time.time())+1)>time.time(),403)
                require(v.get('spec',0) in (0,1,2) and f.get('licensedSpec',v.get('spec',0))==v.get('spec',0),409)
                v['assignedAt']=int(time.time())
            if t==1 and s==0 and v.get('instant'):
                require(not any(x.get('instant') and x['state']==0 and x['spec']==v['spec'] and (x['created'],x.get('sequence',0))<(v['created'],v.get('sequence',0)) for x in visits),409)
            v['state']=t
            v.setdefault('timeline',[]).append([t,int(time.time())])
        elif op=='verify':
            permit(r,1);require(s in [0,1,2]);v['checked']=True
        elif op=='requeue':
            permit(r,1);require(s==0);v.update(alt=not v.get('alt'),reason=number(m.get('reason',0),1),assignedAt=int(time.time()))
            v.setdefault('assignmentHistory',[]).append(dict(clinician='Dr. Paul Hahn' if v.get('alt') else 'Dr. Jonas Weber',reason=v.get('reason',0),at=int(time.time())))
        elif op=='message':
            permit(r,0,1);require(s in (2,3))
            chat=v.setdefault('chat',[]);require(len(chat)<120);phrase=m['phrase']
            if type(phrase) is str:
                require(0<len(phrase.strip())<=300 and phrase.isprintable())
            else:number(phrase,3)
            chat.append([r,phrase])
        elif op=='release':
            permit(r,1);require(s==3 and v.get('checked'))
            require(m.get('draftVersion',0)==v.get('draftVersion',0),409)
            for k in ('draft','draftAt','draftVersion'):v.pop(k,None)
            doc=m['docs'];require(type(doc) is list and 3 in doc and len(doc)<=4)
            v.update({k:number(m.get(k,0),n) for k,n in dict(note=2,plan=2,finding=2,code=1,rx=2,leave=2,referral=2).items()})
            require(f.get('licence',int(time.time())+1)>time.time(),403)
            v.setdefault('timeline',[]).append([4,int(time.time())])
            v.update(docs=sorted(set(number(i,3) for i in doc)),state=4,signed=True,version=1,sent=False,clinicalStatus='signed',reconciliation='pending')
        elif op=='revoke':
            permit(r,1);require(s==4 and not v.get('revoked') and v.get('signed'))
            if v.get('fulfillment') and v['fulfillment']['state']<2:
                v['fulfillment']['state']=3
                v['fulfillment']['events'].append([3,int(time.time())])
            v.update(revoked=True,docs=[],sent=False,claim=0)
        elif op in ['correct','handoff']:
            permit(r,1);require(s==4 and not v.get('revoked'))
            if op=='correct':
                require(not v.get('redeemed'),409)
                v.setdefault('history',[]).append([v.get('version',1),v.get('note',0)])
                v.update(note=number(m['note'],2),version=v.get('version',1)+1,sent=False,claim=0)
            else:require(not v.get('sent') and f.get('interrupted')!=3,409);v['sent']=True;v['reconciliation']='confirmed'
        elif op=='payment':
            p=number(m['value'],3)
            require(v['ins'] and (r,v.get('pay',0),p) in [(0,0,1),(0,1,2),(2,2,3)] and ((s==5)==(p!=1)),403)
            v['pay']=p
            amount=v.setdefault('amount',3500)
            v.setdefault('invoice',uid())
            v.setdefault('entries',[]).append(dict(stage=p,cents={1:amount,2:0,3:-amount}[p],at=int(time.time()),ref=uid()))
            finance_state(d)['ledger'].append(dict(action='payment',uid=v['uid'],**v['entries'][-1]))
        elif op=='redeem':
            permit(r,0);require(s==4 and 0 in v['docs'] and not v.get('redeemed'))
            require(v.get('signed') and not v.get('revoked'),403)
            require(m.get('consent') is True and m.get('version')==v['version'],409)
            require(v.get('rxExpires',time.time()+1)>time.time(),409)
            now=int(time.time())
            v.update(redeemed=True,route=number(m['route'],1),fulfillment=dict(
                ref=uid(),version=v['version'],accepted=now,state=0,events=[[0,now]]))
        elif op=='cancelRoute':
            permit(r,0)
            order=v.get('fulfillment')
            require(order and order['ref']==m['ref'] and order['state']==0 and not v.get('revoked'),409)
            require(time.time()<order['accepted']+12,409)
            order['state']=3
            order['events'].append([3,int(time.time())])
            v.setdefault('pastOrders',[]).append(v.pop('fulfillment'))
            v['redeemed']=False
        else:raise Reject(422)
    return v['uid'] if v else ''
def project(d,r):
    out=json.loads(json.dumps(d))
    out.pop('pendingFile',None)
    # Integration configuration is a privileged operational surface.  Keep it
    # out of patient and clinician projections even though the same practice
    # record stores the registry.
    notice=out.get('org',{}).get('content',{})
    if r==0 and notice.get('published') and notice.get('version'):
        out['notice']={k:notice[k] for k in ('regions','version','at')}
    if r!=2:
        out.pop('integrations',None)
        out.pop('org',None)
    if r!=1:out['flow'].pop('mfa',None)
    if r==0:
        out['canRequest']=not doctor_blocked(d) and d['flow'].get('licence',int(time.time())+1)>time.time()
    if r!=0:
        for key in ('account','access','privacyRequest','reminder'):out['flow'].pop(key,None)
    contract=out['flow'].get('contract')
    if contract and not contract['validFrom']<=day()<=contract['validUntil']:
        out['flow']['enrolled']=0
    if r or (out.get('intakeDraft',{}).get('child') and out['flow'].get('guardian')!=2):
        out.pop('intakeDraft',None)
    if not r and out['flow'].get('guardian')!=2:
        out['visits']=[visit for visit in out['visits'] if not visit.get('child')]
        out.pop('dependent',None)
    if r!=2 and not out.get('example'):
        out.pop('jobs',None)
    if r==1:
        out.pop('tickets',None)
        for key in ('topic','ticket'):out['flow'].pop(key,None)
    if r!=2:out.pop('versions',None)
    out['cases']=[x for x in out.get('cases',[]) if any(actor==r for actor,_ in routes[x['kind']])]
    queue=sorted((x for x in out['visits'] if x.get('instant') and not x.get('async') and x['state']==0),key=lambda x:(x.get('created',0),x.get('sequence',0)))
    for x in out['visits']:
        x.pop('upload',None)
        draft=x.pop('draft',None)
        if r==1 and draft and x['state']==3:x.update(draft)
        if r!=1:
            for field in ('draftAt','draftVersion','assignmentHistory'):x.pop(field,None)
        if x in queue:x['position']=[v for v in queue if v['spec']==x['spec']].index(x)+1
        if not x.get('instant') and x['state']<4:
            x['startsAt']=int(dt.datetime.fromisoformat(x['day']+'T'+x['time']).replace(tzinfo=zone).timestamp())
        if r==2:
            for k in list(x):
                if k not in 'uid day time state startsAt position ins pay sent instant type claim journal revoked code amount invoice entries'.split():del x[k]
        elif r==0:
            if x['state']!=4 or x.get('revoked'):
                for k in ('note','finding','rx','leave','referral'):x.pop(k,None)
            for k in ['history','reason','proof','code','claim','journal']:x.pop(k,None)
        else:
            for field in ('pay','invoice','entries'):x.pop(field,None)
    if 'finance' in out:
        if r==0:
            out['finance']={k:v for k,v in out['finance'].items() if k in ('prices','eligibility','disputes')}
            allowed={v['uid'] for v in out['visits']}
            out['finance']['disputes']=[x for x in out['finance'].get('disputes',[]) if x['uid'] in allowed]
        elif r==1: out['finance']={k:v for k,v in out['finance'].items() if k in ('prices','eligibility','settlements')}
    if r!=0:
        out['flow'].pop('attachment',None)
        for key in ('account','contact','aliases','identifier','primaryId'):out.pop(key,None)
    if r==2:
        out.pop('clinical',None)
        for k in ('city','proof','guardian','contract','enrolled','asyncRx','attachment'):
            out['flow'].pop(k,None)
        out['org']=json.loads(json.dumps(d.get('org',{})))
        out.pop('ins',None)
        out.pop('dependent',None)
        out['flow'].pop('evidence',None)
    else:out['events']=[]
    # Partner and clinical transaction history is synthetic and role-scoped.
    if r==0:
        out['clinical']=[{k:x[k] for k in ('action','status','eligible','route','at') if k in x}
                         for x in out.get('clinical',[])]
    elif r==1:
        out['clinical']=[x for x in out.get('clinical',[]) if x.get('action')!='adapter']
    return out

FEATURES={f'{prefix}{i:02}' for prefix,count in zip('PDAX',(31,17,13,8)) for i in range(1,count+1)}

def fixture(key):
    require(key in FEATURES)
    d=fresh()
    v=d['visits'][0]
    v.update(consent=True,file=1,answer=1,question=1,created=int(time.time()))
    if key in ('P13','D05','A03'):v.update(state=0)
    if key=='D06':v.update(state=2)
    if key in ('P15','P16','D07','D09','D10','D11','D12','D13'):
        v.update(state=3,checked=True,docs={'D10':[0,3],'D11':[1,2,3]}.get(key,[3]),chat=[[1,0]])
    if key in ('P18','P19','P20','P21','P22','P23','P24','D14','D15','A07'):
        doc={'P21':1,'P22':2}.get(key,0)
        v.update(state=4,day=day(-1),type=doc+1,docs=[doc,3],signed=True,checked=True,
                 signature=dict(reference=uid(),at=int(time.time())-86400,version=1),rxExpires=int(time.time())+27*86400,version=1,ins=int(key=='P20'),route=int(key=='P24'),sent=key in ('D15','A07'))
    if key=='P25':v.update(ins=1,pay=0)
    if key=='P26':v.update(ins=1,pay=1,state=5)
    if key=='A06':d['flow'].update(ticket=1,topic=1)

    if key in ('A05','D02','P27','X03'):
        kind={'A05':'accessReview','D02':'practice'}.get(key,'benefits')
        case_action(d,routes[kind][0][0],dict(kind=kind,choice=0))
    if key=='P09':d['flow'].update(question=1,qversion=2)
    d['example']=key
    return d

class Adapter:
    def __init__(self,operation,field,values,reply):
        self.operation,self.field,self.values,self.reply=operation,field,values,reply

    def execute(self,payload,outcome,previous,request_id,now):
        require(type(payload) is dict and list(payload)==[self.field])
        require(payload[self.field] in self.values)
        require(outcome in ('pending','rejected','error','timeout','success'))
        history=previous.get('history',[])
        for event in history:
            if event['id']==request_id:
                require(event['request']==payload and event['status']==outcome,409)
                return previous
        require(len(history)<100,429)
        response={'success':self.reply,'error':'UNAVAILABLE','timeout':'DEADLINE_EXCEEDED',
                  'pending':'PROCESSING','rejected':'REFUSED'}[outcome]
        event=dict(id=request_id,request=payload,status=outcome,stamp=now,response=response)
        return dict(operation=self.operation,reference=previous.get('reference') or uid(),
                    attempt=len(history)+1,history=history+[event],**event)

adapters=[Adapter(op,key,values.split(','),ack) for op,key,values,ack in [
 ('INDAMED','record','visit,correction','IMPORTED'),
 ('HL7','message','ADT,ORU','AA'),
 ('FHIR','resource','Patient,Encounter','201'),
 ('ERezept','task','issue,revoke','SIGNED_DEMO'),
 ('KIM','document','eAU,Arztbrief','DELIVERED_DEMO'),
 ('eGK','proof','card,substitute','MATCH'),
 ('KV','claim','EBM,revision','ACCEPTED'),
 ('GOAE','invoice','consultation,followup','INVOICED'),
 ('MeetOne','channel','video,audio','ROOM_READY'),
 ('Identity','proof','id,manual','VERIFIED_DEMO'),
 ('Payment','action','capture,refund','SETTLED_DEMO'),
 ('Notification','channel','sms,email','SENT_DEMO'),
 ('Pharmacy','route','pickup,shipping','RESERVED'),
 ('Insurance','plan','basic,selective','ELIGIBLE'),
 ('Assistance','session','assisted,private','READY'),
 ('Labor','order','initial,repeat','RECEIVED'),
 ('Region','region','BE,BB','COVERED'),
 ('Storage','operation','backup,restore','CHECKED')]]

def publish(d,question):
    f=d['flow']
    history=d.setdefault('versions',[])
    if not history:history.append(dict(version=f.get('qversion',1),question=f.get('question',0)))
    f.update(question=question,qversion=f.get('qversion',1)+1)
    history.append(dict(version=f['qversion'],question=question,stamp=int(time.time())))

class MockProvider:
    def dependencies(self,m):
        op=m['op']
        if op=='case':
            return {'coverage':[6],'lab':[16],'accessReview':[10],'region':[17],
                    'pharmacy':[15],'benefits':[14],'connector':[2,3]}.get(m['kind'],[])
        if op=='release':
            return [n+4 for n in (0,1) if n in m['docs']]
        return {'handoff':[1,2,3],'payment':[8,11],'redeem':[13],'claim':[7],
                'message':[9],'verify':[10],'book':[12]}.get(op,[])

    def submit(self, service, outcome, previous,m):
        require(type(service) is int and 1<=service<=18)
        adapter=adapters[service-1]
        payload=m.get('payload',{adapter.field:adapter.values[0]})
        return adapter.execute(payload,outcome,previous,m.get('rid') or uid(),int(time.time()))

provider=MockProvider()

def example_session(c,token,m):
    # Never use the host cookie as a tour session or issue a replacement cookie.
    now=int(time.time())
    parent=c.execute('select practice from sessions where token=? and role=-1 and expires>?',(digest(token),now)).fetchone()
    require(parent,403)
    nonce=m['exampleToken']
    require(type(nonce) is str and len(nonce)==36)
    isolated=digest(token+':example:'+nonce)
    if m['op']=='example':
        d=fixture(m['feature'])
        require(c.execute('select count(*) from practices where expires>?',(now,)).fetchone()[0]<10000,429)
        require(c.execute("select count(*) from practices where id like ? and expires>?",(parent[0]+':%',now)).fetchone()[0]<200,429)
        pid=parent[0]+':'+uid()
        revision=0
        if m['feature']=='A10':
            visit=d['visits'][1]['uid']
            for stamp,actor,action,label in [(now-1200,0,'book','Patientin · Buchung'),(now-300,1,'release','Arzt · Freigabe')]:
                revision+=1
                c.execute('insert into events values(?,?,?,?,?,?)',(pid,revision,stamp,actor,action,visit))
                d['events'].insert(0,dt.datetime.fromtimestamp(stamp,zone).strftime('%H:%M')+' · '+label)
        c.execute('insert into practices values(?,?,?,?)',(pid,revision,json.dumps(d),now+3600))
        c.execute('insert into sessions values(?,?,?,?)',(digest(isolated),pid,-1,now+3600))
        m=dict(m,op='start')
    require(m['op']!='join',403)
    require(c.execute('select 1 from sessions where token=? and expires>?',(digest(isolated),now)).fetchone(),401)
    return transact(c,isolated,m)

def reconcile_outbox(c,pid,d,key,now,retry=False):
    """Retry only known synthetic transport errors. Never commit a rejected
    business mutation, retry an ambiguous write or invoke a real provider.
    """
    item=d['integrations'][key]
    index=next(i for i,x in enumerate(INTEGRATION_CATALOG) if x[0]==key)
    adapter=adapters[index]
    # Include operation names from the initial outbox schema.
    args=(pid,key,adapter.operation.lower(),adapter.operation)
    where="practice=? and provider in (?,?) and operation=?"
    if retry:
        require(item['enabled'],409)
        rows=c.execute("select request_id,payload,attempts from integration_outbox where "+where+
                       " and status in ('queued','failed') and last_error='error' and available_at<=? order by available_at limit 25",args+(now,)).fetchall()
        for rid,payload,n in rows:
            outcome=d.get('jobs',{}).get(str(index+1),{}).get('status','success')
            result=adapter.execute(json.loads(payload)['payload'],outcome,{},rid,now)
            c.execute('insert into integration_attempts values(?,?,?,?,?)',(pid,rid,n+1,now,result['status']))
            if outcome=='error':retry_outbox(c,pid,rid,now,error=outcome)
            else:
                status={'pending':'needs_review','timeout':'needs_review','rejected':'dead_letter','success':'recovered'}[outcome]
                complete_outbox(c,pid,rid,now,status=status,attempts=n+1,error=None if outcome=='success' else outcome)
    counts=dict(c.execute("select status,count(*) from integration_outbox where "+where+" group by status",args))
    item['counts']=counts
    item['failures']=[dict(status=st,attempts=n,reason=err,at=t) for st,n,err,t in
        c.execute("select status,attempts,last_error,updated_at from integration_outbox where "+where+
                  " and status not in ('succeeded','recovered') order by updated_at desc limit 10",args)]
    if item['failures']:
        item.update(health='degraded',status='Degraded',lastResult='Unresolved deliveries')

    if retry:item['lastSync']=now


def dispatch(c,pid,d,role,m,now):
    """Validate the entire local change before any simulated delivery."""
    candidate=json.loads(json.dumps(d))
    vid=apply(candidate,role,m,check=False)
    if m['op']=='integration':
        reconcile_outbox(c,pid,candidate,m['integration'],now,m['action']=='retry')

    service_ids=provider.dependencies(m)
    if m['op']=='payment' and m['value']==2:service_ids=[]
    if m['op']=='transition' and m['target']==3:service_ids=[9,10]
    if m['op']=='finance':
        service_ids={'eligibility':[14],'contract':[14],'reconcile':[7,8]}.get(m['action'],[])
    if m['op']=='case' and m['kind']=='clinicInvite':service_ids=[12]
    if m['op']=='release' and 2 in m['docs']:service_ids.append(3)
    if m['op'] in ('correct','revoke'):
        previous=next(x for x in d['visits'] if x['uid']==vid)
        service_ids=[1]+[4+n for n in (0,1) if n in previous['docs']]
    if m['op']=='cancelRoute':service_ids=[13]
    if m['op']=='release':service_ids.append(1)
    for service in dict.fromkeys(service_ids):
        adapter=adapters[service-1]
        status=d.get('jobs',{}).get(str(service),{}).get('status','success')
        alternate={1:m['op'] in ('correct','revoke'),2:m['op']=='handoff',3:m['op']!='profile',
                   4:m['op']=='revoke',5:m['op']=='revoke',6:m.get('choice')==1,
                   7:m.get('stage')==3,8:m.get('value')==3,10:m.get('proof')==2,
                   11:m.get('value')==3,12:m['op']=='case',13:m.get('route')==1,
                   14:m.get('choice')==1,16:m.get('choice')==1,17:m.get('choice')==1}
        payload={adapter.field:adapter.values[int(alternate.get(service,False))]}
        outbox_request=queue_outbox(
            c,pid,INTEGRATION_CATALOG[service-1][0],adapter.operation,payload,
            f'{m["rid"]}:{service}',now,
        )
        result=adapter.execute(payload,status,{},m['rid'],now)
        # Keep identifiers and typed synthetic responses only, never SDP or messages.
        c.execute('insert into deliveries values(?,?,?,?,?,?,?,?,?)',
                  (pid,m['rid'],service,now,role,m['op'],vid,status,json.dumps(result['history'][0])))
        c.execute('insert into integration_attempts values(?,?,?,?,?)',(pid,outbox_request,1,now,status))
        if status=='error':
            retry_outbox(c,pid,outbox_request,now,error=status)
        else:
            final={'success':'succeeded','pending':'needs_review','timeout':'needs_review','rejected':'dead_letter'}[status]
            complete_outbox(c,pid,outbox_request,now,status=final,attempts=1,error=None if status=='success' else status)
        if status!='success':
            return None,dict(pending=425,rejected=424,error=502,timeout=504)[status]
    if m['op'] in ('release','correct'):
        visit=next(x for x in candidate['visits'] if x['uid']==vid)
        visit.update(signature=dict(reference=uid(),at=now,version=visit['version']),rxExpires=now+28*86400)
    d.clear()
    d.update(candidate)
    return vid,None

def transact(c,token,m):
    now=int(time.time());op=m['op'];new=None
    require(isinstance(op,str))
    session=c.execute('select practice,role from sessions where token=? and expires>?',(digest(token),now)).fetchone()
    if op in ('login','recover'):
        require('exampleToken' not in m,403)
        name=m['name'];secret=m['secret']
        require(type(name) is str and type(secret) is str and 8<=len(secret)<=80)
        account=c.execute('select a.practice,a.password,a.recovery,p.expires from accounts a join practices p on p.id=a.practice where a.name=?',(name,)).fetchone()
        require(account and secrets.compare_digest(account[2 if op=='recover' else 1],digest(secret)),403)
        pid=account[0]
        require(account[3]>now,403)
        if op=='recover':
            password=secrets.token_urlsafe(18);recovery=secrets.token_urlsafe(24)
            c.execute('update accounts set password=?,recovery=? where name=?',(digest(password),digest(recovery),name))
            c.execute('delete from sessions where practice=? and role=0',(pid,))
            return dict(name=name,password=password,recovery=recovery),None
        new=secrets.token_urlsafe(32)
        c.execute('insert into sessions values(?,?,0,(select expires from practices where id=?))',(digest(new),pid,pid))
        return dict(ok=True),new
    if op=='join':
        invite=digest(m['invite'])
        session=c.execute('select practice,role from invites where token=? and expires>?',(invite,now)).fetchone()
        require(session,403);c.execute('delete from invites where token=?',(invite,));new=secrets.token_urlsafe(32)
    elif op=='start' and not session:
        for table in ('sessions','invites','practices'):
            c.execute('delete from '+table+' where expires<=?',(now,))
        for table in ('events','receipts','request_bindings','codes','downloads','deliveries','integration_outbox','integration_attempts','integration_webhook_receipts','accounts'):
            c.execute('delete from '+table+' where practice not in(select id from practices)')
        require(c.execute("select count(*) from practices where instr(id,':')=0").fetchone()[0]<2000,429)
        session=(uid(),-1);new=secrets.token_urlsafe(32)
        c.execute('insert into practices values(?,?,?,?)',(session[0],0,json.dumps(fresh()),now+86400))
    require(session,401)
    pid,scope=session
    if new:c.execute('insert into sessions values(?,?,?,(select expires from practices where id=?))',(digest(new),pid,scope,pid))
    row=c.execute('select revision,body from practices where id=? and expires>?',(pid,now)).fetchone()
    require(row,401)
    rev,body=row;d=json.loads(body);d.setdefault('integrations',integration_defaults())
    for integration_key,integration_item in d['integrations'].items():
        integration_item['runtime']=provider_public_status('meetone' if integration_key=='video' else integration_key)
    role=number(m.get('role',0),2) if scope==-1 else scope
    if role==1 and op!='logout':require(not doctor_blocked(d),403)
    if scope==3:
        require(d['flow'].get('staff')==2 and op in ('start','join','poll','logout'),403)
        if op!='logout':
            if op=='poll' and m.get('rev')==rev:return dict(same=True),None
            agenda=[{k:v[k] for k in ('day','time','state')} for v in d['visits'] if v['state']<4]
            return dict(data=dict(visits=agenda,flow={},events=[]),role=3,owner=False,rev=rev),new
    if role==2 and op in ('start','join'):
        pending=c.execute("select distinct operation from integration_outbox where practice=? and status!='succeeded'",(pid,)).fetchall()
        for key,adapter in zip(d['integrations'],adapters):
            if (adapter.operation,) in pending:reconcile_outbox(c,pid,d,key,now)
    if op in ('start','poll'):
        changed=False
        for visit in d['visits']:
            order=visit.get('fulfillment')
            if not order or order['state']>=2 or visit.get('revoked'):continue
            for stage,delay in [(1,12),(2,30)]:
                if order['state']==stage-1 and now>=order['accepted']+delay:
                    order.update(state=stage)
                    order['events'].append([stage,order['accepted']+delay])
                    changed=True
        for visit in d['visits']:
            if visit.get('instant') and not visit.get('async') and visit['state']==0:
                age=now-visit.get('created',now)
                if age>=600:
                    visit.update(state=5,timedOut=True)
                    visit.setdefault('timeline',[]).append([5,visit['created']+600])
                    changed=True
                elif age>=120 and not visit.get('rerouted'):
                    visit.update(alt=not visit.get('alt'),rerouted=True,assignedAt=visit['created']+120)
                    visit.setdefault('assignmentHistory',[]).append(dict(reason='timeout',at=visit['assignedAt']))
                    changed=True
        if changed:
            rev+=1
            c.execute('update practices set revision=?,body=? where id=?',(rev,json.dumps(d),pid))
            c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev,now,role,'queue',''))
    if op=='provider':require(scope==-1,403)
    if op in ('register','devices','removeDevice'):
        permit(role,0)
        require('example' not in d,403)
        if op=='register':
            require(scope==-1 and d['flow'].get('account')==2,403)
            require(not c.execute('select 1 from accounts where practice=?',(pid,)).fetchone(),409)
            name='Demo'+uid()[:12];password=secrets.token_urlsafe(18);recovery=secrets.token_urlsafe(24)
            c.execute('insert into accounts values(?,?,?,?)',(pid,name,digest(password),digest(recovery)))
            d['account']=dict(status='active',method='synthetic-code',verifiedAt=now,identifier=name)
            rev+=1
            c.execute('update practices set revision=?,body=? where id=?',(rev,json.dumps(d),pid))
            c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev,now,role,'register',''))
            return dict(name=name,password=password,recovery=recovery,
                        data=project(d,role),role=role,owner=scope==-1,rev=rev,draftScope=digest("draft:"+pid)[:20]),None
        if op=='removeDevice':
            require(scope==-1,403)
            require(c.execute('delete from sessions where practice=? and role=0 and substr(token,1,16)=?',(pid,m['device'])).rowcount==1,404)
        return dict(devices=[row[0] for row in c.execute('select substr(token,1,16) from sessions where practice=? and role=0 and expires>?',(pid,now))]),None
    if op=='audit':
        permit(role,2)
        rows=c.execute("""select stamp,role,op,visit,revision,null from events where practice=?
                          union all select stamp,role,'download',visit,null,document from downloads where practice=?
                          order by 1 desc,5 desc""",(pid,pid))
        return dict(records=[dict(stamp=t,role=r,action=a,visit=v,revision=n,document=k)
                             for t,r,a,v,n,k in rows]),None
    if op=='deliveries':
        permit(role,2)
        records=c.execute('select service,stamp,operation,state,body from deliveries where practice=? order by rowid desc limit 150',(pid,))
        return dict(records=[dict(service=i,stamp=t,op=o,status=st,event=json.loads(body)) for i,t,o,st,body in records]),None
    if op=='signal':
        permit(role,0,1)
        v=next((v for v in d['visits'] if v['uid']==m['uid']),None)
        if role==0 and v and v.get('child'):require(d['flow'].get('guardian')==2,403)
        require(v and v['state']==3 and v.get('checked') and not v.get('async'),403)
        require(not doctor_blocked(d) and d['flow'].get('licence',now+1)>now,403)
        require(d['flow'].get('interrupted')!=2 and d.get('jobs',{}).get('9',{}).get('status','success')=='success',409)
        if m.get('audioOnly'):require(d['flow'].get('audioPolicy',1)==1,403)
        key=pid+':'+v['uid']
        c.execute('delete from media where expires<=?',(now,))
        action=m['action']
        if action=='offer':
            permit(role,1)
            call=uid()
            c.execute('insert or replace into media values(?,?,?,?,?)',(key,call,'','',now+1800))
        else:
            current=c.execute('select call,offer,answer from media where room=?',(key,)).fetchone()
            if action=='poll':
                return (dict(call=current[0],sdp=current[2 if role else 1]) if current else {}),None
            require(current and current[0]==m['call'],409)
            call=current[0]
            if action=='leave':
                c.execute('delete from media where room=?',(key,))
                return {},None
            permit(role,0)
            require(action=='answer' and not current[2],409)
        sdp=m['sdp']
        require(type(sdp) is str and sdp.startswith('v=0') and len(sdp)<30000)
        column='offer' if role else 'answer'
        c.execute('update media set '+column+'=? where room=?',(sdp,key))
        return dict(call=call),None
    if op=='logout':
        c.execute('delete from sessions where token=?',(digest(token),))
        return dict(closed=True),None
    if op=='endExample':
        require(scope==-1 and 'example' in d,403)
        for table in ('sessions','invites','events','receipts','request_bindings','codes','downloads','deliveries','integration_outbox','integration_attempts','integration_webhook_receipts'):
            c.execute('delete from '+table+' where practice=?',(pid,))
        c.execute('delete from practices where id=?',(pid,))
        return dict(closed=True),None
    if op=='snapshot':
        require(scope==-1 and 'example' in d,403)
        require(d.get('jobs',{}).get('18',{}).get('status','success')=='success',502)
        return dict(snapshot=digest(body),revision=rev,visits=len(d['visits'])),None
    if op=='sample':
        permit(role,0)
        return dict(kind=m['kind'],content=encoded(m['kind'])),None
    if op=='readFile':
        permit(role,0,1)
        v=next((x for x in d['visits'] if x['uid']==m['uid']),None)
        if role==0 and v and v.get('child'):require(d['flow'].get('guardian')==2,403)
        require(v and v.get('upload') and not v.get('revoked') and v['state']!=5,404)
        c.execute('insert into downloads values(?,?,?,?,?)',(pid,v['uid'],now,role,-1))
        return v['upload'],None
    if op=='document':
        permit(role,0,1)
        v=next((x for x in d['visits'] if x['uid']==m['uid']),None)
        if role==0 and v and v.get('child'):require(d['flow'].get('guardian')==2,403)
        require(v and v['state']==4 and not v.get('revoked') and m['number'] in v['docs'] and m['version']==v.get('version',1),404)
        c.execute('insert into downloads values(?,?,?,?,?)',(pid,v['uid'],now,role,m['number']))
        return dict(uid=v['uid'],version=v.get('version',1),number=m['number']),None
    if op in ('code','verifyCode'):
        permit(role,0,1)
        purpose=m['purpose']
        require(purpose in (['account','access'] if role==0 else ['mfa']),403)
        k=digest(token+purpose)
        if op=='code':
            code='%06d'%secrets.randbelow(1000000)
            c.execute('insert or replace into codes values(?,?,?,?,?)',(k,digest(code),now+180,0,pid))
            return dict(example=code),None
        stored=c.execute('select value from codes where id=? and expires>? and attempts<5',(k,now)).fetchone()
        if not stored:return dict(valid=False),None
        if not secrets.compare_digest(stored[0],digest(str(m['code']))):
            c.execute('update codes set attempts=attempts+1 where id=?',(k,))
            return dict(valid=False),None
        c.execute('delete from codes where id=?',(k,))
        d['flow'][purpose]=2
        c.execute('update practices set revision=revision+1,body=? where id=?',(json.dumps(d),pid))
        c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev+1,now,role,purpose,''))
        return dict(valid=True),None
    if op in ('invite','staffLink'):
        require(scope==-1,403)
        if op=='staffLink':
            require(role==2 and d['flow'].get('staff')==2,403)
            role=3
        k=secrets.token_urlsafe(32)
        c.execute('delete from invites where practice=? and role=?',(pid,role))
        c.execute('insert into invites values(?,?,?,?)',(digest(k),pid,role,now+600))
        return dict(invite=k),None
    if op=='poll' and m.get('rev')==rev:return dict(same=True),None
    if op not in ('start','join','poll'):
        rid=m['rid'];require(type(rid) is str and 16<=len(rid)<=64)
        # A retry can carry a newer revision, but cannot change actor or intent.
        # Store only a digest. Original receipts predating bindings remain immutable.
        identity={k:v for k,v in m.items() if k not in ('rev','rid','role','exampleToken')}
        fingerprint=digest(json.dumps([role,identity],sort_keys=True,separators=(',',':'),allow_nan=False))
        bound=c.execute('select fingerprint from request_bindings where practice=? and rid=?',(pid,rid)).fetchone()
        if bound:require(secrets.compare_digest(bound[0],fingerprint),409)
        if not c.execute('select 1 from receipts where practice=? and rid=?',(pid,rid)).fetchone():
            if not bound:c.execute('insert into request_bindings values(?,?,?)',(pid,rid,fingerprint))
            if rev!=m['rev']:
                # Concurrent chat cannot invalidate an otherwise unchanged encounter.
                require(op in ('message','transition','release') and type(m['rev']) is int and 0<=m['rev']<rev,409)
                chat_count=c.execute("select count(*) from events where practice=? and revision>? and op='message'",(pid,m['rev'])).fetchone()[0]
                require(chat_count==rev-m['rev'],409)
            if op in ['reset','disconnect']:
                require(scope==-1,403)
                c.execute('delete from sessions where practice=? and role>=0',(pid,))
                c.execute('delete from invites where practice=?',(pid,))
                if op=='reset':
                    c.execute('delete from media where substr(room,1,?)=?',(len(pid)+1,pid+':'))
                    account=d.get('account')
                    d=fixture(d['example']) if 'example' in d else fresh()
                    if account:
                        d['account']=account
                        d['flow']['account']=2
                vid=''
            else:
                previous=c.execute("select state from deliveries where practice=? and rid=? and state!='success'",(pid,rid)).fetchone()
                if previous:return dict(failure=dict(pending=425,rejected=424,error=502,timeout=504)[previous[0]]),None
                vid,failure=dispatch(c,pid,d,role,m,now)
                if failure:
                    for index,entry in enumerate(INTEGRATION_CATALOG):
                        if c.execute("select 1 from deliveries where practice=? and rid=? and service=? and state!='success'",(pid,rid,index+1)).fetchone():
                            reconcile_outbox(c,pid,d,entry[0],now)
                    rev+=1
                    c.execute('update practices set revision=?,body=? where id=?',(rev,json.dumps(d),pid))
                    c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev,now,role,'delivery_failure',''))
                    return dict(failure=failure),None
            if doctor_blocked(d):
                c.execute('delete from media where substr(room,1,?)=?',(len(pid)+1,pid+':'))
                c.execute('delete from sessions where practice=? and role=1',(pid,))
                c.execute('delete from invites where practice=? and role=1',(pid,))
            if op=='setting' and m.get('key')=='staff' and m['value']==3:
                c.execute('delete from sessions where practice=? and role=3',(pid,))
                c.execute('delete from invites where practice=? and role=3',(pid,))
            rev+=1
            d['events']=([dt.datetime.now(zone).strftime('%H:%M')+' · '+['Patientin','Arzt','Verwaltung'][role]+' · '+dict(intakeDraft='Anfrage gespeichert',discardIntake='Anfrage verworfen',encounterDraft='Entwurf gespeichert',cancelRoute='Lieferung storniert',attachment='Anhang geprüft',provider='Schnittstelle',case='Vorgang',claim='Abrechnung',finance='Finanzvorgang',clinical='Klinischer Vorgang',org='Organisation',schedule='Dienstplan',book='Buchung',setting='Einstellung',message='Nachricht',transition='Terminstatus',payment='Zahlung',release='Freigabe',handoff='Übertragung',verify='Identität',requeue='Zuweisung',correct='Korrektur',revoke='Widerruf',profile='Profil',availability='Verfügbarkeit',redeem='Einlösung',reset='Neustart',disconnect='Geräte getrennt',integration='Integration') .get(op,op)]+d['events'])[:60]
            c.execute('insert into events values(?,?,?,?,?,?)',(pid,rev,now,role,op,vid))
            c.execute('insert into receipts values(?,?)',(pid,rid))
            c.execute('update practices set revision=?,body=? where id=?',(rev,json.dumps(d),pid))
    return dict(data=project(d,role),role=role,owner=scope==-1,rev=rev,draftScope=digest('draft:'+pid)[:20]),new
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        try:
            require(self.path=='/api' and self.headers.get('Origin')==os.environ['TP_ORIGIN'] and self.headers.get_content_type()=='application/json',403)
            length=int(self.headers.get('Content-Length',0));require(0<length<=40000,413)
            cookie=SimpleCookie(self.headers.get('Cookie','')).get('__Host-tp')
            m=json.loads(self.rfile.read(length),parse_constant=reject_constant);require(type(m) is dict)
            with closing(sqlite3.connect(DB)) as c, c:
                c.execute('begin immediate')
                result,new=(example_session if 'exampleToken' in m else transact)(c,cookie.value if cookie else '',m)
            status=result.pop("failure",200)
        except Reject as e:result,new,status={},None,e.args[0]
        except (ValueError,TypeError,KeyError,RecursionError,AttributeError,OverflowError):result,new,status={},None,400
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
