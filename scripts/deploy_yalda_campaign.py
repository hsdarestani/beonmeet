"""One-time guarded Yalda campaign deployment and announcement."""
import json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen

root = Path("/opt/beonmeet")
os.chdir(root)
release = sys.argv[1]
base = "57126953f490c88e91be301d9c7ff33a5738ab87"
files = ["billing_policy.py","i18n.py","landing_page.py","admin_panel.py","main.py"]
backup = Path(tempfile.mkdtemp(prefix=".yalda-source-", dir=root))
os.chmod(backup, 0o700)

def health():
    with urlopen("http://127.0.0.1:8109/health",timeout=8) as r:
        return json.load(r)

def idle():
    h=health()
    assert h["ok"] and not any(h[k] for k in ("free_queue","premium_queue","active_delivery_jobs","pending_delivery_jobs","active_recording_jobs")), "Production busy"
    for port in (9124,9126,9132,9133,9134,9135):
        with urlopen(f"http://127.0.0.1:{port}/capacity", timeout=5) as r:
            d=json.load(r)
        assert int((d.get("data") or d)["runningJobs"]) == 0, "Recorder busy"

def blob(rev,name):
    return subprocess.check_output(["git","show",rev+":app/"+name])

def install(src,dst):
    with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as f:
        f.write(src.read_bytes())
    os.chmod(f.name,0o644)
    os.replace(f.name,dst)

for name in files:
    live=root/"app"/name
    before=backup/(name+".before")
    old=backup/(name+".base")
    new=backup/(name+".new")
    shutil.copy2(live,before)
    old.write_bytes(blob(base,name))
    new.write_bytes(blob(release,name))
    if before.read_bytes()!=new.read_bytes():
        new.write_bytes(subprocess.check_output(["git","merge-file","-p",str(before),str(old),str(new)]))
    compile(new.read_bytes(),name,"exec")

idle()
changed=[]
try:
    for name in files:
        install(backup/(name+".new"),root/"app"/name)
        changed.append(name)
    idle()
    subprocess.run(["systemctl","restart","beonmeet-controller"],check=True)
    for _ in range(30):
        try:
            if health()["ok"]: break
        except OSError: pass
        time.sleep(2)
    else: raise RuntimeError("Controller not healthy")
    for path, markers in (("/",("۱۴۹٬۰۰۰","۲۴۹٬۰۰۰","۴۹۹٬۰۰۰","۵ دی")),("/en",("149,000","249,000","499,000","26 December"))):
        with urlopen("http://127.0.0.1:8109"+path,timeout=8) as r:
            page=r.read().decode()
        assert all(m in page for m in markers), "Live landing price mismatch"
except Exception:
    for name in changed:
        install(backup/(name+".before"),root/"app"/name)
    if changed:
        subprocess.run(["systemctl","restart","beonmeet-controller"],check=True)
    raise
print("YALDA_LIVE_PRICES_VERIFIED",flush=True)

# Run the broadcast using the actual service environment without printing secrets.
pid=subprocess.check_output(["systemctl","show","beonmeet-controller","--property=MainPID","--value"],text=True).strip()
assert int(pid)>0
env=dict(os.environ)
for item in Path("/proc/"+pid+"/environ").read_bytes().split(b"\0"):
    if b"=" in item:
        k,v=item.split(b"=",1)
        env[os.fsdecode(k)]=os.fsdecode(v)
env["PYTHONPATH"]=str(root/"app")
broadcast=backup/"broadcast.py"
broadcast.write_bytes(subprocess.check_output(["git","show",release+":scripts/yalda_broadcast.py"]))
subprocess.run([str(root/".venv/bin/python"),str(broadcast)],env=env,check=True)
