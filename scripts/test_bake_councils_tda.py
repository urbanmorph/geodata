"""Tests for bake_councils_tda.py: rows typed, drawn rows linked to LGD units, entries as requested."""
from __future__ import annotations

import bake_councils_tda as b


def test_rows_get_real_booleans_numbers_and_text_codes():
    r = b.typed({'part': 'True', 'mapped': 'False', 'scheduled': '', 'total_population': '830',
                 'st_population': '', 'lgd_code': 291273, 'name': 'Adooka'})
    assert r == {'part': True, 'mapped': False, 'scheduled': None, 'total_population': 830, 'st_population': None,
                 'lgd_code': '291273', 'name': 'Adooka'}


def test_only_drawn_rows_link_to_an_lgd_unit():
    rows = [{'mapped': True, 'lgd_layer': 'lgd_villages', 'lgd_code': '5'},
            {'mapped': False, 'lgd_layer': '', 'lgd_code': ''},
            {'mapped': True, 'lgd_layer': 'lgd_districts', 'lgd_code': '253'}]
    assert b.parts_of(rows) == {0: [('lgd_villages', '5')], 2: [('lgd_districts', '253')]}


def test_counts_by_council_say_how_many_are_drawn_and_in_part():
    rows = [{'council': 'Moran Autonomous Council', 'state': 'Assam', 'mapped': True, 'part': True},
            {'council': 'Moran Autonomous Council', 'state': 'Assam', 'mapped': False, 'part': False}]
    assert b.counts('autonomous_councils', rows) == {
        'Moran Autonomous Council': {'rows': 2, 'mapped': 1, 'part': 1, 'listed_no_boundary': 0,
                                     'states': {'Assam': 2}, 'units': 1}}


SUMMARY = {'counts': {
    **{k: {'rows': 10, 'mapped': 4, 'part': 3, 'states': {'Assam': 10}} for k in b.ASSAM},
    'ITDP': {'rows': 100, 'mapped': 90, 'part': 0}, 'ITDA': {'rows': 20, 'mapped': 20, 'part': 0},
    'MADA pocket': {'rows': 3258, 'mapped': 2820, 'part': 0, 'units': 44}}}


def test_notes_give_the_counts_and_keep_the_house_style():
    for lid in b.LABEL:
        text = b.notes(lid, SUMMARY)
        assert '—' not in text and 'catalog' not in text.lower()
    assert '36 of the 90 are drawn' in b.notes('autonomous_councils', SUMMARY)
    assert '44 MADA pockets (3,258 villages)' in b.notes('tribal_development_areas', SUMMARY)


def test_both_layers_are_open_curated_and_requested_anonymously():
    s = {'rows': 1, 'names': {f: f'x.{f}' for f in b.EXT}, 'sizes': {f: 1 for f in b.EXT}, **SUMMARY}
    for lid in b.LABEL:
        e = b.catalog_entry(lid, s, '2026-12-15T00:00:00+00:00')
        assert e['requested_by'] == {'anonymous': True}
        assert e['licence'] == 'CC0-1.0' and e['provenance'] == 'curated' and e['category'] == 'boundaries'
        assert e['tags'] == b.TAGS[lid] and e['fetched_at']
        assert e['parquet']['url'].startswith(f'https://data.bharatlas.com/{b.R2_PREFIX[lid]}/')


def test_council_notes_name_every_assam_council_its_source_and_what_is_missing():
    text = b.notes('autonomous_councils', SUMMARY)
    for council in ('Moran', 'Matak', 'Bodo Kachari Welfare', 'Mising', 'Deori', 'Thengal Kachari', 'Rabha Hasong',
                    'Tiwa', 'Sonowal Kachari'):
        assert f'{council} (10' in text, council
    assert 'near_neighbours' in text and 'No.192' in text and 'ECF No.292711/651' in text
    assert 'ECF No.293103/1076' in text and 'Mising council (its' not in text
    assert 'E 293103/1285' in text and 'E 293103/1215' in text
    assert 'E.340223/313' in text and 'Not yet included: the Kamatapur council' in text
    assert 'their lists are scanned gazettes' not in text


def test_rows_the_ministry_only_counts_are_kept_apart_from_drawn_types():
    rows = [{'type': 'MADA pocket', 'feature': 'village', 'state': 'Rajasthan', 'mapped': True, 'unit': 'P1'},
            {'type': 'MADA pocket', 'feature': 'state', 'state': 'Bihar', 'mapped': False, 'unit': 'MADA pocket (Bihar)'}]
    c = b.counts('tribal_development_areas', rows)
    assert c['MADA pocket']['rows'] == 1 and c['counted only']['rows'] == 1


def test_tda_notes_name_the_added_itdps():
    text = b.notes('tribal_development_areas', SUMMARY)
    assert 'Maharashtra' in text and '19 ITDPs' in text and 'are not drawn' not in text.split('Assam')[1][:80]
    assert 'Andaman and Nicobar' in text and 'Daman and Diu' in text and 'Bihar' in text
