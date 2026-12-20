"""Verify the released base catalog in a disposable directory and create a local QA bundle."""
import hashlib, json, re, subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen
ORIGIN='https://sleep.smarbiz.sbs'
def fetch(path):
    with urlopen(ORIGIN+path,timeout=90) as r:
        return r.read()
def check(item):
    path=item['audio']
    assert re.fullmatch('/sound/[a-z]+[0-9]+[.]mp3',path)
    data=fetch(path)
    assert len(data)==item['bytes']
    file=root/path.lstrip('/')
    file.write_bytes(data)
    seconds=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',file]))
    assert abs(seconds-item['seconds'])<0.08
    cmd=['ffmpeg','-hide_banner','-nostats','-xerror','-i',file,'-af','silencedetect=n=-48dB:d=1.5','-f','null','-']
    details=subprocess.run(cmd,capture_output=True,check=True).stderr.decode()
    gaps=[float(x) for x in re.findall(r'silence_duration: ([0-9.]+)',details)]
    if item['kind']=='story':
        assert 1200<=seconds-sum(gaps)<=seconds<=2700
    return [item['id'],seconds,max(gaps+[0]),sum(gaps),hashlib.sha256(data).hexdigest()]
if __name__=='__main__':
    root=Path(sys.argv[1])
    root.mkdir(exist_ok=True,parents=True)
    (root/'sound').mkdir(exist_ok=True)
    body=fetch('/catalog.json')
    catalog=json.loads(body)
    assert len(catalog)==48
    with ThreadPoolExecutor(3) as pool:
        result=list(pool.map(check,catalog))
    assert len(set(t[-1] for t in result))==48
    (root/'catalog.json').write_bytes(body)
    (root/'measurements.json').write_text(json.dumps(result))
    print('All 48 tracks decoded and checked. Columns: ID, seconds, longest quiet interval, total quiet intervals, SHA-256.')
