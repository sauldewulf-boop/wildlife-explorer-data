"""Read the current Preview catalogue using the same bootstrap and signature rules as Android."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.request import urlopen

pilot = Path(__file__).parent
sys.path.insert(0,str(pilot/'future/lab/recent'))
from publish_recent_layer import app_accepts

def load_preview():
    trust = json.loads((pilot/'catalog-trust.json').read_bytes())
    with urlopen('https://raw.githubusercontent.com/sauldewulf-boop/wildlife-explorer-data/preview/catalog.json', timeout=60) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('Preview catalogue exceeds app limit')
    if sha256(raw).hexdigest() == trust['bootstrap']['preview']:
        return json.loads(raw)
    return app_accepts(raw,trust['public_key'],'preview',0)
