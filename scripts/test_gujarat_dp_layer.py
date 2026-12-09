"""The Gujarat DP seats layer's description: brief notes on what to watch out for, counted from the data.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_layer.py -q
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import layer  # noqa: E402

V = ['id', 'dp_no', 'final_code', 'final_name', 'village_latin', 'status', 'no_polygon', 'geometry_from', 'part']


def write(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def v(i, dp, code, status='confirmed', no_polygon='False', geometry_from='', part='False'):
    return {'id': i, 'dp_no': dp, 'final_code': code, 'final_name': f'N{code}', 'village_latin': i, 'status': status,
            'no_polygon': no_polygon, 'geometry_from': geometry_from, 'part': part}


def reconciled(tmp: Path) -> Path:
    write(tmp / 'amreli' / 'villages.csv',
          [v('a', 1, '10', part='True'), v('b', 2, '10', part='True'), v('c', 2, '11', geometry_from='12'),
           v('d', 3, '12', geometry_from='11'), v('e', 3, '', status='listed_no_geometry'),
           v('f', 1, '13', no_polygon='True')], V)
    write(tmp / 'vadodara' / 'villages.csv',
          [v('g', 1, '20'), v('h', 1, '', status='listed_no_geometry'), v('i', 2, '21')], V)
    write(tmp / 'kheda' / 'villages.csv', [v('k', 1, '30'), v('l', 1, '', status='review')], V)
    write(tmp / 'summary.csv', [{'district': 'amreli', 'order': 'final', 'dp_seats': 3},
                                {'district': 'vadodara', 'order': 'preliminary', 'dp_seats': 2},
                                {'district': 'kheda', 'order': 'final', 'dp_seats': 1}],
          ['district', 'order', 'dp_seats'])
    write(tmp / 'source_errors.csv',
          [{'district': 'amreli', 'lgd_code': '11', 'status': 'corrected'},
           {'district': 'amreli', 'lgd_code': '12', 'status': 'corrected'},
           {'district': 'amreli', 'lgd_code': '13', 'status': 'not drawn'},
           {'district': 'kheda', 'lgd_code': '30', 'status': 'not drawn'}], ['district', 'lgd_code', 'status'])
    write(tmp / 'readiness.csv', [{'district': 'amreli', 'status': 'ready'}, {'district': 'vadodara', 'status': 'ready'},
                                  {'district': 'kheda', 'status': 'not ready'}], ['district', 'status'])
    return tmp


def test_stats_are_counted_from_the_reconciled_files(tmp_path):
    s = layer.stats(reconciled(tmp_path))
    assert s['included'] == ['amreli', 'vadodara'] and s['checking'] == ['kheda']
    assert s['preliminary'] == ['vadodara'] and s['seats'] == 5
    assert s['split_villages'] == 1 and s['listed'] == 2
    assert s['corrected'] == 2 and s['undrawn'] == 1          # kheda is not included


def test_notes_say_what_to_watch_out_for_briefly_and_plainly(tmp_path):
    s = layer.stats(reconciled(tmp_path))
    text = layer.notes(s)
    assert 'State Election Commission' in text and 'LGD' in text and 'CC-BY-4.0' in text
    assert 'Amreli' in text and 'Vadodara' in text and 'preliminary' in text and 'Ahmedabad' in text
    assert 'Kheda' in text                                   # an order, not yet checked
    assert '1 village' in text and layer.SPLIT_FLAG in text
    assert '2 places' in text and layer.LISTED_COLUMN in text
    assert '2 village boundaries' in text and '1 ' in text and 'swapped' in text
    assert 'gaps' in text and 'not an official map' in text
    assert '—' not in text and 'catalog' not in text.lower()
    assert 5 <= len(re.findall(r'[.!?](?:\s|$)', text)) <= 8


def test_catalog_entry_credits_the_commission_and_lgd(tmp_path):
    s = {**layer.stats(reconciled(tmp_path)), 'fetched_at': '2026-12-09T00:00:00+00:00'}
    e = layer.catalog_entry(s)
    assert e['id'] == layer.LAYER and e['licence'] == 'CC-BY-4.0' and e['rows'] == 5
    assert 'State Election Commission' in e['attribution']['primary']['name']
    assert e['notes'] == layer.notes(s) and e['fetched_at'] == '2026-12-09T00:00:00+00:00'
    assert '—' not in json.dumps(e)


def test_layer_notes_markdown_is_written(tmp_path):
    out = layer.write_notes(reconciled(tmp_path))
    assert out.name == 'layer_notes.md' and layer.notes(layer.stats(tmp_path)) in out.read_text()
