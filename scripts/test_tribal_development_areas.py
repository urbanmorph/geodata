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
    assert keep({'state': 'Karnataka', 'agency': 'Kodagu', 'district': 'Kodagu'})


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
    assert {('Andaman and Nicobar Islands', 'ITDP', '1'), ('Daman and Diu', 'ITDP', '1'), ('Bihar', 'MADA pocket', '7')} <= {
        (r['state'], r['type'], r['units_listed']) for r in rows}
    assert not any(r['mapped'] for r in rows) and all(r['why_unmapped'] for r in rows)


def test_assam_itdp_districts_split_since_reach_their_successors():
    assert tda.BY_HAND[('Assam', 'Sivasagar')] == ['Sivasagar', 'Charaideo']
    assert tda.BY_HAND[('Assam', 'Morigaon')] == ['Marigaon']
    assert tda.UNIT_BY_HAND[('Maharashtra', 'Vadsa-Desaiganj (partly)')] == 'Desaiganj (Vadasa)'


# ── block, mandal and village lists, and districts drawn only with an official basis (2026-12-16) ─────

def test_an_itdp_with_a_unit_list_replaces_its_district_row():
    keep = tda.keep_district_row
    assert not keep({'state': 'Telangana', 'agency': 'Utnoor', 'district': 'Adilabad'})
    assert not keep({'state': 'Kerala', 'agency': 'Attappady', 'district': 'Palakkad'})       # the whole state's list
    assert not keep({'state': 'Chhattisgarh', 'agency': 'Dharamjaigarh', 'district': 'Raigarh'})
    assert keep({'state': 'Chhattisgarh', 'agency': 'Dharamjaigarh', 'district': 'Jashpur'})  # that part has no list


def test_a_district_is_drawn_only_where_an_official_source_makes_it_the_itdp_s_area():
    basis = tda.district_basis
    assert basis('Jharkhand', 'Ranchi', 'Ranchi') == 'whole'                    # wholly Scheduled (C.O. 229)
    assert basis('Jharkhand', 'Chaibaasa', 'Pashchimi Singhbhum') == 'partly'   # two ITDPs share the district
    assert basis('Maharashtra', 'Pen', 'Ratnagiri') == 'whole'
    assert basis('Chhattisgarh', 'Jashpur', 'Jashpur') == 'partly'
    assert basis('Assam', 'ITDP Nagaon', 'Nagaon') == ''                        # notified by block; no list yet
    assert basis('West Bengal', 'Purulia', 'Purulia') == ''
    assert basis('Maharashtra', 'Chimur', 'Chandrapur') == ''


def test_a_district_without_a_basis_is_listed_not_drawn():
    rows = tda.district_features(FakeLgd(), [{'state': 'Telangana', 'agency': 'Elsewhere', 'district': 'Mahabubabad',
                                              'units': '3', 'listed_by': 'MoTA'}])
    assert [(r['name'], r['mapped'], r['lgd_code'], r['match']) for r in rows] == [
        ('Mahabubabad', False, '', 'district_only')]
    assert 'block' in rows[0]['why_unmapped']


def test_a_district_shared_with_another_itdp_is_drawn_and_marked_partly():
    rows = tda.district_features(FakeLgd(), [{'state': 'Telangana', 'agency': 'Elsewhere', 'district': 'Mahabubabad',
                                              'units': '5', 'listed_by': 'MoTA'}], basis=lambda *a: 'partly')
    assert [(r['name'], r['mapped'], r['lgd_code']) for r in rows] == [('Mahabubabad (partly)', True, 3)]


def test_unit_list_rows_name_their_source_and_flag_part_units():
    units = tda.unit_rows()
    assert {u['source'] for u in units} <= set(tda.SOURCES)
    assert any(u['partly'] for u in units if u['state'] == 'Andhra Pradesh')
    kinds = {(u['state'], u['type']) for u in units}
    assert {('Odisha', 'MADA pocket'), ('Odisha', 'MADA cluster'), ('Madhya Pradesh', 'PVTG area'),
            ('Tamil Nadu', 'ITDP'), ('Gujarat', 'ITDP')} <= kinds


def test_a_unit_given_with_its_lgd_code_is_joined_on_the_code():
    pool = [{'id': 4110, 'name': 'AHWA'}, {'id': 7109, 'name': 'SUBIR'}]
    row = tda._unit_match('Subir#7109', pool, 'lgd_blocks', {'state': 'Gujarat'})
    assert (row['name'], row['match'], row['lgd_code'], row['mapped']) == ('Subir', 'lgd_code', 7109, True)


def test_mada_pockets_and_clusters_counted_but_not_listed_stay_as_counts():
    rows = {(r['state'], r['type']): r['units_listed'] for r in tda.counted_only_rows()}
    assert rows[('Madhya Pradesh', 'MADA pocket')] == '30' and rows[('Jharkhand', 'MADA cluster')] == '7'
    assert ('Odisha', 'MADA pocket') not in rows                 # drawn by block instead
    assert ('Maharashtra', 'MADA pocket') not in rows            # drawn by village (TRTI Pune)


def test_villages_with_a_census_code_join_their_lgd_village_and_take_its_taluka():
    class Villages:
        villages = [{'state': 'MAHARASHTRA', 'sub': 'Sindewahi', 'code': 540984, 'id': 11},
                    {'state': 'MAHARASHTRA', 'sub': 'Sawali', 'code': 540990, 'id': 12},
                    {'state': 'MAHARASHTRA', 'sub': 'Sawali', 'code': 540990, 'id': 13}]
    listed = [{'type': 'MADA pocket', 'unit': 'Mohali', 'itdp': 'Chandrapur', 'district': 'Chandrapur',
               'village': v, 'census_2011': c, 'total_population': '90', 'st_population': '90',
               'source_url': 'https://x/a.pdf'}
              for v, c in [('Chikhal', '540984'), ('Khandala', '540990'), ('Gone', '540999')]]
    rows = tda.census_village_rows(Villages(), 'Maharashtra', listed, 'TRTI, ITDP {itdp}: {source_url}')
    assert [(r['name'], r['subdistrict'], r['match'], r['lgd_code'], r['mapped']) for r in rows] == [
        ('Chikhal', 'Sindewahi', 'census_code', 11, True), ('Khandala', '', 'ambiguous', '', False),
        ('Gone', '', 'no_polygon', '', False)]
    assert rows[0]['source_ref'] == 'TRTI, ITDP Chandrapur: https://x/a.pdf'


class FakeLgd:
    districts = DISTRICTS
    successors = SUCCESSORS

    def district_name(self, i):
        return next(d['name'] for d in DISTRICTS if d['id'] == i)
