"""Resume only this workflow's latest matching authenticated state, including failed acquisitions."""
import json, os, subprocess
from pathlib import Path
repo = 'sauldewulf-boop/wildlife-explorer-data'
name = 'state-' + os.environ['CHANNEL'] + '-' + os.environ['SAOLA_TEST'] + '-v1'
def api(route):
    return json.loads(subprocess.check_output(['gh','api','repos/'+repo+'/actions/'+route]))
for item in api('artifacts?name='+name+'&per_page=30')['artifacts']:
    run_id = item['workflow_run']['id']
    if item['expired'] or run_id >= int(os.environ['GITHUB_RUN_ID']):
        continue
    info = api('runs/'+str(run_id))
    if (info['head_branch'] == 'main' and info['head_repository']['full_name'] == repo
            and info['event'] in ('schedule','workflow_dispatch')
            and info['path'] == '.github/workflows/saola-hosted-updates.yml'):
        subprocess.run(['gh','run','download',str(run_id),'-R',repo,'-n',name,'-D',
                        str(Path(os.environ['RUNNER_TEMP'])/'prior')], check=True)
        print('Previous checkpoint from run',run_id)
        break
else:
    print('No previous checkpoint. Start from the signed hosted catalogue.')
