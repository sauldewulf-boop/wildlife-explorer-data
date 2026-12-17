"""Build the weekly recent-observation layer for one or more countries (see ../RECENT_LAYER.md).

Sources:
  search  GBIF occurrence search API, no account. Fine for small countries (under ~20,000 records).
  sql     GBIF SQL download (async, owner's GBIF account via the existing Windows credential),
          one request for all countries. Steps: --validate, --submit, --status, --download, then build.

Examples:
  python future/lab/recent/build_recent_layer.py search JO IN
  python future/lab/recent/build_recent_layer.py sql --validate NL ES DE
Output: outputs/lab/recent/<through>/recent_<cc>_full.bin.zip (+ _delta when a previous state exists) and manifest.json.
Nothing is uploaded or published by this script.
"""
from __future__ import annotations

import argparse, csv, datetime as dt, hashlib, io, json, re, sys, time, urllib.error, urllib.parse, urllib.request, zipfile

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import recent_codec as codec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'outputs/lab/recent'
WORLDWIDE = '8a863029-f435-446a-821e-275f4f641165'          # Observation.org, Nature data from around the World (weekly)
INATURALIST = '50c9509d-22c7-4a22-a47d-8c48425ef4a7'        # iNaturalist Research-grade Observations (weekly)
INBO_FLANDERS = '280674cb-42f8-4959-b6aa-eee663157965'      # INBO vertebrates from waarnemingen.be, Flanders (delayed)
# Not used: Waarnemingen.be birds (e7cbb0ed…) has no records after 2018 on GBIF; the eBird dataset on
# GBIF (4fa7b334…) has no 2026 records (last update 27 Oct 2026), so neither carries recent data.
EBIRD = 'ebird'                                              # eBird API 2.0, public hotspots (weekly pull, key in ~/.saola/.env)
SOURCE_LABELS = {WORLDWIDE: 'Observation.org', INATURALIST: 'iNaturalist', INBO_FLANDERS: 'Waarnemingen.be (INBO)', EBIRD: 'eBird'}
EBIRD_LICENCE = 'eBird terms'   # non-commercial use with attribution (Cornell eBird API and data access terms)
CLASSES = {212: 'birds', 359: 'mammals'}
WINDOW_DAYS = 30
LICENCES = {  # same allow-list as the app's live search
    'http://creativecommons.org/licenses/by-nc/4.0/legalcode': 'CC BY-NC 4.0',
    'http://creativecommons.org/licenses/by/4.0/legalcode': 'CC BY 4.0',
    'http://creativecommons.org/publicdomain/zero/1.0/legalcode': 'CC0 1.0',
    'CC_BY_NC_4_0': 'CC BY-NC 4.0', 'CC_BY_4_0': 'CC BY 4.0', 'CC0_1_0': 'CC0 1.0',
}
RELEASES = 'https://github.com/sauldewulf-boop/wildlife-explorer-data/releases/download/'
UA = {'User-Agent': 'SAOLA recent-layer builder (+https://saolawildlife.com)'}


def licence_label(value: str) -> str | None:
    if not value:
        return None
    value = value.strip()
    if value == EBIRD_LICENCE:
        return EBIRD_LICENCE
    if value in LICENCES:
        return LICENCES[value]
    m = re.match(r'^https?://creativecommons\.org/(licenses/by(?:-nc)?/4\.0|publicdomain/zero/1\.0)(?:/legalcode)?/?$', value)
    return {'licenses/by-nc/4.0': 'CC BY-NC 4.0', 'licenses/by/4.0': 'CC BY 4.0',
            'publicdomain/zero/1.0': 'CC0 1.0'}.get(m.group(1)) if m else None


def datasets_for(country: str) -> list[str]:
    return [WORLDWIDE, INATURALIST] + ([INBO_FLANDERS] if country == 'BE' else [])


def window(today: dt.date) -> tuple[dt.date, dt.date]:
    return today - dt.timedelta(days=WINDOW_DAYS - 1), today


def last_ingestion() -> str:
    """Date GBIF last finished crawling the worldwide Observation.org dataset: the data's 'through'."""
    url = f'https://api.gbif.org/v1/dataset/{WORLDWIDE}/process?limit=10'
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        runs = json.load(r).get('results', [])
    done = [x['finishedCrawling'][:10] for x in runs if x.get('finishedCrawling') and x.get('finishReason') == 'NORMAL']
    return max(done) if done else dt.date.today().isoformat()


def clean(row: dict, country: str, start: str, end: str) -> tuple | None:
    """Apply the app's live-search rules; return (lat, lon, speciesKey, species, group, date, gbifID, licence, source) or None."""
    try:
        lat, lon = float(row['decimalLatitude']), float(row['decimalLongitude'])
        species_key, key, class_key = int(row['speciesKey']), int(row['gbifID']), int(row['classKey'])
    except (KeyError, TypeError, ValueError):
        return None
    date = str(row.get('eventDate') or '')[:10]
    licence = licence_label(str(row.get('license') or ''))
    species = row.get('species')
    if (class_key not in CLASSES or not licence or not species or key < 1 or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date)
            or not (start <= date <= end) or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0)
            or row.get('informationWithheld') or str(row.get('countryCode') or country) != country):
        return None
    source = SOURCE_LABELS.get(str(row.get('datasetKey') or ''))
    if not source:
        return None
    return lat, lon, species_key, species, CLASSES[class_key], date, key, licence, source


def fetch_search(country: str, start: str, end: str) -> list[dict]:
    # One query per dataset and day keeps every query under GBIF's 100,000 paging limit. The search
    # API still returns backbone keys (Aves 212, species keys as in the packs); since December 2026
    # SQL downloads use the new taxonomy's string keys, which the packs and the app do not know.
    rows, seen = [], set()
    first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    days = [(first + dt.timedelta(n)).isoformat() for n in range((last - first).days + 1)]
    for dataset in datasets_for(country):
        for day in days:
            offset = 0
            while True:
                params = [('eventDate', day), ('occurrenceStatus', 'PRESENT'), ('hasCoordinate', 'true'),
                          ('hasGeospatialIssue', 'false'), ('country', country), ('taxonKey', '212'), ('taxonKey', '359'),
                          ('datasetKey', dataset), ('limit', '300'), ('offset', str(offset))]
                url = 'https://api.gbif.org/v1/occurrence/search?' + urllib.parse.urlencode(params)
                for attempt in range(5):
                    try:
                        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                            data = json.load(r)
                        break
                    except (urllib.error.URLError, TimeoutError, ConnectionError):
                        if attempt == 4:
                            raise
                        time.sleep(10 * (attempt + 1))
                if data['count'] > 99_000 and offset == 0:
                    raise SystemExit(f'{country} {day}: {data["count"]} records in one day exceeds GBIF paging')
                for x in data['results']:
                    if x.get('key') in seen:
                        continue
                    seen.add(x.get('key'))
                    rows.append({'gbifID': x.get('key'), 'speciesKey': x.get('speciesKey'), 'species': x.get('species'),
                                 'classKey': x.get('classKey'), 'decimalLatitude': x.get('decimalLatitude'),
                                 'decimalLongitude': x.get('decimalLongitude'), 'eventDate': x.get('eventDate'),
                                 'license': x.get('license'), 'countryCode': x.get('countryCode'), 'datasetKey': x.get('datasetKey'),
                                 'informationWithheld': x.get('informationWithheld')})
                offset += len(data['results'])
                if data.get('endOfRecords') or not data['results']:
                    break
                time.sleep(0.1)
    return rows


def places_from(rows: list[dict], country: str, start: str, end: str) -> dict[int, tuple]:
    """Clean raw rows; return {gbif_key: (lat, lon, species_key, scientific, group, date, gbif_key, licence)}."""
    out = {}
    for row in rows:
        c = clean(row, country, start, end)
        if c:
            lat, lon, skey, sname, group, date, key, licence, source = c
            # One eBird checklist id covers many species: identity = source + record id + species.
            # Exactly representable on the 1e-5 degree grid the codec stores (no float round-trip drift).
            out[f'{source}:{key}:{skey}'] = (round(lat * 1e5) / 1e5, round(lon * 1e5) / 1e5, skey, sname, group, date, key, licence, source)
    return out


def merge(records) -> list[tuple]:
    """Merge records at the same place/species/date/licence/source: weight = count, key = smallest gbif key."""
    places: dict[tuple, list] = {}
    for lat, lon, skey, sname, group, date, key, licence, source in records:
        p = places.setdefault((lat, lon, skey, date, licence, source), [sname, group, key, 0])
        p[2] = min(p[2], key); p[3] += 1
    return [(k[0], k[1], k[2], v[0], v[1], k[3], v[2], k[4], v[3], k[5]) for k, v in places.items()]


def write_archive(out_dir: Path, country: str, kind: str, header: dict, records: list[tuple]) -> dict:
    name = f'recent_{country.lower()}_{kind}.bin'
    payload = codec.encode(header, records)
    head, decoded = codec.decode(payload)                     # self-check: exact round trip
    assert sorted(decoded) == sorted(records)
    zip_path = out_dir / (name + '.zip')
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)); info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, payload)
    archive = zip_path.read_bytes()
    tag = 'recent-' + header['through']  # one GitHub release per week, e.g. recent-2026-12-02
    return {'country': country, 'kind': kind, 'format': 'saola-recent-v2', 'file_name': zip_path.name,
            'release_tag': tag, 'download_url': RELEASES + tag + '/' + zip_path.name,
            'through': header['through'], 'base_through': header.get('base_through'),
            'record_count': sum(r[8] for r in records), 'point_count': len(records),
            'sources': {s: sum(r[8] for r in records if r[9] == s) for s in sorted({r[9] for r in records})},
            'species_count': len({r[2] for r in records}), 'size_bytes': len(archive),
            'sha256': hashlib.sha256(archive).hexdigest(), 'uncompressed_size_bytes': len(payload),
            'payload_sha256': hashlib.sha256(payload).hexdigest()}


def write_layers(country: str, rows: list[dict], through: str, start: str, end: str, out_dir: Path,
                 state_dir: Path | None) -> list[dict]:
    """Full snapshot, plus a delta against the previous build's state when one exists."""
    out_dir.mkdir(parents=True, exist_ok=True)
    current = places_from(rows, country, start, end)
    # One name per GBIF species key. Sources can disagree (eBird match 'Ardea ibis' vs GBIF
    # occurrence 'Bubulcus ibis'); the GBIF occurrence name wins, then the first eBird match.
    names: dict[int, tuple] = {}
    for r in sorted(current.values(), key=lambda r: r[8] == 'eBird'):
        names.setdefault(r[2], (r[3], r[4]))
    current = {k: r[:3] + names[r[2]] + r[5:] for k, r in current.items()}
    header = {'country': country, 'through': through, 'window_start': start, 'window_end': end,
              'datasets': datasets_for(country)}
    entries = [write_archive(out_dir, country, 'full', dict(header, kind='full'), merge(current.values()))]
    # Rolling eBird results can retract an in-window observation. The current
    # additive delta format cannot remove it. Only publish full snapshots for
    # this weekly job. Keep existing manual delta workflows untouched.
    if state_dir is None:
        return entries
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / f'{country}.json'
    if state_file.exists():
        previous = json.loads(state_file.read_text(encoding='utf-8'))
        if previous['through'] < through:
            known = set(previous['keys'])
            new = [r for k, r in current.items() if k not in known]
            entries.append(write_archive(out_dir, country, 'delta', dict(header, kind='delta', base_through=previous['through']), merge(new)))
    state_file.write_text(json.dumps({'through': through, 'keys': sorted(current)}), encoding='utf-8')
    return entries


def ebird_key() -> str:
    import os
    value = os.environ.get('EBIRD_API_KEY', '')
    env = Path.home() / '.saola/.env'
    if not value and env.is_file():
        for line in env.read_text('utf-8-sig').splitlines():
            name, _, raw = line.partition('=')
            if name.strip() == 'EBIRD_API_KEY':
                value = raw.strip().strip('"').strip("'")
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value or ''):
        raise SystemExit('EBIRD_API_KEY missing (environment or ~/.saola/.env)')
    return value


def _json_retry(req):
    """Retry transient failures only. Do not print request headers or credentials."""
    for attempt in range(4):
        delay=10*(attempt+1)
        try:
            with urllib.request.urlopen(req,timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if attempt==3 or error.code not in (408,429,500,502,503,504):
                raise
            retry=(error.headers or {}).get('Retry-After','')
            if error.code == 429:
                delay=max(delay,60*(attempt+1))
            if retry.isdigit():
                delay=max(delay,int(retry))
            elif retry:
                from email.utils import parsedate_to_datetime
                try:
                    delay=max(delay,parsedate_to_datetime(retry).timestamp()-time.time()+1)
                except (ValueError,TypeError):
                    pass
        except (TimeoutError,ConnectionError,urllib.error.URLError):
            if attempt==3:
                raise
        time.sleep(delay)


def _save_cache(path,obj):
    tmp=path.with_suffix('.partial')
    tmp.write_text(json.dumps(obj),encoding='utf-8')
    tmp.replace(path)


def gbif_species(names: set[str]) -> dict[str, tuple[int, str]]:
    """eBird scientific name -> (GBIF speciesKey, GBIF canonical name), cached; unmatched names are skipped."""
    cache_file = OUT / 'cache' / 'gbif_names.json'
    cache = json.loads(cache_file.read_text(encoding='utf-8')) if cache_file.exists() else {}
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(sorted(n for n in names if n not in cache), 1):
        url = 'https://api.gbif.org/v1/species/match?' + urllib.parse.urlencode({'name': name, 'class': 'Aves', 'strict': 'true'})
        m = _json_retry(urllib.request.Request(url,headers=UA))
        ok = m.get('matchType') in ('EXACT', 'FUZZY') and m.get('rank') == 'SPECIES' and m.get('classKey') == 212 and m.get('usageKey')
        cache[name] = [m.get('speciesKey') or m['usageKey'], m.get('canonicalName') or m.get('species')] if ok else None
        time.sleep(0.05)
        if i % 25 == 0:
            _save_cache(cache_file, cache)
    _save_cache(cache_file, cache)
    return {k: tuple(v) for k, v in cache.items() if v}


def fetch_ebird(country: str, start: str, end: str) -> list[dict]:
    """Latest report per species at every public hotspot active in the window (birds only).

    One request lists the active hotspots, then one request per hotspot (paced, ~1 per 0.6 s).
    Private locations, invalid and provisional reports are excluded; no observer data is kept.
    """
    cache_file = OUT / 'cache' / f'ebird-{country}-{end}.json'
    if cache_file.exists():   # derived rows only (species, place, date, checklist number); retries reuse this dated window
        return [r for r in json.loads(cache_file.read_bytes()) if start <= r['eventDate'] <= end]
    key = ebird_key()
    def get(path):
        req = urllib.request.Request('https://api.ebird.org/v2/' + path, headers={'X-eBirdApiToken': key, **UA})
        return _json_retry(req)
    # A terminated process loses at most one completed API request. Store only
    # public fields used by the layer. Never cache the full provider response.
    import sqlite3
    cache_file.parent.mkdir(parents=True,exist_ok=True)
    checkpoint=cache_file.with_suffix('.sqlite3')
    # Freeze this attempt's public hotspot list. A restart the following
    # day must not discard progress or change the country halfway through.
    plan = checkpoint.with_suffix('.hotspots.json')
    if not plan.exists():
        sites = get(f'ref/hotspot/{country}?back=30&fmt=json')
        if not isinstance(sites,list) or any(not re.fullmatch(r'L[0-9]+',s.get('locId','')) for s in sites):
            raise ValueError(f'{country}: unexpected hotspot list')
        _save_cache(plan, list(dict.fromkeys(s['locId'] for s in sites)))
    hotspots = json.loads(plan.read_bytes())
    raw=[]
    from contextlib import closing
    with closing(sqlite3.connect(checkpoint)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS done(loc TEXT PRIMARY KEY, records TEXT NOT NULL)')
        print(f'{country}: {len(hotspots)} public hotspots in dated plan for {end}',flush=True)
        for i,loc in enumerate(hotspots):
            if not re.fullmatch(r'L[0-9]+',loc):
                continue
            saved=db.execute('SELECT records FROM done WHERE loc=?',(loc,)).fetchone()
            if saved:
                raw.extend(json.loads(saved[0]))
                continue
            reports=get(f'data/obs/{loc}/recent?back=30&includeProvisional=false&maxResults=10000')
            if not isinstance(reports,list):
                raise ValueError('Unexpected public hotspot response')
            rows=[{k:r[k] for k in ('sciName','subId','lat','lng','obsDt')} for r in reports
                  if r.get('obsValid') is True and r.get('locationPrivate') is False
                  and r.get('locId',loc)==loc and start <= r.get('obsDt','')[:10] <= end
                  and re.fullmatch(r'S[0-9]+',r.get('subId','')) and r.get('sciName')]
            with db:
                db.execute('INSERT INTO done VALUES(?,?)',(loc,json.dumps(rows)))
            raw.extend(rows)
            if (i+1)%100==0:
                print(f'{country}: {i+1}/{len(hotspots)} hotspots saved',flush=True)
            time.sleep(0.6)
    names = gbif_species({r['sciName'] for r in raw if r.get('sciName') and start <= r['obsDt'][:10] <= end})
    rows = []
    for r in raw:
        match = names.get(r.get('sciName'))
        if not match or not start <= r['obsDt'][:10] <= end:
            continue
        rows.append({'gbifID': int(r['subId'][1:]), 'speciesKey': match[0], 'species': match[1], 'classKey': 212,
                     'decimalLatitude': r['lat'], 'decimalLongitude': r['lng'], 'eventDate': r['obsDt'][:10],
                     'license': EBIRD_LICENCE, 'countryCode': country, 'datasetKey': EBIRD})
    print(f'{country}: eBird {len(hotspots)} hotspots, {len(raw)} reports, {len(rows)} matched to GBIF species')
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    _save_cache(cache_file,rows)
    checkpoint.unlink(missing_ok=True)
    return rows


def sql_request(countries: list[str], start: dt.date, end: dt.date) -> str:
    datasets = sorted({d for c in countries for d in datasets_for(c)})
    days = ' OR '.join(f'("year" = {d.year} AND "month" = {d.month} AND "day" = {d.day})'
                       for d in (start + dt.timedelta(n) for n in range((end - start).days + 1)))
    return ('SELECT gbifID, speciesKey, species, classKey, decimalLatitude, decimalLongitude, eventDate, license, countryCode '
            'FROM occurrence WHERE datasetKey IN (' + ','.join(f"'{d}'" for d in datasets) + ') '
            'AND countryCode IN (' + ','.join(f"'{c}'" for c in countries) + ') AND classKey IN (212, 359) '
            "AND occurrenceStatus = 'PRESENT' AND hasGeospatialIssues = FALSE AND decimalLatitude IS NOT NULL "
            f'AND decimalLongitude IS NOT NULL AND speciesKey IS NOT NULL AND ({days})')


def bulk_predicate(countries: list[str], start: dt.date, end: dt.date) -> dict:
    """GBIF predicate download (SIMPLE_CSV): backbone keys like the search API, one file for all countries."""
    datasets = sorted({d for c in countries for d in datasets_for(c)})
    return {'type': 'and', 'predicates': [
        {'type': 'in', 'key': 'COUNTRY', 'values': countries},
        {'type': 'in', 'key': 'DATASET_KEY', 'values': datasets},
        {'type': 'in', 'key': 'TAXON_KEY', 'values': ['212', '359']},
        {'type': 'equals', 'key': 'EVENT_DATE', 'value': f'{start.isoformat()},{end.isoformat()}'},
        {'type': 'equals', 'key': 'OCCURRENCE_STATUS', 'value': 'PRESENT'},
        {'type': 'equals', 'key': 'HAS_COORDINATE', 'value': 'true'},
        {'type': 'equals', 'key': 'HAS_GEOSPATIAL_ISSUE', 'value': 'false'}]}


CLASS_KEYS = {'Aves': 212, 'Mammalia': 359}


def bulk_row(row: dict) -> dict | None:
    """SIMPLE_CSV row -> builder row. The CSV has no informationWithheld: obscured iNaturalist
    locations carry an uncertainty above 10 km (55 of 55 checked in NL, 11 Dec 2026), so drop those."""
    try:
        if float(row.get('coordinateUncertaintyInMeters') or 0) > 10_000:
            return None
    except ValueError:
        return None
    class_key = CLASS_KEYS.get(row.get('class') or '')
    if class_key is None or not row.get('speciesKey'):
        return None
    return {**row, 'classKey': class_key}


def gbif_json(url, payload=None, authorization=None):
    """Use only the official HTTPS origin for authenticated requests."""
    target = urllib.parse.urlsplit(url)
    if target.scheme != 'https' or target.netloc != 'api.gbif.org':
        raise ValueError('Unexpected GBIF API origin')
    headers = dict(UA)
    if authorization:
        headers['Authorization'] = authorization
    if payload is not None:
        headers['Content-Type'] = 'application/json'

    class RejectRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = urllib.request.build_opener(RejectRedirect)
    request = urllib.request.Request(url,json.dumps(payload).encode() if payload is not None else None,headers)
    try:
        with opener.open(request,timeout=60) as response:
            data = response.read(2_000_001)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'GBIF HTTP {error.code}') from None
    if len(data)>2_000_000:
        raise ValueError('GBIF API response too large')
    try:
        return json.loads(data)
    except ValueError:
        return data.decode().strip()


def gbif_account():
    import base64
    import os
    user = os.environ.get('SAOLA_GBIF_USERNAME','')
    password = os.environ.get('SAOLA_GBIF_PASSWORD','')
    email = os.environ.get('WILDLIFE_GBIF_EMAIL','').strip()
    if not (user or password) and os.name == 'nt':
        sys.path.insert(0,str(ROOT/'pipeline'))
        import request_ebird_grid_summary as gbif
        store = gbif.credential_module()
        user,password = store.read_windows_generic_credential(store.DEFAULT_CREDENTIAL_TARGET)
    if not user or not password or not email:
        raise SystemExit('GBIF account and WILDLIFE_GBIF_EMAIL required to submit a download')
    auth = base64.b64encode(f'{user}:{password}'.encode()).decode('ascii')
    return user,email,'Basic '+auth


def sql_flow(countries: list[str], start: dt.date, end: dt.date, a) -> None:
    """Submit, poll and fetch a GBIF download."""
    state = OUT / a.source / f"{'-'.join(countries)}_{end.isoformat()}.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    if a.submit:
        if state.exists():
            raise SystemExit(f'Already submitted: {state}')
        user, email, authorization = gbif_account()
        payload = ({'format': 'SIMPLE_CSV', 'predicate': bulk_predicate(countries, start, end)} if a.source == 'bulk'
                   else {'format': 'SQL_TSV_ZIP', 'sql': sql_request(countries, start, end)})
        payload.update({'creator': user, 'notificationAddresses': [email], 'sendNotification': False})
        key = gbif_json('https://api.gbif.org/v1/occurrence/download/request',payload,authorization)
        if not isinstance(key, str) or not re.fullmatch(r'[0-9A-Za-z-]+', key):
            raise SystemExit(f'Unexpected GBIF download key: {key}')
        _save_cache(state, {'download_key': key, 'countries': countries, 'window_end': end.isoformat()})
        print('Submitted GBIF SQL download:', key); return
    key = json.loads(state.read_text(encoding='utf-8'))['download_key']
    meta = gbif_json(f'https://api.gbif.org/v1/occurrence/download/{key}')
    print('GBIF status:', meta.get('status'), 'records:', meta.get('totalRecords'))
    if a.download:
        if meta.get('status') != 'SUCCEEDED':
            raise SystemExit('GBIF download is not ready')
        target = state.with_suffix('.zip')
        tmp = target.with_suffix('.partial')
        with urllib.request.urlopen(urllib.request.Request(meta['downloadLink'], headers=UA), timeout=300) as r, open(tmp, 'wb') as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        with zipfile.ZipFile(tmp) as archive:
            if archive.testzip() is not None:
                raise ValueError('GBIF download failed CRC')
        tmp.replace(target)
        print('Downloaded:', target, '-> build with: sql', ' '.join(countries), '--from-tsv', target)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('source', choices=['search', 'sql', 'bulk'])
    p.add_argument('countries', nargs='+')
    p.add_argument('--ebird', action='store_true', help='also add eBird hotspot reports (EBIRD_API_KEY)')
    p.add_argument('--validate', action='store_true', help='sql: validate the SQL with GBIF (public, no account)')
    p.add_argument('--submit', action='store_true', help='sql: request the download with the owner GBIF account (Windows credential)')
    p.add_argument('--status', action='store_true', help='sql: show the status of the submitted download')
    p.add_argument('--download', action='store_true', help='sql: fetch the finished archive, then build with --from-tsv')
    p.add_argument('--from-tsv', type=Path, help='sql: build from a downloaded SQL_TSV_ZIP archive')
    p.add_argument('--state-dir', type=Path, default=OUT / 'state', help='previous build state (gbif keys) for deltas')
    p.add_argument('--out', type=Path, help='output directory (default outputs/lab/recent/<through>)')
    p.add_argument('--through', help='explicit date of combined snapshot')
    p.add_argument('--window-end',type=dt.date.fromisoformat,help='fixed end of the GBIF and eBird acquisition window')
    p.add_argument('--recovery-sample',action='store_true',help='use previously verified partial eBird sample from recover_week.py')
    p.add_argument('--snapshot-only',action='store_true',help='emit full snapshots without changing a delta state')
    p.add_argument('--until', help='test only: keep records observed up to this date (simulates an earlier build)')
    a = p.parse_args()
    countries = [c.upper() for c in a.countries]
    if not all(re.fullmatch(r'[A-Z]{2}', c) for c in countries):
        p.error('use two-letter country codes')
    start, end = window(a.window_end or dt.date.today())
    if a.window_end and not 0 <= (dt.date.today()-end).days <= 6:
        p.error('Scheduled window expired or in the future')
    if a.recovery_sample and not (a.ebird and a.snapshot_only and a.window_end and a.through == end.isoformat()):
        p.error('Recovery requires dated full eBird snapshots')
    if a.source in ('sql', 'bulk') and (a.submit or a.status or a.download):
        sql_flow(countries, start, end, a)
        return
    if a.source == 'sql' and a.validate:
        payload = json.dumps({'format': 'SQL_TSV_ZIP', 'sql': sql_request(countries, start, end)}).encode()
        req = urllib.request.Request('https://api.gbif.org/v1/occurrence/download/request/validate', data=payload,
                                     headers={**UA, 'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=60) as r:
            print(r.read(600).decode())
        return
    through = a.through or last_ingestion()
    out_dir = a.out or OUT / (a.through or through)
    if a.source == 'search':
        by_country = {c: fetch_search(c, start.isoformat(), end.isoformat()) for c in countries}
    else:
        if not a.from_tsv:
            p.error('sql/bulk builds need --from-tsv (submit/download with the existing credential flow first)')
        by_country = {c: [] for c in countries}
        with zipfile.ZipFile(a.from_tsv) as z:
            member = next(n for n in z.namelist() if n.endswith(('.tsv', '.csv', '.txt')))
            reader = csv.DictReader(io.TextIOWrapper(z.open(member), encoding='utf-8'), delimiter='\t')
            for row in reader:
                if a.source == 'bulk':
                    row = bulk_row(row)
                if row and row.get('countryCode') in by_country:
                    by_country[row['countryCode']].append({k:row.get(k) for k in (
                        'gbifID','speciesKey','species','classKey','decimalLatitude','decimalLongitude',
                        'eventDate','license','countryCode','datasetKey','informationWithheld')})
    layers = []
    for c in countries:
        rows = by_country.pop(c)
        if a.ebird:
            if a.recovery_sample:
                rows.extend(json.loads((OUT/'recovery'/end.isoformat()/f'{c}.json').read_bytes()))
            else:
                rows.extend(fetch_ebird(c, start.isoformat(), end.isoformat()))
        if a.until:
            rows = [r for r in rows if str(r.get('eventDate') or '')[:10] <= a.until]
        layers.extend(write_layers(c, rows, through, start.isoformat(), end.isoformat(), out_dir,
                                   None if a.snapshot_only else a.state_dir))
        print(c, 'checked', layers[-1]['point_count'], 'points', flush=True)
        del rows
    manifest = {'format': 'saola-recent-v2', 'through': a.through or through, 'window_start': start.isoformat(),
                'window_end': end.isoformat(), 'layers': layers}
    if a.ebird:
        manifest['ebird_coverage']='partial-public-hotspots' if a.recovery_sample else 'active-public-hotspots'
    # Catalogue fragment for the publisher: merge as the top-level `recent_layers` array of the
    # catalogue, upload the zips to release `recent-<through>`, then sign as usual.
    keep = ('country', 'kind', 'format', 'through', 'base_through', 'file_name', 'download_url', 'size_bytes',
            'sha256', 'uncompressed_size_bytes', 'payload_sha256', 'record_count')
    fragment = [{k: e[k] for k in keep if e.get(k) is not None} for e in layers]
    _save_cache(out_dir / 'recent_layers.json', fragment)
    _save_cache(out_dir / 'manifest.json', manifest)
    for layer in layers:
        print(f"{layer['country']} {layer['kind']:5}: {layer['record_count']} records {layer['sources']}, {layer['point_count']} points, "
              f"{layer['species_count']} species, {layer['size_bytes']/1024:.1f} KB zip, {layer['size_bytes']/max(1,layer['record_count']):.1f} B/record")
    print(out_dir / 'manifest.json')


if __name__ == '__main__':
    sys.exit(main())
