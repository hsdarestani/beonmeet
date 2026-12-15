"""VideoJob presentation tenant. Synthetic content only, scoped by a fixed UUID.
Run with Django shell in the existing API container. To remove, run the same
script with VJ_PRESENTATION_REMOVE=1; never remove other tenants.
"""
import os, io, hashlib, uuid, textwrap
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from django.db import transaction
from django.utils.timezone import now
from django.core.files.base import ContentFile
from django.conf import settings
from jobs.models import (User,Profile,Company,Membership,Job,Asset,Application,Event,
    Communication,Signal,Invitation,Talent,CV,Agreement,ContractTemplate,Choice)
from jobs.asset_store import derivative, delete_files
from jobs.tasks import run
from jobs.serializers import Candidate
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

TENANT=uuid.UUID("a241e65f-d374-49d8-a157-8edc19612155")
DOMAIN="vj-praesentation.invalid"
EMAILS=["arbeitgeber@"+DOMAIN,"bewerber@"+DOMAIN]
HASHES=["pbkdf2_sha256$1000000$40ff05d340e347b4e4f83647$unYuJz6Q9qZFfcHxZPWcRHaEfdrfGapYxdJYuuRc85M=","pbkdf2_sha256$1000000$d713e018328c266192ca3856$E4SBgAzECNW8LUuXXgVzCdVYlclvEmgNXWOszXjcfGE="]
T=now()
def key(s): return uuid.uuid5(TENANT,s)
def tenant_users(): return User.objects.filter(profile__sandbox=TENANT)
def check():
    assert not settings.SANDBOX, "Must use public production mode"
    assert not tenant_users().exclude(username__endswith="@"+DOMAIN).exists()
    assert not Membership.objects.filter(company__sandbox=TENANT).exclude(user__profile__sandbox=TENANT).exists()
    assert not Membership.objects.filter(user__profile__sandbox=TENANT).exclude(company__sandbox=TENANT).exists()
    assert not Application.objects.filter(job__company__sandbox=TENANT).exclude(candidate__profile__sandbox=TENANT).exists()
    assert not Application.objects.filter(candidate__profile__sandbox=TENANT).exclude(job__company__sandbox=TENANT).exists()
check()
if os.environ.get("VJ_PRESENTATION_REMOVE")=="1":
    with transaction.atomic():
        for a in Asset.objects.filter(owner__profile__sandbox=TENANT):
            delete_files(a.pk,a.file.name,a.file.storage)
        Company.objects.filter(sandbox=TENANT).delete()
        tenant_users().delete()
    print("PRESENTATION_REMOVED")
    raise SystemExit
# Seed only our own namespace. Existing prior presentation rows are reused, never public rows.
def account(email,role,profession,city,prefs,password=None):
    u,created=User.objects.get_or_create(username=email,defaults={"email":email,"is_active":True})
    if created:
        if password: u.password=password
        else: u.set_unusable_password()
        u.save(update_fields=["password"])
        Profile.objects.create(user=u,sandbox=TENANT,role=role,adult=True,visibility="visible",
            consent_version="1.0",availability="active",profession=profession,city=city,
            employment="full",preferences=prefs)
    else:
        assert u.email==email and not u.is_staff and not u.is_superuser and u.profile.sandbox==TENANT and u.profile.role==role
        if password: assert u.password==password, "Existing demo password differs"
    return u
def font(size,bold=False):
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if bold else "")+".ttf",size)
palettes=[("#102f49","#00a699"),("#2e2557","#a58bff"),("#173d32","#b7da79"),("#172c54","#52b9f0"),("#492c34","#f1a36d"),("#283744","#f4d078"),("#13434c","#7bdfdd")]
def img_bytes(im):
    f=io.BytesIO();im.save(f,"JPEG",quality=91);return f.getvalue()
def write_derivative(a,name,data):
    storage=a.file.storage; dest=derivative(a.pk,name)
    if not storage.exists(dest):
        assert storage.save(dest,ContentFile(data))==dest
def asset(owner,kind,label):
    a,created=Asset.objects.get_or_create(id=key(label),defaults=dict(owner=owner,kind=kind,state="queued",approved=False))
    assert a.owner_id==owner.pk and a.kind==kind
    return a
def ready(a,duration=0):
    a.state="ready";a.approved=True;a.duration=duration
    a.save(update_fields=["state","approved","duration"])
def logo(owner,name,index):
    a=asset(owner,"logo","logo"+str(index))
    if a.state!="ready":
        bg,accent=palettes[index%len(palettes)]
        im=Image.new("RGB",(360,360),bg);d=ImageDraw.Draw(im)
        d.rounded_rectangle((49,48,311,312),radius=72,outline=accent,width=8)
        initials="".join(w[0] for w in name.split()[:2]).upper()
        d.text((180,156),initials,font=font(100,True),fill="white",anchor="mm")
        d.text((180,252),"DEMO",font=font(23,True),fill=accent,anchor="mm")
        write_derivative(a,"image.jpg",img_bytes(im));ready(a)
    return a
def portrait(owner,i,first,last):
    a=asset(owner,"photo","portrait"+str(i))
    if a.state!="ready":
        bg,accent=palettes[i%len(palettes)]
        im=Image.new("RGB",(400,400),bg);d=ImageDraw.Draw(im)
        # Original illustrated, explicitly synthetic professional portrait.
        skin=["#e6b997","#b87951","#f3cfb7","#946044","#c99068"][i%5]
        hair=["#312821","#a56337","#332c29","#d8b46f","#5a3d31"][i%5]
        d.ellipse((25,18,375,368),fill=accent)
        d.rounded_rectangle((72,267,328,450),radius=80,fill=["#243956","#625468","#e7e3de","#35433b"][i%4])
        d.rectangle((177,232,223,281),fill=skin)
        d.ellipse((124,65,276,248),fill=hair)
        d.rounded_rectangle((137,94,263,247),radius=59,fill=skin)
        d.pieslice((127, sixty:=60,273,195),180,350,fill=hair)
        for x in (173,228):
            d.ellipse((x-5,151,x+5,159),fill="#322b29")
        d.arc((181,175,220,212),10,165,fill="#8a4942",width=3)
        if i%4==0:
            for x in (153,214): d.rounded_rectangle((x,137,x+37,167),radius=8,outline="#333333",width=3)
            d.line((190,148,214,148),fill="#333333",width=3)
        d.rounded_rectangle((14,345,386,388),radius=13,fill=bg)
        d.text((200,366),f"{first} {last} · DEMO",font=font(17,True),fill="white",anchor="mm")
        write_derivative(a,"image.jpg",img_bytes(im));ready(a)
    return a
def document(owner,i,first,last,profession,prefs):
    a=asset(owner,"cv","cv"+str(i))
    if a.state!="ready":
        f=io.BytesIO();p=canvas.Canvas(f,pagesize=(595,842))
        p.setFillColorRGB(.08,.18,.28);p.rect(0,710,595,132,fill=1,stroke=0)
        p.setFillColorRGB(1,1,1);p.setFont("Helvetica-Bold",27);p.drawString(45,775,first+" "+last)
        p.setFont("Helvetica",14);p.drawString(45,746,profession+" | Fiktives Demo-Profil")
        y=665
        for heading,body in [("BERUFSERFAHRUNG",prefs["current"]+" | "+str(prefs["years"])+" Jahre"),("QUALIFIKATION",prefs["education"]),("KOMPETENZEN",", ".join(prefs["skills"])),("SPRACHEN",", ".join(prefs["languages"])),("VERFUEGBARKEIT","Nach Absprache / kurzfristig"),("HINWEIS","Nur zur Demonstration, keine reale Person.")]:
            p.setFillColorRGB(.1,.36,.4);p.setFont("Helvetica-Bold",13);p.drawString(45,y,heading);y-=23
            p.setFillColorRGB(.12,.15,.18);p.setFont("Helvetica",12)
            for ln in textwrap.wrap(body,75): p.drawString(45,y,ln);y-=17
            y-=30
        p.showPage();p.save()
        dest="incoming/"+str(a.pk)+".pdf"
        if not a.file.storage.exists(dest): assert a.file.storage.save(dest,ContentFile(f.getvalue()))==dest
        a.file.name=dest;a.save(update_fields=["file"])
        write_derivative(a,"preview.txt",(first+" "+last+"\n"+profession+"\n"+prefs["education"]).encode());ready(a)
    return a
def card(title,sub,lines,accent,background,label,page):
    im=Image.new("RGB",(360,640),background);d=ImageDraw.Draw(im)
    d.ellipse((237,-70,470,163),fill=accent)
    d.rounded_rectangle((22,25,175,57),radius=14,fill=accent)
    d.text((98,41),label,font=font(13,True),fill=background,anchor="mm")
    d.text((25,108),sub[:30],font=font(16,True),fill=accent)
    y=158
    for ln in textwrap.wrap(title,19):
        d.text((25,y),ln,font=font(29,True),fill="white");y+=35
    y=max(y+35,305)
    for line in lines:
        for ln in textwrap.wrap(line,30):
            d.text((25,y),ln,font=font(18),fill="#e7edf4");y+=25
        y+=11
    d.line((25,565,335,565),fill=accent,width=3)
    d.text((25,582),"VideoJob  /  Fiktive Demo",font=font(16,True),fill="white")
    d.text((335,612),f"0{page} / 02",font=font(12),fill=accent,anchor="ra")
    return im
def clip(owner,label,kind,title,sub,lines,index):
    a=asset(owner,kind,label)
    if a.state=="ready": return a
    bg,accent=palettes[index%len(palettes)]
    with TemporaryDirectory() as td:
        p=Path(td)
        for n,ls in enumerate((lines[:2],lines[2:]),1):
            card(title,sub,ls,accent,bg,"STELLENANGEBOT" if kind=="job" else "VIDEO-LEBENSLAUF",n).save(p/f"{n}.png")
        (p/"list.txt").write_text("file '1.png'\nduration 4\nfile '2.png'\nduration 4\nfile '2.png'\n")
        run("ffmpeg","-v","error","-nostdin","-y","-f","concat","-safe","1","-i",str(p/"list.txt"),
            "-t","8","-vf","fps=24,format=yuv420p","-c:v","libx264","-preset","ultrafast","-threads","1",
            "-g","96","-sc_threshold","0","-f","hls","-hls_time","4","-hls_playlist_type","vod",str(p/"360.m3u8"),timeout=90)
        assert "#EXT-X-ENDLIST" in (p/"360.m3u8").read_text()
        (p/"1.png").unlink();(p/"2.png").unlink();(p/"list.txt").unlink()
        (p/"index.m3u8").write_text("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-STREAM-INF:BANDWIDTH=700000,RESOLUTION=360x640\n360.m3u8\n")
        for path in p.iterdir(): write_derivative(a,path.name,path.read_bytes())
        write_derivative(a,"thumbnail.jpg",img_bytes(card(title,sub,lines[:2],accent,bg,"DEMO",1)))
    ready(a,8);return a

# Each entry is original fictional brand / city / industry / two concrete job roles / specialty / skills.
rows=[
("Elbbrücke Personal","Hamburg","Logistik","Fachkraft Lagerlogistik","Disponent Nahverkehr","Koordiniert regionale Warenflüsse für den norddeutschen Handel",["Warenwirtschaft","Staplerschein","Disposition"]),
("Nordlicht Hafenservice","Hamburg","Logistik","Kommissionierer","Speditionskaufmann","Bündelt nachhaltige Lager- und Transportlösungen",["Inventur","Lagerverwaltung","Tourenplanung"]),
("Morgenhafen Hotel","Bremen","Gastronomie","Rezeptionist","Servicekraft","Betreibt ein modernes Stadthotel mit regionaler Küche",["Gästebetreuung","Reservierung","Service"]),
("Kaffeewerk Spree","Berlin","Gastronomie","Barista","Schichtleitung Café","Führt eine Rösterei mit gemütlichen Nachbarschaftscafés",["Kaffeezubereitung","Kasse","Teamleitung"]),
("Lindenmarkt Handel","Leipzig","Einzelhandel","Verkäufer","Filialassistenz","Verkauft regionale Lebensmittel und Alltagsprodukte",["Beratung","Kasse","Warenpräsentation"]),
("Fjord & Faden","Kiel","Einzelhandel","Modeberater","Visual Merchandiser","Gestaltet langlebige Mode und persönliche Einkaufserlebnisse",["Kundenservice","Verkauf","Warenpräsentation"]),
("Pflegebogen Rhein","Köln","Gesundheit","Pflegefachkraft","Pflegeassistenz","Betreut ältere Menschen in kleinen Wohngruppen",["Pflegedokumentation","Grundpflege","Empathie"]),
("Praxis Sonnental","Düsseldorf","Gesundheit","Medizinische Fachangestellte","Praxisassistenz","Verbindet hausärztliche Versorgung mit Prävention",["Terminplanung","Patientenbetreuung","Praxissoftware"]),
("Spreecode Digital","Berlin","IT","Frontend Entwickler","IT Support Spezialist","Entwickelt barrierearme digitale Dienste für KMU",["JavaScript","Support","Git"]),
("Alpenpixel Systems","München","IT","Softwareentwickler","QA Engineer","Entwickelt sichere Software für die Mobilitätsbranche",["Python","SQL","Testautomatisierung"]),
("Bauwerk Finken","Frankfurt","Bau","Elektroniker","Bauleiter Assistenz","Modernisiert Gebäude mit energieeffizienter Technik",["Elektrotechnik","Baustellenplanung","Arbeitssicherheit"]),
("Mainufer Ausbau","Mainz","Bau","Anlagenmechaniker","Trockenbauer","Realisiert hochwertige Sanierungs- und Ausbauprojekte",["Montage","Handwerk","Qualitätssicherung"]),
("Kontor Klarblick","Hannover","Verwaltung","Bürokaufmann","Sachbearbeitung Personal","Unterstützt Unternehmen mit verlässlichen Büroprozessen",["MS Office","Organisation","Kommunikation"]),
("Rundum Büroservice","Dresden","Verwaltung","Empfangsmitarbeiter","Teamassistenz","Bietet flexible Verwaltung für lokale Betriebe",["Terminplanung","Korrespondenz","Excel"]),
("Westwind Kurier","Dortmund","Logistik","Fahrer Nahverkehr","Logistikkoordinator","Organisiert pünktliche Lieferungen mit kurzen Transportwegen",["Führerschein","Disposition","Kundenservice"])
]
firsts="Lena Jonas Amira Felix Hannah Milan Sofia Noah Emilia Leon Clara Elias Maya Paul Emma Sami Nora Theo Aylin Anton Marie David Julia Luis Yara Finn Sara Emil Alina Oskar Lara Ben Mina Jan Selin Tim Leyla Max Nele Luca".split()
lasts="Winter Lenz Berger Sommer Falk Brandt Weber Stern Seidel Keller Holm Wolf Lind Kern Bach Kühn Stein Blum Roth Ernst Hartmann Vogel Grimm Seitz Braun Fuchs Frank Engel Lang Böhm Graf Hahn Lorenz Schütz Sauer Beck Otto Kraft Breuer Koch".split()
benefits=["Jobticket","Weiterbildung","30 Urlaubstage","Planbare Arbeitszeiten"]
with transaction.atomic():
    employer=account(EMAILS[0],"employer","Recruiting Manager","Hamburg",dict(first_name="Mara",last_name="Neumann (Demo)"),HASHES[0])
    companies=[];jobs=[]
    for i,(name,city,industry,t1,t2,desc,skills) in enumerate(rows):
        c,_=Company.objects.get_or_create(sandbox=TENANT,name=name+" · Demo",defaults=dict(approved=True,description=desc+". Ausschließlich fiktive Demonstrationsdaten.",locations=[city],benefits=benefits))
        owner=employer if i==0 else account(f"firma{i:02}@"+DOMAIN,"employer","Personalreferent",city,dict(first_name="Team",last_name=name))
        Membership.objects.get_or_create(user=owner,company=c,defaults=dict(owner=True))
        c.logo=logo(owner,name,i);c.save(update_fields=["logo"])
        companies.append((c,owner))
        titles=[t1,t2]+(["Schichtleiter Logistik","Versandmitarbeiter","Teamleiter Lager","Kaufmann für Spedition"] if i==0 else [])
        for n,title in enumerate(titles):
            j,_=Job.objects.get_or_create(company=c,title=title+" · Demo",defaults=dict(city=city,country="DE",office=city,
                description=f"Bei {name} verantwortest du als {title} einen wichtigen Teil unseres Teams. Dein Alltag umfasst {', '.join(skills[:2])} und Abstimmung mit Kolleginnen und Kollegen. Wir bieten strukturierte Einarbeitung, faire Arbeitszeiten und Weiterbildung. Bewirb dich mit einem kurzen Profil. Fiktives Stellenangebot, keine echte Beschäftigung.",
                employment="full" if n%3!=1 else "part",industry=industry,experience=n%3,hours=40 if n%3!=1 else 30,shifts=industry in ("Logistik","Gastronomie","Gesundheit"),immediate=True,
                benefits=benefits,salary=32000+i*1350+n*2800,currency="EUR",period="year",expires=T+timedelta(days=90)))
            jobs.append((j,owner,i,n))
    candidates=[]
    for i,(first,last) in enumerate(zip(firsts,lasts)):
        idx=0 if i==0 else (i-1)%15
        name,city,industry,job1,job2,desc,skills=rows[idx]
        profession=job1 if i%2==0 else job2
        prefs=dict(first_name=first,last_name=last+" (Demo)",current=profession+" bei einem regionalen Betrieb",years=2+i%9,education="Abgeschlossene Berufsausbildung im Bereich "+industry,training="Fortbildung: "+skills[0],skills=skills,languages=["Deutsch","Englisch"],cities=[city,"Hamburg"],permits=["DE"],hours=40,start=(T+timedelta(days=i%14)).date().isoformat(),salary=33000+i%10*1400,currency="EUR",period="year",cv=f"{first} {last}: {2+i%9} Jahre Erfahrung in {industry}. Schwerpunkte: {', '.join(skills)}. Zuverlässig und teamorientiert. Fiktiver Lebenslauf.")
        u=account(EMAILS[1] if i==0 else f"talent{i:02}@"+DOMAIN,"candidate",profession,city,prefs,HASHES[1] if i==0 else None)
        a=portrait(u,i,first,last);cv=document(u,i,first,last,profession,prefs)
        CV.objects.get_or_create(candidate=u.profile,title="Lebenslauf · Demo",defaults=dict(body=prefs["cv"],approved=True))
        candidates.append((u,a,cv))
    # Seed actual recruitment state and historic status records without emitting signals or mail.
    apps=[]
    stages=["match","interview_scheduled","interview_completed","shortlist","offer","review","submitted","viewed","negotiation","interview_scheduled","interview_completed","match","review","shortlist","submitted","interview_scheduled","interview_completed","match","offer","review","viewed","submitted","shortlist","match","rejected"]
    for k in range(40):
        ci=k if k<35 else 0
        ji=(k%6) if k<35 else 6+(k-35)*2
        u,photo,cv=candidates[ci];j,owner,_,_=jobs[ji];status=stages[k%len(stages)]
        if k in (0,1,2,3,4,5,6,7,8,9,35,36): status=["interview_scheduled","interview_scheduled","interview_completed","interview_scheduled","interview_completed","interview_scheduled","interview_completed","interview_scheduled","interview_scheduled","interview_completed","interview_scheduled","interview_completed"][(list((0,1,2,3,4,5,6,7,8,9,35,36))).index(k)]
        a,created=Application.objects.get_or_create(job=j,candidate=u,defaults=dict(anonymous=False,snapshot=dict(profession=u.profile.profession,city=u.profile.city,employment=u.profile.employment,email=u.email,application_questions=[],preferences=u.profile.preferences),message=f"Guten Tag, ich interessiere mich für die Stelle {j.title.replace(' · Demo','')}. Meine Erfahrung und meine flexible Verfügbarkeit bringe ich gerne in Ihr Team ein.",status=status))
        if created:
            a.documents.add(photo,cv)
            for stage in dict.fromkeys(["submitted","viewed",status]):
                Event.objects.create(application=a,status=stage)
        apps.append((a,owner))
        if k<15 or k>=35:
            for author,msg in [(owner,"Guten Tag! Vielen Dank für Ihre Bewerbung. Ihre Berufserfahrung passt gut zu unserem Bedarf. Wann können wir uns kennenlernen?"),(u,"Vielen Dank für die Rückmeldung! Ich könnte gerne vormittags sprechen und freue mich auf weitere Informationen."),(owner,"Sehr gerne. Wir besprechen den Einstieg, die Einarbeitung und Ihre Fragen im Gespräch.")]:
                Communication.objects.get_or_create(application=a,author=author,kind="chat",text=msg)
        if k<10 or k in (35,36):
            past=status=="interview_completed"
            start=T+timedelta(days=(-12+k%6 if past else 1+k%7),hours=k%5)
            Communication.objects.get_or_create(application=a,author=owner,kind="interview",text="Kennenlerngespräch · Demo",defaults=dict(starts=start,ends=start+timedelta(minutes=30),accepted=True,meeting="video",host=owner))
        if k in (4,8,18,37):
            terms="DEMO – KEIN RECHTSWIRKSAMER VERTRAG\nMusterangebot: "+j.title+"\nVergütung: "+str(j.salary)+" EUR brutto/Jahr\nArbeitszeit: "+str(j.hours)+" Stunden/Woche\nStart nach Absprache. Dieses Dokument dient ausschließlich der Produktpräsentation."
            Agreement.objects.get_or_create(reference=key("agreement"+str(k)),defaults=dict(application=a,author=owner,terms=terms,digest=hashlib.sha256(terms.encode()).hexdigest(),delivered=T))
    main=candidates[0][0]
    for i,(u,_,_) in enumerate(candidates):
        seen=[jobs[(i*3+n)%len(jobs)][0] for n in range(6)]
        for j in seen:
            Signal.objects.get_or_create(profile=u.profile,job=j,kind="view")
            Signal.objects.get_or_create(profile=u.profile,job=j,kind="play")
        if i<12: Talent.objects.get_or_create(candidate=u.profile,company=companies[0][0])
    for j,_,_,_ in jobs[17:27]:
        Signal.objects.get_or_create(profile=main.profile,job=j,kind="save",defaults=dict(folder="Interessante Stellen"))
        Signal.objects.get_or_create(profile=main.profile,job=j,kind="like")
    for c,_ in companies[1:6]: main.profile.following.add(c)
    Invitation.objects.get_or_create(job=jobs[-1][0],candidate=main)
    ContractTemplate.objects.get_or_create(company=companies[0][0],country="DE",title="Mustervertrag · Demo",defaults=dict(body="Ausschließlich fiktives Muster: Tätigkeit, Vergütung, Arbeitszeit und Eintritt nach Absprache. Kein rechtswirksamer Vertrag."))
    check()
print("PRESENTATION_RECORDS",len(companies),len(candidates),len(jobs),len(apps),flush=True)
# Produce original, role-specific synthetic video stories. One encoder thread,
# bounded small assets, isolated object paths. No public uploads or external providers.
for i,(j,owner,idx,n) in enumerate(jobs):
    if i>=24: break
    title=j.title.replace(" · Demo","")
    a=clip(owner,"job-video"+str(i),"job",title,j.company.name.replace(" · Demo",""),
       [j.city+" | "+str(j.hours)+" Std./Woche",f"{j.salary:,} EUR brutto/Jahr".replace(",","."),"Strukturierte Einarbeitung","Jetzt Profil entdecken"],i)
    j.videos.add(a)
    j.video_order=[str(a.pk)];j.save(update_fields=["video_order"])
    print("PRESENTATION_JOB_VIDEO",i+1,flush=True)
for i in [0,1,2,3,4,5,6,7,8,9]:
    u,_,_=candidates[i];p=u.profile
    a=clip(u,"intro-video"+str(i),"intro",p.preferences["first_name"]+" "+p.preferences["last_name"].replace(" (Demo)",""),p.profession,
      [str(p.preferences["years"])+" Jahre Berufserfahrung",", ".join(p.preferences["skills"][:2]),p.city+" | kurzfristig verfügbar","Ich freue mich auf ein Kennenlernen!"],i)
    for app in Application.objects.filter(candidate=u,job__company__sandbox=TENANT): app.documents.add(a)
    print("PRESENTATION_INTRO_VIDEO",i+1,flush=True)
check()
print("PRESENTATION_READY",Company.objects.filter(sandbox=TENANT).count(),Profile.objects.filter(sandbox=TENANT,role="candidate").count(),Job.objects.filter(company__sandbox=TENANT).count(),Application.objects.filter(job__company__sandbox=TENANT).count(),Asset.objects.filter(owner__profile__sandbox=TENANT,kind__in=["intro","job"],state="ready",approved=True).count(),Communication.objects.filter(application__job__company__sandbox=TENANT,kind="interview").count(),flush=True)
