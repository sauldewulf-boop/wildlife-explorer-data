"""Normal snapshotted updater with explicit future-only optional enrichment."""
import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--workspace', type=Path, required=True)
parser.add_argument('--admin-regions', action='store_true')
parser.add_argument('--backbone-fallback', action='store_true')
parser.add_argument('--catalog-branch', choices=('main','preview'), default='main')
arguments, remaining = parser.parse_known_args()
if '--no-publish' not in remaining:
    raise SystemExit('Staging must remain non-publishing')
sys.path.insert(0, str(arguments.workspace.resolve() / 'pipeline'))
import update_all_country_packs as updater
if arguments.backbone_fallback:
    from source_taxonomy_fallback import install as install_source_fallback
    install_source_fallback(updater)
extended = (arguments.admin_regions or arguments.backbone_fallback or arguments.catalog_branch == 'preview')
if extended:
    from taxonomy_reference_recovery import install as install_taxonomy_recovery
    install_taxonomy_recovery(updater)
    from marine_family_compatibility import install as install_marine_compatibility
    install_marine_compatibility(updater)
    from introduced_scope import install as install_introduced_scope
    install_introduced_scope(updater)
if arguments.catalog_branch == 'preview':
    from expansion_scopes import install as install_expansion, install_griis_scope
    install_expansion(updater)
    from national_source import install as national_review
    if '--only' in remaining:
        scope = remaining[remaining.index('--only')+1]
        install_griis_scope(scope)
        national_review(updater, scope)
    from preview_publication import catalogue
    updater.catalog = lambda: catalogue('preview')
if arguments.admin_regions:
    from admin_regions import install
    install(updater)
if extended:
    from portrait_identity_guard import install as install_portrait_identity_guard
    install_portrait_identity_guard(updater)
from canonical_taxonomy import install as install_taxonomy_gate, require_current_avilist
if '--plan' not in remaining:
    try:
        version = require_current_avilist()
    except ValueError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
    print(f'Bird taxonomy verified: AviList {version}', flush=True)
install_taxonomy_gate(updater)
from ebird_recent import install as install_recent
install_recent(updater)
sys.argv = ['update_all_country_packs.py', *remaining]
raise SystemExit(updater.main())
