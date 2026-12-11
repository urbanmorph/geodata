"""The Gujarat DP seats layer: its rows (seats, and the village -> seat table), notes and entry, all counted from
the reconciled files of the districts marked ready, across both data roots (2026 orders; older orders).

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_layer.py -q
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import audit, layer  # noqa: E402

V = ['id', 'dp_no', 'dp_name_gu', 'dp_name_latin', 'taluka_gu', 'taluka_latin', 'tp_no', 'tp_name_gu', 'village_gu',
     'village_latin', 'final_code', 'final_name', 'status', 'no_polygon', 'geometry_from', 'part', 'evidence']
SQUARE = {'type': 'Polygon', 'coordinates': [[[72.0, 21.0], [72.1, 21.0], [72.1, 21.1], [72.0, 21.0]]]}


def write(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def v(i, dp, code, status='confirmed', no_polygon='False', geometry_from='', part='False', tp='1'):
    return {'id': i, 'dp_no': dp, 'dp_name_gu': f'ગ{dp}', 'dp_name_latin': f'Seat {dp}', 'taluka_gu': 'ત',
            'taluka_latin': 'Taluka', 'tp_no': tp, 'tp_name_gu': f'ટી{tp}', 'village_gu': f'ગામ {i}',
            'village_latin': f'V{i}', 'final_code': code, 'final_name': f'N{code}' if code else '', 'status': status,
            'no_polygon': no_polygon, 'geometry_from': geometry_from, 'part': part,
            'evidence': 'printed total equals the Census 2011 sum exactly'}


def seats_geojson(path: Path, nos: list[int], older: bool = False) -> None:
    feats = []
    for n in nos:
        p = {'dp_no': n, 'dp_name_gu': f'ગ{n}', 'dp_name_latin': f'Seat {n}', 'taluka_gu': 'ત',
             'taluka_latin': 'Taluka', 'reservation': 'SC', 'population_2011_printed': 12345,
             'shares_a_village': n == 1, 'listed_without_geometry': ''}
        if older:
            p['reservation_order'] = 'ST'
        feats.append({'type': 'Feature', 'geometry': SQUARE, 'properties': p})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': feats}))


def roots(tmp: Path) -> list[tuple[Path, bool]]:
    new, old = tmp / 'reconciled', tmp / 'older' / 'reconciled'
    write(new / 'amreli' / 'villages.csv',
          [v('a', 1, '10', part='True'), v('b', 2, '10', part='True', tp='2'), v('c', 2, '11', geometry_from='12', tp='2'),
           v('d', 3, '12', geometry_from='11', tp='3'), v('e', 3, '', status='listed_no_geometry', tp='3'),
           v('f', 1, '13', no_polygon='True')], V)
    seats_geojson(new / 'amreli' / 'dp_seats.geojson', [1, 2, 3])
    write(new / 'vadodara' / 'villages.csv',
          [v('g', 1, '20'), v('h', 1, '', status='listed_no_geometry'), v('i', 2, '21', tp='2')], V)
    seats_geojson(new / 'vadodara' / 'dp_seats.geojson', [1, 2])
    write(new / 'kheda' / 'villages.csv', [v('k', 1, '30'), v('l', 1, '', status='review')], V)
    write(new / 'summary.csv', [{'district': 'amreli', 'order': 'final', 'dp_seats': 3},
                                {'district': 'vadodara', 'order': 'preliminary', 'dp_seats': 2},
                                {'district': 'kheda', 'order': 'final', 'dp_seats': 1}],
          ['district', 'order', 'dp_seats'])
    write(new / 'source_errors.csv',
          [{'district': 'amreli', 'lgd_code': '11', 'status': 'corrected'},
           {'district': 'amreli', 'lgd_code': '12', 'status': 'corrected'},
           {'district': 'amreli', 'lgd_code': '13', 'status': 'not drawn'},
           {'district': 'kheda', 'lgd_code': '30', 'status': 'not drawn'}], ['district', 'lgd_code', 'status'])
    write(new / 'readiness.csv', [{'district': 'amreli', 'status': 'ready'}, {'district': 'vadodara', 'status': 'ready'},
                                  {'district': 'kheda', 'status': 'not ready'}], ['district', 'status'])
    write(old / 'dang' / 'villages.csv', [v('m', 1, '40'), v('n', 1, '41')], V)
    seats_geojson(old / 'dang' / 'dp_seats.geojson', [1], older=True)
    write(old / 'summary.csv', [{'district': 'dang', 'order': 'final', 'dp_seats': 1},
                                {'district': 'junagadh', 'order': 'final', 'dp_seats': 30}], ['district', 'order', 'dp_seats'])
    write(old / 'source_errors.csv', [], ['district', 'lgd_code', 'status'])
    write(old / 'readiness.csv', [{'district': 'dang', 'status': 'ready'}, {'district': 'junagadh', 'status': 'not ready'}],
          ['district', 'status'])
    return [(new, False), (old, True)]


POLYS = {'10', '11', '12', '20', '21', '40'}          # 13 has a polygon but is logged not drawn; 41 has none


def test_stats_are_counted_from_both_roots(tmp_path):
    s = layer.stats(roots(tmp_path), POLYS)
    assert s['included'] == ['amreli', 'dang', 'vadodara'] and s['checking'] == ['junagadh', 'kheda']
    assert s['older'] == {'dang': 2015} and s['preliminary'] == ['vadodara'] and s['seats'] == 6
    assert s['split_villages'] == 1
    assert s['not_drawn'] == 4                  # e, h (listed), f (logged no polygon), n (no polygon in the file)
    assert s['corrected'] == 2 and s['undrawn'] == 1


def test_seat_rows_carry_the_release_columns_and_nothing_else(tmp_path):
    feats = layer.seat_features(roots(tmp_path), POLYS)
    assert len(feats) == 6
    props = [f['properties'] for f in feats]
    assert audit.release_leaks(props, layer.SEAT_COLUMNS) == []          # no printed population, no evidence
    a2 = next(p for p in props if p['district'] == 'Amreli' and p['dp_no'] == 2)
    assert a2['villages'] == '10 N10; 11 N11' and a2['tp_seats'] == 'Taluka 2 ટી2'
    assert a2['corrected_boundaries'] == '11' and a2['shares_a_village'] is False
    assert a2['older_delimitation'] is False and a2['delimitation_year'] == 2026 and a2['order_type'] == 'final'
    a1 = next(p for p in props if p['district'] == 'Amreli' and p['dp_no'] == 1)
    assert a1['listed_without_geometry'] == 'Vf' and a1['shares_a_village'] is True
    a3 = next(p for p in props if p['district'] == 'Amreli' and p['dp_no'] == 3)
    assert a3['listed_without_geometry'] == 'Ve'
    d1 = next(p for p in props if p['district'] == 'Dang')
    assert d1['older_delimitation'] is True and d1['delimitation_year'] == 2015
    assert d1['reservation'] == 'SC' and d1['reservation_order'] == 'ST' and d1['listed_without_geometry'] == 'Vn'
    assert next(p for p in props if p['district'] == 'Vadodara')['preliminary_order'] is True
    assert all(p['seat_id'] for p in props) and len({p['seat_id'] for p in props}) == 6


def test_village_table_maps_every_printed_row_to_its_seat_without_census_figures(tmp_path):
    rows = layer.village_rows(roots(tmp_path), POLYS)
    assert audit.release_leaks(rows, layer.VILLAGE_COLUMNS) == []
    assert len(rows) == 11                                                  # kheda is not ready
    e = next(r for r in rows if r['village_printed'] == 'ગામ e')
    assert (e['lgd_code'], e['dp_no'], e['match_status'], e['drawn']) == ('', 3, 'listed_no_geometry', False)
    c = next(r for r in rows if r['village_printed'] == 'ગામ c')
    assert (c['lgd_code'], c['village'], c['drawn_with_boundary_of'], c['district']) == ('11', 'N11', '12', 'Amreli')


def test_notes_say_what_to_watch_out_for_briefly_and_plainly(tmp_path):
    s = layer.stats(roots(tmp_path), POLYS)
    text = layer.notes(s)
    assert 'State Election Commission' in text and 'LGD' in text and 'CC-BY-4.0' in text
    # counts, not district lists: the district names live in the layer's own fields (owner, 2026-12-09)
    assert f"({s['seats']}) in {len(s['included'])} Gujarat districts" in text
    assert 'Amreli' not in text and 'Dang' not in text
    assert f"{len(s['older'])} of them polled in 2026 on older orders (2015)" in text
    assert f"{len(s['checking'])} districts are left out" in text
    assert 'preliminary' in text                                         # Vadodara is drawn from a preliminary order
    assert '1 village split between seats by ward is drawn whole' in text and '1 villages' not in text
    assert layer.SPLIT_FLAG in text
    assert '4 places' in text and layer.LISTED_COLUMN in text
    # some listed places are populated localities no one publishes a boundary for (owner, 2026-12-11)
    assert 'no published boundary' in text and 'smaller than its printed population' in text
    assert '2 boundaries' in text and 'swapped' in text
    assert 'gaps' in text and 'not an official map' in text
    assert '—' not in text and 'catalog' not in text.lower()
    assert 5 <= len(re.findall(r'[.!?](?:\s|$)', text)) <= 8
    assert len(text.split()) <= 160          # the 2026-12-11 release reads 159 words


def test_catalog_entry_credits_the_commission_and_lgd_and_names_no_requester(tmp_path):
    s = {**layer.stats(roots(tmp_path), POLYS), 'fetched_at': '2026-12-09T00:00:00+00:00'}
    blocks = {'parquet': {'url': 'https://data.bharatlas.com/x.parquet', 'bytes': 1}}
    e = layer.catalog_entry(s, blocks)
    assert e['id'] == layer.LAYER and e['licence'] == 'CC-BY-4.0' and e['rows'] == 6 and e['parquet'] == blocks['parquet']
    assert 'State Election Commission' in e['attribution']['primary']['name']
    # The Dataset JSON-LD reads it as "Source: State Election Commission, Gujarat; village boundaries from
    # LGD/NIC via ramSeraph." (view-dataset.ts creditLine), not "... via village boundaries: LGD/NIC via ...".
    assert e['attribution']['publisher'] == {'name': 'LGD/NIC via ramSeraph', 'role': 'village boundaries',
                                             'url': 'https://github.com/ramSeraph/indian_admin_boundaries'}
    assert e['category'] == 'people' and e['source_check']['method'] == 'manual' and e['refresh']['class']
    assert e['requested_by'] == {'anonymous': True}     # a request through Take part, no credit name given
    assert e['notes'] == layer.notes(s) and e['fetched_at'] == '2026-12-09T00:00:00+00:00'
    assert '—' not in json.dumps(e, ensure_ascii=False)


def test_notes_count_preliminary_orders_in_the_plural(tmp_path):
    s = layer.stats(roots(tmp_path), POLYS)
    text = layer.notes({**s, 'preliminary': ['vadodara', 'gandhinagar']})
    assert '2 districts are drawn from preliminary orders, the only ones published.' in text


def test_layer_notes_markdown_is_written(tmp_path):
    rs = roots(tmp_path)
    out = layer.write_notes(rs, POLYS, tmp_path / 'layer_notes.md')
    assert layer.notes(layer.stats(rs, POLYS)) in out.read_text()
