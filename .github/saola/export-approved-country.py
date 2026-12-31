"""Transfer an independently validated country stage, not runner credentials or caches."""
import hashlib,json,os,re,sys,zipfile
import landen
CC=os.environ['CC']; VERSION=os.environ['VERSION']; SOURCE_RUN=int(os.environ['SOURCE_RUN'])
if CC not in landen.ISO or not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}\.add'+CC.lower()+'1',VERSION):raise SystemExit('Unexpected country or version')

def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def fetch():
    landen.fetch(SOURCE_RUN,'saola-landen-data-'+CC,landen.BASE/'prior')
    proof=json.loads((landen.BASE/'prior/result.json').read_bytes());row=proof['row']
    if proof['country']!=CC or row['run']!=SOURCE_RUN or row['version']!=VERSION or row['status']!='klaar voor landcontrole':raise SystemExit('Country is not independently validated')

def pack():
    stage_root=landen.ROOT/landen.DATA/'generated/gbif_bulk/country_summary_updates'/VERSION
    stages=list(stage_root.glob('*/validated.json'))
    if len(stages)!=1:raise SystemExit('Unique validated country stage required')
    stage=stages[0].parent;records=list(stage.glob('*_1y.json'))
    if len(records)!=1:raise SystemExit('Unique country metadata required')
    meta=json.loads(records[0].read_bytes());receipt=json.loads(stages[0].read_bytes());qa=json.loads((stage/'independent-qa.json').read_bytes())
    if meta['country_code']!=CC or meta['version']!=VERSION or meta.get('region_code') or not re.fullmatch(r'[a-z0-9_]+_1y',meta['id']):raise SystemExit('Country identity mismatch')
    if meta['file_name']!=meta['id']+'.sqlite3.zip':raise SystemExit('Unexpected archive name')
    archive=stage/meta['file_name'];checks=qa.get('integrity',{})
    required_checks=('source_weight_matches_pack','map_plus_hidden_matches','zip_valid','archive_hash_matches','sqlite_hash_matches','archive_database_matches','recent_weight_matches_metadata')
    if not (digest(archive)==receipt['sha256']==meta['sha256'] and archive.stat().st_size==meta['size_bytes'] and qa.get('metadata')==meta and checks.get('quick_check')=='ok' and all(checks.get(k) is True for k in required_checks)):raise SystemExit('Independent archive validation mismatch')
    with zipfile.ZipFile(archive) as z:
        member=meta['id']+'.sqlite3'
        if z.namelist()!=[member]:raise SystemExit('Unexpected archive members')
        with z.open(member) as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=meta['sqlite_sha256']:raise SystemExit('Database hash mismatch')
    files=[records[0].name,archive.name,'validated.json','independent-qa.json','taxonomy-label-review.json','taxonomy-report.json','national-source.json','national-decisions.json','source.zip','source-unfiltered.zip','source-original.zip','portrait-coverage.json']
    required={'validated.json','independent-qa.json','taxonomy-label-review.json','taxonomy-report.json','national-source.json','national-decisions.json','source.zip','source-unfiltered.zip'}
    if any(not (stage/name).is_file() for name in required):raise SystemExit('Missing required national evidence')
    with zipfile.ZipFile(landen.BASE/'public-stage.zip','x',zipfile.ZIP_STORED) as out:
        for name in files:
            path=stage/name
            if path.is_file() and not path.is_symlink():out.write(path,name)
    print('Exact validated country stage prepared',CC,VERSION,archive.stat().st_size)

if __name__=='__main__': {'fetch':fetch,'pack':pack}[sys.argv[1]]()

