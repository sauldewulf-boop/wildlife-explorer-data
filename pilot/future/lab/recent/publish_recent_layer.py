"""Publish one weekly recent-observation build (future/lab/RECENT_LAYER.md, "Weekly publishing").

Steps, all checked:
1. GitHub release `recent-<through>` with the zips of the build (created once; existing assets must match).
2. Every asset is downloaded again and checked against the catalogue entry (size and SHA-256).
3. The live main catalogue is authenticated, then only `recent_layers`, `catalog_version` and
   `updated` change; packs and every other key must stay byte-for-byte equal as JSON.
4. The candidate is signed with the CNG catalogue key (catalog_auth.py) and verified twice: by the
   pipeline verifier and by an independent re-implementation of the app's PackSecurity/CatalogFreshness.
5. Only with --publish: PUT with optimistic concurrency, then the raw file is fetched and compared.

    python future/lab/recent/publish_recent_layer.py outputs/lab/recent/<through>            # dry run
    python future/lab/recent/publish_recent_layer.py outputs/lab/recent/<through> --publish
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'future/pipeline'))
from catalog_auth import authenticated, signature  # noqa: E402

REPO = 'sauldewulf-boop/wildlife-explorer-data'
RAW = f'https://raw.githubusercontent.com/{REPO}/main/catalog.json'
TRUST = ROOT / 'future/preview/catalog-trust.json'
UA = {'User-Agent': 'saola-recent-publisher'}
HEADER = re.compile(rb'^\{"_saola_signature":"([A-Za-z0-9+/=]+)",')
VERSION_DAY = re.compile(r'^(\d{4})\.(\d{2})\.(\d{2})(?:\.|$)')
FILE_NAME = re.compile(r'recent_([a-z]{2})_(full|delta)\.bin\.zip')


def gh(*args, input_bytes=None):
    return subprocess.run(['gh', *args], check=True, capture_output=True, input=input_bytes).stdout


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
        return r.read()


def der_rsa_public(spki_b64):
    """(n, e) from a SubjectPublicKeyInfo, enough DER for an RSA key."""
    data = base64.b64decode(spki_b64)

    def tlv(buf, i):
        tag, length = buf[i], buf[i + 1]
        i += 2
        if length & 0x80:
            count = length & 0x7F
            length = int.from_bytes(buf[i:i + count], 'big')
            i += count
        return tag, buf[i:i + length], i + length
    _, spki, _ = tlv(data, 0)
    _, _, i = tlv(spki, 0)                      # AlgorithmIdentifier
    _, bits, _ = tlv(spki, i)                   # BIT STRING
    _, rsa, _ = tlv(bits[1:], 0)                # RSAPublicKey
    _, n, j = tlv(rsa, 0)
    _, e, _ = tlv(rsa, j)
    return int.from_bytes(n, 'big'), int.from_bytes(e, 'big')


def app_accepts(raw, public_key, channel, newest_day):
    """Independent copy of PackSecurity.catalog + CatalogFreshness.check (minSdk app rules)."""
    text = raw.decode('utf-8')
    match = HEADER.match(raw)
    if not match:
        raise ValueError('No signature header')
    payload = '{' + text[len(match[0]):]
    n, e = der_rsa_public(public_key)
    k = (n.bit_length() + 7) // 8
    em = pow(int.from_bytes(base64.b64decode(match[1]), 'big'), e, n).to_bytes(k, 'big')
    digest = hashlib.sha256(('SAOLA catalog v1\n' + channel + '\n' + payload).encode('utf-8')).digest()
    prefix = bytes.fromhex('3031300d060960864801650304020105000420')
    if em != b'\x00\x01' + b'\xff' * (k - 3 - len(prefix) - 32) + b'\x00' + prefix + digest:
        raise ValueError('Signature does not verify like the app')
    catalog = json.loads(payload)
    day = VERSION_DAY.match(catalog.get('catalog_version', '').strip())
    if not day or int(''.join(day.groups())) < newest_day:
        raise ValueError('Catalogue version date older than one the app already accepted')
    if not isinstance(catalog.get('packs'), list):
        raise ValueError('packs list missing')
    return catalog


def publish_assets(tag,through,build,files,coverage='active-public-hotspots'):
    """Populate and verify a draft first. Never overwrite an immutable release."""
    def view():
        return json.loads(gh('release','view',tag,'-R',REPO,'--json','assets,isDraft'))
    if not files:
        raise SystemExit('Refusing to publish an empty release')
    try:
        release=view()
    except subprocess.CalledProcessError as e:
        if b'release not found' not in (e.stderr or b'').lower() and b'HTTP 404' not in (e.stderr or b''):
            raise
        notes = ('Weekly wildlife observations from GBIF (Observation.org, iNaturalist and eligible INBO records) '
                 'and validated public eBird hotspots. Data sources and licences are recorded with every point. ')
        if coverage=='partial-public-hotspots':
            notes += ('Recovery edition with partial eBird coverage. Includes the latest eligible public hotspot report '
                      'per species and country where available, supplemented by completed hotspot surveys.')
        else:
            notes += 'eBird uses the latest eligible report per species per surveyed public hotspot.'
        gh('release','create',tag,'-R',REPO,'--draft','--title',f'Recent observations through {through}',
           '--notes',notes)
        release=view()
    if not release['isDraft']:
        # A retry may verify and finish the catalogue step for a complete release.
        if set(files)!={a['name'] for a in release['assets']}:
            raise SystemExit('Published assets do not match this build. Existing release left untouched.')
        return
    missing=set(files)-{a['name'] for a in release['assets']}
    if missing:
        gh('release','upload',tag,'-R',REPO,*[str(build/n) for n in sorted(missing)])
    draft=view()
    assets={a['name']:a for a in draft['assets']}
    if not draft['isDraft'] or set(files)!=set(assets):
        raise SystemExit('Unexpected draft inventory. Publication stopped.')
    for name,data in files.items():
        remote=assets[name]
        prefix=f'https://api.github.com/repos/{REPO}/releases/assets/'
        asset_url=remote.get('apiUrl','')
        if not asset_url.startswith(prefix) or not asset_url[len(prefix):].isdigit():
            raise SystemExit('Invalid draft asset URL')
        body=gh('api',asset_url,'-H','Accept: application/octet-stream')
        if body!=data:
            raise SystemExit(f'Draft checksum mismatch: {name}')
    gh('release','edit',tag,'-R',REPO,'--draft=false','--latest=false')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('build', type=Path, help='build folder with manifest.json, recent_layers.json and the zips')
    p.add_argument('--publish', action='store_true', help='upload and replace the live catalogue')
    a = p.parse_args()

    sys.path.insert(0,str(ROOT/'future/automation'))
    from catalog_lock import publication_lock
    with publication_lock():
        publish(a)


def validate_archive(data,entry,manifest):
    import io,struct,zipfile
    import recent_codec
    name = entry['file_name']
    if not 0 < len(data) <= 64*1024*1024 or not 0 < entry['uncompressed_size_bytes'] <= 128*1024*1024:
        raise SystemExit('Recent layer exceeds Android size limits')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.namelist()!=[name[:-4]] or archive.infolist()[0].file_size!=entry['uncompressed_size_bytes']:
            raise SystemExit('Unexpected recent layer archive')
        payload=archive.read(name[:-4])
    if sha256(payload)!=entry['payload_sha256'] or not 2 <= struct.unpack_from('<I',payload,4)[0] <= 2_000_000:
        raise SystemExit('Invalid recent layer payload')
    header,rows=recent_codec.decode(payload)
    if any(entry[k]!=header[k] for k in ('country','kind','through')) or any(header[k]!=manifest[k] for k in ('window_start','window_end')):
        raise SystemExit('Header does not match the manifest')
    if not set(header['licences']) <= {'CC BY-NC 4.0','CC BY 4.0','CC0 1.0','eBird terms'} or not set(header['sources']) <= {'Observation.org','iNaturalist','Waarnemingen.be (INBO)','eBird'}:
        raise SystemExit('Unknown recent layer licence or source')
    if len(rows)>3_000_000 or len(header['species'])>100_000 or sum(r[8] for r in rows)!=entry['record_count']:
        raise SystemExit('Unexpected recent layer counts')
    if any(not (header['window_start']<=r[5]<=header['window_end'] and -90<=r[0]<=90 and -180<=r[1]<=180
                and r[6]>0 and 1<=r[8]<=1_000_000 and r[4] in ('birds','mammals')) for r in rows):
        raise SystemExit('Invalid recent observation')
    if manifest.get('ebird_coverage')=='partial-public-hotspots' and not any(r[9]=='eBird' for r in rows):
        raise SystemExit('Recovery must have verified eBird data for every country')


def publish(a):
    manifest = json.loads((a.build / 'manifest.json').read_text(encoding='utf-8'))
    layers = json.loads((a.build / 'recent_layers.json').read_text(encoding='utf-8'))
    through = manifest['through']
    tag = f'recent-{through}'
    if not re.fullmatch(r'recent-\d{4}-\d{2}-\d{2}', tag):
        raise SystemExit('Unexpected build date')
    coverage=manifest.get('ebird_coverage','active-public-hotspots')
    if dt.date.fromisoformat(manifest['window_end']) - dt.date.fromisoformat(manifest['window_start']) != dt.timedelta(days=29):
        raise SystemExit('Expected a 30-day observation window')
    if manifest['window_end']>dt.date.today().isoformat() or not 0 <= (dt.date.today()-dt.date.fromisoformat(through)).days <= 6:
        raise SystemExit('Refusing to release a future or stale weekly layer')
    files = {}
    for entry in layers:
        name = entry['download_url'].rsplit('/', 1)[1]
        if not FILE_NAME.fullmatch(name) or entry['download_url'] != f'https://github.com/{REPO}/releases/download/{tag}/{name}':
            raise SystemExit(f'Unexpected layer URL: {entry["download_url"]}')
        data = (a.build / name).read_bytes()
        if len(data) != entry['size_bytes'] or sha256(data) != entry['sha256']:
            raise SystemExit(f'Local zip differs from its entry: {name}')
        if name != f"recent_{entry['country'].lower()}_{entry['kind']}.bin.zip" or entry['file_name']!=name:
            raise SystemExit('Layer member and URL disagree')
        validate_archive(data,entry,manifest)
        if 'ebird_coverage' in manifest:
            entry['ebird_coverage']=coverage
        files[name] = data
    print(f'{len(layers)} layers for {len({e["country"] for e in layers})} countries, through {through}')

    # Live catalogue, authenticated exactly as the pipeline does.
    meta = json.loads(gh('api', f'repos/{REPO}/contents/catalog.json?ref=main'))
    raw = base64.b64decode(meta['content'])
    before = authenticated('main', raw)
    today = dt.date.today()
    expected={pack['country_code'] for pack in before['packs']}
    if {entry['country'] for entry in layers if entry['kind']=='full'}!=expected:
        raise SystemExit('Missing full layers or unexpected country. Catalogue unchanged.')
    if any(entry.get('country') not in expected or entry['through']!=through or entry['format']!='saola-recent-v2' for entry in layers) or len(files)!=len(layers):
        raise SystemExit('Inconsistent release dates or duplicate assets')
    if any(entry.get('through','')>through for entry in before.get('recent_layers',[])):
        raise SystemExit('Refusing to replace newer recent layers')
    candidate = dict(before)
    candidate['catalog_version'] = f'{today:%Y.%m.%d}.recent'
    candidate['updated'] = today.isoformat()
    candidate['recent_layers'] = layers
    keep = lambda c: {k: v for k, v in c.items() if k not in ('recent_layers', 'catalog_version', 'updated')}
    if keep(before) != keep(candidate) or before['packs'] != candidate['packs']:
        raise SystemExit('Only recent_layers and the version may change')
    old_day = VERSION_DAY.match(before['catalog_version'])
    payload = json.dumps(candidate, indent=2, ensure_ascii=False).encode('utf-8')
    signed = b'{"_saola_signature":"' + signature('main', payload) + b'",' + payload[1:]
    authenticated('main', signed)                                      # pipeline verifier (CNG public key)
    public_key = json.loads(TRUST.read_text(encoding='utf-8'))['public_key']
    app_accepts(signed, public_key, 'main', int(''.join(old_day.groups())) if old_day else 0)
    out = a.build / 'catalog.signed.json'
    out.write_bytes(signed)
    print('Signed candidate verified (pipeline + app rules):', out, len(signed), 'bytes')
    if not a.publish:
        print('Dry run: nothing uploaded.')
        return

    publish_assets(tag,through,a.build,files,coverage)
    for entry in layers:
        name = entry['download_url'].rsplit('/', 1)[1]
        data = fetch(entry['download_url'])
        if len(data) != entry['size_bytes'] or sha256(data) != entry['sha256']:
            raise SystemExit(f'Published asset differs from catalogue entry: {name}. Catalogue not changed.')
    print('All release assets verified after upload.')

    if before.get('recent_layers')==layers and fetch(RAW + f'?t={time.time()}')==raw:
        print('Existing public release and live signed catalogue verified.')
        return
    body = {'message': f'Add weekly recent-observation layers through {through}', 'branch': 'main',
            'sha': meta['sha'], 'content': base64.b64encode(signed).decode()}
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        json.dump(body, f)
    result = json.loads(gh('api', '-X', 'PUT', f'repos/{REPO}/contents/catalog.json', '--input', f.name))
    Path(f.name).unlink()
    print('Catalogue commit:', result['commit']['sha'])
    for attempt in range(30):
        live = fetch(RAW + f'?t={time.time()}')
        if live == signed:
            print('Live catalogue matches the signed candidate.')
            return
        time.sleep(20)
    raise SystemExit('Live catalogue not yet identical after 10 minutes; check raw.githubusercontent cache.')


if __name__ == '__main__':
    main()
