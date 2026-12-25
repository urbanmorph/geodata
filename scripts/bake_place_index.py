#!/usr/bin/env python3
"""
The places the home search and every map's search box know: states, districts, towns, talukas, blocks,
constituencies, parks, rivers and reservoirs in one file ("big"), villages, gram panchayats, stations, highways and
canals in another ("small"). Both are name indexes (scripts/bake_name_index.py says how the file works) made from
many layers: an entry's kind is 10 times the place's position in TIERS plus the usual 0, 1 or 2, so one read finds
a name in all of them and the page lists a district before a village of that name.

It also writes the extent of every layer's map (its tile file's header), so a search offers a map only for places
it covers.

web/public/api-data/place-index.json   (committed) the two files, their tiers and the layers they were made from
web/public/api-data/place-names.json  (committed) state, district, town and taluka names, for closest-spelling
web/public/api-data/layer-extents.json (committed) {layer id: [w, s, e, n]}

web/tests/place-index-fresh.test.ts fails when a source layer or a layer's tiles have changed since.

Run (R2 creds in the env for upload). A second run with nothing changed does nothing:
    python3 -u scripts/bake_place_index.py bake
    python3 -u scripts/bake_place_index.py upload
"""
from __future__ import annotations

import argparse
import heapq
import json
import struct
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_name_index as names  # noqa: E402
import pipeline  # noqa: E402
from bake_filter_stats import CATALOG, source_of  # noqa: E402
from pipeline import log  # noqa: E402

VERSION = 3
PUBLIC = HERE.parent / 'web' / 'public' / 'api-data'
MANIFEST = PUBLIC / 'place-index.json'
EXTENTS = PUBLIC / 'layer-extents.json'
NAMES = PUBLIC / 'place-names.json'
SPELL = ('lgd_states', 'lgd_districts', 'towns', 'lgd_subdistricts')  # a tie goes to the bigger place
TOWNS = HERE.parent / 'shared' / 'town_index.json'
WORK = pipeline.work_dir('place_index', 'PLACE_INDEX_WORK')

# (layer, what one is called, whether a map can be taken to it: a place on land people name to say where)
TIERS: dict[str, list[tuple[str, str, bool]]] = {
    'big': [('lgd_states', 'State', True), ('lgd_districts', 'District', True), ('towns', 'Town', True),
            ('lgd_subdistricts', 'Taluka or tehsil', True), ('lgd_blocks', 'Block', True),
            ('lgd_parliament', 'Lok Sabha seat', False), ('lgd_assembly', 'Assembly seat', False),
            ('gs_wildlife', 'Protected area', False), ('wris_rivers', 'River', False),
            ('wris_reservoirs', 'Reservoir', False)],
    'small': [('lgd_villages', 'Village', True), ('lgd_panchayats', 'Gram panchayat', True),
              ('ir_stations', 'Railway station', False), ('gs_highways', 'Highway', False),
              ('wris_canals', 'Canal', False)],
}
TOWN_SPEC = {'name': 'name', 'also': ['alt1', 'alt2', 'alt3'], 'context': ['state']}


def town_rows() -> list[dict]:
    """The towns of the ward maps, once each (a town of two ward maps is one place)."""
    out = {}
    for name, state, _wards, w, s, e, n, others, _layer, _id in json.loads(TOWNS.read_text())['towns']:
        alts = [*others, None, None, None][:3]
        out.setdefault((name.lower(), state), {'name': name, 'state': state, 'xmin': w, 'ymin': s, 'xmax': e, 'ymax': n,
                                               **{f'alt{i + 1}': a for i, a in enumerate(alts)}})
    return list(out.values())


def tier_entries(position: int, rows):
    for r in rows:
        r[1] += 10 * position
        yield r


def file_of(group: str, sources: dict[str, dict], specs: dict[str, dict], spell: dict[str, list[str]]) -> dict:
    """Bake one of the two files; its manifest."""
    WORK.mkdir(parents=True, exist_ok=True)
    kept: list[list] = []
    counts = {}
    for i, (lid, label, _) in enumerate(TIERS[group]):
        con = pipeline.make_con(temp_dir=WORK / 'tmp', memory_limit='16GB')
        if lid == 'towns':
            src = WORK / 'towns.json'
            src.write_text(json.dumps(town_rows()))
            url = str(WORK / 'towns.parquet')
            con.execute(f"COPY (SELECT * FROM read_json('{src}', columns = {{name: 'VARCHAR', state: 'VARCHAR', "
                        "alt1: 'VARCHAR', alt2: 'VARCHAR', alt3: 'VARCHAR', xmin: 'DOUBLE', ymin: 'DOUBLE', xmax: 'DOUBLE', "
                        f"ymax: 'DOUBLE'}})) TO '{url}' (FORMAT parquet)")
        else:
            url = sources[lid]['url']
            con.execute('INSTALL httpfs; LOAD httpfs; SET http_retries = 8; SET http_retry_wait_ms = 2000;')
        names.load(con, url, TOWN_SPEC if lid == 'towns' else specs[lid], None)
        # sorted here as the pages compare keys: by code point
        kept.append(sorted(tier_entries(i, names.entries(con)), key=lambda r: (r[0], r[1])))
        counts[lid] = con.execute('SELECT count(*) FROM places').fetchone()[0]
        if lid in SPELL:
            spell[lid] = [r[0] for r in con.execute('SELECT DISTINCT name FROM places ORDER BY name').fetchall()]
        con.close()
        log(f'{group}: {lid} {counts[lid]:,} places ({label})')
    part = WORK / f'{group}.part.idx'
    info = names.pack(heapq.merge(*kept, key=lambda r: (r[0], r[1])), part)
    name = f'places-{group}.{pipeline.file_md5(part)[:8]}.idx'
    part.replace(WORK / name)
    return {'url': f'{pipeline.R2_PUBLIC}/{names.R2_PREFIX}/{name}', **info, 'places': sum(counts.values()),
            'tiers': [{'layer': 'sbm_wards' if lid == 'towns' else lid, 'label': label, 'place': place}
                      for lid, label, place in TIERS[group]]}


def tile_extent(url: str) -> list[float]:
    """[w, s, e, n] from a PMTiles v3 header (bytes 102 to 118, degrees times 10 million)."""
    def read() -> bytes:
        if local := pipeline.local_copy(url):
            with local.open('rb') as f:
                return f.read(127)
        # Cloudflare turns away Python's own user agent
        req = urllib.request.Request(url, headers={'Range': 'bytes=0-126', 'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read(127)
    head = pipeline.with_retries(read)
    if head[:7] != b'PMTiles' or len(head) < 118:
        raise ValueError(f'{url} is not a PMTiles file')
    return [round(v / 1e7, 3) for v in struct.unpack('<4i', head[102:118])]


def bake_extents(catalog: dict) -> None:
    try:
        old = json.loads(EXTENTS.read_text())
    except (OSError, ValueError):
        old = {'tiles': {}, 'extents': {}}
    tiles = {x['id']: x['pmtiles']['url'] for x in catalog['layers'] if (x.get('pmtiles') or {}).get('url')}
    todo = [i for i, u in tiles.items() if old['tiles'].get(i) != u.rsplit('/', 1)[1]]
    with ThreadPoolExecutor(8) as ex:
        new = dict(zip(todo, ex.map(lambda i: tile_extent(tiles[i]), todo)))
    pipeline.write_json(EXTENTS, {'tiles': {i: tiles[i].rsplit('/', 1)[1] for i in sorted(tiles)},
                                  'extents': {i: new.get(i) or old['extents'][i] for i in sorted(tiles)}})
    log(f'{len(todo)} layer extent(s) read, {len(tiles)} in all')


def sources_of(catalog: dict) -> dict[str, dict]:
    ids = {lid for tiers in TIERS.values() for lid, _, _ in tiers} - {'towns'}
    out = {x['id']: source_of(x) for x in catalog['layers'] if x['id'] in ids}
    return {**dict(sorted(out.items())), 'towns': {'md5': pipeline.file_md5(TOWNS)}}


def bake() -> int:
    catalog, specs = json.loads(CATALOG.read_text()), json.loads(names.SPEC.read_text())
    bake_extents(catalog)
    sources = sources_of(catalog)
    stamp = {'version': VERSION, 'made_of': {g: [list(t) for t in ts] for g, ts in TIERS.items()}, 'sources': sources,
             'search': {i: specs[i] for i in sources if i != 'towns'}}
    try:
        old = json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        old = {}
    if all(old.get(k) == v for k, v in stamp.items()):
        log('place index is up to date')
        return 0
    spell: dict[str, list[str]] = {}
    out = {g: file_of(g, sources, specs, spell) for g in TIERS}
    listed = list(dict.fromkeys(n for lid in SPELL for n in spell[lid]))
    major = len({n for lid in SPELL[:2] for n in spell[lid]})
    pipeline.write_json(NAMES, {'major': major, 'names': listed})
    pipeline.write_json(MANIFEST, {**stamp, **out})
    for g, m in out.items():
        log(f"{g}: {m['places']:,} places, {m['entries']:,} entries, {m['blocks']} blocks, {m['bytes'] / 1e6:.2f} MB")
    return 0


def upload() -> int:
    s3, m = pipeline.r2_client(), json.loads(MANIFEST.read_text())
    for g in TIERS:
        name = m[g]['url'].rsplit('/', 1)[1]
        pipeline.r2_upload_retrying(s3, WORK / name, f'{names.R2_PREFIX}/{name}')
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['bake', 'upload'])
    return bake() if ap.parse_args(argv).step == 'bake' else upload()


if __name__ == '__main__':
    sys.exit(main())
