"""Resume the read-only Jordan pilot from another hosted runner's artifact."""
import json
import os
from pathlib import Path
import subprocess

repo = 'sauldewulf-boop/wildlife-explorer-data'
workflow = 'saola-scheduled-pilot.yml'
checkpoint = 'saola-jo-checkpoint-v1'
done = 'saola-jo-finished-v1'
root = Path(os.environ['RUNNER_TEMP'])

def gh(*args):
    return json.loads(subprocess.check_output(['gh',*args]))

runs = gh('api',f'repos/{repo}/actions/workflows/{workflow}/runs?branch=main&status=success&per_page=30')['workflow_runs']
found = {}
for run in runs:
    artifacts = gh('api',f"repos/{repo}/actions/runs/{run['id']}/artifacts")['artifacts']
    for a in artifacts:
        if not a['expired'] and a['name'] in (checkpoint,done):
            found.setdefault(a['name'],run['id'])
    if done in found:
        break
if done in found:
    action = 'complete'
elif checkpoint in found:
    action = 'resume'
    folder = root/'resume'
    subprocess.run(['gh','run','download',str(found[checkpoint]),'--repo',repo,'--name',checkpoint,'--dir',str(folder)],check=True)
    state = json.loads((folder/'request.json').read_bytes())
    import datetime as dt,re
    end = dt.date.fromisoformat(state['window_end'])
    if (state['countries'] != ['JO'] or not re.fullmatch(r'\d{7}-\d{15}',state['download_key'])
            or not 0 <= (dt.date.today()-end).days <= 6):
        raise SystemExit('Invalid or expired checkpoint')
    source = Path('pilot-code/pilot/outputs/lab/recent/bulk')
    source.mkdir(parents=True,exist_ok=True)
    (source/f'JO_{end.isoformat()}.json').write_text(json.dumps(state),encoding='utf8')
    with open(os.environ['GITHUB_ENV'],'a') as f:
        print(f'WINDOW_END={end.isoformat()}',file=f)
    print(f'Resuming the saved request from run {found[checkpoint]} via {os.environ["GITHUB_EVENT_NAME"]}.')
else:
    action = 'start'
with open(os.environ['GITHUB_OUTPUT'],'a') as f:
    print(f'action={action}',file=f)

