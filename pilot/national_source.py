"""Country-scoped CoL to AviList 2026 / MDD 2.5 reconciliation before indexing."""
from collections import Counter
from contextlib import closing
import json
import shutil
import sqlite3
import zipfile

from canonical_taxonomy import norm, reference, source_hash

PACKS = {'GE':'ge_1y', 'NL':'nl_1y', 'PL':'poland_1y', 'CZ':'czechia_1y', 'LU':'luxembourg_1y'}
PIN = 'cab9b06c19d1be13a7cfb05f7bed2a6639e90e09e6ec6504bf3940a860f4ac49'
POLICY = 'national-source-review-v2'
# Original CoL key AND binomial required. Unlisted splits remain blocked.
RULES = {}
for line in """54MTB Tamias sibiricus Eutamias sibiricus
CPPDW Zapornia parva
CNWNW Grus virgo
TMX9 Charadrius morinellus Eudromias morinellus
TMWL Charadrius alexandrinus Anarhynchus alexandrinus
CTW5J Clanga pomarina
CPZZL Ardea ibis
39FTN Emberiza schoeniclus Schoeniclus schoeniclus
DDBLT Curruca nisoria
DDBMF Curruca curruca
598TT Troglodytes troglodytes Nannus troglodytes
7TKLR Eptesicus nilssonii Cnephaeus nilssonii
6FZ6J Eptesicus serotinus Cnephaeus serotinus
439CH Microtus oeconomus Alexandromys oeconomus
MLPT Bos bonasus
CND78 Antigone vipio
CND6Y Antigone canadensis
CP3N7 Menelikornis leucotis
D5JSP Gulosus aristotelis
39FTR Emberiza spodocephala Schoeniclus spodocephalus
NBQ3Z Curruca undata
54HRH Taeniopygia bichenovii Stizoptera bichenovii
D5KCG Ardenna gravis
454Q4 Myodes glareolus Clethrionomys glareolus
3BG5Q Erythrura gouldiae Chloebia gouldiae
DDDMC Suthora webbiana
7VV7P Microtus arvalis
4398S Microtus agrestis
H3SY Arvicola amphibius
VG7Z Circus cyaneus
5X6P9 Calandrella brachydactyla
6H2XM Erithacus rubecula
44Q67 Muscicapa striata
QLXL Canis lupus
44QYC Mustela putorius
53HGR Sus scrofa
3DXW2 Felis silvestris
SLBSS Rupicapra asiatica Rupicapra rupicapra
CPCMT Porphyrio poliocephalus Porphyrio porphyrio
YNHH Corvus cornix Corvus corone
DGN9 Anas carolinensis Anas crecca
8TTQ Acanthis hornemanni Acanthis flammea
4QFXW Puffinus mauretanicus Puffinus yelkouan
79QRF Saxicola stejnegeri Saxicola maurus""".splitlines():
    key, genus, epithet, *target = line.split()
    RULES[key, genus+' '+epithet] = ' '.join(target or [genus, epithet])

EXCLUDE = {'Mammuthus primigenius':'extinct', 'Coelodonta antiquitatis':'extinct',
           'Ovis aries':'domestic', 'Bubalus bubalis':'domestic',
           'Sus domesticus':'domestic', 'Canis familiaris':'domestic',
           'Mustela furo':'domestic', 'Charadrius tricollaris':'unconfirmed range'}


HISTORICAL = {
    'microtus arvalis': {'microtus mystacinus','microtus obscurus'},
    'microtus agrestis': {'microtus rozianus'},
    'arvicola amphibius': {'arvicola destructor'},
    'circus cyaneus': {'circus hudsonius'},
    'calandrella brachydactyla': {'calandrella dukhunensis'},
    'sus scrofa': {'sus domesticus'},
    'felis silvestris': {'felis lybica'},
    'canis lupus': {'canis familiaris'},
    'mustela putorius': {'mustela furo'},
}


# Luxembourg's completed GBIF request supplies the exact local species keys.
# AviList v2026 and MDD 2.5 keep the competing Asian and American taxa distinct.
LUXEMBOURG_CONCEPTS = {
    ('T56G', 'Cervus elaphus'): 'cervus canadensis',
    ('34GHX', 'Delichon urbicum'): 'delichon lagopodum',
    ('3F6VX', 'Gallinula chloropus'): 'gallinula galeata',
}


def digest(path):
    stat = path.stat()
    return source_hash(path,stat.st_size,stat.st_mtime_ns)


def rows(stream):
    header = stream.readline()
    cols = header.decode('utf-8-sig').strip().lower().split('\t')
    key, name, weight = (cols.index(k) for k in ('specieskey','species','occurrence_count'))
    yield header
    for line in stream:
        fields = line.split(b'\t')
        yield (fields[key].decode(),fields[name].decode()), int(fields[weight]), fields, key, name


def curate(archive, state):
    original = archive.with_name('source-unfiltered.zip')
    audit = archive.with_name('national-source.json')
    if not original.exists():
        tmp = original.with_suffix('.tmp')
        shutil.copyfile(archive,tmp)
        tmp.replace(original)
    if audit.exists():
        prior = json.loads(audit.read_bytes())
        if prior['original'] != digest(original) or prior['key'] != state['download_key']:
            raise ValueError('Original GBIF source changed')
        if prior['policy']==POLICY and prior['filtered']==digest(archive):
            return prior
    tmp = archive.with_suffix('.reviewing')
    names, totals, held, merged = {}, Counter(), Counter(), Counter()
    with zipfile.ZipFile(original) as src:
        member, = src.namelist()
        with src.open(member) as f:
            it = rows(f)
            header = next(it)
            for pair, weight, *_ in it:
                if names.setdefault(pair[1], pair) != pair or weight <= 0:
                    raise ValueError('Ambiguous source key or invalid count')
        with src.open(member) as f, zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as out, out.open(member,'w') as dest:
            it = rows(f)
            dest.write(next(it))
            for pair, weight, fields, k, n in it:
                key, name = pair
                reason = EXCLUDE.get(name)
                if state['country_code']=='GE' and name=='Microtus arvalis':
                    reason = 'unresolved Caucasus vole split'
                if {'x','×'}.intersection(name.split()):
                    reason = 'hybrid'
                if reason:
                    held[reason+' | '+name] += weight
                    continue
                target = RULES.get(pair,name)
                if target != name and target in names:
                    parent = names[target]
                    if parent not in {('YNHJ','Corvus corone'),('DGND','Anas crecca'),
                                      ('8TTP','Acanthis flammea'),('6XQRF','Saxicola maurus')}:
                        raise ValueError('Review new parent collision: '+name)
                    merged[name+' -> '+target] += weight
                    fields[k],fields[n] = parent[0].encode(),target.encode()
                    key = parent[0]
                totals[key] += weight
                dest.write(b'\t'.join(fields))
    tmp.replace(archive)
    report = dict(policy=POLICY,key=state['download_key'],original=digest(original),
                  filtered=digest(archive),held=held,merged=merged,counts=totals)
    tmp.write_text(json.dumps(report,indent=2),encoding='utf8')
    tmp.replace(audit)
    return report


def decisions(stage, meta):
    if reference()[-1] != PIN or PACKS.get(meta['country_code']) != meta['id']:
        raise ValueError('Recheck national taxon concepts for this reference or scope')
    audit = json.loads((stage/'national-source.json').read_bytes())
    if (audit['policy'] != POLICY or audit['key'] != meta['source_gbif_sql_download_key']
            or audit['original'] != digest(stage/'source-unfiltered.zip')
            or audit['filtered'] != digest(stage/'source.zip')):
        raise ValueError('National source evidence changed')
    mappings = json.loads((stage/'taxonomy-report.json').read_bytes())['mappings']
    ids = Counter(r['species_id'] for r in mappings)
    for row in mappings:
        key, name, sid = row['source_key'], row['source_name'], row['species_id']
        target = RULES.get((key,name))
        if meta['country_code']=='LU' and (key,name) in LUXEMBOURG_CONCEPTS:
            target = name
        if target:
            if ids[sid] != 1:
                raise ValueError('Ambiguous assignment for '+name)
            yield sid, target, audit['counts'][key], name


def verified(stage, meta):
    if meta['national_source_review'] != digest(stage/'national-source.json'):
        raise ValueError('National review changed')
    return {sid:[norm(target), count] for sid,target,count,_ in decisions(stage,meta)
            if norm(target) in reference()[2]['review']}


def reconcile(database, meta):
    taxa, aliases, *_ = reference()
    changes = []
    with closing(sqlite3.connect(database)) as db, db:
        for sid,target,count,source in decisions(database.parent,meta):
            accepted = norm(target)
            group = taxa[accepted][0]
            actual = db.execute('SELECT species_group,scientific_name,sum(occurrence_count) FROM observations '
                                'WHERE species_id=? GROUP BY 1,2',(sid,)).fetchall()
            if len(actual)!=1 or actual[0][0]!=group or actual[0][2]!=count:
                raise ValueError('Source ID/count mismatch for '+source)
            old = actual[0][1]
            if norm(old) in taxa and norm(old)!=accepted:
                raise ValueError('Conflicting current species: '+old)
            removed = []
            for alias, in db.execute('SELECT scientific_name_norm FROM species_aliases WHERE species_id=?',(sid,)).fetchall():
                other = aliases.get(norm(alias),norm(alias))
                if other in taxa and other!=accepted:
                    allowed = HISTORICAL.get(accepted, set())
                    if meta['country_code']=='LU':
                        local = {alternative for (_, name), alternative in LUXEMBOURG_CONCEPTS.items()
                                 if norm(name)==accepted}
                        allowed = allowed | local
                    if other not in allowed:
                        raise ValueError('Unreviewed competing alias for '+source+': '+other)
                    removed.append(alias)
                    db.execute('DELETE FROM species_aliases WHERE species_id=? AND scientific_name_norm=?',(sid,alias))
            db.execute('INSERT OR IGNORE INTO species_aliases VALUES (?,?)',(sid,accepted))
            if old!=target:
                db.execute('UPDATE observations SET scientific_name=?, scientific_name_norm=? WHERE species_id=?',
                           (target,accepted,sid))
            changes.append(dict(id=sid,source=source,previous=old,accepted=target,count=count,removed=removed))
    database.with_name('national-decisions.json').write_text(json.dumps(changes,indent=2),encoding='utf8')
    meta['national_source_review'] = digest(database.with_name('national-source.json'))
    database.with_suffix('.json').write_text(json.dumps(meta,indent=2),encoding='utf8')


def install(updater, code):
    if code not in PACKS:
        return
    original = updater.build
    updater.BUILD_POLICY += '+'+POLICY

    def build(entry,state,archive,info,stage):
        if entry['id'] != PACKS[code] or state['country_code'] != code:
            raise ValueError('Wrong national source')
        curate(archive,state)
        entry = dict(entry)
        entry.pop('national_source_review',None)
        database,meta = original(entry,state,archive,info,stage)
        if 'national_source_review' not in meta:
            reconcile(database,meta)
        verified(stage,meta)
        return database,meta
    updater.build = build

