#!/usr/bin/env python3
"""
Bake two list layers drawn by LGD units, each a bharatlas compilation of official lists (CC0, sources in
the notes), both requested through Take part (anonymous):

  autonomous_councils        Autonomous councils outside the Sixth Schedule (autonomous_councils.py)
  tribal_development_areas   ITDAs/ITDPs, MADA pockets, MADA clusters, the Sahariya area (tribal_development_areas.py)

Every listed unit is a row; one with no LGD boundary found is kept without geometry (mapped = false,
why_unmapped says why), so each layer holds its whole list.

Usage:
    python3 -u scripts/bake_councils_tda.py bake       # local files in data/councils_tda/out/
    python3 -u scripts/bake_councils_tda.py upload     # every format to R2 (content-versioned keys; md5-skipped)
    python3 -u scripts/bake_councils_tda.py register   # patch catalog.json + manifest from the summary
    python3 -u scripts/bake_councils_tda.py stats      # the Filter panel's stats, from the local parquet

Idempotent: the lists and matches are rebuilt from the cached sources, uploads skip on an md5 match and
register patches by layer id.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import autonomous_councils as ac  # noqa: E402
import bake_designations as bd  # noqa: E402
import pipeline  # noqa: E402
import tribal_development_areas as tda  # noqa: E402

ROOT = HERE.parent
CATALOG = ROOT / 'catalog.json'
MANIFEST = HERE / 'external-ingested.json'
OUT = ROOT / 'data' / 'councils_tda' / 'out'
GEO = bd.RAW / 'geo'
EXT = bd.EXT
R2_PREFIX = {'autonomous_councils': 'boundaries/autonomous-councils',
             'tribal_development_areas': 'boundaries/tribal-development-areas'}
LICENCE = 'CC0-1.0'
ATTRIBUTION = {'autonomous_councils': {'name': 'bharatlas, compiled from the council notifications',
                                       'url': 'https://bharatlas.com'},
               'tribal_development_areas': {'name': 'bharatlas, compiled from the Ministry of Tribal Affairs and '
                                                    'state tribal department lists', 'url': 'https://bharatlas.com'}}
LABEL = {'autonomous_councils': 'Autonomous councils outside the Sixth Schedule',
         'tribal_development_areas': 'Tribal development areas (ITDA, ITDP, MADA pockets and clusters)'}
UNIT = {'autonomous_councils': 'council villages and areas', 'tribal_development_areas': 'areas'}
TILE_FIELDS = {'autonomous_councils': ['name', 'council', 'district', 'state', 'part'],
               'tribal_development_areas': ['name', 'unit', 'type', 'district', 'state']}
TAGS = {
    'autonomous_councils': ['autonomous council', 'statutory council', 'tribal council', 'Moran', 'Matak',
                            'Bodo Kachari', 'Deori', 'Thengal Kachari', 'Mising', 'Rabha Hasong', 'Tiwa',
                            'Sonowal Kachari', 'Kamatapur', 'Assam', 'hill council', 'Manipur ADC',
                            'autonomous district council', 'Gorkhaland', 'GTA', 'Darjeeling', 'Sinlung',
                            'Hmar', 'Deuri', 'tribal', 'villages', 'boundaries'],
    'tribal_development_areas': ['ITDA', 'ITDP', 'Integrated Tribal Development Agency',
                                 'Integrated Tribal Development Project', 'MADA', 'MADA pocket', 'cluster',
                                 'Modified Area Development Approach', 'Tribal Sub Plan', 'TSP', 'Sahariya',
                                 'PVTG', 'tribal', 'Adivasi', 'scheduled tribes', 'tribal development',
                                 'districts', 'blocks', 'villages', 'boundaries'],
}
# Who asked for the layer (shown as "Requested by"); both came anonymously through Take part.
REQUESTED_BY = {'autonomous_councils': {'anonymous': True}, 'tribal_development_areas': {'anonymous': True}}
BOOLS = {'part', 'mapped', 'scheduled'}
INTS = {'total_population', 'st_population'}


def typed(row: dict) -> dict:
    """A feature row with real booleans and numbers (the builders write text)."""
    out = {}
    for k, v in row.items():
        if k in BOOLS:
            out[k] = v if isinstance(v, bool) else (None if v == '' else str(v) == 'True')
        elif k in INTS:
            out[k] = int(v) if str(v).strip().isdigit() else None
        elif k == 'lgd_code':
            out[k] = str(v)
        else:
            out[k] = v
    return out


def parts_of(rows: list[dict]) -> dict[int, list]:
    return {i: [(r['lgd_layer'], r['lgd_code'])] for i, r in enumerate(rows) if r['mapped'] and r['lgd_code']}


def counts(layer_id: str, rows: list[dict]) -> dict:
    group = 'council' if layer_id == 'autonomous_councils' else 'type'
    by: dict[str, dict] = {}
    for r in rows:
        key = 'counted only' if r.get('feature') == 'state' else r[group]   # counted by the Ministry, no area
        g = by.setdefault(key, {'rows': 0, 'mapped': 0, 'part': 0, 'listed_no_boundary': 0,
                                'states': Counter(), 'units': set()})
        g['rows'] += 1
        g['mapped'] += bool(r['mapped'])
        g['part'] += bool(r.get('part'))
        g['listed_no_boundary'] += bool(not r['mapped'] and r.get('lgd_code'))
        g['states'][r['state']] += 1
        g['units'].add(r.get('unit') or r.get('council'))
    return {k: {**v, 'states': dict(v['states']), 'units': len(v['units'])} for k, v in sorted(by.items())}


def build_rows(layer_id: str) -> list[dict]:
    module = ac if layer_id == 'autonomous_councils' else tda
    rows = module.all_features()
    module.write(rows)
    return [typed(r) for r in rows]


def geometry_sources() -> None:
    import bake_formats
    for layer in ('lgd_villages', 'lgd_subdistricts', 'lgd_districts', 'lgd_blocks'):
        dest = GEO / f'{layer}.parquet'
        if not dest.exists():
            bake_formats.fetch_layer_file(CATALOG, layer, 'parquet', dest)


def bake() -> dict:
    geometry_sources()
    con = pipeline.make_con()
    con.execute('INSTALL spatial; LOAD spatial;')
    summary = {}
    for layer_id in LABEL:
        rows = build_rows(layer_id)
        pipeline.log(f'{layer_id}: {len(rows):,} rows, {sum(r["mapped"] for r in rows):,} drawn')
        s = bd.write_lgd_layer(con, OUT, GEO, layer_id, rows, parts_of(rows), TILE_FIELDS[layer_id])
        summary[layer_id] = {**s, 'counts': counts(layer_id, rows)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=2, default=str))
    return summary


# ── notes ────────────────────────────────────────────────────────────────────

# Assam's councils in the notes' order, each with the notification its villages come from.
ASSAM_SOURCES = {
    'Moran Autonomous Council': 'Social Justice and Empowerment eCF No.246773/770 (2026)',
    'Matak Autonomous Council': 'Social Justice and Empowerment eCF No.246718/458 (2026)',
    'Bodo Kachari Welfare Autonomous Council': 'Tribal Affairs (Plain) ECF No.513453/302 (22 May 2025)',
    'Mising Autonomous Council': 'Tribal Affairs (Plain) ECF No.293103/1076 (10 January 2025) as modified by '
                                 'E 293103/1224 (28 July 2026, two villages deleted), E 293103/1284 and E 293103/1285 '
                                 '(3 September 2026, two villages moved); E 293103/1215 (21 July 2026) is cited but '
                                 'not published in the gazette archive, so not applied',
    'Sonowal Kachari Autonomous Council': 'Tribal Affairs (Plain) ECF No.292611/545 (6 September 2024) as modified '
                                          'by ECF No.292711/651 (27 December 2024)',
    'Deori Autonomous Council': 'WPT&BC TAD/BC/615/2018/171 (22 June 2022)',
    'Thengal Kachari Autonomous Council': 'TAD/BC/16/09/40 (21 April 2010, as used for the 2022 election)',
    'Rabha Hasong Autonomous Council': 'Assam Gazette No.192, TAD/BC/135/2005/10 (17 May 2005, core area)',
    'Tiwa Autonomous Council': 'Assam Gazette No.191, TAD/BC/134/2005/16 (17 May 2005, core and satellite areas) '
                               'and the villages Tribal Affairs (Plain) E.340223/313 (3 August 2024) adds',
}
ASSAM = list(ASSAM_SOURCES)


def _n(c: dict, k: str) -> str:
    return f"{c.get(k, {}).get('rows', 0):,}"


def councils_notes(s: dict) -> str:
    c = s['counts']
    listed = sum(c[k]['rows'] for k in ASSAM if k in c)
    drawn = sum(c[k]['mapped'] for k in ASSAM if k in c)
    part = sum(c[k]['part'] for k in ASSAM if k in c)
    no_boundary = sum(c[k].get('listed_no_boundary', 0) for k in ASSAM if k in c)
    councils = '; '.join(f"{k.replace(' Autonomous Council', '')} ({_n(c, k)} villages, {src})"
                         for k, src in ASSAM_SOURCES.items())
    return (
        'Autonomous councils created by state law, outside the Sixth Schedule (the Sixth Schedule councils are in '
        f'scheduled_areas_sixth). Assam, from the notifications that list each council\'s villages: {councils}. '
        'The Mising, Sonowal Kachari, Rabha Hasong and Tiwa lists are scanned gazettes, read from the page images. '
        'Manipur: the six Autonomous District Councils under the Manipur (Hill Areas) '
        'District Councils Act, 1971, drawn by the hill districts they serve and the districts carved from them '
        'in 2016. West Bengal: the Gorkhaland Territorial Administration (West Bengal Act 20 of 2011), drawn by '
        'its hill sub-divisions and the 18 Siliguri mouzas the Act names. Mizoram: the Sinlung Hills Council, '
        f'listed by village. Each feature is an LGD village, sub-district or district. In Assam, {part:,} of the '
        f'{listed:,} listed villages are notified only in part (where the community lives); part is true for '
        'them and the whole village is drawn, so the drawn area is larger than the council\'s. Each listed village '
        'is looked up in LGD\'s village list of 6 December 2026 (today\'s names and circles) and drawn by its LGD '
        'code; failing that, by its name among the 2011 Census villages LGD\'s boundaries carry (matched_in says '
        'which; match says how: exact, exact_alias for a name in brackets, exact_in_circle, fuzzy or '
        'close_in_circle, the last two only with the same village numbers, first letter and kind of village '
        '(N.C., tea estate, forest village); near_neighbours for a near spelling or shared name settled by place, '
        'the one best-spelled candidate among the villages already drawn in its constituency or circle). '
        f'{drawn:,} of the {listed:,} are drawn. {no_boundary:,} more are in LGD\'s list (their LGD code is '
        'given) but LGD has no boundary for them: its boundary layer covers about 55% of Assam\'s villages. The '
        'rest (villages LGD does not list under that name, municipal wards, forest villages) and all Mizoram '
        'villages (no LGD boundaries) are rows without geometry; why_unmapped says why. Not yet included: the '
        'Kamatapur council (no village list notified). A compilation for reference, not a legal '
        'record: the notifications prevail.')


def tda_notes(s: dict) -> str:
    c = s['counts']
    get = lambda k: c.get(k, {'rows': 0, 'mapped': 0, 'units': 0})   # noqa: E731
    itd = [get('ITDP'), get('ITDA')]
    mada = [get('MADA pocket'), get('MADA cluster')]
    pvtg = get('PVTG area')
    return (
        'Integrated Tribal Development Agencies and Projects (ITDA, ITDP), the Modified Area Development Approach '
        '(MADA) pockets and clusters of the Tribal Sub Plan, and the areas of agencies for Particularly Vulnerable '
        'Tribal Groups (PVTG); type says which. Each row is a unit an agency works in, drawn by its LGD boundary, '
        'and a unit it covers only in part is named (partly). ITDPs are notified by block, so a district is drawn '
        'only where an official source makes it the agency\'s area: Jharkhand\'s wholly Scheduled districts '
        '(Scheduled Areas Order 2007), Maharashtra\'s district-wide ITDPs, Manipur\'s, Sikkim\'s and Karnataka\'s '
        'ITDPs named after their districts, and the Chhattisgarh and Madhya Pradesh ITDPs whose block count is the '
        'whole district; a district split since is drawn as its successors. Every other ITDP in the Ministry of '
        'Tribal Affairs\' Area Statement (as on 1.6.2016) that has no published block list, among them Assam\'s 19 '
        '(2016 ARIAS plan), West Bengal\'s and Uttar Pradesh\'s, is listed without geometry (match: district_only) '
        'until one is found. Block, mandal, taluka and village lists replace the districts where they exist: '
        'Odisha\'s 23 ITDAs by block (2024); Gujarat\'s 14 ITDPs by their 53 blocks (the Tribal Development '
        'Department\'s list, matched to LGD by the requester); Kerala\'s 7 by the blocks in an RTI reply; Andhra '
        'Pradesh\'s ITDAs by the 77 mandals of G.O.Ms.No.16 (2019), Tribal Sub-Plan mandals marked (partly); '
        'Telangana\'s by the Scheduled Area mandals of G.O.Ms.No.89 (2015) and ITDA Eturnagaram by village; Tamil '
        'Nadu\'s 10 by village (Tribal Sub Plan 2015-16); Himachal Pradesh\'s, Rajasthan\'s and 12 of '
        'Maharashtra\'s by tehsil or taluka; and parts of Jharkhand, Chhattisgarh and Madhya Pradesh by block. '
        f"MADA: {mada[0].get('units', 0) + mada[1].get('units', 0)} MADA pockets and clusters drawn: Rajasthan's "
        'and Maharashtra\'s (TRTI Pune) by village, joined on the 2011 Census code, with each village\'s total and ST '
        'population (Maharashtra: the ITDP of each pocket is in source_ref); Odisha\'s by '
        'block (2015-16 list) and Himachal Pradesh\'s two (Chamba and Bhatiyat blocks), both marked (partly) since '
        'a pocket is a group of villages. Andhra Pradesh, Chhattisgarh, Gujarat, Jharkhand, Madhya Pradesh, '
        'Uttar Pradesh, West Bengal and Bihar publish only counts, kept as rows without geometry, as '
        'are the ITDPs counted in Andaman and Nicobar and in Daman and Diu. PVTG: Rajasthan\'s Sahariya area by '
        'village, Madhya Pradesh\'s Sahariya and Baiga agencies by district, and Odisha\'s micro project agencies '
        'by block (partly). source_ref names the list behind each row. '
        f'Drawn: {sum(x["mapped"] for x in itd):,} of {sum(x["rows"] for x in itd):,} ITDA/ITDP rows, '
        f'{sum(x["mapped"] for x in mada):,} of {sum(x["rows"] for x in mada):,} MADA rows and '
        f'{pvtg["mapped"]:,} of {pvtg["rows"]:,} PVTG rows; the rest are rows without geometry, why_unmapped says '
        'why. A compilation for reference, not a legal record: the government lists prevail.')


def notes(layer_id: str, s: dict) -> str:
    return councils_notes(s) if layer_id == 'autonomous_councils' else tda_notes(s)


def description(layer_id: str) -> str:
    if layer_id == 'autonomous_councils':
        return ('Autonomous councils created by state law, outside the Sixth Schedule: Assam\'s statutory councils '
                'by their notified villages, Manipur\'s hill district councils, the Gorkhaland Territorial '
                'Administration and the Sinlung Hills Council.')
    return ('Integrated Tribal Development Agencies and Projects, MADA pockets and clusters, and PVTG agency areas, '
            'by the blocks, mandals, talukas or villages they cover, or by district where that is their notified '
            'area.')


# ── catalog ──────────────────────────────────────────────────────────────────

def catalog_entry(layer_id: str, s: dict, fetched_at: str) -> dict:
    att = ATTRIBUTION[layer_id]
    return {'id': layer_id, 'level': layer_id, 'source': att['name'], 'rows': s['rows'],
            **pipeline.format_blocks(EXT, s['names'], s['sizes'], f'{pipeline.R2_PUBLIC}/{R2_PREFIX[layer_id]}'),
            'licence': LICENCE, 'attribution': {'primary': dict(att), 'publisher': None},
            'category': 'boundaries', 'provenance': 'curated', 'fetched_at': fetched_at,
            'notes': notes(layer_id, s), 'tags': TAGS[layer_id], 'requested_by': dict(REQUESTED_BY[layer_id])}


def upload() -> None:
    for layer_id in LABEL:
        pipeline.upload_layer(OUT, layer_id, EXT, R2_PREFIX[layer_id])


def register() -> None:
    summary = json.loads((OUT / 'summary.json').read_text())
    for layer_id in LABEL:
        s = summary[layer_id]
        att = ATTRIBUTION[layer_id]
        meta = {'label': LABEL[layer_id], 'unit': UNIT[layer_id], 'description': description(layer_id)}
        row = {'id': layer_id, 'name': LABEL[layer_id], 'level': layer_id, 'category': 'boundaries',
               'source': att['name'], 'description': meta['description'], 'unit': UNIT[layer_id],
               'features': s['rows'], 'license': LICENCE, 'r2_prefix': R2_PREFIX[layer_id],
               **pipeline.manifest_files(s['names'], s['sizes']), 'source_url': att['url'],
               'source_org': att['name'], 'notes': notes(layer_id, s), 'tags': TAGS[layer_id]}
        pipeline.register_layer(CATALOG, MANIFEST, catalog_entry(layer_id, s, pipeline.now_iso()), row, meta,
                                attribution=(att['name'], att), category=('boundaries', 'Boundaries'))


def stats() -> None:
    """The Filter panel's stats for each layer, read from the local parquet (same bytes as the catalog's)."""
    import bake_filter_stats
    catalog = json.loads(CATALOG.read_text())
    for layer_id in LABEL:
        layer = next(x for x in catalog['layers'] if x['id'] == layer_id)
        if not bake_filter_stats.bake_layer(layer, read=OUT / f'{layer_id}.parquet'):
            raise RuntimeError(f'{layer_id}: no complete filter stats')


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    steps = {'bake': bake, 'upload': upload, 'register': register, 'stats': stats}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    steps[sys.argv[1]]()
