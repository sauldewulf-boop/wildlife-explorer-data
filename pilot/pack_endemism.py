"""Read-only comparison of pack names against the reviewed country list and shipped Android lookup."""
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

from canonical_taxonomy import norm, reference
from stage_country import ROOT, digest

PREVIEW = ROOT / 'future/preview'
# Update the channel pin when that Android version is distributed.
TARGETS = {
    'preview': ('outputs/next-phase/preview-validation/where-next-92/build-tree/app/build/outputs/apk/debug/app-debug.apk',
                '84b5bb71706beff877e68ebab2dbe274d68cf683852a8b473875f406b3a24009'),
    'stable': ('outputs/next-phase/release-preview70/artifacts/saola-0.6.22-70.aab',
               '8f4913e6824064698fd4b9c2751afa54abd37208c275138c23ef4deecee4de72'),
}


def supported(data, lookup):
    countries = data['countries']
    result = set(countries).intersection(lookup)
    # CountryRangeHighlights.ranges() returns an empty map for absent keys.
    # Only reviewed negatives are equivalent, never inferred from missing data.
    for code, name in [('PL','Poland'), ('CZ','Czechia'), ('LU','Luxembourg')]:
        day = '2026-12-18' if code == 'LU' else '2026-12-17'
        if (countries.get(code) == dict(name=name, entries=[], rangeReview=f'national-species-{day}-{code}')
                and data['sources'].get('avilist-2026.json') == '0f00995c819903e35eaee65cf5313193868362f1a6383e05949fe3d3600a8b39'
                and data['sources'].get('MDD_v2.5.csv') == '0d07a7e9409712fa86c1e3afadcf4c67bf4f9e16d5693a878e11ec1bf6860493'):
            result.add(code)
    return result


def compare(db, country, aliases, runtime):
    expected = {(r['group'], r['name']): r['status'] for r in country['entries']
                if r['status'] in ('endemic', 'near')}
    labels = {(r['group'], norm(r['english'])) for r in country['entries']
              if r['status'] in ('endemic', 'near')}
    matches = set()
    errors = []
    # The point and Species queries can receive different spellings for the same ID.
    rows = db.execute("""SELECT species_group,scientific_name,species FROM observations
                         UNION SELECT species_group,scientific_name,species FROM species_summary""")
    for group, scientific, english in rows:
        key = norm(scientific)
        accepted = country.get('birdAliases', {}).get(key) if group == 'birds' else None
        accepted = accepted or aliases.get(key, key)
        status = expected.get((group, accepted))
        actual = runtime.get(group, {}).get((scientific or '').strip().lower())
        if status != actual:
            errors.append(f'{scientific} ({english}): expected {status or "unmarked"}, app {actual or "unmarked"}')
        elif not status and (group, norm(english)) in labels:
            errors.append(f'{scientific} ({english}): review scientific synonym before marking')
        if status:
            matches.add((group, accepted))
    if errors:
        raise ValueError('Endemism mismatch. Review the country reference, synonyms and target app.\n'
                         + '\n'.join(sorted(set(errors))))
    return {'matched_species':len(matches), 'reference_species':len(expected)}


def check(stage, meta, channel):
    code = meta['country_code'].upper()
    data = (PREVIEW/'country-endemics-data.js').read_text(encoding='utf-8')
    data = json.loads(data.split('=', 1)[1].strip().removesuffix(';'))
    country = data['countries'].get(code)
    if country is None:
        raise ValueError(f'{code}: review and register the country endemism reference before publication')
    name, checksum = TARGETS[channel]
    target = ROOT/name
    if not target.is_file() or digest(target) != checksum:
        raise ValueError(f'{channel}: verified app required at {target}. Restore it or update the channel pin after rollout.')
    with zipfile.ZipFile(target) as archive:
        prefix = 'base/assets' if target.suffix == '.aab' else 'assets'
        lookup = json.loads(archive.read(f'{prefix}/country-range-highlights.json'))
    if code not in supported(data, lookup):
        raise ValueError(f'{channel}: country {code} missing from the app range lookup')
    database = stage/(meta['id']+'.sqlite3')
    if not database.is_file() or digest(database) != meta['sqlite_sha256']:
        raise ValueError(f'{database}: restore the SQLite file matching the validated pack')
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        try:
            result = compare(db, country, reference()[1], lookup.get(code, {}))
        except ValueError as error:
            raise ValueError(f'{channel} {code}: {error}') from error
    return dict(result, country=code, channel=channel, app_sha256=checksum, pack_sqlite_sha256=meta['sqlite_sha256'])
