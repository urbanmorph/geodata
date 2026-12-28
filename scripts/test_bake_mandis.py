"""mandis: one point per agricultural market, chosen from several sources and checked against the district and town
the market is named after.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_mandis.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_mandis as m  # noqa: E402


def cand(source, lat=20.0, lon=77.0, **kw):
    return {'source': source, 'lat': lat, 'lon': lon, 'in_state': True, 'district_km': 0.0, 'district_known': True,
            'town_km': None, 'name_km': None, 'shared': False, **kw}


def test_base_drops_yard_words_and_brackets():
    assert m.base('Lasalgaon Apmc') == 'lasalgaon'
    assert m.base('Azadpur (F&V) APMC') == 'azadpur'
    assert m.base('SMY Palampur') == 'palampur'
    assert m.base('APMC') == ''


def test_state_key_joins_spellings():
    assert m.state_key('Chattisgarh') == m.state_key('Chhattisgarh')
    assert m.state_key('Jammu & Kashmir') == m.state_key('Jammu and Kashmir')
    assert m.state_key('NCT of Delhi') == m.state_key('Delhi')


def test_decimals():
    assert m.decimals(20.0) == 0
    assert m.decimals(20.14) == 2


def test_a_point_outside_its_district_or_state_is_refused():
    assert m.refusal(cand('idp', lat=20.141, lon=77.151)) is None
    assert m.refusal(cand('idp', lat=20.14, lon=77.15, in_state=False))
    assert m.refusal(cand('idp', lat=20.141, lon=77.151, district_km=9.0))
    assert m.refusal(cand('idp', lat=20.141, lon=77.151, district_km=1.5)) is None


def test_a_rounded_or_shared_point_is_refused():
    assert m.refusal(cand('idp', lat=20.1, lon=77.123)) is not None
    assert m.refusal(cand('idp', lat=20.12, lon=77.123, shared=True)) is not None


def test_a_point_far_from_the_town_of_its_name_is_refused():
    assert m.refusal(cand('bhuvan', lat=20.123, lon=77.123, town_km=30.0)) is not None


def test_a_district_we_cannot_match_needs_the_town():
    c = cand('bhuvan', lat=20.123, lon=77.123, district_known=False, district_km=None)
    assert m.refusal(c) is not None
    assert m.refusal({**c, 'town_km': 2.0}) is None


def test_choose_prefers_the_point_at_the_town():
    far, near = cand('idp', 20.123, 77.123, town_km=8.0), cand('bhuvan', 20.201, 77.123, town_km=0.0)
    got = m.choose([far, near])
    assert got['source'] == 'bhuvan'
    assert got['location'] == 'at the town'


def test_choose_prefers_open_points_when_two_agree():
    got = m.choose([cand('bhuvan', 20.121, 77.121), cand('idp', 20.123, 77.123)])
    assert got['source'] == 'idp' and got['location'] == 'two sources agree'


def test_choose_says_when_sources_differ_or_only_one_has_it():
    got = m.choose([cand('idp', 20.123, 77.123), cand('bhuvan', 20.223, 77.123)])
    assert got['source'] == 'idp' and got['location'] == 'sources differ' and 10 < got['differ_km'] < 12
    # too far apart, and no town to settle it: neither is trusted
    assert m.choose([cand('idp', 20.123, 77.123), cand('bhuvan', 20.523, 77.123)]) is None
    assert m.choose([cand('idp', 20.123, 77.123, town_km=1.0), cand('bhuvan', 20.523, 77.123)])['source'] == 'idp'
    assert m.choose([cand('idp', 20.123, 77.123)])['location'] == 'one source'
    assert m.choose([cand('idp', 20.0, 77.0)]) is None


def test_choose_prefers_a_point_inside_the_district_to_one_just_outside():
    got = m.choose([cand('idp', 20.123, 77.123, district_km=1.2), cand('bhuvan', 20.223, 77.123)])
    assert got['source'] == 'bhuvan'


def test_a_market_at_its_town_may_be_in_a_district_split_off_since():
    c = cand('idp', 20.123, 77.123, district_km=15.0)
    assert m.refusal(c)
    assert m.refusal({**c, 'town_km': 0.0, 'name_km': 0.0}) is None
    assert m.refusal({**c, 'town_km': 0.0, 'name_km': 0.0, 'district_km': 90.0})
    assert m.refusal({**c, 'name_km': 4.0})            # near a place of its name is not enough: at it


def test_names_that_differ_in_brackets_numbers_or_real_district_are_not_joined():
    real = {('gujarat', 'surat'), ('gujarat', 'junagadh'), ('maharashtra', 'nanded'), ('maharashtra', 'sangli')}
    book = m.Book(real)
    book.add('Tiruppur (North)', 'Tamil Nadu', 'Tiruppur')
    book.add('Mannargudi I', 'Tamil Nadu', 'Tiruvarur')
    book.add('Chamkaur Sahib', 'Punjab', 'Rupnagar')
    a = book.add('Mangrol', 'Gujarat', 'Junagadh')
    book.add('Islampur', 'Maharashtra', 'Sangli')
    for name, state, district in (('Tiruppur (South)', 'Tamil Nadu', 'Tiruppur'), ('Mangrol', 'Gujarat', 'Surat'),
                                  ('Mannargudi II', 'Tamil Nadu', 'Tiruvarur'), ('Islapur', 'Maharashtra', 'Nanded'),
                                  ('Chamkaur Sahib (Bela)', 'Punjab', 'Rupnagar')):
        assert book.find(name, state, district) == (None, 'none'), name
    assert book.find('Mangrol', 'Gujarat', 'Junagarh') == (a, 'exact')     # Junagarh is no real name: may be the same


def test_a_market_listed_under_the_old_district_is_the_same_market():
    kin = {('ap', 'prakasam'): {'Prakasam', 'Markapuram'}, ('ap', 'markapuram'): {'Markapuram', 'Prakasam'},
           ('ap', 'guntur'): {'Guntur'}}
    book = m.Book(set(kin), kin)
    a = book.add('Giddalur APMC', 'AP', 'Markapuram')
    assert book.find('Giddalur', 'AP', 'Prakasam') == (a, 'exact')
    assert book.find('Giddalur', 'AP', 'Guntur') == (None, 'none')


def test_match_exact_then_near_in_the_same_district():
    book = m.Book()
    a = book.add('Mayabandar APMC', 'Andaman and Nicobar', 'North')
    b = book.add('Kolar APMC', 'Karnataka', 'Kolar')
    assert book.find('Kolar', 'Karnataka', 'Kolar') == (b, 'exact')
    assert book.find('Mayabander', 'Andaman and Nicobar', 'North') == (a, 'near')
    assert book.find('Kolar', 'Kerala', 'Kolar') == (None, 'none')
    assert book.find('APMC', 'Kerala', 'Kolar') == (None, 'blank')


def test_two_markets_of_one_name_go_by_district():
    book = m.Book()
    book.add('Rampur', 'Uttar Pradesh', 'Rampur')
    b = book.add('Rampur', 'Uttar Pradesh', 'Saharanpur')
    assert book.find('Rampur', 'Uttar Pradesh', 'Saharanpur') == (b, 'exact')
    assert book.find('Rampur', 'Uttar Pradesh', 'Meerut') == (None, 'none')


def test_an_older_name_beside_a_listed_market_is_dropped():
    listed = {'name': 'Chakdah APMC', 'state': 'West Bengal', 'agmarknet_id': 5, 'lat': 23.08, 'lon': 88.52}
    old = {'name': 'Chakda', 'state': 'West Bengal', 'agmarknet_id': None, 'lat': 23.081, 'lon': 88.521}
    other = {**old, 'name': 'Madanpur'}
    assert m.drop_doubles([listed, old, other]) == [listed, other]


def test_an_older_name_inside_a_listed_name_at_the_same_spot_is_dropped():
    def row(name, listed):
        return {'name': name, 'state': 'X', 'agmarknet_id': 1 if listed else None, 'lat': 23.0801, 'lon': 88.5201}
    for listed, old in (('Babai (Makhan Nagar) APMC', 'Babai'), ('SMY Nadaun', 'Hamirpur(Nadaun)'),
                        ('The Agricultural Produce Market Committee-Amreli', 'Amreli')):
        assert m.drop_doubles([row(listed, True), row(old, False)]) == [row(listed, True)]
    assert m.drop_doubles([row('Kodakandla', False), row('Kodakandal', False)]) == [row('Kodakandla', False)]
    same = {**row('Khandwa', False), 'lat': 23.11}      # 3 km off, the very same name
    assert m.drop_doubles([row('Khandwa APMC', True), same]) == [row('Khandwa APMC', True)]
    both = [row('Khurai APMC', True), row('Khurai(F&V) APMC', True)]
    assert m.drop_doubles(both) == both      # two markets Agmarknet lists stay two


def test_the_map_tiles_are_fine_enough_to_place_a_market():
    # a tile is 4096 steps wide: at the last zoom a step must be a few metres, not a kilometre
    assert 40_075_000 / 2 ** m.TILE_ZOOM / 4096 < 5
    tiles = m.SPEC.out_dir / 'Mandis.pmtiles'
    if tiles.exists():
        assert tiles.read_bytes()[101] == m.TILE_ZOOM


def test_an_older_name_needs_a_second_check():
    def p(location, source='idp'):
        return {'location': location, 'source': source}
    assert m.trusted({'agmarknet_id': 5}, p('one source'))
    assert not m.trusted({'agmarknet_id': None}, p('one source'))
    assert not m.trusted({'agmarknet_id': None}, p('sources differ'))
    assert m.trusted({'agmarknet_id': None}, p('at the town'))
    assert m.trusted({'agmarknet_id': None}, p('two sources agree', 'bhuvan'))
    assert m.trusted({'agmarknet_id': None}, p('one source', 'state'))     # the board names and places it itself


def test_the_committed_state_points_are_whole_and_hold_no_contacts():
    rows = m.read_state_points()
    assert len(rows) > 300
    assert set(rows[0]) == {'state', 'name', 'type', 'district', 'lat', 'lon', 'source'}
    assert all(6 <= r['lat'] <= 37.5 and 68 <= r['lon'] <= 98 for r in rows)
    text = m.STATE_POINTS.read_text()
    assert '@' not in text and not m.PHONE.search(text)


def test_catalog_entry_credits_labels_and_never_promises_prices():
    s = {'rows': 100, 'on_agmarknet': 80, 'by_source': {'idp': 60, 'bhuvan': 30, 'state': 10},
         'by_location': {'at the town': 50, 'two sources agree': 20, 'one source': 20, 'sources differ': 10},
         'names': {f: f'M.x.{f}' for f in m.SPEC.exts}, 'sizes': {f: 1 for f in m.SPEC.exts},
         'town_checked': 60, 'listed': 4179, 'pulled_at': '2026-12-28T00:00:00+00:00', 'idp_complete': False}
    e = m.catalog_entry(s, {}, 'https://data.example')
    assert e['non_commercial'] is True and e['licence'] == 'NRSC terms'
    assert 'NRSC' in e['notes'] and 'India Data Portal' in e['notes'] and 'Agmarknet' in e['notes']
    assert 'All rights reserved' in e['notes'] and '60 of them' in e['notes']
    assert 'no prices' in e['notes'].lower()
    assert e['tags'] and e['fetched_at']
    assert '\u2014' not in json.dumps(e, ensure_ascii=False) + m.SPEC.description


def test_town_names_reads_the_place_in_brackets_and_drops_scheme_words():
    assert m.town_names('Bardoli(Madhi) APMC') == ['bardolimadhi', 'madhi']
    assert m.town_names('Balaramapuram VFPCK Market') == ['balaramapuram']
    assert m.town_names('Katpadi(Uzhavar Santhai)') == ['katpadi']
    assert m.town_names('Guntur APMC') == ['guntur']
    assert m.town_names('APMC') == []


def test_a_district_spelt_another_way_is_learnt_from_its_points():
    falls = {('punjab', 'bhatinda'): {'Bathinda': 32, 'Mansa': 1},
             ('tamil nadu', 'villupuram'): {'Viluppuram': 18, 'Kallakurichi': 17, 'Chennai': 1},
             ('tamil nadu', 'virudhunagar'): {'Virudhunagar': 9, 'Tenkasi': 4},
             ('bihar', 'xyz'): {'Patna': 1}}
    got = m.learn_districts(falls, real={('tamil nadu', 'virudhunagar')})
    assert got['punjab', 'bhatinda'] == {'Bathinda'}
    assert got['tamil nadu', 'villupuram'] == {'Viluppuram', 'Kallakurichi'}
    assert ('bihar', 'xyz') not in got
    assert ('tamil nadu', 'virudhunagar') not in got     # a district by its real name is only itself


def test_split_districts_come_from_the_2011_codes():
    # (state, district today, 2011 code, villages)
    got = m.split_families([('ap', 'Prakasam', '548', 500), ('ap', 'Markapuram', '548', 300),
                            ('ap', 'Bapatla', '548', 200), ('ap', 'Bapatla', '547', 250), ('ap', 'Guntur', '547', 400),
                            ('ap', 'Nellore', '550', 600), ('ap', 'Nellore', '548', 3)])
    assert got['ap', 'prakasam'] == {'Prakasam', 'Markapuram', 'Bapatla'}
    assert got['ap', 'guntur'] == {'Guntur', 'Bapatla'}
    assert got['ap', 'nellore'] == {'Nellore'}


def test_a_shared_point_stays_with_the_parent_market_only():
    users = {'rampura phul': 'Rampura Phul APMC', 'rampuraphul chowke': 'Rampuraphul(Chowke) APMC'}
    assert not m.is_shared('Rampura Phul APMC', users, None)
    assert m.is_shared('Rampuraphul(Chowke) APMC', users, None)
    assert m.is_shared('Mangalagiri', {'guntur': 'Guntur', 'mangalagiri': 'Mangalagiri'}, 18.0)
    assert not m.is_shared('Guntur', {'guntur': 'Guntur', 'mangalagiri': 'Mangalagiri'}, 0.0)
    assert not m.is_shared('Guntur', {'guntur': 'Guntur'}, None)
