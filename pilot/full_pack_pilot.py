"""Run the standard Georgia staging pipeline on a disposable hosted runner."""
import base64
import datetime as dt
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
from types import SimpleNamespace

root = Path(sys.argv[1]).resolve()
version = dt.date.today().strftime('%Y.%m.%d')+'.hosted1'
workspace = root/'outputs/next-phase/country-staging/hosted'
workspace.mkdir(parents=True,exist_ok=True)
for path in ('pipeline','data/generated/mobile_packs'):
    shutil.copytree(root/path, workspace/path, dirs_exist_ok=True)
scope = os.getenv('SAOLA_PACK_SCOPE','GE')
if os.getenv('SAOLA_REPLAY_GE') == 'true' or os.getenv('SAOLA_REPLAY_GAMBIA') == 'true' or scope=='LU':
    replay = {'GE':'georgia-replay-request.json','GM':'gambia-replay-request.json','LU':'luxembourg-replay-request.json'}
    request = json.loads(Path(__file__).with_name(replay[scope]).read_bytes())
    request['version'] = version
    stage = workspace/'data/generated/gbif_bulk/country_summary_updates'/version/request['pack_id']
    stage.mkdir(parents=True,exist_ok=True)
    (stage/'request.json').write_text(json.dumps(request),encoding='utf8')
    print('Replaying verified Georgia GBIF request',request['download_key'],flush=True)
shutil.copyfile(Path(__file__).with_name('avilist-cornell-codes.json'),
                root/'future/pipeline/avilist-cornell-codes.json')
shutil.copyfile(Path(__file__).with_name('expansion_scopes.py'),root/'future/pipeline/expansion_scopes.py')
for name in ('national_source.py','run_staged_updater.py','pack_endemism.py'):
    shutil.copyfile(Path(__file__).with_name(name),root/'future/pipeline'/name)
shutil.copyfile(Path(__file__).with_name('scope-endemics.js'),root/'future/preview/country-endemics-data.js')
sys.path[:0] = [str(root/'future/pipeline'),str(workspace/'pipeline')]
import request_ebird_grid_summary as gbif
import update_all_country_packs as updater
from expansion_scopes import SCOPES
import catalog_auth
sys.path.insert(0,str(Path(__file__).with_name('future')/'lab/recent'))
from publish_recent_layer import app_accepts

original_authenticate = catalog_auth.authenticated

def authenticate_catalogue(channel, raw):
    if not catalog_auth.HEADER.match(raw):
        return original_authenticate(channel, raw)
    trust = json.loads(catalog_auth.TRUST.read_bytes())['public_key']
    return app_accepts(raw, trust, channel, 0)

catalog_auth.authenticated = authenticate_catalogue
scope = os.getenv('SAOLA_PACK_SCOPE','GE')
assert scope in ('GE',*SCOPES)

def get_credentials(_):
    return os.environ['SAOLA_GBIF_USERNAME'],os.environ['SAOLA_GBIF_PASSWORD']

def basic_auth(username,password):
    return 'Basic '+base64.b64encode(f'{username}:{password}'.encode()).decode('ascii')

gbif.credential_module = lambda: SimpleNamespace(
    DEFAULT_CREDENTIAL_TARGET='hosted',
    read_windows_generic_credential=get_credentials,
    basic_auth_header=basic_auth)
sys.argv = [str(root/'future/pipeline/run_staged_updater.py'),
            '--workspace',str(workspace),'--catalog-branch','preview','--no-publish',
            '--only',scope,'--version',version,'--wait']
(root/'latest-stage.txt').write_text(version,encoding='ascii')
os.chdir(workspace)
runpy.run_path(sys.argv[0],run_name='__main__')

