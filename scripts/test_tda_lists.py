"""Tests for tda_lists.py: the tribal development area lists read as published."""
from __future__ import annotations

import tda_lists as t

STATEMENT = """
3        CHHATTISGARH
           1  Ambikapur                     Balrampur                         1
                                            Surguja                           7
              2   Baikunthpur               Koriya                            5
     Total        2 ITDPs                   3 Districts                  13 Blocks    55,262 ⁺
4      GOA
    Total :       There is no ITDP / ITDA                                                               0
6       HIMACHAL PRADESH
          1  Bharmour                   Chamba                     Bharmour                   1818
          3  Kinnaur                    Kinnaur(Reckong Peo)       Nichar, Kalpa,
                                                                   Pooh                       6401
    Total :    2 ITDPs                  2 Districts                    4 Blocks             23,655
8     JHARKHAND
    A      1 Chaibaasa
                                        Pashchimi Singhbhum
           2 Chakradharpur
           3 Dumka                      Dumka                            10
    B    15 Godda                       Godda                            2
    Total    4 ITDPs                   3 Districts                 12 Blocks              43,604
                                                   Page 2
     Sl. No.            ITDP / ITDA                  District   unit below Dist. Area in sq.km.
            1                2                          3               4               5
15      TAMIL NADU
      A     1 Arunuthumalai                    Salem                               1
            2 Jawadhu Hills, Jamunamarathur HQ Tiruvannamalai                      1
     Total :  2 ITDPs                         2 Districts                     2 Blocks              2,058
TRIBAL MAJORITY STATES
24      ARUNACHAL PRADESH   83743
"""


def test_statement_rows_one_per_agency_and_district():
    rows = t.parse_statement(STATEMENT)
    got = [(r['state'], r['agency'], r['district'], r['units'], r['listed_by']) for r in rows]
    assert got == [
        ('Chhattisgarh', 'Ambikapur', 'Balrampur', '1', 'MoTA'),
        ('Chhattisgarh', 'Ambikapur', 'Surguja', '7', 'MoTA'),
        ('Chhattisgarh', 'Baikunthpur', 'Koriya', '5', 'MoTA'),
        ('Himachal Pradesh', 'Bharmour', 'Chamba', 'Bharmour', 'MoTA'),
        ('Himachal Pradesh', 'Kinnaur', 'Kinnaur(Reckong Peo)', 'Nichar, Kalpa, Pooh', 'MoTA'),
        ('Jharkhand', 'Chaibaasa', 'Pashchimi Singhbhum', '', 'MoTA'),
        ('Jharkhand', 'Chakradharpur', 'Pashchimi Singhbhum', '', 'MoTA'),
        ('Jharkhand', 'Dumka', 'Dumka', '10', 'MoTA'),
        ('Jharkhand', 'Godda', 'Godda', '2', 'State'),
        ('Tamil Nadu', 'Arunuthumalai', 'Salem', '1', 'MoTA'),
        ('Tamil Nadu', 'Jawadhu Hills, Jamunamarathur HQ', 'Tiruvannamalai', '1', 'MoTA'),
    ]


def test_statement_totals_are_read_for_the_count_check():
    totals = t.statement_totals(STATEMENT)
    assert totals['Chhattisgarh'] == 2 and totals['Jharkhand'] == 4 and totals['Goa'] == 0


def test_count_check_compares_agencies_per_state():
    rows = t.parse_statement(STATEMENT)
    assert t.agency_counts(rows) == {'Chhattisgarh': 2, 'Himachal Pradesh': 2, 'Jharkhand': 4, 'Tamil Nadu': 2}


ODISHA = """
Revenue Division          District        Name of the I.T.D.A.s       Blocks covered.
    Central         1. Balasore        1. Nilagiri              1. Nilagiri
                    2. Mayurbhanja     2. Baripada              2. Baripada
                                                                3. Badasahi (Barsahi)
                                      3. Kaptipada              4. Khunta
                           2
                                               5. Lahunipara
           6. Deogarh      12.Teleibani        6. Teleibani
"""


def test_odisha_blocks_by_itda_and_district_in_column_order():
    rows = t.parse_odisha(ODISHA)
    assert [(r['district'], r['itda'], r['block']) for r in rows] == [
        ('Balasore', 'Nilagiri', 'Nilagiri'), ('Mayurbhanja', 'Baripada', 'Baripada'),
        ('Mayurbhanja', 'Baripada', 'Badasahi (Barsahi)'), ('Mayurbhanja', 'Kaptipada', 'Khunta'),
        ('Mayurbhanja', 'Kaptipada', 'Lahunipara'), ('Deogarh', 'Teleibani', 'Teleibani')]


ETURNAGARAM = """
                                      (1) ETURNAGARAM MANDAL (SCHEDULED VILLAGES)
 1      ETURNAGARAM          AKULAVARI GHANPUR                45        4506              877         1218          658   MULUGU
 13     KONDAI               KONDRED (DESERTED)               36           0                0            0                 -DO-
Sub Total :-   15999   3320   7821   2318
                                     ETURNAGARAM MANDAL (NON-SCHEDULED VILLAGES)
 1      KONDAI               KORATPALLY (DESERTED)          55             0             0       0              MULUGU
                                        (12) NALLABELLY MANDAL (SCHEDULED VILLAGES)
 1      MEDAPALLY            MEDAPALLY                     19            2506         617        454          92 NARSAMPET
 13     NARSAPUR(P.A)        KONDAINAGARAM     "         "     31               0             0            0                 -DO-
 1      KARLAPALLY           VENKATAPUR (DESERTED)                 -                 0             0            0   MULUGU
 9      GOVINDARAOPET        KAVITLA                           MERGED IN RANGAPUR
"""


def test_eturnagaram_villages_carry_mandal_and_scheduled_flag():
    rows = t.parse_eturnagaram(ETURNAGARAM)
    assert [(r['mandal'], r['gram_panchayat'], r['village'], r['scheduled']) for r in rows] == [
        ('Eturnagaram', 'ETURNAGARAM', 'AKULAVARI GHANPUR', True),
        ('Eturnagaram', 'KONDAI', 'KONDRED (DESERTED)', True),
        ('Eturnagaram', 'KONDAI', 'KORATPALLY (DESERTED)', False),
        ('Nallabelly', 'MEDAPALLY', 'MEDAPALLY', True),
        ('Nallabelly', 'NARSAPUR(P.A)', 'KONDAINAGARAM', True),
        ('Nallabelly', 'KARLAPALLY', 'VENKATAPUR (DESERTED)', True),
        ('Nallabelly', 'GOVINDARAOPET', 'KAVITLA', True)]
    assert [r['mandal_code'] for r in rows[-3:]] == ['31', '', '']
    assert rows[-1]['remark'] == 'MERGED IN RANGAPUR'
    assert t.parse_eturnagaram(' (1) MULUGU MANDAL (SCHEDULED VILLAGES)\n 28     GP     PEDDAVENKATAPUR ( "     " )    62')[0][
        'village'] == 'PEDDAVENKATAPUR'


RAJ = {
    'units': [{'type': 'mada_pocket', 'name': 'राजगढ-अलवर', 'href': 'https://x/pages/department-page/1716',
               'cells': ['1', 'अलवर', '1. राजगढ-अलवर', '2', '156839', '81399', '51.90']}],
    'rows': {'1716': [
        ['District', 'Alwar', 'Mada Pocket Name : Rajgarh-Alwar'],
        ['Tehsil', 'Rajgarh & Alwar', 'According to Census 2011'],
        ['S. No.', 'Name of Village', 'Village Code No.', 'Total Population', 'S.T. Population', '%'],
        ['1', 'Adooka', '73280', '830', '663', '79.88'],
        ['', 'Total (Rajgarh)', '', '830', '663', '79.88'],
        ['2', 'Ahmadpur', '073437', '859', '686', '79.86'],
        ['', 'Total (Alwar)', '', '859', '686', '79.86'],
        ['Grand Total', '', '', '1689', '1349', '79.9']]}}


def test_rajasthan_villages_keep_census_code_padded_and_tehsil_from_its_subtotal():
    rows = t.parse_rajasthan(RAJ)
    assert [(r['type'], r['unit'], r['district'], r['tehsil'], r['village'], r['census_2011']) for r in rows] == [
        ('MADA pocket', 'Rajgarh-Alwar', 'Alwar', 'Rajgarh', 'Adooka', '073280'),
        ('MADA pocket', 'Rajgarh-Alwar', 'Alwar', 'Alwar', 'Ahmadpur', '073437')]
    assert rows[0]['total_population'] == '830' and rows[0]['st_population'] == '663'
    assert rows[0]['source_url'] == 'https://x/pages/department-page/1716'


def test_a_district_printed_between_two_agencies_goes_to_the_one_the_source_correction_names():
    text = """
3        CHHATTISGARH
              6   Daundi Lohara             Balod                             4
                                            Raigarh                           5
              7   Dharamjaigarh             Jashpur                           1
"""
    rows = t.parse_statement(text)
    assert [(r['agency'], r['district'], r['units']) for r in rows] == [
        ('Daundi Lohara', 'Balod', '4'), ('Dharamjaigarh', 'Raigarh', '5'), ('Dharamjaigarh', 'Jashpur', '1')]


TRTI = """
                     Tribal Research & Training Institute, Maharashtra
                                                   Tahsil : 1) Sindewahi (4069) 2)
District : Chandrapur (509)
                                                   Sawali (4068)
Mada Pocket Name : Mohali                          ITDP Name : Chandrapur
 Sr.                                 Census Code                Population 2011
  1    Chikhal Minghari**              540984                  90             90    100.00
  2    Khandala                        540990                 715            402     56.22
Note :- 1. Villages from Sr. No. 1 to 50 are from Sindewahi Tahsil
District : Thane (517)               Tahsil : Murbad (4183)
Cluster Name : Patgaon Chargaon                 ITDP Name : Shahapur
  1       Fansoli                         553121             961             960     99.90
"""


def test_trti_maharashtra_pockets_and_clusters_by_village_with_their_itdp():
    rows = t.parse_trti_maharashtra(TRTI, 'https://x/Mada_Pockets_Chandrapur.pdf')
    assert [(r['type'], r['unit'], r['itdp'], r['district'], r['village'], r['census_2011'], r['atsp'])
            for r in rows] == [
        ('MADA pocket', 'Mohali', 'Chandrapur', 'Chandrapur', 'Chikhal Minghari', '540984', True),
        ('MADA pocket', 'Mohali', 'Chandrapur', 'Chandrapur', 'Khandala', '540990', False),
        ('MADA cluster', 'Patgaon Chargaon', 'Shahapur', 'Thane', 'Fansoli', '553121', False)]
    assert rows[1]['total_population'] == '715' and rows[1]['st_population'] == '402'
    assert rows[0]['source_url'] == 'https://x/Mada_Pockets_Chandrapur.pdf'
