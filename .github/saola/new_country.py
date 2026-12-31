"""Prepare one new country in an isolated runtime. No publishing or signing."""
import argparse
import base64
import hashlib
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from datetime import date
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import sys
from types import SimpleNamespace

import pycountry

ROOT = Path.cwd()
TOOLS = ROOT / 'future/pipeline'
WORK = ROOT / 'outputs/next-phase/country-staging/queue'
sys.path.insert(0, str(TOOLS))


def validate(code, version, catalogue):
    if (not re.fullmatch('[A-Z]{2}', code) or code in ('US', 'CN')
            or not pycountry.countries.get(alpha_2=code)):
        raise ValueError('country')
    if not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.add' + code.lower() + r'[1-9]\d*', version):
        raise ValueError('version')
    if date.fromisoformat(version[:10].replace('.', '-')) > date.today():
        raise ValueError('future version')
    if not catalogue['packs'] or any(p['country_code'] == code for p in catalogue['packs']):
        raise ValueError('not a new country')


WEST_AFRICA = frozenset('BJ BF CV CI GH GN GW LR ML MR NE NG SN SL TG'.split())

def install_west_africa_review(code):
    """Reuse only existing exact, non-historical nomenclatural decisions.

    Regional concept/alias exceptions and decisions about species splits still
    require country-specific review. The normal national source audit and
    canonical gate continue to check archive hashes, weights and identities.
    """
    if code not in WEST_AFRICA:
        return
    import national_source
    import expansion_taxonomy
    from build_and_publish_v14 import bootstrap_country_meta
    from canonical_taxonomy import norm, reference

    pack_id = bootstrap_country_meta(code)['id']
    taxa, _, policy, *_ = reference()
    rules = {}
    for (key, source), target in expansion_taxonomy.mappings(code).items():
        # A matching species epithet covers reviewed genus changes, not a
        # historical split, lump or transfer of a regional identity decision.
        if (norm(source).split()[-1] == norm(target).split()[-1]
                and norm(target) in taxa and norm(source) not in policy['review']
                and norm(target) not in policy['review']):
            rules[key, source] = target
    manifest_path = Path(__file__).with_name('west-africa-taxonomy.json')
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest['reference_sha256'] != reference()[-1]:
        raise ValueError('West Africa taxonomy reference changed; review decisions again')
    for item in manifest['rules']:
        target = norm(item['target'])
        if target not in taxa or target in policy['review'] or norm(item['source']) in policy['review']:
            raise ValueError('West Africa taxonomy decision no longer matches approved reference')
        rules[item['key'], item['source']] = item['target']
    holds = {(item['key'],item['source']):item['reason'] for item in manifest['held']}
    for pair in holds:
        rules.pop(pair,None)
    expansion_taxonomy.PACKS[pack_id] = code
    expansion_taxonomy.HOLD[code] = holds
    # Force source reconciliation from the preserved original archive whenever
    # the exact decision manifest changes, including on an existing checkpoint.
    national_source.POLICY += '-wa-' + hashlib.sha256(manifest_bytes).hexdigest()[:16]
    previous = national_source.decision_rules

    def decision_rules(country, candidate):
        if country == code and candidate == pack_id:
            return rules
        return previous(country, candidate)

    national_source.decision_rules = decision_rules

    if code == 'CI':
        install_ivory_coast_buffalo_merge(national_source, rules)


def install_ivory_coast_buffalo_merge(national_source, rules):
    """Both CoL buffalo taxa are synonyms of the same MDD species in this scope.

    If the accepted-name row is absent, keep a single original source key so the
    normal reconciliation can assign the accepted name and validate all counts.
    """
    import zipfile
    from collections import Counter

    representative = ('THYSD', 'Syncerus brachyceros')
    synonym = ('THYTX', 'Syncerus nanus')
    if rules.get(representative) != 'Syncerus caffer' or rules.get(synonym) != 'Syncerus caffer':
        raise ValueError('Ivory Coast buffalo equivalence requires the reviewed MDD mapping')
    national_source.POLICY += '-ci-buffalo-v1'
    original = national_source.curate

    def curate(archive, state):
        report = original(archive, state)
        if state['country_code'] != 'CI':
            raise ValueError('Unexpected Ivory Coast buffalo review scope')
        with zipfile.ZipFile(archive) as source:
            member, = source.namelist()
            with source.open(member) as stream:
                rows = national_source.rows(stream)
                next(rows)
                found = {pair for pair, *_ in rows if pair in (representative, synonym)}
            if found != {representative, synonym}:
                return report
            temporary = archive.with_suffix('.buffalo-reviewing')
            counts = Counter(report['counts'])
            moved = 0
            with source.open(member) as stream, zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as output, output.open(member, 'w') as destination:
                rows = national_source.rows(stream)
                destination.write(next(rows))
                for pair, weight, fields, k, n in rows:
                    if pair == synonym:
                        fields[k] = representative[0].encode()
                        fields[n] = representative[1].encode()
                        moved += weight
                    destination.write(b'\t'.join(fields))
        assert moved > 0 and counts.pop(synonym[0]) == moved
        counts[representative[0]] += moved
        assert sum(counts.values()) == sum(report['counts'].values())
        temporary.replace(archive)
        report['counts'] = dict(counts)
        report['merged']['Syncerus nanus -> Syncerus brachyceros (MDD Syncerus caffer)'] = moved
        report['filtered'] = national_source.digest(archive)
        audit = archive.with_name('national-source.json')
        pending = audit.with_suffix('.tmp')
        pending.write_text(json.dumps(report, indent=2), encoding='utf8')
        pending.replace(audit)
        return report

    national_source.curate = curate


def stage(code, version, catalogue, plan):
    # The checkpoint contains only data. Load code exclusively from pinned inputs.
    work = ROOT
    if not plan:
        from stage_country import workspace
        work = workspace(WORK)
        shutil.copytree(ROOT/'pipeline', work/'pipeline', dirs_exist_ok=True)
        seed = Path('data/generated/mobile_packs')
        if not (work/seed).exists():
            shutil.copytree(ROOT/seed, work/seed)
        os.environ['SAOLA_EBIRD_CACHE'] = str(ROOT/'ebird-cache')
    sys.path.insert(0, str(work/'pipeline'))
    import preview_publication
    import request_ebird_grid_summary as gbif
    import update_all_country_packs as updater
    install_west_africa_review(code)

    def preview(channel):
        if channel != 'preview':
            raise ValueError('catalogue channel')
        return catalogue, None

    def credentials(_):
        return os.environ['SAOLA_GBIF_USERNAME'], os.environ['SAOLA_GBIF_PASSWORD']

    def basic_auth(user, password):
        return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode('ascii')

    # Use the normal updater's ID and grid. Reject scope and slug collisions before acquisition.
    selection = []
    specs = updater.specs

    def select(*args):
        rows = specs(*args)
        (entry, grid), = rows
        key = entry['id']
        if (entry['country_code'] != code or entry.get('region_code') or entry.get('sha256')
                or not re.fullmatch(r'[a-z0-9_]+_1y', key)
                or any(p['id'] == key for p in catalogue['packs'])):
            raise ValueError('scope collision')
        selection.append((key, grid))
        return rows

    def prohibited(*args, **kwargs):
        raise RuntimeError('action outside queue scope')

    updater.publish = updater.publish_pack_archive = prohibited
    if plan:
        updater.request_state = prohibited
    updater.specs = select
    preview_publication.catalogue = preview
    if not plan:
        gbif.credential_module = lambda: SimpleNamespace(
            DEFAULT_CREDENTIAL_TARGET='hosted', read_windows_generic_credential=credentials,
            basic_auth_header=basic_auth)
    sys.argv = [str(TOOLS/'run_staged_updater.py'), '--workspace', str(work),
                '--catalog-branch', 'preview', '--no-publish', '--only', code, '--version', version]
    if plan:
        sys.argv.append('--plan')
    try:
        with chdir(work):
            runpy.run_path(sys.argv[0], run_name='__main__')
    except SystemExit as result:
        if result.code in (0, 3) and len(selection) == 1:
            return result.code, *selection[0]
    if selection and not plan:
        report = updater.STAGE/version/'report.json'
        if report.exists():
            failures = json.loads(report.read_bytes()).get('failures', {})
            raise RuntimeError(failures.get(selection[0][0], 'staging failed'))
    raise RuntimeError('AviList preflight' if not plan and not selection else 'staging failed')


def check(code, version, key):
    from canonical_taxonomy import require_ready
    from country_stage_qa import inspect, require_bound_qa
    from living_species_photos import validate as validate_portraits
    from update_all_country_packs import STAGE, require_complete_portraits

    folder = STAGE/version/key
    meta = json.loads((folder/(key+'.json')).read_bytes())
    proof = json.loads((folder/'validated.json').read_bytes())
    if (meta['id'] != key or meta['country_code'] != code or meta.get('region_code')
            or meta['version'] != version or meta['file_name'] != key+'.sqlite3.zip'
            or (folder/meta['file_name']).stat().st_size != meta['size_bytes']
            or proof['previous_sha256'] is not None or proof['sha256'] != meta['sha256']):
        raise ValueError('candidate identity')
    qa = inspect(folder, WORK)
    require_bound_qa(qa, meta)
    require_ready(folder, meta, publishing=True)
    require_complete_portraits(meta)
    with closing(sqlite3.connect((folder/(key+'.sqlite3')).as_uri()+'?mode=ro', uri=True)) as db:
        validate_portraits(db)
    if qa['photo_count'] != meta['species_photo_count']:
        raise ValueError('portrait count')
    qa['country_review_required'] = True
    (folder/'independent-qa.json').write_text(json.dumps(qa, indent=2), encoding='utf8')
    return int(qa['photo_count'])


def category(phase, error):
    if phase == 'input':
        return 'input'
    text = str(error).lower()
    for reason, markers in (
        ('credentials', ('credential', 'api_key', 'gbif_username', 'gbif_password')),
        ('dependencies', ('no module named', 'no such file')),
        ('avilist', ('avilist',)),
        ('taxonomy', ('taxonom', 'unresolved', 'taxon', 'binomial', 'species name')),
        ('portraits', ('portrait', 'photo', 'thumbnail')),
        ('geography', ('griis', 'geograph', 'boundary', 'coast', 'habitat')),
        ('ebird', ('ebird',)),
        ('gbif', ('gbif', 'sql query')),
        ('provider', ('http error', 'timed out', 'urlopen', 'connection')),
        ('archive', ('checksum', 'integrity', 'sqlite', 'zip', 'validation')),
    ):
        if any(marker in text for marker in markers):
            return reason
    return phase


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('country')
    parser.add_argument('version')
    parser.add_argument('--plan', action='store_true')
    args = parser.parse_args()
    code = args.country
    phase = 'input'
    try:
        catalogue = json.loads((ROOT/'catalogue.json').read_bytes())
        validate(code, args.version, catalogue)
        # Upstream errors can include provider URLs and request details. Keep these out of logs.
        phase = 'staging'
        with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
            rc, key, grid = stage(code, args.version, catalogue, args.plan)
            if not args.plan and rc == 0:
                phase = 'archive'
                count = check(code, args.version, key)
        if args.plan:
            print(f'PLAN {code} {key} grid={1/grid:.2f}')
        elif rc == 3:
            print(f'PENDING {code}')
        else:
            print(f'DATA_OK {code} {key} photos={count} country_review_required=true')
        return rc
    except Exception as error:
        reason = category(phase, error)
        print('BLOCKED', code if re.fullmatch('[A-Z]{2}', code) else '-', reason)
        if reason in ('taxonomy', 'portraits'):
            try:
                runpy.run_path(str(Path(__file__).with_name('diagnose-country.py')), run_name='__main__')
            except Exception:
                print('Taxonomy diagnostics unavailable')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
