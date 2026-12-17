import datetime as dt
import json
from pathlib import Path
import sys
from urllib.request import urlopen

pilot = Path(__file__).parent
sys.path.insert(0,str(pilot/'future/lab/recent'))
from publish_recent_layer import app_accepts

root = Path(sys.argv[1])
trust = json.loads((pilot/'catalog-trust.json').read_bytes())['public_key']
hosted = (pilot/'hosted-preview-key.txt').read_text().strip()
since = int((dt.date.today()-dt.timedelta(days=60)).strftime('%Y%m%d'))
if sys.argv[2] == 'prepare':
    with urlopen('https://raw.githubusercontent.com/sauldewulf-boop/wildlife-explorer-data/preview/catalog.json', timeout=60) as response:
        data = app_accepts(response.read(2_000_001),trust,'preview',since)
    (root/'manifest.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
else:
    raw = (root/'preview-signed.json').read_bytes()
    assert app_accepts(raw,hosted,'preview',since) == json.loads((root/'manifest.json').read_bytes())
    for key,channel in ((hosted,'main'),(trust,'preview')):
        try:
            app_accepts(raw,key,channel,since)
        except ValueError:
            continue
        raise AssertionError('Unexpected catalogue trust')
    print('Hosted signature accepted only with the Preview key and channel.')

