"""Summarize public taxon names and known failure reasons from a restored checkpoint."""
import collections
import json
import os
from pathlib import Path
import re

ROOT = Path(os.environ['RUNNER_TEMP']) / 'pack'
DATA = ROOT / 'outputs/next-phase/country-staging/queue/data'


def name(value):
    value = str(value)
    return value if re.fullmatch(r"[A-Za-z][A-Za-z .()'\-]{0,100}", value) else 'omitted'


def reason(value):
    value = str(value).lower()
    for marker in ('unresolved exact col taxonomy', 'unresolved gbif species',
                   'source taxon id has conflicting names', 'unresolved exact taxa',
                   'canonical taxonomy review missing', 'canonical taxonomy changed',
                   'http 429', 'http 503', 'timed out', 'avilist', 'taxonomy reference'):
        if marker in value:
            return marker
    return 'other'


def main():
    for path in DATA.rglob('portrait-coverage.json'):
        value = json.loads(path.read_bytes())
        counts = {k:v for k,v in value.items() if isinstance(v,int) and not isinstance(v,bool) and re.fullmatch(r'[a-z_]{1,60}',k)}
        print('portrait coverage counts:', json.dumps(counts,sort_keys=True))
    for filename in ('taxonomy-report.json', 'taxonomy-label-review.json', 'taxonomy-unresolved.json', 'report.json'):
        for path in DATA.rglob(filename):
            value = json.loads(path.read_bytes())
            if filename == 'report.json':
                failures = value.get('failures', {})
                if failures:
                    print('stage failures:', collections.Counter(reason(v) for v in failures.values()))
            elif filename == 'taxonomy-report.json':
                errors = value.get('errors', [])
                print('source taxonomy:', len(errors), 'of', value.get('source_species'))
                for item in errors[:40]:
                    print(name(item.get('name')), reason(item.get('error')))
            elif filename == 'taxonomy-label-review.json':
                issues = value.get('blockers', [])
                print('canonical taxonomy:', len(issues), 'issues')
                mapping_path = path.with_name('taxonomy-report.json')
                mappings = json.loads(mapping_path.read_bytes()).get('mappings', []) if mapping_path.exists() else []
                by_id = collections.defaultdict(list)
                for mapping in mappings:
                    key = str(mapping.get('source_key', ''))
                    if re.fullmatch(r'[A-Za-z0-9]{1,16}', key):
                        by_id[mapping.get('species_id')].append(key + ':' + name(mapping.get('source_name')))
                for item in issues[:80]:
                    code = item.get('code', '')
                    if re.fullmatch(r'[a-z_]{1,60}', code):
                        candidates = [name(x) for x in item.get('candidates', [])]
                        print(code, name(item.get('scientific_name', '')), 'source', '; '.join(by_id[item.get('species_id')]), 'candidates', '; '.join(candidates))
            else:
                print('unresolved:', name(value.get('name')), reason(value.get('error')))


if __name__ == '__main__':
    main()
