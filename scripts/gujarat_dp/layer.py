"""The Gujarat District Panchayat seats layer's entry and its notes: brief, plain sentences on what a user should
watch out for, every count read from the reconciled files (reconciled/<district>/villages.csv, summary.csv,
source_errors.csv, readiness.csv). Only districts marked ready are included. Nothing here writes the site's
layer list: catalog_entry() returns the entry for a later register step."""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

LAYER = 'gujarat_dp_seats_2026'
LICENCE = 'CC-BY-4.0'
ORDERS_URL = 'https://sec.gujarat.gov.in/dp-delimination-2026.htm'
SPLIT_FLAG = 'shares_a_village'                   # seat property: the seat holds a village drawn in another seat too
LISTED_COLUMN = 'listed_without_geometry'         # seat property: places the order lists that are not drawn
NAMES = {'amreli': 'Amreli', 'anand': 'Anand', 'aravalli': 'Aravalli', 'banaskantha': 'Banaskantha',
         'bhavnagar': 'Bhavnagar', 'chhotaudepur': 'Chhota Udepur', 'dahod': 'Dahod',
         'devbhumi_dwarka': 'Devbhumi Dwarka', 'gandhinagar': 'Gandhinagar', 'kachchh': 'Kachchh', 'kheda': 'Kheda',
         'mahesana': 'Mahesana', 'mahisagar': 'Mahisagar', 'morbi': 'Morbi', 'narmada': 'Narmada',
         'navsari': 'Navsari', 'panchamahal': 'Panchmahal', 'porbandar': 'Porbandar', 'sabarkantha': 'Sabarkantha',
         'surat': 'Surat', 'surendranagar': 'Surendranagar', 'tapi': 'Tapi', 'vadodara': 'Vadodara',
         'valsad': 'Valsad', 'vav_tharad': 'Vav-Tharad'}
# Gujarat's other districts: the State Election Commission's 2026 page has no District Panchayat order for them
NO_ORDER = ['Ahmedabad', 'Bharuch', 'Botad', 'Dang', 'Gir Somnath', 'Jamnagar', 'Junagadh', 'Patan', 'Rajkot']


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _names(slugs: list[str]) -> str:
    names = [NAMES.get(s, s) for s in slugs]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def stats(out: Path) -> dict:
    """Counts for the notes, from the reconciled files of the districts readiness.csv marks ready."""
    ready = {r['district']: r['status'] for r in _read(out / 'readiness.csv')}
    summary = {r['district']: r for r in _read(out / 'summary.csv')}
    included = sorted(d for d in summary if ready.get(d) == 'ready')
    split = listed = 0
    for d in included:
        seats = defaultdict(set)
        for r in _read(out / d / 'villages.csv'):
            listed += r['status'] == 'listed_no_geometry'
            if r['final_code'] and r['no_polygon'] != 'True':
                seats[r['geometry_from'] or r['final_code']].add(r['dp_no'])
        split += sum(len(s) > 1 for s in seats.values())
    errors = [e for e in _read(out / 'source_errors.csv') if e['district'] in included]
    return {'included': included, 'checking': sorted(d for d in summary if d not in included),
            'preliminary': [d for d in included if summary[d]['order'] == 'preliminary'],
            'seats': sum(int(summary[d]['dp_seats']) for d in included), 'split_villages': split, 'listed': listed,
            'corrected': len({(e['district'], e['lgd_code']) for e in errors if e['status'] == 'corrected'}),
            'undrawn': len({(e['district'], e['lgd_code']) for e in errors if e['status'] == 'not drawn'})}


def _plural(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def notes(s: dict) -> str:
    """Five to seven plain sentences: source and method, coverage, overlaps, what is not drawn, corrections,
    towns, authority and credit."""
    prelim = (f" ({_names(s['preliminary'])} from {'its' if len(s['preliminary']) == 1 else 'their'} preliminary "
              "order)") if s['preliminary'] else ''
    checking = (f"; {_names(s['checking'])} have orders but are still being checked") if s['checking'] else ''
    return (
        f"District Panchayat seats ({s['seats']}) from the State Election Commission Gujarat's 2026 delimitation "
        "orders: each seat is drawn as the union of the LGD village boundaries of the villages its order lists. "
        f"Included: {_names(s['included'])}{prelim}; {_names(NO_ORDER)} have no 2026 order and are left out"
        f"{checking}. "
        f"{_plural(s['split_villages'], 'village', 'villages')} divided between seats by ward "
        f"{'is' if s['split_villages'] == 1 else 'are'} drawn whole in each seat, so those seats overlap "
        f"({SPLIT_FLAG} marks them). "
        f"{_plural(s['listed'], 'place', 'places')} the orders list, such as hamlets and submerged villages, "
        + ('has no boundary of its own and is' if s['listed'] == 1 else 'have no boundary of their own and are')
        + f" not drawn ({LISTED_COLUMN} names them). "
        f"{_plural(s['corrected'], 'village boundary was', 'village boundaries were')} corrected where the source "
        f"swapped two villages' boundaries, and {s['undrawn']} with a wrong source boundary "
        f"{'is' if s['undrawn'] == 1 else 'are'} left undrawn. "
        "Municipal areas are not part of District Panchayats, so towns appear as gaps, and this is not an "
        "official map: the order's own map remains the authority. "
        f"Licence {LICENCE}: credit State Election Commission, Gujarat; village boundaries from LGD/NIC.")


def catalog_entry(s: dict) -> dict:
    """The layer's entry (download blocks are added by the register step that uploads the files)."""
    return {'id': LAYER, 'level': LAYER, 'source': 'SEC Gujarat', 'rows': s['seats'], 'licence': LICENCE,
            'attribution': {'primary': {'name': 'State Election Commission, Gujarat', 'url': ORDERS_URL},
                            'publisher': None},
            'category': 'people', 'provenance': 'curated', 'fetched_at': s['fetched_at'], 'notes': notes(s)}


def write_notes(out: Path) -> Path:
    """reconciled/layer_notes.md: the notes as a user will read them, for the owner."""
    path = out / 'layer_notes.md'
    path.write_text('# Gujarat District Panchayat seats 2026: layer notes\n\n'
                    'Rendered from the reconciled files (districts marked ready only).\n\n' + notes(stats(out)) + '\n',
                    encoding='utf-8')
    return path
