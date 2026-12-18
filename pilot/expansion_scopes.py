"""Explicit catalogue identifiers for the hosted expansion pilot."""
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
