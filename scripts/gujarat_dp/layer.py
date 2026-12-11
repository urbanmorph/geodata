"""The Gujarat District Panchayat seats layer: its seat rows, the village -> seat table, its notes and its entry,
every count read from the reconciled files (reconciled/<district>/villages.csv and dp_seats.geojson, summary.csv,
source_errors.csv, readiness.csv) of the districts marked ready, across both data roots: the 25 districts on a 2026
order (data/gujarat_dp/reconciled) and the 9 polled on an older one (data/gujarat_dp/older/reconciled).

The release reads only the columns it lists (SEAT_COLUMNS, VILLAGE_COLUMNS): no population, printed or Census, and
no evidence text. Nothing here writes the site's layer list: catalog_entry() returns the entry for a later step."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

LAYER = 'gujarat_dp_seats_2026'
LICENCE = 'CC-BY-4.0'
ORDERS_URL = 'https://sec.gujarat.gov.in/dp-delimination-2026.htm'
SEC = 'https://sec.gujarat.gov.in/'
SPLIT_FLAG = 'shares_a_village'                   # seat property: the seat holds a village drawn in another seat too
LISTED_COLUMN = 'listed_without_geometry'         # seat property: places the order lists that are not drawn
LISTED = 'listed_no_geometry'
NAMES = {'amreli': 'Amreli', 'anand': 'Anand', 'aravalli': 'Aravalli', 'banaskantha': 'Banaskantha',
         'bhavnagar': 'Bhavnagar', 'chhotaudepur': 'Chhota Udepur', 'dahod': 'Dahod',
         'devbhumi_dwarka': 'Devbhumi Dwarka', 'gandhinagar': 'Gandhinagar', 'kachchh': 'Kachchh', 'kheda': 'Kheda',
         'mahesana': 'Mahesana', 'mahisagar': 'Mahisagar', 'morbi': 'Morbi', 'narmada': 'Narmada',
         'navsari': 'Navsari', 'panchamahal': 'Panchmahal', 'porbandar': 'Porbandar', 'sabarkantha': 'Sabarkantha',
         'surat': 'Surat', 'surendranagar': 'Surendranagar', 'tapi': 'Tapi', 'vadodara': 'Vadodara',
         'valsad': 'Valsad', 'vav_tharad': 'Vav-Tharad', 'ahmedabad': 'Ahmedabad', 'bharuch': 'Bharuch',
         'botad': 'Botad', 'dang': 'Dang', 'gir_somnath': 'Gir Somnath', 'jamnagar': 'Jamnagar',
         'junagadh': 'Junagadh', 'patan': 'Patan', 'rajkot': 'Rajkot'}
# the districts polled in 2026 on an older delimitation: (order year, DP order file under images/pdf/ on the SEC site,
# per older_orders/REPORT.md)
OLDER = {'ahmedabad': (2020, 'Ahmedabad-DP-2020.pdf'), 'bharuch': (2020, 'Bharuch-DP-2020.pdf'),
         'gir_somnath': (2020, 'GirSomnath-DP-2020.pdf'), 'patan': (2020, 'Patan-DP-2020.pdf'),
         'rajkot': (2020, 'Rajkot-DP-2020.pdf'), 'botad': (2015, 'Botad-DP-2015.pdf'),
         'dang': (2015, 'Dang-DP-2015.pdf'), 'jamnagar': (2015, 'Jamnagar-DP-2015.pdf'),
         'junagadh': (2015, 'Junaghad-DP-2015.pdf')}
# order dates as the orders print them (pass 2 notes); the rest are not recorded and are left empty
ORDER_DATES = {'ahmedabad': '2020-10-01', 'rajkot': '2020-10-01', 'patan': '2020-10', 'botad': '2015-09-03',
               'jamnagar': '2015-09-03', 'junagadh': '2015-09-03', 'dang': '2015-09', 'vadodara': '2026-02-25',
               'valsad': '2026-03-18'}
SEAT_COLUMNS = ['seat_id', 'district', 'dp_no', 'dp_name_gu', 'dp_name_latin', 'taluka', 'taluka_gu', 'reservation',
                'reservation_order', 'order_url', 'order_date', 'order_type', 'delimitation_year', 'tp_seats',
                'villages', 'villages_count', LISTED_COLUMN, SPLIT_FLAG, 'corrected_boundaries',
                'older_delimitation', 'preliminary_order']
TILE_FIELDS = ['district', 'dp_no', 'dp_name_latin', 'dp_name_gu', 'taluka', 'reservation', 'delimitation_year',
               'order_type']
VILLAGE_COLUMNS = ['district', 'taluka', 'tp_no', 'tp_name_gu', 'dp_no', 'dp_name_latin', 'lgd_code', 'village',
                   'village_printed', 'match_status', 'drawn', 'drawn_with_boundary_of', 'delimitation_year',
                   'order_type']


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _names(slugs: list[str]) -> str:
    names = [NAMES.get(s, s) for s in slugs]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _no(x) -> int:
    return int(str(x))


def order_meta(slug: str, older: bool, order: str) -> dict:
    """Where a district's seats come from: the order's URL, date, kind and delimitation year."""
    year, pdf = OLDER.get(slug, (2026, ''))
    return {'order_url': f'{SEC}images/pdf/{pdf}' if older else ORDERS_URL, 'order_date': ORDER_DATES.get(slug, ''),
            'order_type': 'preliminary' if order == 'preliminary' else 'final', 'delimitation_year': year,
            'older_delimitation': older, 'preliminary_order': order == 'preliminary'}


def ready(roots: list[tuple[Path, bool]]) -> list[tuple[str, Path, bool, dict]]:
    """(district, its reconciled root, older?, its summary row) of every district readiness.csv marks ready."""
    out = []
    for root, older in roots:
        status = {r['district']: r['status'] for r in _read(root / 'readiness.csv')}
        for s in _read(root / 'summary.csv'):
            if status.get(s['district']) == 'ready':
                out.append((s['district'], root, older, s))
    return sorted(out, key=lambda x: x[0])


def drawn(r: dict, polys: set) -> bool:
    """Whether a row's village is drawn: a code, a polygon in the file (its own, or its partner's when the source
    swapped the two), and not logged as not drawn."""
    return bool(r['final_code']) and r['no_polygon'] != 'True' and (r['geometry_from'] or r['final_code']) in polys


def _join(items) -> str:
    return '; '.join(dict.fromkeys(i for i in items if i))


def seat_features(roots: list[tuple[Path, bool]], polys: set) -> list[dict]:
    """GeoJSON features of every seat of the ready districts, with SEAT_COLUMNS only."""
    feats = []
    for slug, root, older, summ in ready(roots):
        meta = order_meta(slug, older, summ['order'])
        by_dp = defaultdict(list)
        for r in _read(root / slug / 'villages.csv'):
            if r['dp_no'] != '':
                by_dp[_no(r['dp_no'])].append(r)
        gj = json.loads((root / slug / 'dp_seats.geojson').read_text(encoding='utf-8'))
        for f in gj['features']:
            p, rs = f['properties'], by_dp.get(_no(f['properties']['dp_no']), [])
            props = {'seat_id': f"{slug}-{_no(p['dp_no']):02d}", 'district': NAMES[slug], 'dp_no': _no(p['dp_no']),
                     'dp_name_gu': p['dp_name_gu'], 'dp_name_latin': p['dp_name_latin'],
                     'taluka': p['taluka_latin'], 'taluka_gu': p['taluka_gu'], 'reservation': p['reservation'],
                     'reservation_order': p.get('reservation_order') if older else None,
                     **{k: meta[k] for k in ('order_url', 'order_date', 'order_type', 'delimitation_year')},
                     'tp_seats': _join(f"{r['taluka_latin']} {r['tp_no']} {r['tp_name_gu']}" for r in rs),
                     'villages': _join(f"{r['final_code']} {r['final_name']}" for r in rs if r['final_code']),
                     'villages_count': len({r['final_code'] for r in rs if r['final_code']}),
                     LISTED_COLUMN: _join(r['village_latin'] for r in rs if not drawn(r, polys)),
                     SPLIT_FLAG: bool(p.get(SPLIT_FLAG)),
                     'corrected_boundaries': _join(r['final_code'] for r in rs if r['geometry_from']),
                     'older_delimitation': meta['older_delimitation'], 'preliminary_order': meta['preliminary_order']}
            feats.append({'type': 'Feature', 'geometry': f['geometry'], 'properties': props})
    return feats


def village_rows(roots: list[tuple[Path, bool]], polys: set) -> list[dict]:
    """The village -> seat table: every printed row of the ready districts (drawn or not), VILLAGE_COLUMNS only."""
    out = []
    for slug, root, older, summ in ready(roots):
        meta = order_meta(slug, older, summ['order'])
        for r in _read(root / slug / 'villages.csv'):
            out.append({'district': NAMES[slug], 'taluka': r['taluka_latin'], 'tp_no': _no(r['tp_no']),
                        'tp_name_gu': r['tp_name_gu'], 'dp_no': _no(r['dp_no']), 'dp_name_latin': r['dp_name_latin'],
                        'lgd_code': r['final_code'], 'village': r['final_name'], 'village_printed': r['village_gu'],
                        'match_status': r['status'], 'drawn': drawn(r, polys),
                        'drawn_with_boundary_of': r['geometry_from'] if drawn(r, polys) else '',
                        'delimitation_year': meta['delimitation_year'], 'order_type': meta['order_type']})
    return out


def stats(roots: list[tuple[Path, bool]], polys: set) -> dict:
    """Counts for the notes, from the ready districts of both roots."""
    rdy = ready(roots)
    included = [d for d, *_ in rdy]
    every = sorted({r['district'] for root, _ in roots for r in _read(root / 'summary.csv')})
    split = not_drawn = 0
    errors = []
    for slug, root, _, _ in rdy:
        seats = defaultdict(set)
        for r in _read(root / slug / 'villages.csv'):
            if drawn(r, polys):
                seats[r['geometry_from'] or r['final_code']].add(r['dp_no'])
            elif r['status'] != 'review':
                not_drawn += 1
        split += sum(len(s) > 1 for s in seats.values())
    for root, _ in roots:
        errors += [e for e in _read(root / 'source_errors.csv') if e['district'] in included]
    return {'included': included, 'checking': [d for d in every if d not in included],
            'older': {d: OLDER[d][0] for d, _, older, _ in rdy if older},
            'preliminary': [d for d, _, _, s in rdy if s['order'] == 'preliminary'],
            'seats': sum(int(s['dp_seats']) for *_, s in rdy), 'split_villages': split, 'not_drawn': not_drawn,
            'corrected': len({(e['district'], e['lgd_code']) for e in errors if e['status'] == 'corrected'}),
            'undrawn': len({(e['district'], e['lgd_code']) for e in errors if e['status'] == 'not drawn'})}


def _plural(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def notes(s: dict) -> str:
    """Five to seven plain sentences of counts (the district names live in the layer's own fields): source and
    method, coverage, older and preliminary orders, overlaps, what is not drawn, corrections, towns, authority, credit."""
    years = ' or '.join(str(y) for y in sorted(set(s['older'].values()), reverse=True))
    older = f" {len(s['older'])} of them polled in 2026 on older orders ({years});" if s['older'] else ''
    k = len(s['preliminary'])
    prelim = (f" {_plural(k, 'district is', 'districts are')} drawn from "
              f"{'the only order published, a preliminary one' if k == 1 else 'preliminary orders, the only ones published'}"
              ".") if k else ''
    left = f" {len(s['checking'])} districts are left out while their seats are still being checked." \
        if s['checking'] else ''
    n, m = s['split_villages'], s['not_drawn']
    coverage = (older + left).rstrip(';')
    if older and not left:
        coverage = coverage.rstrip(';') + '.'
    return (
        f"District Panchayat seats ({s['seats']}) in {len(s['included'])} Gujarat districts, drawn from the State "
        "Election Commission's delimitation orders as the union of the LGD village boundaries each order lists."
        + coverage + prelim + ' '
        f"{_plural(n, 'village', 'villages')} split between seats by ward {'is' if n == 1 else 'are'} drawn whole "
        f"in each, so those seats overlap ({SPLIT_FLAG}). "
        f"{_plural(m, 'place', 'places')} the orders list, mostly hamlets and forest settlements, "
        f"{'has' if m == 1 else 'have'} no published boundary and {'is' if m == 1 else 'are'} named but not drawn "
        f"({LISTED_COLUMN}); some are populated, so a seat can look smaller than its printed population. "
        f"{_plural(s['corrected'], 'boundary', 'boundaries')} the source had swapped "
        f"{'was' if s['corrected'] == 1 else 'were'} corrected. "
        "Towns are not in District Panchayats and show as gaps; this is not an official map, the order's own map "
        "is the authority. "
        f"Licence {LICENCE}: credit the State Election Commission, Gujarat; village boundaries from LGD/NIC via "
        "ramSeraph.")


def catalog_entry(s: dict, blocks: dict) -> dict:
    """The layer's entry, with the download blocks of the files the upload step published. It was requested
    through Take part, and the requester left the credit blank where the form said "Leave blank to stay
    anonymous": a choice to stay anonymous, credited as "Requested anonymously"."""
    return {'id': LAYER, 'level': LAYER, 'source': 'SEC Gujarat', 'rows': s['seats'], **blocks, 'licence': LICENCE,
            'attribution': {'primary': {'name': 'State Election Commission, Gujarat', 'url': ORDERS_URL},
                            'publisher': {'name': 'LGD/NIC via ramSeraph', 'role': 'village boundaries',
                                          'url': 'https://github.com/ramSeraph/indian_admin_boundaries'}},
            'category': 'people', 'provenance': 'curated', 'requested_by': {'anonymous': True},
            'fetched_at': s['fetched_at'], 'notes': notes(s),
            'source_check': {'method': 'manual', 'url': ORDERS_URL,
                             'reason': 'scanned orders read page by page; re-check the SEC pages for final orders '
                                       '(Vadodara and Gandhinagar are preliminary) and new delimitations'},
            'refresh': {'class': 'slow', 'check': 'monthly', 'rebuild': 'on_change', 'release': 'on_rebuild',
                        'audit': 'seat count per district equals the order; no Census figure in any file; '
                                 'flat bbox and Hilbert sort; tiles decode to the seat count',
                        'audited_at': None, 'next_due': None}}


def village_table(csv_file: dict, parquet_file: dict, rows: int) -> dict:
    """The village -> seat table as the entry's `tables` lists it: a download beside the map, and queryable through
    the API and MCP as <layer>.villages (it has no geometry, so it is not a layer of its own)."""
    return {'id': 'villages', 'title': 'Villages and their seats',
            'description': ('Each village the orders list, with its LGD code, Taluka Panchayat seat and District '
                            'Panchayat seat'),
            'rows': rows, 'csv': dict(csv_file), 'parquet': dict(parquet_file)}


def level_meta(s: dict) -> dict:
    return {'label': 'Gujarat District Panchayat seats', 'unit': 'seats',
            'description': (f"{s['seats']} District Panchayat seats of {len(s['included'])} Gujarat districts, drawn "
                            "from the State Election Commission's delimitation orders with LGD village boundaries."),
            'source_url': ORDERS_URL, 'source_org': 'State Election Commission, Gujarat',
            'seo_title': 'Gujarat District Panchayat seat map (Zilla Panchayat constituencies)',
            'seo_description': ('Map of Gujarat District Panchayat (Zilla Panchayat) seats with their villages, '
                                'talukas and reservations. Download Parquet, GeoJSON, KML.')}


def write_notes(roots: list[tuple[Path, bool]], polys: set, path: Path) -> Path:
    """The notes as a user will read them, for the owner."""
    path.write_text('# Gujarat District Panchayat seats: layer notes\n\n'
                    'Rendered from the reconciled files (districts marked ready only).\n\n'
                    + notes(stats(roots, polys)) + '\n', encoding='utf-8')
    return path
