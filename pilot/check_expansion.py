"""Exercise the real country-pack SQL planning for all expansion scopes."""
import datetime as dt
from pathlib import Path
import shutil
import sys
import urllib.parse
from urllib.request import urlopen
import json

root = Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root/'pipeline'))
sys.path.insert(0,str(root/'future/pipeline'))
from expansion_scopes import SCOPES, REGIONS, install
from preview_reader import load_preview
import update_all_country_packs as updater

install(updater)
updater.catalog = lambda: (load_preview(),None)
entries = updater.specs(SCOPES)
assert len(entries)==len(SCOPES)
for entry,grid in entries:
    country = entry['country_code']
    scope = entry.get('region_code') or country
    gid = entry.get('region_gid')
    latest = updater.latest_ebird_year(country,gid)
    sql = updater.query(country,grid,latest,dt.date.today().year-1,gid)
    result = updater.gbif.json_request('https://api.gbif.org/v1/occurrence/download/request/validate',
        {'format':'SQL_TSV_ZIP','sql':sql})
    if not isinstance(result,dict) or result.get('status')=='INVALID':
        raise ValueError(f'GBIF rejected the query for {scope}')
    if gid:
        params = urllib.parse.urlencode(dict(country='US',gadmGid=gid,limit=15,hasCoordinate='true'))
        with urlopen('https://api.gbif.org/v1/occurrence/search?'+params,timeout=30) as r:
            records=json.load(r)['results']
        assert records and all(x['gadm']['level1']['name']==REGIONS[scope][0] and x['gadm']['level1']['gid']==gid for x in records)
    print(scope,entry['id'],entry['name'],f'grid {1/grid:.3f}',flush=True)
