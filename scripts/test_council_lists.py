"""Tests for council_lists.py: the Assam council notifications read into village rows."""
from __future__ import annotations

import council_lists as cl

MORAN = """
               Name of the Constituency: 01-TINSUKIA-BAGHJAN
                 Sl. No.     Name of Revenue Village                         Revenue       District
                                                                             Circle
                    1        Gelapukhuri (Moran Part)                        Tinsukia      Tinsukia
                    21       No.4 FS Rongagorah                              Tinsukia      Tinsukia
                             (i) Guijan (Natun Rongagorah) (Moran Part),
                             (ii) No.4 FS Rongagorah TE Natun Gaon
                             (Moran Part)
                    22       Baghjan Gaon                                    Doomdooma     Tinsukia
                                                              Page 1 of 12
               Name of the Constituency: 04-BAREKURI – HAPJAN (RESERVED FOR WOMEN OF THE
               MORAN COMMUNITY)
                 Sl. No.     Name of Revenue Village                         Revenue     District
                    23       Hapjan Gaon                                     Doomdooma     Tinsukia
                   3.  The S.O to the Chief Secretary, Assam.
"""

MATAK = """
                                                   Constituency Name : No 1 Banipur
                Sl.No       District                             Village Name                          Circle Office
                 3         Dibrugarh     Bongal Gaon(Matak Community Inhabited Part)                     Dbr East
                                         1/159 Orr Grant( Natun Nirmali)(Matak Community Inhabited
                 4         Dibrugarh                                                                    Dbr West
                                         Part)
                 5         Dibrugarh     Natun Bharali(Matak Community Inhabited Part)                   Moran
                      Constituency Name : No 2 Bogdung-Bharalua (Reserved For Women of Matak Community of Matak
                                                              Community)
                Sl.No       District                             Village Name                          Circle Office
                 8         Dibrugarh     Pukhuri Jan Gaon (Matak Community Inhabited Part)               Chabua
"""

BKWAC = """
                 1- Darrang District
              Sl.No Name of Village / Part of village                           Revenue Circle
                  1.     Balipota (Bodo part)                                   Mangaldoi
                  2.     Durga Gaon (Bodo part)                                 Kalaigaon
            14 –      Sribhumi District
             Sl.No Name of Village                                       Revenue Circle
                  3.     Dekapam                                        Patharkandi
              1            Medli Grant (Reang)                        Pathar Kandi
            Memo ECF No.513453/302 -A                                        Dated Dispur, the 22nd May, 2025
                  4.     Not a village                                  Nowhere
"""

DEORI = """the Deori Autonomous Council. The name of the constituencies of the General Council is notified as follows:
  SI. No.                                    Name of new constituencies after delimitation
     1.     sadiya constitutency (Reserved for ST)
            Tinsukia District
            1. Burhaburhi Deori 2. Kopoupathar Deori
            3. Bhabanigarh      4. Milonpur
     8.     JORHAT CONSTITUENCY (Reserved for ST)
            Jorhat District
            1. Uppor Deori Gaon 2. Nam Deori Gaon            3. 2 No. Nam Deori Gaon.   4. Kareng Chapori
10.   SISI BARGAON CONSTITUENCY (Reserved for ST)
      Dhemaji District
      1. Purani Dhunaguri     2. Dhunaguri (Borgayan)
      3. Bormuria 4. Sisimukh 5. Silapathar
     7.     rajabari constituency (Reserved for ST)
            Sivasagar District/Charaideo District
            1. Rajabari
                                                                            Sd/- (Mukesh Chandra Sahu, IAS)
      1. Not a village
"""

TKAC = """name of the constituencies of the General Election is notified as follows:-
NAME OF DISTRICT: JORHAT
   SI
              Name of the Constituency                          Name of the Village
  No.
   1      Nagabat (ST)                         1 Nagabat Thengal gaon
                                               2 No. 1 Ajoy nagar
   2      Borholla (General open)              1 Borholla
                                               2 Kalapani

                                                       3
                       5    Rajabari
3   Madhapur (ST)       1   Kopahtoli
NAME OF DISTRICT: GOLAGHAT
  11 Thengal Kamar gaon (ST)        1   Salmari (No. 2 Koibarta gaon)
7   Samoguri (Women)    1   Tokoubari
15   Chawdang Pathar Doyang    1   Nawjan chuk
     (Women)                   2   Suban gaon
                                    1   Khaga
  18   Lakhimpur East (ST)          2   Kuchiamari
                                                                        L. PHANGCHO,
                                    9   Not a village
"""


def test_part_villages_are_flagged_and_their_names_kept_whole():
    assert cl.split_part('Gelapukhuri (Moran Part)') == ('Gelapukhuri', True)
    assert cl.split_part('Natun Bharali(Matak Community Inhabited Part)') == ('Natun Bharali', True)
    assert cl.split_part('Balipota (Bodo part)') == ('Balipota', True)
    assert cl.split_part('Joypur Pichala (Part-II)') == ('Joypur Pichala', True)
    assert cl.split_part('Dhunaguri (Borgayan)') == ('Dhunaguri (Borgayan)', False)
    assert cl.split_part('Baghjan Gaon') == ('Baghjan Gaon', False)


def test_moran_rows_carry_constituency_circle_district_and_wrapped_names():
    rows = cl.parse_moran(MORAN)
    assert [r['sl'] for r in rows] == ['1', '21', '22', '23']
    assert rows[0] == {**rows[0], 'constituency': '01-TINSUKIA-BAGHJAN', 'circle': 'Tinsukia',
                       'district': 'Tinsukia', 'village': 'Gelapukhuri (Moran Part)'}
    assert rows[1]['village'] == ('No.4 FS Rongagorah (i) Guijan (Natun Rongagorah) (Moran Part), '
                                  '(ii) No.4 FS Rongagorah TE Natun Gaon (Moran Part)')
    assert rows[2]['circle'] == 'Doomdooma'
    assert rows[3]['constituency'] == '04-BAREKURI – HAPJAN (RESERVED FOR WOMEN OF THE MORAN COMMUNITY)'


def test_matak_cell_wrapped_above_and_below_its_number_line_joins_that_row():
    rows = cl.parse_matak(MATAK)
    assert [r['sl'] for r in rows] == ['3', '4', '5', '8']
    assert rows[1]['village'] == '1/159 Orr Grant( Natun Nirmali)(Matak Community Inhabited Part)'
    assert (rows[1]['district'], rows[1]['circle']) == ('Dibrugarh', 'Dbr West')
    assert rows[2]['village'] == 'Natun Bharali(Matak Community Inhabited Part)'
    assert all(r['constituency'] == 'No 1 Banipur' for r in rows[:3])
    assert rows[2]['village'] == 'Natun Bharali(Matak Community Inhabited Part)'
    assert rows[3]['constituency'] == ('No 2 Bogdung-Bharalua (Reserved For Women of Matak Community of Matak '
                                       'Community)')


def test_bkwac_rows_take_the_district_heading_and_stop_at_the_memo():
    rows = cl.parse_bkwac(BKWAC)
    assert [(r['district'], r['village'], r['circle']) for r in rows] == [
        ('Darrang', 'Balipota (Bodo part)', 'Mangaldoi'),
        ('Darrang', 'Durga Gaon (Bodo part)', 'Kalaigaon'),
        ('Sribhumi', 'Dekapam', 'Patharkandi'),
        ('Sribhumi', 'Medli Grant (Reang)', 'Pathar Kandi')]


def test_deori_numbered_villages_several_to_a_line():
    rows = cl.parse_deori(DEORI)
    assert [r['village'] for r in rows] == [
        'Burhaburhi Deori', 'Kopoupathar Deori', 'Bhabanigarh', 'Milonpur',
        'Uppor Deori Gaon', 'Nam Deori Gaon', '2 No. Nam Deori Gaon.', 'Kareng Chapori',
        'Purani Dhunaguri', 'Dhunaguri (Borgayan)', 'Bormuria', 'Sisimukh', 'Silapathar', 'Rajabari']
    assert rows[0]['constituency'] == 'sadiya constitutency (Reserved for ST)'
    assert rows[0]['district'] == 'Tinsukia'
    assert rows[-2]['district'] == 'Dhemaji'
    assert rows[-2]['constituency'] == 'SISI BARGAON CONSTITUENCY (Reserved for ST)'
    assert rows[-1]['district'] == 'Sivasagar/Charaideo'


def test_tkac_constituency_column_and_village_column():
    rows = cl.parse_tkac(TKAC)
    assert [(r['district'], r['constituency'], r['village']) for r in rows] == [
        ('Jorhat', 'Nagabat (ST)', 'Nagabat Thengal gaon'),
        ('Jorhat', 'Nagabat (ST)', 'No. 1 Ajoy nagar'),
        ('Jorhat', 'Borholla (General open)', 'Borholla'),
        ('Jorhat', 'Borholla (General open)', 'Kalapani'),
        ('Jorhat', 'Borholla (General open)', 'Rajabari'),
        ('Jorhat', 'Madhapur (ST)', 'Kopahtoli'),
        ('Golaghat', 'Thengal Kamar gaon (ST)', 'Salmari (No. 2 Koibarta gaon)'),
        ('Golaghat', 'Samoguri (Women)', 'Tokoubari'),
        ('Golaghat', 'Chawdang Pathar Doyang (Women)', 'Nawjan chuk'),
        ('Golaghat', 'Chawdang Pathar Doyang (Women)', 'Suban gaon'),
        ('Golaghat', 'Lakhimpur East (ST)', 'Khaga'),
        ('Golaghat', 'Lakhimpur East (ST)', 'Kuchiamari')]


def test_count_check_names_the_council_when_a_list_comes_up_short():
    cl.check_count('Moran', [{}] * 411, 411)
    try:
        cl.check_count('Moran', [{}] * 410, 411)
    except ValueError as e:
        assert 'Moran' in str(e) and '410' in str(e)
    else:
        raise AssertionError('a short list must fail')


def test_match_key_drops_the_generic_words_assam_lists_add_or_omit():
    assert cl.match_name_form('Gelapukhuri') == cl.match_name_form('Gelapukhuri Gaon')
    assert cl.match_name_form('Chaulkhowa Grant Gaon') == cl.match_name_form('Chaulkhowa Grant')
    assert cl.match_name_form('Kachujan Gaon (CT)') == cl.match_name_form('Kachujan')
    assert cl.match_name_form('Merbil N.C.') == cl.match_name_form('Merbil')
    assert cl.match_name_form('No. 2 Mordholi') != cl.match_name_form('No. 1 Mordholi')
    assert cl.match_name_form('Gaon') == 'Gaon'          # never down to nothing


def test_signature_and_split_column_headers_never_join_a_village_name():
    text = """
               Name of the Constituency: 30-DIBRUGARH - LAKHIMPUR
                 Sl. No.     Name of Revenue Village                         Revenue       District
                    411      Kabula No 28                                    Tingkhong     Dibrugarh
                                                              (Shri Pallav Gopal Jha), IAS
                                                      Secretary to the Govt. of Assam
                                              Department of Social Justice and Empowerment
                                                          Dispur ::: Guwahati-6
"""
    assert cl.parse_moran(text)[-1]['village'] == 'Kabula No 28'
    bk = """
            4– Dibrugarh District
             Sl.No Name of Village                                       Revenue Circle
                  11.     Dh Ekiajan Gaon No. 1(Bodo Part)              Tengakhat
              Sl.
                       Name of Village                    Revenue Circle
              No.
            5 – Lakhimpur District
                  1.     Bihpuria (Bodo part)                           Bihpuria
"""
    rows = cl.parse_bkwac(bk)
    assert [r['village'] for r in rows] == ['Dh Ekiajan Gaon No. 1(Bodo Part)', 'Bihpuria (Bodo part)']


def test_part_markers_anywhere_and_run_together():
    assert cl.split_part('No.1TegheriaGaon (Bodopart)') == ('No.1TegheriaGaon', True)
    assert cl.split_part('Beesakopie 8 No LC (Moran Part) (10 No. & 2 No. Majdur Line)') == (
        'Beesakopie 8 No LC (10 No. & 2 No. Majdur Line)', True)
    assert cl.split_part('Gaon (Partabpur)') == ('Gaon (Partabpur)', False)


# ── lists transcribed from scanned gazettes ───────────────────────────────────────────────────────

def test_rabha_hasong_rows_take_their_district_from_the_2005_circle():
    rows = cl.parse_rabha_hasong([[{'circle': 'Palashbari', 'sl_no': '1', 'name': 'Marabhitha'},
                                   {'circle': 'Dudhnoi', 'sl_no': '520', 'name': 'Bhalukdubi N.C.'}]])
    assert [(r['district'], r['circle'], r['sl'], r['village']) for r in rows] == [
        ('Kamrup', 'Palashbari', '1', 'Marabhitha'), ('Goalpara', 'Dudhnoi', '520', 'Bhalukdubi N.C.')]


def _sk(no, sl, rev, local, name='SADIYA', district='Tinsukia'):
    return {'constituency_no': no, 'constituency': name, 'district': district, 'sl_no': sl,
            'revenue_name': rev, 'local_names': local}


def test_sonowal_rows_apply_the_december_order_and_count_a_printed_repeat_once():
    sep = [_sk('1', '1', 'Ratanpur', 'Ratanpur | Balioni'), _sk('1', '2', 'Muluk Chapori', 'Muluk Chapori'),
           _sk('1', '2', 'Muluk Chapori', 'Muluk Chapori'),            # printed twice in the gazette
           _sk('1', '3', 'No.1 Rampur Megela', 'Rampur Megala (Sonowal part)')]
    dec = [_sk('1', '1', 'Ratanpur', 'Ratanpur (Sonowal part) | Balioni(Sonowal part)')]
    rows = cl.parse_sonowal([sep, dec])
    assert [(r['constituency'], r['sl'], r['village']) for r in rows] == [
        ('1-SADIYA', '1', 'Ratanpur (Sonowal part)'), ('1-SADIYA', '2', 'Muluk Chapori'),
        ('1-SADIYA', '3', 'No.1 Rampur Megela (Sonowal part)')]
    assert all(r['district'] == 'Tinsukia' and r['circle'] == '' for r in rows)


def test_sonowal_december_order_replaces_a_changed_revenue_name():
    sep = [_sk('8', '26', 'No.3 Borhullung (Eragaon)', 'x', 'TENGAKHAT', 'Dibrugarh')]
    dec = [_sk('8', '26', 'Horu Abhoipuria', 'Horu Abhoipuria(Sonowal part)', 'TENGAKHAT', 'Dibrugarh')]
    assert cl.parse_sonowal([sep, dec])[0]['village'] == 'Horu Abhoipuria (Sonowal part)'


def test_the_transcribed_sources_are_registered_with_their_declared_counts():
    assert cl.SOURCES['Rabha Hasong'][3] == 779
    assert cl.SOURCES['Sonowal Kachari'][3] == 701


def test_tiwa_rows_take_district_from_circle_and_say_core_or_satellite():
    rows = cl.parse_tiwa([[{'area': 'core', 'district': '', 'circle': 'Mayang', 'panchayat': '', 'sl_no': '1',
                            'name': 'Pachim Mayang'},
                           {'area': 'satellite', 'district': '', 'circle': 'Lanka', 'panchayat': 'X', 'sl_no': '40',
                            'name': 'Lanka Gaon'},
                           {'area': 'satellite', 'district': '', 'circle': '', 'panchayat': 'Tetelia', 'sl_no': '60',
                            'name': 'Khat Telelia'}]])
    assert [(r['district'], r['circle'], r['constituency'], r['area'], r['village']) for r in rows] == [
        ('Morigaon', 'Mayang', '', 'core area', 'Pachim Mayang'), ('Hojai', 'Lanka', '', 'satellite area', 'Lanka Gaon'),
        ('Kamrup(Metro)', '', '', 'satellite area', 'Khat Telelia')]
    assert cl.SOURCES['Tiwa'][3] == 528


def test_an_area_named_by_the_list_goes_into_the_source_reference(monkeypatch):
    monkeypatch.setitem(cl.SOURCES, 'X', (('x.csv',), lambda t: [{'district': 'D', 'circle': 'C', 'sl': '1',
                                                                 'village': 'V', 'area': 'core area'}], 'Ref', None))
    monkeypatch.setattr(cl, 'transcribed', lambda files: [[]])
    assert cl.rows_for('X')[0]['source_ref'] == 'Ref, core area'


def test_mising_rows_carry_constituency_circle_and_district_as_printed():
    rows = cl.parse_mising([[{'page': '1', 'constituency_no': '1', 'constituency': 'JONAI', 'sl_no': '20',
                              'village': 'Bera Chapori Kachari (Part)', 'circle': 'Jonai', 'district': 'Dhemaji'}]])
    assert rows == [{'district': 'Dhemaji', 'constituency': '01-JONAI', 'circle': 'Jonai', 'sl': '20',
                     'village': 'Bera Chapori Kachari (Part)'}]
    assert cl.SOURCES['Mising'][3] == 1573


def test_mising_amendments_delete_and_move_villages():
    base = [{'page': '1', 'constituency_no': '36', 'constituency': 'SADIYA', 'sl_no': '34', 'village': 'Bozaltoli',
             'circle': 'Sadiya', 'district': 'Tinsukia'},
            {'page': '1', 'constituency_no': '39', 'constituency': 'GHUNASUTI', 'sl_no': '11',
             'village': 'Bogichur Koligaon', 'circle': 'Kadam', 'district': 'Lakhimpur'}]
    amend = [{'ref': 'E 293103/1224', 'action': 'delete', 'constituency_no': '36', 'sl_no': '34', 'village': '',
              'to_constituency_no': '', 'to_constituency': '', 'circle': '', 'district': ''},
             {'ref': 'E 293103/1285', 'action': 'move', 'constituency_no': '39', 'sl_no': '11',
              'village': 'Bogichur Koligaon', 'to_constituency_no': '20', 'to_constituency': 'OBONORI',
              'circle': 'Subansiri', 'district': 'Lakhimpur'}]
    rows = cl.parse_mising([base, amend])
    assert rows == [{'district': 'Lakhimpur', 'constituency': '20-OBONORI', 'circle': 'Subansiri', 'sl': '11',
                     'village': 'Bogichur Koligaon', 'area': 'as modified by E 293103/1285'}]


def test_a_mising_amendment_that_names_another_village_is_refused():
    base = [{'page': '1', 'constituency_no': '32', 'constituency': 'RIKKONG MAJULI', 'sl_no': '2', 'village': 'X Gaon',
             'circle': 'Majuli', 'district': 'Majuli'}]
    amend = [{'ref': 'r', 'action': 'move', 'constituency_no': '32', 'sl_no': '2', 'village': 'Kaibortta Gaon',
              'to_constituency_no': '23', 'to_constituency': 'LUHIT', 'circle': 'Majuli', 'district': 'Majuli'}]
    import pytest
    with pytest.raises(ValueError):
        cl.parse_mising([base, amend])


def test_tiwa_2024_additions_join_the_2005_list_with_their_own_district_and_reference():
    rows = cl.parse_tiwa([[{'area': 'core', 'district': '', 'circle': 'Mayang', 'panchayat': '', 'sl_no': '1',
                            'name': 'Sukatiputa'}],
                          [{'sl_no': '1', 'name': 'Jaribor (Bhakuamari ST Part)', 'district': 'Morigaon',
                            'circle': 'Bhuragaon'}]])
    assert [(r['district'], r['circle'], r['area'], r['village']) for r in rows] == [
        ('Morigaon', 'Mayang', 'core area', 'Sukatiputa'),
        ('Morigaon', 'Bhuragaon', 'added by E.340223/313, 3 August 2024', 'Jaribor (Bhakuamari ST Part)')]
    assert cl.split_part('Jaribor (Bhakuamari ST Part)') == ('Jaribor', True)
