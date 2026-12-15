"""Remove only superseded synthetic presentation video assets; keep recruitment records."""
from uuid import UUID
from django.conf import settings
from django.db import transaction
from django.utils.timezone import now
from jobs.models import Asset, Job, Application, Profile, Signal, Audit
from jobs.asset_store import delete_files
from jobs.discovery import feed

tenant=UUID("a241e65f-d374-49d8-a157-8edc19612155")
keep={UUID(s) for s in (
"3d4a6a34-08aa-5cd0-a253-a93ee9838592",
"cbf6ce43-8c35-598b-a3b1-79ee1e03fcf8",
"46061840-5d76-570e-b76d-983f57033aab",
"57956ad8-3ff1-5980-8106-3f3076f7c4d2",
"4d522dda-12b0-571b-868c-ec19d4dbd2e2")}
assert not settings.SANDBOX
p=Profile.objects.get(sandbox=tenant,user__username="bewerber@vj-praesentation.invalid",role="candidate")
assets=Asset.objects.filter(owner__profile__sandbox=tenant,kind__in=["intro","job"])
assert assets.filter(pk__in=keep,state="ready",approved=True).count()==5
assert assets.filter(pk__in=keep,kind="intro").count()==3
assert assets.filter(pk__in=keep,kind="job").count()==2
old=list(assets.exclude(pk__in=keep))
assert all(a.owner.username.endswith("@vj-praesentation.invalid") for a in old)
assert not Job.objects.filter(videos__in=old).exclude(company__sandbox=tenant).exists()
assert not Application.objects.filter(documents__in=old).exclude(candidate__profile__sandbox=tenant,job__company__sandbox=tenant).exists()
before=(Job.objects.filter(company__sandbox=tenant).count(),Application.objects.filter(job__company__sandbox=tenant).count())
oldids={str(a.pk) for a in old}
with transaction.atomic():
    for j in Job.objects.filter(company__sandbox=tenant):
        if any(str(v) in oldids for v in j.video_order):
            j.video_order=[v for v in j.video_order if str(v) not in oldids]
            j.save(update_fields=["video_order"])
    for a in old:
        a.job_set.clear()
        a.application_set.clear()
        a.approved=False
        a.save(update_fields=["approved"])
        Audit.objects.get_or_create(action="asset.demo.superseded",reference=str(a.pk))
    # A candidate cannot discover a vacancy already applied to. Reuse the
    # warehouse clip on another matching vacancy of the SAME fictional firm.
    logistics=assets.get(pk=UUID("4d522dda-12b0-571b-868c-ec19d4dbd2e2"))
    if not Job.objects.filter(company__sandbox=tenant,videos=logistics,suspended=False).exclude(application__candidate=p.user).exists():
        alternative=Job.objects.get(company__sandbox=tenant,company__membership__user=logistics.owner,title="Versandmitarbeiter · Demo")
        assert not Application.objects.filter(job=alternative,candidate=p.user).exists()
        alternative.videos.add(logistics)
        alternative.video_order=[str(logistics.pk)]
        label="KI-generiertes Demovideo – fiktives Beispiel."
        if label not in alternative.description: alternative.description+="\n\n"+label
        alternative.save(update_fields=["video_order","description"])
    eligible=Job.objects.filter(company__sandbox=tenant,videos__pk__in=keep,suspended=False).exclude(application__candidate=p.user)
    Signal.objects.filter(profile=p,job__in=eligible,kind__in=["skip","disinterest"]).delete()
    assert eligible.distinct().count()==2
    assert (Job.objects.filter(company__sandbox=tenant).count(),Application.objects.filter(job__company__sandbox=tenant).count())==before
    assert assets.filter(state="ready",approved=True).count()==5
    assert not Job.objects.filter(company__sandbox=tenant,videos__pk__in=oldids).exists()
    assert not Application.objects.filter(job__company__sandbox=tenant,documents__pk__in=oldids).exists()
# Revoke and detach first, then delete storage and records only for the old demo media.
for a in old:
    delete_files(a.pk,a.file.name,a.file.storage)
    a.delete()
assert set(assets.values_list("pk",flat=True))==keep
print("FLOW_ONLY_OK",len(old),"removed",5,"remaining","jobs/apps preserved",before,flush=True)
for j in eligible.distinct(): print("FLOW_VISIBLE_JOB",j.pk,j.title,flush=True)
