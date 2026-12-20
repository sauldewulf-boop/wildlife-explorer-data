"""Run from the pinned, expanded SAOLA runtime. Never pass runner source via artifacts."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile


STATE = Path('state')
PLAN = STATE / 'monthly.json'
BUILD = Path('build')
WORK = Path('outputs/next-phase/country-staging/work')
STAGES = WORK / 'data/generated/gbif_bulk/country_summary_updates'
TRANSFER = Path('transfer.zip')
LOOKUP = '61fbd81c158232b7b501ffbfa188ccf4a7740438802f81dab166a7b28d120051'
TEST = os.getenv('SAOLA_TEST') == '1'
LAYER = re.compile(r'recent_[a-z]{2}_(?:full|delta)\.bin\.zip')
EVIDENCE = ('validated.json', 'taxonomy-label-review.json', 'taxonomy-report.json',
            'national-source.json', 'source-unfiltered.zip', 'source-original.zip', 'source.zip')


def run(channel, *args, pending=False):
    signer = Path(os.environ['GITHUB_WORKSPACE']) / '.github/saola/sign_live_proof.ps1'
    cmd = [sys.executable, '-B', '-u', f'future/automation/hosted_{channel}.py', '--signer', signer, *args]
    # Source diagnostics may include request URLs and payloads. Expose bounded progress only.
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace') as child:
        count = 0
        detail = ''
        for line in child.stdout:
            if re.fullmatch(r'(?:GBIF status |Hotspot budget reached|The current weekly layer |'
                            r'GBIF request checkpoint |[A-Z]{2}: \d+ public hotspots |'
                            r'\d+ layers for \d+ countries|Verified the archive |'
                            r'Verified signed hosted readback |Bird taxonomy verified: )[A-Za-z0-9 .:_,-]{0,135}\s*', line):
                if count < 40:
                    print(line.rstrip(), flush=True)
                count += 1
            frame = re.match(r'^  File ".*/([a-zA-Z0-9_]+[.]py)", line ([0-9]+)', line)
            if frame:
                print('Location',frame[1],frame[2],flush=True)
            if 'FAILED:' in line or 'Error:' in line or 'AviList' in line:
                reasons = ['GBIF','portrait','image','scope','unresolved','taxonomy','AviList','synonym',
                           'HTTP','timed out','species','archive','missing','No module named','key','stage',
                           'version','release','checksum','database','photo','installer','source','bird',
                           'data','torch','catalogue','credentials','provider','normalization','expected',
                           'expired','match','permission','download','metadata','disk','HTTP 4','HTTP 5',
                           'public','rate limit','review','SQL','BIRD','QA','No such file','Windows','endemic']
                print('Context', [term for term in reasons if term in line],flush=True)
            if re.fullmatch(r'[A-Z]{2}: [0-9]+/[0-9]+ hotspots saved\s*',line) and count < 10:
                print(line.rstrip(),flush=True)
                count += 1
            if re.match(r'^[A-Za-z]+(?:Error|Exception):', line):
                detail = line.split(':')[0][:50]
        result = child.wait()
    if result and not (pending and result == 3):
        if channel=='monthly' and PLAN.exists():
            for path in STAGES.glob('*/*/portrait-coverage.json'):
                coverage=json.loads(path.read_bytes())
                print('Unresolved portrait count',int(coverage.get('retryable_unresolved',0)),flush=True)
        raise SystemExit(f'{channel} {args[0]} failed ({result} {detail}). Keep the encrypted checkpoint.')
    return result


def job(plan):
    key = plan['current']
    item = plan['jobs'][key]
    if (item['id'] != key or not re.fullmatch(r'[a-z0-9_]+_1y', key)
            or not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.hosted[1-9]\d*', item['version'])):
        raise ValueError('Invalid monthly checkpoint')
    return item


def acquire(channel):
    if channel == 'weekly':
        if TEST and os.getenv('WEEKLY_TRIAL') == 'resume':
            # Finish only the existing all-country request. A timer may never create a new trial.
            records = list((STATE/'bulk').glob('*_2026-12-20.json'))
            if dt.date.today() > dt.date(2026,12,26):
                print('One-off validation window ended')
                return False
            if len(records) != 1:
                raise SystemExit('The trial checkpoint is missing')
            repo = os.environ['GITHUB_REPOSITORY']
            result = json.loads(subprocess.check_output(['gh', 'api',
                f'repos/{repo}/actions/artifacts?name=verified-weekly-96']))
            if any(not a['expired'] and a['workflow_run']['head_branch'] == 'main'
                   for a in result['artifacts']):
                print('Weekly validation already complete.')
                return False
        run(channel, 'acquire', '--state', STATE, '--build', BUILD,
            *(['--test', '--budget-minutes', '195' if os.getenv('WEEKLY_TRIAL') == 'resume' else '1'] if TEST else []))
        return (BUILD / 'manifest.json').is_file()
    Path('ebird-cache').mkdir(exist_ok=True)
    os.environ['SAOLA_EBIRD_CACHE'] = str(Path('ebird-cache').resolve())
    run(channel, '--plan', '--state', STATE, *(['--only', 'GE'] if TEST else []))
    plan = json.loads(PLAN.read_bytes())
    if not plan['current']:
        print('No country due for this slot')
        return False
    item = job(plan)
    print('Monthly scope', item['id'], item['version'], flush=True)
    if TEST:
        replay = json.loads(Path('georgia-replay-request.json').read_bytes())
        if item['id'] != 'ge_1y' or replay['pack_id'] != item['id'] or replay['country_code'] != 'GE':
            raise ValueError('Replay must match the Georgia test')
        # Reuse completed lookups under the same seven-day policy as the desktop cache.
        # They must never displace a real photograph or turn a provider failure into a miss.
        import sqlite3, time
        from contextlib import closing
        receipts = json.loads(os.environ.pop('SAOLA_GE_REPLAY_RECEIPTS','') or '[]')
        with closing(sqlite3.connect('data/generated/mobile_packs/species_photo_cache_v2.sqlite3')) as db, db:
            for name, review, ts in receipts:
                if review.get('reason') != 'no_acceptable_candidate' or not 0 <= time.time()-ts < 7*86400:
                    continue
                db.execute("INSERT OR IGNORE INTO portraits(name,review,checked_at) VALUES(?,?,?)",
                           (name,json.dumps(review),ts))
            print('Current cached searches restored',db.total_changes,flush=True)
        replay['version'] = item['version']
        saved = STATE / 'stages' / item['version'] / item['id'] / 'request.json'
        saved.parent.mkdir(parents=True, exist_ok=True)
        if saved.exists():
            if json.loads(saved.read_bytes()) != replay:
                raise ValueError('A different request is pending')
            print('Reusing the Georgia checkpoint')
        else:
            saved.write_text(json.dumps(replay), encoding='utf8')
    return run(channel, '--acquire', '--state', STATE, '--workspace', WORK, pending=True) == 0


def validate(channel, publish=False):
    if publish and TEST:
        raise SystemExit('A trial cannot publish')
    if channel == 'weekly':
        run(channel, *(['publish'] if publish else ['verify', '--unsigned']), '--build', BUILD)
    else:
        run(channel, '--workspace', WORK, '--state', STATE, '--range-lookup', 'range-lookup.json',
            '--range-lookup-sha256', LOOKUP, *(['--publish'] if publish else []))


def files(channel, archive=None):
    if channel == 'weekly':
        names = archive.namelist() if archive else (f.name for f in BUILD.iterdir())
        return {name: BUILD / name for name in names
                if name in ('recent_layers.json', 'manifest.json') or LAYER.fullmatch(name)}
    plan = json.loads(archive.read('monthly.json') if archive else PLAN.read_bytes())
    item = job(plan)
    if item['state'] != 'staged':
        raise ValueError('Missing country stage')
    key = item['id']
    stage = STAGES / item['version'] / key
    result = {'monthly.json': PLAN}
    for name in (*EVIDENCE, key + '.json', key + '.sqlite3.zip'):
        if (name in archive.namelist() if archive else (stage / name).is_file()):
            result[name] = stage / name
    return result


def transfer(channel):
    # Only public candidates and the exact QA inputs. The workflow encrypts this before upload.
    with zipfile.ZipFile(TRANSFER, 'x', allowZip64=True) as archive:
        for name, path in files(channel).items():
            archive.write(path, name)
    print('Verified candidate ready for encrypted transfer')


def extract(archive, name, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(name) as source, path.open('xb') as target:
        shutil.copyfileobj(source, target, 1024 * 1024)


def restore(channel):
    with zipfile.ZipFile(TRANSFER) as archive:
        allowed = files(channel, archive)
        if not allowed or sorted(allowed) != sorted(archive.namelist()):
            raise ValueError('Unexpected transfer member')
        for name, path in allowed.items():
            extract(archive, name, path)
    if channel == 'monthly':
        item = job(json.loads(PLAN.read_bytes()))
        name = item['id'] + '.sqlite3'
        database = STAGES / item['version'] / item['id'] / name
        with zipfile.ZipFile(allowed[name + '.zip']) as archive:
            if archive.namelist() != [name]:
                raise ValueError('Unexpected country archive')
            extract(archive, name, database)
        for folder in ('pipeline', 'data/generated/mobile_packs'):
            shutil.copytree(folder, WORK / folder)
    print('Restored data only. Revalidation required before publication.')


def checkpoint(channel):
    # Dated eBird progress and GBIF request records survive, never the bulk download.
    if channel == 'weekly':
        for path in (STATE / 'bulk').glob('*'):
            if re.fullmatch(r'[A-Z]{2}(?:-[A-Z]{2})*_\d{4}-\d{2}-\d{2}\.(?:zip|partial)', path.name):
                path.unlink()
        for path in (STATE / 'cache').glob('ebird-*'):
            match = re.fullmatch(r'ebird-[A-Z]{2}-(\d{4}-\d{2}-\d{2})\.(?:hotspots\.json|json|sqlite3)', path.name)
            if match and (dt.date.today() - dt.date.fromisoformat(match[1])).days > 6:
                path.unlink()
    print('Checkpoint ready for encryption')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('channel', choices=['weekly', 'monthly'])
    parser.add_argument('action', choices=['acquire', 'verify', 'publish', 'restore', 'checkpoint'])
    args = parser.parse_args()
    if not Path('range-lookup.json').is_file() or not Path('future/automation').is_dir():
        raise SystemExit('Use the dedicated expanded runtime')
    if args.action == 'acquire':
        STATE.mkdir(exist_ok=True)
        ready = acquire(args.channel)
        if ready:
            validate(args.channel)
            transfer(args.channel)
        else:
            print('No candidate yet. Save state for the next run.')
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf8') as output:
            print('ready=' + str(ready).lower(), file=output)
    elif args.action == 'restore':
        restore(args.channel)
    elif args.action == 'checkpoint':
        checkpoint(args.channel)
    else:
        validate(args.channel, args.action == 'publish')


if __name__ == '__main__':
    main()
