import json
import os
from pathlib import Path
import sqlite3
import sys

root,workspace = map(Path,sys.argv[1:3])
version = sys.argv[3]
sys.path[:0] = [str(root/'future/pipeline'),str(workspace/'pipeline')]
from country_stage_qa import inspect, require_bound_qa
from canonical_taxonomy import require_ready, reference
from pack_endemism import compare, supported
import update_all_country_packs as updater
from portrait_pack_updates import source_pack

scope = os.getenv('SAOLA_PACK_SCOPE','GE')
from expansion_scopes import COUNTRIES, REGIONS
if scope in COUNTRIES:
    packid = COUNTRIES[scope][1]
elif scope in REGIONS:
    packid = f'united_states_{scope.split("-")[1].lower()}_1y'
else:
    assert scope=='GE'
    packid = 'ge_1y'
stage = updater.STAGE/version/packid
meta = json.loads((stage/(packid+'.json')).read_bytes())
receipt = json.loads((stage/'validated.json').read_bytes())
assert meta['sha256'] == receipt['sha256']
qa = inspect(stage,workspace)
require_bound_qa(qa,meta)
require_ready(stage,meta,publishing=True)
data = json.loads((root/'future/preview/country-endemics-data.js').read_text().split('=',1)[1].strip()[:-1])
from preview_reader import load_preview
old = next((p for p in load_preview()['packs'] if p['id']==packid),None)
if old:
    assert receipt['previous_sha256'] == old['sha256']
with sqlite3.connect((stage/(packid+'.sqlite3')).resolve().as_uri()+'?mode=ro',uri=True) as db:
    if scope=='GE':
        compare(db,data['countries'][scope],reference()[1],{})
    elif scope=='LU':
        assert scope in supported(data,{})
        compare(db,data['countries'][scope],reference()[1],{})
    else:
        print('New country requires reviewed endemism before publication.')
    if old and old.get('portrait_policy')=='portrait-v2' and old.get('species_photo_count'):
        db.execute('ATTACH DATABASE ? AS old',(source_pack(updater,old).resolve().as_uri()+'?mode=ro',))
        mismatches = db.execute("""
            SELECT count(*) FROM old.species_photos p
            JOIN (SELECT DISTINCT scientific_name_norm FROM observations) o USING(scientific_name_norm)
            LEFT JOIN main.species_photos n USING(scientific_name_norm)
            WHERE n.image_webp IS NOT p.image_webp OR n.license IS NOT p.license
               OR n.attribution IS NOT p.attribution OR n.source_url IS NOT p.source_url
        """).fetchone()[0]
        assert not mismatches, 'Existing portraits changed for retained species'
print(f"Verified the {scope} pack archive with {qa['species_total']} species and {qa['photo_count']} portraits.")

