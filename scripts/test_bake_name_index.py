"""Run: python3 -m pytest -p no:recording scripts/test_bake_name_index.py -q"""
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bake_name_index as b  # noqa: E402
import pipeline  # noqa: E402

SPECS = json.loads(b.SPEC.read_text())


@pytest.fixture
def con():
    return pipeline.make_con()


def places(con, tmp_path, rows, spec):
    """rows: dicts with the columns and an (x, y) or (w, s, e, n) `box`."""
    path = tmp_path / 'p.parquet'
    cols = [c for c in rows[0] if c != 'box']
    vals = ', '.join('(' + ', '.join([*("NULL" if r[c] is None else "'" + str(r[c]) + "'" for c in cols),
                                      *map(str, (r['box'] * 2)[:4])]) + ')' for r in rows)
    names = ', '.join([*map(b.q, cols), 'xmin', 'ymin', 'xmax', 'ymax'])
    con.execute(f"COPY (SELECT * FROM (VALUES {vals}) t({names})) TO '{path}'")
    b.load(con, str(path), spec, None)
    return list(b.entries(con))


def test_the_sql_key_is_name_key(con):
    for text, key in json.loads((b.HERE.parent / 'shared' / 'name_key_cases.json').read_text())['cases']:
        assert con.execute(f"SELECT {b.key_sql('?')}", [text]).fetchone()[0] == key, text


def test_an_entry_is_found_by_its_name_its_later_words_and_its_codes(con, tmp_path):
    row = {'n': 'Kempegowda International Airport', 'code': 'BLR', 'st': 'Karnataka', 'box': (77.7, 13.2)}
    got = places(con, tmp_path, [row], {'name': 'n', 'also': ['code'], 'context': ['st']})
    assert [(e[0], e[1]) for e in got] == [
        ('airport', 1), ('blr', 2), ('internationalairport', 1), ('kempegowdainternationalairport', 0)]
    assert got[1] == ['blr', 2, 'Kempegowda International Airport', 'Karnataka', 77.7, 13.2, 'BLR']


def test_the_pieces_of_a_road_or_forest_are_one_entry_with_the_whole_extent(con, tmp_path):
    got = places(con, tmp_path, [{'n': 'Ram Nagar', 'd': 'Agra', 'box': (78, 27, 78.1, 27.1)},
                                 {'n': 'Ram  Nagar', 'd': 'Agra', 'box': (78.2, 27, 78.3, 27.4)},
                                 {'n': 'Ram Nagar', 'd': 'Pune', 'box': (73, 18, 73.1, 18.1)}],
                 {'name': 'n', 'context': ['d'], 'pieces': True})
    whole = [e for e in got if e[1] == 0]
    assert [e[3] for e in whole] == ['Agra', 'Pune'] and whole[0][4:] == [78, 27, 78.3, 27.4]


def test_namesakes_in_one_district_stay_apart_by_place_and_by_code(con, tmp_path):
    # PMGSY codes 1000004 and 1000006 both opened one "Sitapura, Tonk" 100 km wide (review, 23 Dec 2026)
    spec = {'name': 'n', 'also': ['c'], 'context': ['d']}
    row = {'n': 'Sitapura', 'd': 'Tonk'}
    got = places(con, tmp_path, [{**row, 'c': 1, 'box': (75.1, 26)}, {**row, 'c': 2, 'box': (75.1, 26)},
                                 {**row, 'c': 2, 'box': (76, 26.4)}, {**row, 'c': 2, 'box': (76.001, 26.4)}], spec)
    assert sorted((e[0], e[4]) for e in got if e[1] == 2) == [('1', 75.1), ('2', 75.1), ('2', 76)]
    assert all(len(e) < 9 or e[6] - e[4] < 0.05 for e in got if e[1] == 0)


def test_a_bare_number_finds_a_labelled_ward_of_one_or_two_digits(con, tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'COMMON_WORD', 0)
    got = places(con, tmp_path, [{'n': '7', 'box': (78, 27)}, {'n': '12', 'box': (79, 27)}], {'name': 'n', 'label': 'Ward'})
    assert {('7', 'Ward 7'), ('12', 'Ward 12')} <= {(e[0], e[2]) for e in got}


def test_an_index_is_stale_when_its_parquet_line_or_district_file_changes(tmp_path):
    layer = {'id': 'x', 'parquet': {'url': 'u', 'bytes': 1}}
    spec, d = {'name': 'n', 'context': [b.DISTRICT]}, {'url': 'd1', 'bytes': 2}
    m = {'version': b.VERSION, 'parquet': layer['parquet'], 'search': spec, 'districts': d}
    (tmp_path / 'x.json').write_text(json.dumps(m))
    assert b.is_fresh(layer, spec, d, tmp_path)
    assert not b.is_fresh(layer, spec, {'url': 'd2', 'bytes': 2}, tmp_path)
    assert not b.is_fresh({**layer, 'parquet': {'url': 'u2', 'bytes': 1}}, spec, d, tmp_path)
    assert not b.is_fresh(layer, {'name': 'n'}, d, tmp_path)


def test_two_places_of_one_name_with_no_context_stay_apart(con, tmp_path):
    got = places(con, tmp_path, [{'n': 'Rampur', 'box': (78, 27)}, {'n': 'Rampur', 'box': (73, 18)}],
                 {'name': 'n'})
    assert len(got) == 2


def test_a_label_goes_before_a_bare_number_only(con, tmp_path):
    got = places(con, tmp_path, [{'n': '12.0', 'box': (78, 27)}, {'n': 'Ward 13', 'box': (78, 27)}],
                 {'name': 'n', 'label': 'Ward'})
    assert sorted({e[2] for e in got}) == ['Ward 12', 'Ward 13']
    assert [e[0] for e in got if e[2] == 'Ward 12' and e[1] == 0] == ['ward12']


def test_the_first_column_with_a_value_names_it(con, tmp_path):
    got = places(con, tmp_path, [{'a': None, 'b': 'Kohima', 'box': (94, 25)}, {'a': 'Leh', 'b': 'x', 'box': (77, 34)}],
                 {'name': ['a', 'b']})
    assert [e[2] for e in got] == ['Kohima', 'Leh']


def test_a_word_most_places_share_is_no_key(con, tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'COMMON_WORD', 2)
    got = places(con, tmp_path, [{'n': f'{x} Nagar', 'box': (78, 27)} for x in ('Ram', 'Sita', 'Gopal')], {'name': 'n'})
    assert 'nagar' not in [e[0] for e in got]


def test_a_code_of_one_digit_is_kept_and_a_single_letter_is_not(con, tmp_path):
    got = places(con, tmp_path, [{'n': 'A', 'c': '7', 'box': (78, 27)}], {'name': 'n', 'also': ['c']})
    assert [e[0] for e in got] == ['7']


def test_pack_round_trips_and_blocks_stay_small(tmp_path, monkeypatch):
    monkeypatch.setattr(b, 'BLOCK_BYTES', 300)
    rows = [[f'k{i:03}', 0, f'Name {i}', 'ಬೆಂಗಳೂರು', 77.1, 12.9] for i in range(50)]
    info = b.pack(iter(rows), tmp_path / 'x.idx')
    raw = (tmp_path / 'x.idx').read_bytes()
    d = json.loads(gzip.decompress(raw[info['dir'][0]:info['dir'][1]]))
    assert info['bytes'] == len(raw) and info['entries'] == 50 and len(d['keys']) == info['blocks'] > 5
    back, at = [], 0
    for key, size in zip(d['keys'], d['sizes']):
        block = json.loads(gzip.decompress(raw[at:at + size]))
        assert block[0][0] == key
        back += block
        at += size
    assert back == rows and at == info['dir'][0]


def test_every_line_of_layer_search_json_names_columns_or_says_why_not():
    for lid, s in SPECS.items():
        assert ('none' in s) != ('name' in s), lid
        assert set(s) <= {'none', 'name', 'also', 'context', 'label', 'pieces'}, lid


def test_no_line_searches_people():
    for lid, s in SPECS.items():
        if 'name' in s:
            people = ('corporator', 'officer', 'applicant', 'occupant', 'mobile')
            assert not [c for c in b.columns_of(s) if any(w in c.lower() for w in people)], lid
