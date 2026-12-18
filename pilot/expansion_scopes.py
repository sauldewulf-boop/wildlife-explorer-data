"""Explicit catalogue identifiers for the hosted expansion pilot."""
import json
from pathlib import Path

REGIONS = {
    'US-WY': ('Wyoming', 'USA.51_1'),
    'US-MT': ('Montana', 'USA.27_1'),
    'US-CO': ('Colorado', 'USA.6_1'),
}
COUNTRIES = {
    'GM': ('Gambia','gambia_1y'),
    'TW': ('Taiwan','taiwan_1y'),
    'ZA': ('South Africa','south_africa_1y'),
    'BZ': ('Belize','belize_1y'),
    'LU': ('Luxembourg','luxembourg_1y'),
}
SCOPES = tuple(COUNTRIES)+tuple(REGIONS)

def install(updater):
    import build_and_publish_v14 as publisher
    bootstrap = publisher.bootstrap_country_meta

    def metadata(code):
        value = bootstrap(code)
        if code in COUNTRIES:
            value['name'],value['id'] = COUNTRIES[code]
        return value

    publisher.bootstrap_country_meta = metadata
    updater.REGION_PACKS = {**updater.REGION_PACKS,**REGIONS}


def install_griis_scope(scope):
    if scope != 'LU' and scope not in REGIONS:
        return
    import country_introduced as introduced
    original = introduced.checklist

    def checklist(country, cache, *, contiguous_us=False):
        if scope in REGIONS and country == 'US':
            return original(country,cache,contiguous_us=True)
        if country == 'LU' and scope == 'LU':
            key = 'a811c07f-206d-46b8-ad59-93af4e2ce7c0'
            entry = introduced.get('https://api.gbif.org/v1/dataset/'+key).json()
            if (entry.get('key') != key or entry.get('type') != 'CHECKLIST'
                    or entry.get('publishingOrganizationKey') != introduced.PUBLISHER
                    or entry.get('title') not in {
                        'Global Register of Introduced and Invasive Species GRIIS - Luxembourg',
                        'Global Register of Introduced and Invasive Species - Luxembourg',
                    }):
                raise ValueError('Luxembourg GRIIS identity changed. Review source metadata.')
            index = Path(cache)/'griis_datasets.json'
            datasets = json.loads(index.read_bytes()) if index.exists() else []
            normalized = {**entry,'title':introduced.PREFIX+'Luxembourg'}
            datasets = [item for item in datasets if item['key'] != key] + [normalized]
            index.parent.mkdir(parents=True,exist_ok=True)
            pending = index.with_suffix('.tmp')
            pending.write_text(json.dumps(datasets),encoding='utf8')
            pending.replace(index)
        return original(country,cache,contiguous_us=contiguous_us)

    introduced.checklist = checklist
