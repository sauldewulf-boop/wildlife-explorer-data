"""Apply only this committed taxonomy update to the authenticated runner runtime."""
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(sys.argv[1]).resolve()
PATCH=Path(__file__).with_name('taxonomy-upgrade.json')
ALLOWED={'future/pipeline/canonical_taxonomy.py','future/pipeline/national_source.py',
         'future/pipeline/source_concepts.py','future/pipeline/regional_taxonomy_gate.py','future/pipeline/legacy_scope_review.py','future/pipeline/ebird_recent.py'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


files=json.loads(PATCH.read_bytes())['files']
if set(files)!=ALLOWED:
    raise ValueError('Unexpected taxonomy upgrade scope')
results={}
for name, record in files.items():
    path=(ROOT/name).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError('Unexpected taxonomy runtime location')
    original=b'' if record['new'] and not path.exists() else path.read_bytes()
    if digest(original)!=record['base_sha256']:
        raise ValueError(f'Unexpected authenticated runtime source: {name}')
    lines=original.decode('utf-8').splitlines(keepends=True)
    for change in reversed(record['changes']):
        lines[change['start']:change['end']]=change['lines']
    updated=''.join(lines).encode('utf-8')
    if digest(updated)!=record['target_sha256']:
        raise ValueError(f'Taxonomy upgrade checksum mismatch: {name}')
    results[path]=updated
for path, data in results.items():
    path.write_bytes(data)
print('Pinned taxonomy source upgrade verified',flush=True)
