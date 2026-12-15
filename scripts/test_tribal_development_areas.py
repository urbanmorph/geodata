"""Tests for tribal_development_areas.py: the lists joined to LGD units, never guessed."""
from __future__ import annotations

import tribal_development_areas as tda

DISTRICTS = [{'state': 'TELANGANA', 'name': 'Khammam', 'id': 1}, {'state': 'TELANGANA', 'name': 'Bhadradri Kothagudem', 'id': 2},
             {'state': 'TELANGANA', 'name': 'Mahabubabad', 'id': 3}, {'state': 'KERALA', 'name': 'Idukki', 'id': 4},
             {'state': 'GUJARAT', 'name': 'Surat', 'id': 5}, {'state': 'GUJARAT', 'name': 'Tapi', 'id': 6}]
SUCCESSORS = {'Telangana': {'Khammam': ['Khammam', 'Bhadradri Kothagudem', 'Mahabubabad']}}


def test_a_listed_district_is_today_s_district_of_that_name():
    assert tda.district_ids('Kerala', 'Idukki', DISTRICTS, SUCCESSORS) == ([4], 'district')


def test_a_district_since_split_is_drawn_as_all_its_successors():
    assert tda.district_ids('Telangana', 'Khammam', DISTRICTS, SUCCESSORS) == ([1, 2, 3], 'successor_districts')


def test_hand_mapped_districts_carry_their_own_match():
    assert tda.district_ids('Gujarat', 'Surat-I', DISTRICTS, SUCCESSORS) == ([6], 'district_by_hand')


def test_unknown_district_is_not_guessed():
    assert tda.district_ids('Kerala', 'Atlantis', DISTRICTS, SUCCESSORS) == ([], 'none')


def test_statement_rows_drawn_finer_elsewhere_are_left_out_of_the_district_rows():
    keep = tda.keep_district_row
    assert not keep({'state': 'Odisha', 'agency': 'Baripada'})
    assert not keep({'state': 'Himachal Pradesh', 'agency': 'Pangi'})
    assert not keep({'state': 'Rajasthan', 'agency': 'Banswara'})
    assert not keep({'state': 'Telangana', 'agency': 'Eturunagaram'})
    assert keep({'state': 'Telangana', 'agency': 'Utnoor'})
    assert keep({'state': 'Kerala', 'agency': 'Attappady'})


def test_named_units_split_into_one_per_tehsil():
    assert tda.unit_names('Nichar, Kalpa, Pooh') == ['Nichar', 'Kalpa', 'Pooh']
    assert tda.unit_names('Girwa (Partly), Aburoad (Block)') == ['Girwa (Partly)', 'Aburoad (Block)']
    assert tda.unit_names('7') == []


def test_split_districts_entered_by_hand_are_successors():
    d = DISTRICTS + [{'state': 'SIKKIM', 'name': 'Gangtok', 'id': 7}, {'state': 'SIKKIM', 'name': 'Pakyong', 'id': 8}]
    assert tda.district_ids('Sikkim', 'East District', d, SUCCESSORS) == ([7, 8], 'successor_districts')


def test_a_hand_checked_block_spelling_wins_over_the_matcher():
    pool = [{'id': 31, 'name': 'BETNOTI'}, {'id': 32, 'name': 'BARIPADA'}]
    row = tda._unit_match('Betanati', pool, 'lgd_blocks', {'state': 'Odisha'})
    assert (row['match'], row['lgd_code'], row['mapped']) == ('by_hand', 31, True)


# ── ITDPs added from state and Ministry lists (2026-12-16) ───────────────────────────────────────

def test_maharashtra_s_eleven_itdps_with_talukas_replace_their_district_rows():
    keep = tda.keep_district_row
    assert not keep({'state': 'Maharashtra', 'agency': 'Jawhar'})
    assert not keep({'state': 'Maharashtra', 'agency': 'Pandharkawda'})
    assert keep({'state': 'Maharashtra', 'agency': 'Shahapur'})
    assert len(tda.MAHARASHTRA_TALUKAS) == 11


def test_taluka_lists_read_part_talukas_as_partly():
    assert tda.taluka_names('Dahanu,Talasari,Palghar(p), Vasai(p)') == [
        'Dahanu', 'Talasari', 'Palghar (partly)', 'Vasai (partly)']
    assert tda.taluka_names('Kelapur(p),Ralegaon,), Ghatanji(p), Zari-Jamani(p).') == [
        'Kelapur (partly)', 'Ralegaon', 'Ghatanji (partly)', 'Zari-Jamani (partly)']


def test_assam_s_nineteen_itdps_are_one_per_district():
    assert len(tda.ASSAM_ITDP_DISTRICTS) == 19 and 'Kamrup Metro' in tda.ASSAM_ITDP_DISTRICTS


def test_agencies_the_ministry_counts_without_naming_an_area_stay_listed_without_geometry():
    rows = tda.counted_only_rows()
    assert {(r['state'], r['type'], r['units_listed']) for r in rows} == {
        ('Andaman and Nicobar Islands', 'ITDP', '1'), ('Daman and Diu', 'ITDP', '1'), ('Bihar', 'MADA pocket', '7')}
    assert not any(r['mapped'] for r in rows) and all(r['why_unmapped'] for r in rows)


def test_assam_itdp_districts_split_since_reach_their_successors():
    assert tda.BY_HAND[('Assam', 'Sivasagar')] == ['Sivasagar', 'Charaideo']
    assert tda.BY_HAND[('Assam', 'Morigaon')] == ['Marigaon']
    assert tda.UNIT_BY_HAND[('Maharashtra', 'Vadsa-Desaiganj (partly)')] == 'Desaiganj (Vadasa)'
