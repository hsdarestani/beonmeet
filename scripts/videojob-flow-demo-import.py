"""Import five owner-supplied synthetic Flow clips; never touch public records."""
import os, uuid, hashlib
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.core.files import File
from jobs.models import User, Asset, Application, Job, Audit, Membership
from jobs.asset_store import derivative
from jobs.tasks import process

tenant=uuid.UUID("a241e65f-d374-49d8-a157-8edc19612155")
base=Path(os.environ["VJ_MEDIA_DIR"])
domain="@vj-praesentation.invalid"
assert not settings.SANDBOX
items=[
("358200070_1797343238370563.mp4","a9d5b81a45954944e949ed5fc9e4d9c781e8f6df","intro","talent01"+domain,None,None),
("967458938_1797343321709355.mp4","ee69e82dfe8672eb890ab32fd4bc5e29cf775b74","intro","talent28"+domain,None,None),
("220248770_1797343403232458.mp4","0676ddd500eb29e8792df07f11d31e1e45837591","intro","talent09"+domain,None,None),
("499573807_1797343498112516.mp4","431541f6cf035de246a005783b1687753a0e1c1a","job","firma02"+domain,"Morgenhafen Hotel · Demo","Servicekraft · Demo"),
("1049488092_1797343504762570.mp4","f173cdb900972d54b2082018e68e126bb9391e72","job","arbeitgeber"+domain,"Elbbrücke Personal · Demo","Fachkraft Lagerlogistik · Demo"),
]
targets=[]
for name,sha,kind,email,company,title in items:
    src=base/name
    data=src.read_bytes()
    assert hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()==sha
    assert 0<len(data)<10*1024*1024
    owner=User.objects.get(username=email,email=email,profile__sandbox=tenant,profile__role="candidate" if kind=="intro" else "employer",is_staff=False,is_superuser=False)
    if kind=="job":
        target=Job.objects.get(company__sandbox=tenant,company__name=company,title=title)
        assert Membership.objects.filter(user=owner,company=target.company,owner=True).exists()
    else:
        target=list(Application.objects.filter(candidate=owner,job__company__sandbox=tenant,anonymous=False))
        assert target
    targets.append((src,sha,kind,owner,target))
# Prepare all assets using existing scanner, transcode and moderation pipeline.
prepared=[]
for src,sha,kind,owner,target in targets:
    aid=uuid.uuid5(tenant,"flow-demo-"+sha)
    a,created=Asset.objects.get_or_create(pk=aid,defaults={"owner":owner,"kind":kind,"state":"queued"})
    assert a.owner_id==owner.pk and a.kind==kind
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
    prepared.append((a,target))
    print("FLOW_PROCESSED",a.pk,a.kind,a.duration,flush=True)
label="KI-generiertes Demovideo – fiktives Beispiel."
# Replace only the old deterministic presentation title cards, not genuine assets.
old_intro={uuid.uuid5(tenant,"intro-video"+str(i)) for i in range(10)}
old_job={uuid.uuid5(tenant,"job-video"+str(i)) for i in range(40)}
with transaction.atomic():
    for a,target in prepared:
        a.approved=True
        a.save(update_fields=["approved"])
        Audit.objects.get_or_create(action="asset.demo.flow_import",reference=str(a.pk),defaults={"reason":label})
        if a.kind=="job":
            j=Job.objects.select_for_update().get(pk=target.pk,company__sandbox=tenant)
            old=list(j.videos.filter(pk__in=old_job,owner__profile__sandbox=tenant).values_list("pk",flat=True))
            j.videos.remove(*old)
            j.videos.add(a)
            j.video_order=[str(a.pk)]+[v for v in j.video_order if v!=str(a.pk) and v not in {str(k) for k in old}]
            if label not in j.description: j.description += "\n\n"+label
            j.save(update_fields=["video_order","description"])
            assert j.videos.filter(pk=a.pk).exists()
            print("FLOW_JOB_LINKED",j.pk,a.pk,j.title,flush=True)
        else:
            for app in target:
                app=Application.objects.select_for_update().get(pk=app.pk,candidate=a.owner,job__company__sandbox=tenant)
                old=list(app.documents.filter(pk__in=old_intro,owner=a.owner).values_list("pk",flat=True))
                app.documents.remove(*old)
                app.documents.add(a)
                assert app.documents.filter(pk=a.pk).exists()
                print("FLOW_INTRO_LINKED",app.pk,a.pk,flush=True)
assert len(prepared)==5
print("FLOW_IMPORT_OK",len(prepared),flush=True)
