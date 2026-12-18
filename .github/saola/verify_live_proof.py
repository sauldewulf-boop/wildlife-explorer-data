import json
from pathlib import Path
import sys
from urllib.request import urlopen

pilot=Path('pilot-code/pilot')
sys.path.insert(0,str(pilot/'future/lab/recent'))
from publish_recent_layer import app_accepts

root=Path(sys.argv[1])
trust=json.loads((pilot/'catalog-trust.json').read_bytes())['public_key']
live=(Path(__file__).parent/'main-public-key.txt').read_text().strip()
preview=(pilot/'hosted-preview-key.txt').read_text().strip()
if sys.argv[2]=='prepare':
    with urlopen('https://raw.githubusercontent.com/sauldewulf-boop/wildlife-explorer-data/main/catalog.json',timeout=30) as f:
        data=app_accepts(f.read(2_000_001),trust,'main',0)
    (root/'payload.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
else:
    raw=(root/'signed.json').read_bytes()
    assert app_accepts(raw,live,'main',0)==json.loads((root/'payload.json').read_bytes())
    for key,channel in ((live,'preview'),(preview,'main'),(trust,'main')):
        try:
            app_accepts(raw,key,channel,0)
        except ValueError:
            continue
        raise AssertionError('Unexpected acceptance of hosted live signature')
    print('Hosted live signature verified. Preview and previous trust configurations rejected it.')
