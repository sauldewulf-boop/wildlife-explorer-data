from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).parent/'future/lab/recent'))
from publish_recent_layer import validate_archive

root = Path(sys.argv[1])
expected = int(sys.argv[2]) if len(sys.argv)>2 else 1
manifest = json.loads((root/'manifest.json').read_bytes())
layers = manifest['layers']
assert len(layers) == expected
assert len({entry['country'] for entry in layers}) == expected
for entry in layers:
    assert entry['kind'] == 'full'
    data = (root/entry['file_name']).read_bytes()
    assert sha256(data).hexdigest() == entry['sha256']
    validate_archive(data,entry,manifest)
assert sum(entry['record_count'] for entry in layers) > 0
print(f"Verified {expected} recent layers with {sum(entry['record_count'] for entry in layers)} observations")

