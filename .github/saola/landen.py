"""Country queue. This workflow has no catalogue write or signing permission."""
import base64
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ISO = set('AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'.split())
REPO = 'sauldewulf-boop/wildlife-explorer-data'
FLOW = '.github/workflows/saola-landen.yml'
BASE = Path(os.environ.get('RUNNER_TEMP', '.'))
ROOT = BASE / 'pack'
INDEX = BASE / 'landen.json'
DATA = Path('outputs/next-phase/country-staging/queue/data')
PROBE = os.environ.get('CHECK_ONLY') == 'true'
PREFIX = 'saola-proef' if PROBE else 'saola-landen'
ACTIVE = {'wacht', 'GBIF', 'hervatten'}
STATUSES = ACTIVE | {'controle nodig','klaar voor landcontrole','bestaat al','regiopacks','proef geslaagd'}
TODAY = dt.date.today()
RUN = int(os.environ.get('GITHUB_RUN_ID', '0'))


def codes(text):
    valid, skipped = {}, {}
    for pos, part in enumerate(re.findall(r'[^\s,;]+', text), 1):
        cc = part.upper()
        if part.isascii() and cc in ISO:
            valid[cc] = None
        else:
            # Only echo short, harmless codes into public Markdown and runner commands.
            label = cc if re.fullmatch(r'[A-Za-z0-9_-]{1,12}', part) else f'invoer {pos}'
            skipped[label] = None
    return list(valid), list(skipped)


def report_skipped(skipped, requested):
    labels = ', '.join(skipped[:50])
    if len(skipped) > 50:
        labels += f' en nog {len(skipped) - 50}'
    print('::warning title=Landcodes overgeslagen::Ongeldige landcodes overgeslagen: ' + labels)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf8') as f:
        print('## Overgeslagen invoer\n', file=f)
        print('Ongeldige landcodes overgeslagen: ' + ', '.join(skipped) + '.\n', file=f)
        print('Gebruik ISO-landcodes van twee letters, bijvoorbeeld SE voor Zweden.\n', file=f)
        if requested:
            print('Geldige codes voor controle: ' + ', '.join(requested) + '.', file=f)
        else:
            print('Geen geldige codes. De wachtrij is ongewijzigd.', file=f)


def output(key, value):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf8') as f:
        print(f'{key}={value}', file=f)


def api(path):
    return json.loads(subprocess.check_output(['gh','api',f'repos/{REPO}/{path}']))


def fetch(run, name, folder):
    info = api(f'actions/runs/{run}')
    if (info['head_branch'] != 'main' or info['head_repository']['full_name'] != REPO
            or info['event'] not in ('schedule','workflow_dispatch') or info['path'] != FLOW):
        raise SystemExit('Onverwachte herkomst van de wachtrij')
    subprocess.run(['gh','run','download',str(run),'-R',REPO,'-n',name,'-D',str(folder)],check=True)


def last():
    candidates = {}
    for suffix in ('lijst', 'stand'):
        name = f'{PREFIX}-{suffix}'
        for a in api(f'actions/artifacts?name={name}&per_page=10')['artifacts']:
            run = a['workflow_run']['id']
            if (not a['expired'] and run != RUN and a['workflow_run']['head_branch']=='main'
                    and a['name']==name):
                created = a['created_at']
                previous = candidates.get(run)
                if previous is None or suffix == 'stand':
                    candidates[run] = (created, run, suffix == 'stand', name)
    if not candidates:
        return {}
    _, run, finished, name = max(candidates.values())
    fetch(run,name,BASE/'previous')
    state = json.loads((BASE/'previous/landen.json').read_bytes())
    for cc, item in state.items():
        if (cc not in ISO or item['status'] not in STATUSES
                or not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.add'+cc.lower()+'1',item['version'])
                or type(item.get('run',0)) != int):
            raise SystemExit('Ongeldige opgeslagen status')
    if not finished:
        state = recover(run, state)
    print('Wachtrij hersteld uit run',run)
    return state


def summary(state, title):
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:
        print('##', title, file=f)
        print('Alleen voorbereiding. Publicatie blijft een aparte beslissing.\n',file=f)
        print('| Land | Stand | Laatste controle |', '|---|---|---|', sep='\n',file=f)
        for cc,item in state.items():
            run = item.get('run')
            note = f'[Resultaat](https://github.com/{REPO}/actions/runs/{run})' if run else '–'
            print(f"| {cc} | {item['status']} | {note} |",file=f)


def intake():
    text = os.environ.get('LANDEN', '')
    requested, skipped = codes(text)
    # Only an empty field or a scheduled run should resume without a valid code.
    if text.strip() and not requested and not skipped:
        skipped = ['geen landcode tussen de scheidingstekens']
    if skipped:
        report_skipped(skipped, requested)
        if not requested:
            output('work', 'false')
            output('save', 'false')
            return
    state = last()
    # Dry runs have an independent index and cannot start or alter real work.
    if PROBE and requested:
        state = {}
    for cc in requested:
        if cc not in state:
            state[cc] = dict(version=TODAY.strftime('%Y.%m.%d')+'.add'+cc.lower()+'1',
                             status='regiopacks' if cc in ('US','CN') else 'wacht')
        elif state[cc]['status']=='controle nodig':
            state[cc].update(status='hervatten',tries=0)
    INDEX.write_text(json.dumps(state),encoding='utf8')
    work = any(row['status'] in ACTIVE or (PROBE and row['status']=='proef geslaagd') for row in state.values())
    output('work',str(work).lower())
    output('save',str(bool(requested) or work).lower())
    if not work:
        summary(state, 'Geen openstaande landen')


def catalogues():
    sys.path.insert(0,str(ROOT/'future/lab/recent'))
    from publish_recent_layer import app_accepts
    legacy = json.loads((ROOT/'future/preview/catalog-trust.json').read_bytes())['public_key']
    hosted = (ROOT/'future/preview/catalog-hosted-main-key.txt').read_text().strip()
    scopes = set()
    for branch,file,key in (('main','catalog.json',legacy),('main','catalog-hosted.json',hosted),
                            ('preview','catalog.json',legacy)):
        body = api('contents/'+file+'?ref='+branch)
        catalog = app_accepts(base64.b64decode(body['content']),key,branch,0)
        if not catalog['packs']:
            raise SystemExit('Lege catalogus')
        scopes.update(row.get('region_code') or row['country_code'] for row in catalog['packs'])
    (ROOT/'catalogue.json').write_text(json.dumps(catalog),encoding='utf8')
    return scopes


def select():
    state = json.loads(INDEX.read_bytes())
    existing = catalogues()
    for cc, row in state.items():
        if cc in existing:
            row['status']='bestaat al'
        elif cc in ('US','CN') or any(r.startswith(cc+'-') for r in existing):
            row['status']='regiopacks'
    selected = [cc for cc,row in state.items() if row['status'] in ACTIVE][:4]
    if PROBE and not selected and not os.getenv('LANDEN','').strip():
        selected = [cc for cc,row in state.items() if row['status']=='proef geslaagd'][:4]
    output('matrix',json.dumps(selected, separators=(',',':')))
    output('work',str(bool(selected)).lower())
    INDEX.write_text(json.dumps(state),encoding='utf8')


def prepare():
    fetch(RUN,PREFIX+'-plan',BASE)
    cc=os.environ['CC']
    state=json.loads(INDEX.read_bytes())
    row=state[cc]
    if row['status'] not in ACTIVE and not (PROBE and row['status']=='proef geslaagd'):
        raise SystemExit('Land is niet actief')
    if cc in catalogues():
        raise SystemExit('Land inmiddels gepubliceerd; volgende ronde slaat het over')
    output('version',row['version'])
    if row.get('run'):
        fetch(row['run'],PREFIX+'-data-'+cc,BASE/'prior')
        print('Versleutelde landgegevens opgehaald voor',cc)


def run():
    cc = os.environ['CC']
    row = json.loads(INDEX.read_bytes())[cc]
    cmd = [sys.executable,'-B','-u',str(Path(__file__).with_name('new_country.py').resolve()),cc,row['version']]
    if PROBE:
        if row.get('run') and (ROOT/'proef.txt').read_text() != cc:
            raise SystemExit('Onjuist controlepunt')
        cmd.append('--plan')
    try:
        # Keep time to encrypt and upload progress before the runner times out.
        rc = subprocess.run(cmd,cwd=ROOT,timeout=90*60).returncode
    except subprocess.TimeoutExpired:
        rc = 124
    status = {0:'proef geslaagd' if PROBE else 'klaar voor landcontrole',3:'GBIF',
              124:'hervatten'}.get(rc,'controle nodig')
    if status in ('GBIF','hervatten') and row.get('tries',0)>=7:
        status='controle nodig'
    output('status',status)
    print(cc,status)


def checkpoint():
    # Keep data only. Executable files always come from the pinned runtime.
    with zipfile.ZipFile(BASE/'progress.zip','x',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        if PROBE:
            z.writestr('proef.txt',os.environ['CC'])
        else:
            for folder in (DATA,Path('ebird-cache')):
                for path in (ROOT/folder).rglob('*'):
                    rel=path.relative_to(ROOT)
                    if (path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT.resolve())
                            and path.suffix.lower() not in ('.py','.pyc','.exe','.sh','.ps1','.env','.pem','.key','.jks')
                            and 'photo_models' not in rel.parts):
                        z.write(path,rel.as_posix())


def receipt():
    cc=os.environ['CC']
    status=os.environ['RESULT']
    if status not in STATUSES:
        raise SystemExit('Ongeldig resultaat')
    row=json.loads(INDEX.read_bytes())[cc]
    updated=dict(row,status=status,run=RUN,tries=row.get('tries',0)+1)
    (BASE/'result.json').write_text(json.dumps({'country':cc,'row':updated}),encoding='utf8')


def recover(run, state):
    artifacts=api(f'actions/runs/{run}/artifacts?per_page=100')['artifacts']
    names={a['name'] for a in artifacts if not a['expired']}
    if PREFIX+'-plan' in names:
        folder=BASE/f'plan-{run}'
        fetch(run,PREFIX+'-plan',folder)
        state=json.loads((folder/'landen.json').read_bytes())
    for cc in list(state):
        data=PREFIX+'-data-'+cc
        result=PREFIX+'-result-'+cc
        if data not in names:
            continue
        # Normally only the small receipt is downloaded. If upload of the
        # separate receipt failed, recover it from the checkpoint artifact.
        folder=BASE/f'result-{run}-{cc}'
        fetch(run,result if result in names else data,folder)
        path=folder/'result.json'
        if not path.exists():
            raise SystemExit(f'Controlepunt zonder resultaat voor {cc}; handmatige controle nodig')
        saved=json.loads(path.read_bytes())
        row=saved['row']
        previous=state[cc]
        if (saved['country']!=cc or row['run']!=run or row['version']!=previous['version']
                or row['status'] not in STATUSES or row['tries']!=previous.get('tries',0)+1):
            raise SystemExit('Onverwacht landresultaat')
        state.pop(cc)
        state[cc]=row
    return state


def finish():
    fetch(RUN,PREFIX+'-plan',BASE/'finish')
    state=json.loads((BASE/'finish/landen.json').read_bytes())
    state=recover(RUN,state)
    INDEX.write_text(json.dumps(state),encoding='utf8')
    summary(state,'Proef zonder aanvragen' if PROBE else 'SAOLA-landen')
    if any(row['run']==RUN and row['status']=='controle nodig' for row in state.values() if 'run' in row):
        output('blocked','true')


if __name__=='__main__':
    dict(intake=intake, select=select, prepare=prepare, run=run, checkpoint=checkpoint,
         receipt=receipt, finish=finish)[sys.argv[1]]()
