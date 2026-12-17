from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).parent/'future/lab/recent'))
sys.path.insert(0,str(Path(__file__).parent/'future/pipeline'))
from publish_recent_layer import validate_archive

root = Path(sys.argv[1])
manifest = json.loads((root/'manifest.json').read_bytes())
files = list(root.glob('recent_jo_full.bin.zip'))
assert len(files) == 1
entry = next(e for e in manifest['layers'] if e['file_name'] == files[0].name)
data = files[0].read_bytes()
assert sha256(data).hexdigest() == entry['sha256']
assert entry['record_count'] > 0
validate_archive(data,entry,manifest)
print(f"Verified Jordan layer with {entry['record_count']} observations")

