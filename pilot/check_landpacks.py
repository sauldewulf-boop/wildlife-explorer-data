import datetime as dt
import hashlib
from pathlib import Path
import shutil
import sqlite3
import sys
from urllib.request import urlopen
import zipfile

pilot = Path(__file__).parent
sys.path.insert(0,str(pilot/'future/lab/recent'))
from preview_reader import load_preview
from planning import select_night

root = Path(sys.argv[1])
manifest = load_preview()
rows = {p['id']:p for p in manifest['packs']}
plan = dict(started=[],jobs={key:dict(state='queued') for key in rows})
today = dt.date.today()
attempted = set()
for offset in range(60):
    now = today + dt.timedelta(days=offset)
    due = select_night(now,plan,rows,root)
    assert len(due) <= min(4,(len(rows)+59)//60)
    assert sum(rows[k]['size_bytes'] >= 100_000_000 for k in due) <= 1
    for key in due:
        attempted.add(key)
        plan['jobs'][key].update(state='verified',last=now.isoformat())
assert attempted == set(rows)
print(f'Tested staged planning for {len(rows)} signed catalogue entries')

pack = rows['ge_1y']
archive = root/'country.zip'
url = pack['download_url']
assert url.startswith('https://github.com/sauldewulf-boop/wildlife-explorer-data/releases/download/')
with urlopen(url,timeout=90) as response, archive.open('wb') as out:
    shutil.copyfileobj(response,out)
with archive.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest() == pack['sha256']
db = root/'country.db'
with zipfile.ZipFile(archive) as z, z.open(pack['id']+'.sqlite3') as src, db.open('wb') as out:
    shutil.copyfileobj(src,out)
with db.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest() == pack['sqlite_sha256']
with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
    assert conn.execute('PRAGMA quick_check').fetchone() == ('ok',)
    assert conn.execute('SELECT count(*) FROM observations').fetchone()[0] > 0
print('Downloaded and checked published Georgia archive on the runner.')

