"""Reproducible, offline runtime assets. Build in CI only. No user-provided text."""
import hashlib, json, os, re, subprocess, sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'public' / 'sound'
OUT.mkdir(exist_ok=True)
CACHE = Path(os.getenv('SOURCES', HERE / 'sources'))
CACHE.mkdir(exist_ok=True)
MODEL = 'https://huggingface.co/rhasspy/piper-voices/resolve/c6f97394e50f7b497d4c739188a49a0f1b532767/fa/fa_IR/reza_ibrahim/medium/fa_IR-reza_ibrahim-medium.onnx'
SOURCES = [
 ('3/3d/Rain.ogg','c34d12243125c28f09426c076019f8321b602347a8564c38be771cb997c1a152',0,10),
 ('1/1f/Waves.ogg','8015cbcf2e8016ccdcaab103342cc53c105f2592e29c0fa754285c9b54bfaaba',26,180),
 ('3/32/Fire_Crackle.wav','1249cb19c1cf693eccbb5e05671f15c7df5c62cbcf04162696d75183e57b0b37',1,28),
 ('a/a2/Complete_train_ride_4_minutes.ogg','f97d0ed990b7024faf5935438fea5e682cd47aed2e765371fb5a618776e0aff3',54,112),
 ('3/3f/Nightingale_wind_crickets_-_cut.ogg','e14086400e5c7b11130dc5150923b2ddead93e9c2f1455b89a5e6fd34d577866',92,180)
]
def source(url, name, sha):
    p=CACHE/name
    if not p.exists():
        subprocess.run(['curl','-fsSL','--retry','4',url,'-o',str(p)],check=True)
    if hashlib.sha256(p.read_bytes()).hexdigest()!=sha:
        raise ValueError(name)
    return p

def duration(p):
    return float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(p)]))

def encode(part, raw, rate, stereo=False, voice=False):
    path=OUT/(part+'.mp3')
    filters='highpass=f=65,lowpass=f=9400,' + ('acompressor=threshold=0.16:ratio=2:attack=20:release=280,volume=1.1' if voice else 'alimiter=limit=0.78:level=false')
    subprocess.run(['ffmpeg','-loglevel','error','-y','-f','s16le','-ar',str(rate),'-ac',str(1+int(stereo)),'-i','-',
        '-af',filters,'-c:a','libmp3lame','-b:a','96k' if stereo else '64k','-map_metadata','-1',str(path)],input=raw,check=True)
    print(part, duration(path),flush=True)

def landscape(i):
    sr=24000
    rng=np.random.default_rng(216+i)
    if i<5:
        url,sha,start,secs=SOURCES[i]
        p=source('https://upload.wikimedia.org/wikipedia/commons/'+url,url.split('/')[-1],sha)
        cmd=['ffmpeg','-loglevel','error','-i',str(p),'-ss',str(start),'-t',str(secs),'-map','0:a:0','-ar',str(sr),'-ac','2','-af','highpass=f=55,lowpass=f=7200,dynaudnorm=f=400:g=17:p=0.45:m=8','-f','f32le','-']
        x=np.frombuffer(subprocess.check_output(cmd),'<f4').reshape(-1,2).copy()
        if i in (0,2):
            # Layer offset grains from actual rain / fire with varying lengths and equal-power overlaps.
            y=np.zeros((sr*127,2),'f')
            for layer in range(3 if not i else 1):
                at=0
                while at<len(y):
                    size=int(sr*rng.uniform(5,9 if not i else 22))
                    begin=rng.integers(len(x)-size)
                    z=x[begin:begin+size].copy()
                    phase=np.linspace(0,np.pi/2,sr*2)[:,None]
                    z[:2*sr]*=np.sin(phase)
                    z[-2*sr:]*=np.cos(phase)
                    y[at:at+size]+=z[:len(y)-at]*rng.uniform(.7,1)
                    at+=size-sr*2
            x=y[sr*3:]
    else:
        t=np.arange(sr*154)/sr
        def wave(f):return np.sin(2*np.pi*t*f)
        def bed(cut):
            a=np.abs(np.fft.rfftfreq(len(t),1/sr))
            return np.fft.irfft(np.fft.rfft(rng.standard_normal(len(t)))/(1+(a/cut)**2))
        if i==5:
            z=bed(410)*(.6+.2*wave(.037)+.17*wave(.061)+.08*wave(.117))
        elif i==6:
            z=bed(790)+.049*wave(98.4)+.011*wave(196.9)+.06*bed(3100)
        else:
            z=bed(160)*.03
            for j in range(27):
                f=rng.choice([146.83,220,293.66,329.63,369.99,440,587.33])
                env=np.maximum(0,1-abs(t-j*6)/12)**2
                z+=(wave(f)+.38*wave(f*1.0018)+.12*wave(f*2))*env*.1
        x=np.stack((z+bed(750)*.055,z+bed(780)*.055),1)
    if len(x)<sr*70:raise ValueError('short bed')
    # Rotate the crossfaded end into the start. First & last samples are adjacent in original recording.
    k=sr*4
    a=np.linspace(0,np.pi/2,k)[:,None]
    x[:k]=x[:k]*np.sin(a)+x[-k:]*np.cos(a)
    x=x[:-k]
    x=np.tanh(x*(.112/np.sqrt((x*x).mean())))
    encode('b'+str(i),(x*30000).astype('<i2').tobytes(),sr,True)
    
def setup():
    import onnxruntime as rt
    rt.disable_telemetry_events()
    from piper_tts import PiperVoice
    global voice
    old=rt.SessionOptions
    def opts():
        o=old()
        o.intra_op_num_threads=2
        o.inter_op_num_threads=1
        return o
    rt.SessionOptions=opts
    voice=PiperVoice.load(CACHE/'reza.onnx')

def narrate(row):
    from piper_tts import SynthesisConfig
    part,kind,title,art,premium,body=row
    if kind=='story':part='tale'+part[1:]
    f=OUT/(part+'.mp3')
    if f.exists() and os.environ.get('REUSE'):return
    story=kind=='story'
    audio=bytearray()
    cfg=SynthesisConfig(length_scale=1.44 if story else 1.28, noise_scale=.45,noise_w_scale=.29)
    def rest(seconds):audio.extend(bytes(int(22050*seconds)*2))
    rest(.45)
    for paragraph in [title]+body.split('\n'):
        for sentence in re.split(r'(?<=[.!؟])\s+',paragraph.strip()):
            if not sentence:continue
            for chunk in voice.synthesize(sentence,cfg):
                audio.extend(chunk.audio_int16_bytes)
            rest(1.65 if story else 2.5)
        rest(2.4 if story else 2 if paragraph==title else 11 if kind=='scan' else 8)
    encode(part,bytes(audio),22050,False,True)

def rows():
    rows=[]
    for src in sorted(HERE.glob('*.fa')):
        for block in src.read_text().strip().split('\n\n'):
            fields,body=block.split('\n',1)
            part,kind,title,art,pro=fields.split('|')
            if kind=='story':
                chapter=HERE/'chapters'/(part+'.txt')
                if chapter.is_file():body+='\n'+chapter.read_text().strip()
            rows.append((part,kind,title,int(art),pro=='1',body))
    return rows

if __name__=='__main__':
    data=rows()
    if 'beds' in sys.argv:
        with ProcessPoolExecutor(2) as pool:list(pool.map(landscape,range(8)))
    if 'voice' in sys.argv or 'prepare' in sys.argv:
        source(MODEL,'reza.onnx','2651a4faf8cd2ccc3c66d2bfee165a3513e7ad65aabea99773bb756aab7b51ec')
        source(MODEL+'.json','reza.onnx.json','cf082030ba08b2fa75feab74fdcd924f3a3d17e48dbfd4a47b56db645245a6ad')
    if 'voice' in sys.argv:
        if [r.split(':')[0].strip() for r in Path('/proc/net/dev').read_text().splitlines()[2:]]!=['lo']:
            raise RuntimeError('Voice rendering requires a loopback-only network namespace')
        with ProcessPoolExecutor(int(os.getenv('WORKERS',2)),initializer=setup) as pool:list(pool.map(narrate,[r for r in data if not os.getenv('ONLY') or r[0] in os.environ['ONLY'].split(',')]))
    if 'index' in sys.argv:
        assert len(data)==40 and len(set(r[0] for r in data))==40
        catalog=[]
        for i,title in enumerate(['باران','موج','آتش','قطار','جنگل','باد','کولر','موسیقی']):
            data.append(('b'+str(i),'bed',title,[1,3,0,0,1,2,0,2][i],False,''))
        for part,kind,title,art,pro,body in data:
            f=OUT/(('tale'+part[1:] if kind=='story' else part)+'.mp3')
            sec=duration(f)
            assert sec>(1200 if kind=='story' else 45) and f.stat().st_size>10000
            if kind=='story':
                assert len(body.split())>=1850 and sec<2700
                measure=subprocess.run(['ffmpeg','-hide_banner','-nostats','-xerror','-i',str(f),
                    '-af','silencedetect=n=-48dB:d=1.5','-f','null','-'],capture_output=True,check=True)
                quiet=sum(map(float,re.findall(r'silence_duration: ([0-9.]+)',measure.stderr.decode())))
                print(f'{part}: {sec:.2f} seconds including pauses, {sec-quiet:.2f} excluding long quiet intervals')
                assert sec-quiet>=1200
            catalog.append(dict(id=part,kind=kind,title=title,art=art,pro=pro,text=body,seconds=sec,bytes=f.stat().st_size,audio='/sound/'+f.name,voice='' if kind=='bed' else 'm'))
        (OUT.parent/'catalog.json').write_text(json.dumps(catalog,ensure_ascii=False))
