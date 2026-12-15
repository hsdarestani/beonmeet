"""Import six owner-supplied synthetic recruitment clips into the presentation tenant."""
import os, uuid, hashlib
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.core.files import File
from django.utils.timezone import now
from datetime import timedelta
from jobs.models import User, Asset, Job, Audit, Membership, Company, Signal
from jobs.asset_store import derivative
from jobs.tasks import process
from jobs.discovery import feed

tenant=uuid.UUID("a241e65f-d374-49d8-a157-8edc19612155")
base=Path(os.environ["VJ_MEDIA_DIR"])
domain="@vj-praesentation.invalid"
assert not settings.SANDBOX
items=[
("Lagerist_Employer.mp4","6bd85a0b457b57367afbdf7aa25b659e171793aa","arbeitgeber","Elbbrücke Personal · Demo","Fachkraft Lagerlogistik · Demo","Hamburg","Logistik",False),
("Servicekraft_Employer.mp4","f4439ac46a9bde04dd9ca1dd6097a6ee2cc530a1","firma02","Morgenhafen Hotel · Demo","Servicekraft · Demo","Bremen","Gastronomie",False),
("Kuechenhilfe_Employer.mp4","568ce16e4b4ed7fc16bfb3bb84736a3bb7a9e84d","firma02","Morgenhafen Hotel · Demo","Küchenhilfe · Demo","Bremen","Gastronomie",True),
("Housekeeping_Employer.mp4","971975f87fa2eaac4421bef8011292865847acb4","firma02","Morgenhafen Hotel · Demo","Housekeeping · Demo","Bremen","Gastronomie",True),
("FrontOffice_Employer.mp4","c5ce213755129fbc0eaba37acdd3cd05f3434278","firma02","Morgenhafen Hotel · Demo","Rezeptionist · Demo","Bremen","Gastronomie",False),
("MFA_Employer.mp4","1ae2cec748198e6c91f5f5df3a0932a837cbf300","firma07","Praxis Sonnental · Demo","Medizinische Fachangestellte · Demo","Düsseldorf","Gesundheit",False),
]
label="KI-generiertes Demovideo – fiktives Beispiel."
targets=[]
for name,sha,email,company,title,city,industry,allow_create in items:
    src=base/name
    data=src.read_bytes()
    assert hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()==sha
    assert 0<len(data)<10*1024*1024
    owner=User.objects.get(username=email+domain,email=email+domain,profile__sandbox=tenant,profile__role="employer",profile__adult=True,is_active=True,is_staff=False,is_superuser=False)
    c=Company.objects.get(sandbox=tenant,name=company,approved=True)
    assert Membership.objects.filter(user=owner,company=c,owner=True).exists()
    if not allow_create:
        Job.objects.get(company=c,title=title)
    targets.append((src,sha,owner,c,title,city,industry,allow_create))
prepared=[]
for src,sha,owner,c,title,city,industry,allow_create in targets:
    aid=uuid.uuid5(tenant,"flow-demo-"+sha)
    a,_=Asset.objects.get_or_create(pk=aid,defaults={"owner":owner,"kind":"job","state":"queued"})
    assert a.owner_id==owner.pk and a.kind=="job"
    if not a.file:
        assert a.state=="queued"
        with src.open("rb") as f: a.file.save(f"flow-demo-{aid}.mp4",File(f),save=True)
    if a.state=="queued":
        process.run(str(a.pk))
        a.refresh_from_db()
    assert a.state=="ready", f"Media pipeline did not clear {aid}: {a.state}"
    assert 0<a.duration<=90
    for part in ["index.m3u8","360.m3u8","720.m3u8","thumbnail.jpg"]:
        assert a.file.storage.exists(derivative(a.pk,part)),part
    prepared.append((a,c,title,city,industry,allow_create))
    print("FLOW_PROCESSED",a.pk,a.duration,flush=True)
with transaction.atomic():
    candidate=User.objects.get(username="bewerber"+domain,profile__sandbox=tenant,profile__role="candidate")
    linked={}
    for a,c,title,city,industry,allow_create in prepared:
        if allow_create:
            j,_=Job.objects.get_or_create(company=c,title=title,defaults=dict(city=city,country="DE",office=city,employment="full",industry=industry,description="Fiktives Stellenangebot zur Demonstration. Keine echte Beschäftigung.",expires=now()+timedelta(days=90)))
        else:
            j=Job.objects.get(company=c,title=title)
        j=Job.objects.select_for_update().get(pk=j.pk,company__sandbox=tenant)
        assert not j.suspended and j.publish<=now() and (j.expires is None or j.expires>now())
        a.approved=True
        a.save(update_fields=["approved"])
        Audit.objects.get_or_create(action="asset.demo.flow_import",reference=str(a.pk),defaults={"reason":label})
        j.videos.set([a])
        j.video_order=[str(a.pk)]
        if label not in j.description: j.description += "\n\n"+label
        j.save(update_fields=["video_order","description"])
        linked[j.pk]=str(a.pk)
        print("FLOW_JOB_LINKED",j.pk,a.pk,j.title,flush=True)
    Signal.objects.filter(profile=candidate.profile,job_id__in=linked,kind__in=["skip","disinterest"]).delete()
    result=feed(candidate.profile,{"presentation_showcase":"1"})
    # The discovery feed returns the exact presentation vacancies, with approved media.
    if isinstance(result,dict):
        result=result.get("results",result.get("jobs",[]))
    visible={int(row["id"]):[str(v) for v in row["videos"]] for row in result}
    assert set(visible)==set(linked), (set(visible),set(linked))
    assert all(visible[j]==[aid] for j,aid in linked.items()),visible
    print("FLOW_IMPORT_OK",len(linked),flush=True)
