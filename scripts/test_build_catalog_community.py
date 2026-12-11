"""build_catalog.py: the full rebuild is retired (catalog.json is patched in
place); its carry-forward helpers, which kept community layers alive across a
rebuild, stay pinned here.

Community submissions are baked straight into catalog.json by
bake_community.py (id `c_<id>`, provenance:'community'); build_catalog.py
never reconstructs them from its curated sources. The only thing that keeps
them alive across a rebuild is carry_forward_unbuilt -- so we pin it here.
A future refactor that breaks this fails loudly instead of silently
nuking every community contribution.

Run: python3 -m pytest scripts/test_build_catalog_community.py -v"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))


def test_carry_forward_preserves_community_entries() -> None:
    import build_catalog
    built = [{'id': 'lgd_states', 'provenance': 'curated'}]
    prev = {
        'lgd_states': {'id': 'lgd_states', 'provenance': 'curated'},
        'c_nL7zNStsW3': {'id': 'c_nL7zNStsW3', 'provenance': 'community', 'rows': 779},
    }
    out = build_catalog.carry_forward_unbuilt(built, prev)
    ids = [l['id'] for l in out]
    assert 'c_nL7zNStsW3' in ids, 'community entry was dropped by a full rebuild'
    assert ids.count('lgd_states') == 1, 'a freshly-built layer must not be duplicated'
    # The carried-forward entry is the prev one, verbatim.
    community = next(l for l in out if l['id'] == 'c_nL7zNStsW3')
    assert community['rows'] == 779


def test_carry_forward_does_not_clobber_rebuilt_layers() -> None:
    import build_catalog
    built = [{'id': 'lgd_states', 'provenance': 'curated', 'rows': 36}]
    prev = {'lgd_states': {'id': 'lgd_states', 'provenance': 'curated', 'rows': 999}}
    out = build_catalog.carry_forward_unbuilt(built, prev)
    # The fresh build wins for ids it produced; prev is only a fallback.
    assert [l['rows'] for l in out if l['id'] == 'lgd_states'] == [36]


def test_a_geoboundaries_layer_refreshed_after_the_build_keeps_its_refresh() -> None:
    # refresh_geoboundaries.py publishes versioned files from geoBoundaries' current build; a rebuild from the
    # pinned commit in sources/geoboundaries must not put the old files back
    import build_catalog
    R2 = 'https://data.bharatlas.com/geoboundaries'
    built = {'id': 'gb_adm3', 'rows': 6824, 'geojson': {'url': f'{R2}/IND_ADM3.geojson'}}
    refreshed = {'id': 'gb_adm3', 'rows': 6820, 'geojson': {'url': f'{R2}/IND_ADM3.db0dfa78.geojson'}}
    assert build_catalog.unless_refreshed(built, refreshed) == refreshed
    assert build_catalog.unless_refreshed(built, {**refreshed, 'geojson': built['geojson']}) == built
    assert build_catalog.unless_refreshed(built, None) == built


def test_the_full_rebuild_is_retired(tmp_path) -> None:
    """build() crashed (KeyError on 30 manifest sources missing from ATTR) and, fixed, would
    drop 27 attribution and 4 level entries: catalog.json is patched in place, never rebuilt
    (audit 2026-12-12 DC1). Running the script refuses and changes nothing; the constants and
    helpers other scripts import stay."""
    import hashlib
    import subprocess
    import build_catalog
    assert not hasattr(build_catalog, 'build')
    for name in ('ATTR', 'LEVELS', 'LAYERS', 'YASHVEER_HOSTED', 'CATEGORIES', 'R2', 'carry_forward_unbuilt',
                 'carry_forward_from_prev', 'provenance_for'):
        assert hasattr(build_catalog, name), name
    catalog = ROOT / 'catalog.json'
    before = hashlib.md5(catalog.read_bytes()).hexdigest()
    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build_catalog.py')], capture_output=True, text=True,
                       cwd=tmp_path, timeout=60)
    assert r.returncode == 2
    assert 'patch catalog.json in place' in r.stderr
    assert hashlib.md5(catalog.read_bytes()).hexdigest() == before
