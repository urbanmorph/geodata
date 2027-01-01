"""mining_leases_major: reading IBM's table of leases, and keeping people's names out.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_mining_leases.py -q"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_mining_leases as b  # noqa: E402
import survey_layers as sl  # noqa: E402

TEXT = """
    Table- 3: State-wise/District-wise/Mineral-wise Distribution of Mining
State               District     Primary Mineral     Count of Total   Sum of Total Lease
        Anantapur
                               Limestone                  28              1213.274
                               Total                      28              1213.274
                                           9
                                                         Table- 3, Contd.,
                 Vizianagaram
                                   Manganese Ore   25     548.575
                                   Semi Precious
                                   Stone           10     77.958
                                   Total           35     626.533
Andhra Pradesh
Total                                              63   1839.807
Assam
                 Dima Hasao
                                   Limestone       4       518.5
                 Dima Hasao Total  Total           4       518.5
Assam Total                                        4       518.5
Grand Total                                                                                 67               2358.307
"""


def test_reads_the_table_with_its_state_totals():
    assert b.read_table(TEXT) == [
        ('Andhra Pradesh', 'Anantapur', 'Limestone', 28, 1213.274),
        ('Andhra Pradesh', 'Vizianagaram', 'Manganese Ore', 25, 548.575),
        ('Andhra Pradesh', 'Vizianagaram', 'Semi Precious Stone', 10, 77.958),
        ('Assam', 'Dima Hasao', 'Limestone', 4, 518.5)]


def test_the_committed_table_adds_up():
    rows = sl.read_csv(b.IBM)
    assert sum(int(r['leases']) for r in rows) == b.IBM_LEASES
    by_state = Counter()
    for r in rows:
        by_state[r['state']] += int(r['leases'])
    assert (by_state['Odisha'], by_state['Andhra Pradesh'], by_state['Goa']) == (185, 376, 13)


def test_mineral_names_meet():
    assert b.mineral('Lime Shell') == b.mineral('Limeshell')
    assert b.mineral('MANGANESE ORE') == b.mineral('Manganese Ore')
    assert b.mineral('Lead Zinc Ore') == b.mineral('Lead & Zinc Ore')
    assert b.mineral('Iron Ore/Manganese') == b.mineral('Iron Ore & Manganese Ore') == 'iron'


def test_only_a_registered_name_is_given():
    for raw, said in {
            'M/s Tata Steel Limited': 'Tata Steel Limited',
            'M/s Example Ltd, Example House, 12 Some Road, Mumbai': 'Example Ltd',
            'M/S EXAMPLE STEEL LTD, F s 91-22-00000000': 'EXAMPLE STEEL LTD',
            'EXAMPLE PRODUCTS PVT.LIMITED REP BY A PERSON; TRANSFERRED FROM B PERSON': 'EXAMPLE PRODUCTS PVT.LIMITED',
            'EXAMPLE LIME PVT.LTD/A PERSON': 'EXAMPLE LIME PVT.LTD', 'A Person/Example Mining Pvt.Ltd': 'Example Mining Pvt.Ltd',
            'A Person (Example Minerals Private Ltd.)': 'Example Minerals Private Ltd',
            'A Person Managing Partner M/s Example Cements Ltd.': 'Example Cements Ltd',
            'Example Cement (Bharat) Limited': 'Example Cement (Bharat) Limited'}.items():
        assert b.holder(raw, 'Private') == said
    assert b.holder('M/s SAIL,Industry House, Kolkata-700017', 'CPSU') == 'SAIL'
    for person in ('A. Example Person', 'Example & Sons Limestone Mine', 'A. Person (Example Mineral Corporation)'):
        assert b.holder(person, 'Private') is None


def test_a_mine_named_for_a_person_is_not_named():
    here = 'Kallur Sedam Kalaburagi'
    assert b.mine('Example Limestone Mine', 'A. Example Person', None, here) is None
    assert b.mine('Person Limestone Mine', 'Other Firm', None, here) is None
    assert b.mine('Kallurr Limestone Mine', 'A. Example Person', None, here) == 'Kallurr Limestone Mine'
    assert b.mine('12 KP K A. Rao & Co Kallur Lst', 'Other Firm', None, here) is None
    assert b.mine('Noamundi', 'M/s Tata Steel Limited', 'Tata Steel Limited', here) == 'Noamundi'
    assert b.mine('Ora (TR FROM A PERSON)', 'X Ltd', 'X Ltd', here) == 'Ora'
    assert b.mine('PROP: A PERSON', 'X Ltd', 'X Ltd', here) is None
    assert b.mine('Person Mine', 'X Ltd/A Person', 'X Ltd', here) is None


def test_two_districts_are_not_one():
    look = b.Listed([dict(state='Meghalaya', district='West Khasi Hills', mineral='Limestone', leases='2', area_ha='1'),
                     dict(state='Jharkhand', district='Singhbhum (E)', mineral='Iron Ore', leases='2', area_ha='1')])
    assert look.find('Meghalaya', 'East Khasi Hills', 'Limestone')[0] == b.IN_STATE
    assert look.find('Jharkhand', 'Pashchimi Singhbhum', 'Iron Ore')[0] == b.IN_STATE


def test_what_the_list_says_about_a_lease():
    ibm = [dict(state='Odisha', district='Keonjhar', mineral='Iron Ore', leases='52', area_ha='1'),
           dict(state='Odisha', district='Sundargarh', mineral='Limestone', leases='9', area_ha='1')]
    look = b.Listed(ibm)
    assert look.find('ODISHA', 'Kendujhar (Keonjhar)', 'Iron Ore') == (b.IN_DISTRICT, 52)
    assert look.find('Odisha', 'Sundergarh', 'Limestone') == (b.IN_DISTRICT, 9)
    assert look.find('Odisha', 'Angul', 'Iron Ore') == (b.IN_STATE, None)
    assert look.find('Odisha', 'Angul', 'Diamond') == (b.NOT_LISTED, None)


def test_a_renamed_or_split_district_is_found():
    look = b.Listed(sl.read_csv(b.IBM))
    for state, district, kind in [('ANDHRA PRADESH', 'KURNOOL', 'Limestone'), ('Jharkhand', 'Pashchimi Singhbhum', 'Iron Ore'),
                                  ('Gujarat', 'Kachchh', 'Bauxite'), ('TAMIL NADU', 'Thoothukkudi', 'Limestone')]:
        assert look.find(state, district, kind)[0] == b.IN_DISTRICT, district


def test_every_other_name_is_in_ibms_table():
    named = {(r['state'].replace('Tamilnadu', 'Tamil Nadu'), r['district']) for r in sl.read_csv(b.IBM)}
    for state, districts in b.OTHER_NAMES.items():
        for others in districts.values():
            for d in others:
                assert (state, d) in named, d
