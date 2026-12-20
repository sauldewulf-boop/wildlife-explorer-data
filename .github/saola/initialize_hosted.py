"""Initialize the independent v96 catalogue once, using the current signed public data."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen

sys.path.insert(0, 'pilot-code/pilot/future/lab/recent')
from publish_recent_layer import app_accepts

ROOT = Path(__file__).parent
REPO = 'sauldewulf-boop/wildlife-explorer-data'
RAW = f'https://raw.githubusercontent.com/{REPO}/main/'
PATH = 'catalog-hosted.json'
LEGACY = json.loads(Path('pilot-code/pilot/catalog-trust.json').read_bytes())['public_key']
HOSTED = (ROOT / 'main-public-key.txt').read_text().strip()


def gh(*args, body=None):
    raw = subprocess.check_output(['gh', 'api', *args], input=body)
    return json.loads(raw)


def checked(entry, size_limit):
    url = entry['download_url']
    prefix = f'https://github.com/{REPO}/releases/download/'
    if not url.startswith(prefix) or url.rsplit('/', 1)[-1] != entry['file_name']:
        raise ValueError('Unexpected public archive address')
    size = int(entry['size_bytes'])
    if not 0 < size <= size_limit:
        raise ValueError('Unexpected archive size')
    sha = hashlib.sha256()
    total = 0
    with urlopen(url, timeout=90) as response:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > size:
                raise ValueError('Unexpected archive length')
            sha.update(chunk)
    if total != size or sha.hexdigest() != entry['sha256']:
        raise ValueError('Public archive failed readback')


def verify(work, create):
    legacy_bytes = Path('catalog.json').read_bytes()
    baseline = app_accepts(legacy_bytes, LEGACY, 'main', 0)
    signed = (work / 'signed.json').read_bytes()
    candidate = app_accepts(signed, HOSTED, 'main', 0)
    if candidate != baseline:
        raise ValueError('Bootstrap must preserve the complete legacy payload')
    if len(candidate['packs']) == 0:
        raise ValueError('Empty legacy catalogue')
    countries = {pack['country_code'] for pack in candidate['packs']}
    if {r['country'] for r in candidate['recent_layers'] if r['kind'] == 'full'} != countries:
        raise ValueError('Incomplete recent layer coverage')
    for layer in candidate['recent_layers']:
        checked(layer, 64 * 1024 * 1024)
    georgia = next(row for row in candidate['packs'] if row['country_code'] == 'GE')
    checked(georgia, 1024 ** 3)
    print(f"Checked {len(countries)} countries, all weekly assets and the Georgia pack")
    if not create:
        return
    latest = gh(f'repos/{REPO}/contents/catalog.json?ref=main')
    if base64.b64decode(latest['content']) != legacy_bytes:
        raise ValueError('Legacy catalogue advanced. Repeat initialization.')
    if not Path(PATH).exists():
        # No sha: GitHub refuses to replace an existing file.
        body = dict(message='Initialize independent signed catalogue for build 96', branch='main',
                    content=base64.b64encode(signed).decode('ascii'))
        gh('-X', 'PUT', f'repos/{REPO}/contents/{PATH}', '--input', '-', body=json.dumps(body).encode())
    for delay in (0, 5, 15, 30, 45, 60):
        time.sleep(delay)
        try:
            with urlopen(RAW + PATH + f'?readback={time.time_ns()}', timeout=30) as response:
                raw = response.read(2_000_001)
        except OSError:
            continue
        if raw == signed and app_accepts(raw, HOSTED, 'main', 0) == baseline:
            break
    else:
        raise ValueError('Hosted readback could not be verified')
    if gh(f'repos/{REPO}/contents/catalog.json?ref=main')['sha'] != latest['sha']:
        raise ValueError('The legacy file changed during initialization')
    print('Hosted and legacy catalogues verified independently, identical payloads.')


if __name__ == '__main__':
    verify(Path(sys.argv[1]), sys.argv[2] == 'seed')
