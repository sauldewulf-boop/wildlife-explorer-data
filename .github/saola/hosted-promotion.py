"""One fixed, read-verified expansion of the hosted production catalogue."""
import base64,concurrent.futures,datetime,hashlib,json,os,re,sys,time,urllib.request,subprocess
from pathlib import Path
ROOT=Path(__file__).parent;WORK=Path(sys.argv[1]);MODE=sys.argv[2];REPO='sauldewulf-boop/wildlife-explorer-data';sys.path.insert(0,'pilot-code/pilot/future/lab/recent');from publish_recent_layer import app_accepts
legacy_key=json.loads(Path('pilot-code/pilot/catalog-trust.json').read_bytes())['public_key'];hosted_key=(ROOT/'main-public-key.txt').read_text().strip()
manifest_bytes=(ROOT/'public-approved-packs.json').read_bytes();assert hashlib.sha256(manifest_bytes).hexdigest()==os.environ['APPROVED_MANIFEST_SHA256'];manifest=json.loads(manifest_bytes);assert manifest and len({p['id'] for p in manifest})==len(manifest);assert all(re.fullmatch(r'[a-z0-9_]+_1y',p['id']) and re.fullmatch(r'[a-f0-9]{64}',p['sha256']) and set(p)=={'id','version','sha256','size_bytes'} for p in manifest)

def api(*args,body=None):
 return json.loads(subprocess.check_output(['gh','api',*args],input=body))

def catalogue(branch,path,key,channel):
 body=api(f'repos/{REPO}/contents/{path}?ref={branch}');return app_accepts(base64.b64decode(body['content']),key,channel,0),body['sha']

def index(c):
 result={p['id']:p for p in c['packs']};assert len(result)==len(c['packs']);return result

def check_remote(entry):
 url=entry['download_url'];assert url.startswith(f'https://github.com/{REPO}/releases/download/') and url.rsplit('/',1)[1]==entry['file_name'];size=entry['size_bytes'];assert 0<size<=1024**3
 digest=hashlib.sha256();read=0
 with urllib.request.urlopen(url,timeout=90) as response:
  while chunk:=response.read(1024*1024):
   digest.update(chunk);read+=len(chunk);assert read<=size
 assert read==size and digest.hexdigest()==entry['sha256'];return entry['id']

def prepare():
 legacy,legacy_sha=catalogue('main','catalog.json',legacy_key,'main');preview,preview_sha=catalogue('preview','catalog.json',legacy_key,'preview');hosted,hosted_sha=catalogue('main','catalog-hosted.json',hosted_key,'main');li,pi,hi=index(legacy),index(preview),index(hosted);entries=[]
 for expected in manifest:
  p=li[expected['id']];assert p==pi[p['id']] and all(p[k]==v for k,v in expected.items()),'Legacy and verified Preview entries differ';assert p['id'] not in hi or hi[p['id']]==p,'Unexpected hosted replacement';entries.append(p)
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
  for name in pool.map(check_remote,entries):print('Archive verified',name)
 candidate=dict(hosted);candidate['packs']=hosted['packs']+[p for p in entries if p['id'] not in hi];day=datetime.date.today().isoformat();assert day>=legacy['updated'] and day>=hosted['updated'];candidate['updated']=day;candidate['catalog_version']=day.replace('-','.')+'.publicpacks'
 (WORK/'payload.json').write_text(json.dumps(candidate,ensure_ascii=False,separators=(',',':')),encoding='utf8');(WORK/'promotion-state.json').write_text(json.dumps({'legacy_sha':legacy_sha,'preview_sha':preview_sha,'hosted_sha':hosted_sha,'hosted':hosted,'expected':candidate}),encoding='utf8')

def publish():
 state=json.loads((WORK/'promotion-state.json').read_bytes());signed=(WORK/'signed.json').read_bytes();candidate=app_accepts(signed,hosted_key,'main',0);assert candidate==state['expected'];legacy,legacy_sha=catalogue('main','catalog.json',legacy_key,'main');preview,preview_sha=catalogue('preview','catalog.json',legacy_key,'preview');hosted,hosted_sha=catalogue('main','catalog-hosted.json',hosted_key,'main');assert (legacy_sha,preview_sha,hosted_sha)==(state['legacy_sha'],state['preview_sha'],state['hosted_sha']) and hosted==state['hosted']
 old=index(hosted);new=index(candidate);assert all(new[k]==v for k,v in old.items()) and set(new)-set(old)=={p['id'] for p in manifest}-set(old)
 body={'message':'Add checked Preview country packs to hosted production catalogue','branch':'main','sha':hosted_sha,'content':base64.b64encode(signed).decode()};api('-X','PUT',f'repos/{REPO}/contents/catalog-hosted.json','--input','-',body=json.dumps(body).encode())
 after,after_sha=catalogue('main','catalog-hosted.json',hosted_key,'main');assert after==candidate and catalogue('main','catalog.json',legacy_key,'main')[1]==legacy_sha and catalogue('preview','catalog.json',legacy_key,'preview')[1]==preview_sha
 url=f'https://raw.githubusercontent.com/{REPO}/main/catalog-hosted.json'
 for delay in (0,5,10,20,35,45,60):
  if delay:time.sleep(delay)
  with urllib.request.urlopen(url+'?readback='+str(time.time_ns()),timeout=45) as response:raw=response.read(2_000_001)
  if app_accepts(raw,hosted_key,'main',0)==after:break
 else:raise ValueError('Hosted raw readback not fresh')
 print('Hosted production catalogue verified:',len(after['packs']),after_sha)

{'prepare':prepare,'publish':publish}[MODE]()


