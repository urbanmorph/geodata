"""bake_designations: official lists that name places, drawn on LGD and ULB boundaries."""
import re

import pytest

import bake_designations as d

RAW = d.RAW


def test_names_compare_loosely():
    assert d.name_key('Bhadradri-Kothagudem') == d.name_key('Bhadradri Kothagudem')
    assert d.name_key('Gujarat (5)') == d.name_key('Gujarat')
    assert d.state_key('Andhra Pradesh (7)') == d.state_key('ANDHRA PRADESH')
    assert d.state_key('Delhi') == d.state_key('NCT of Delhi')


def test_datagov_rows_skip_totals_and_keep_the_list_columns():
    bbbp = [{'records': [{'sr__no_': 1, 'name_of_state_ut': 'Gujarat (5)', 'name_of_districts': 'Surat'}]},
            {'records': []}, {'records': [{'s_no_': 1, 'name_of_state_uts': 'Bihar (1)', 'name_of_districts': 'Patna'}]}]
    assert d.listed_rows('bbbp_districts', bbbp) == [
        {'state': 'Gujarat', 'district': 'Surat', 'phase': '1', 'year': '2015-16'},
        {'state': 'Bihar', 'district': 'Patna', 'phase': '3', 'year': '2018-19'}]
    hriday = [{'records': [{'sl__no_': '1', 'name_of_the_city__state_': 'Dwarka', 'state': 'Gujarat',
                            'funds_allocated__upto_31_03_2019_': 22.26}]}]
    assert d.listed_rows('hriday_cities', hriday) == [
        {'state': 'Gujarat', 'city': 'Dwarka', 'funds_allocated__upto_31_03_2019_': 22.26}]


def geo():
    return d.Geo(
        districts=[{'stname': 'Rajasthan', 'dtname': 'Alwar', 'dist_lgd': 87},
                   {'stname': 'Rajasthan', 'dtname': 'Kotputli-Behror', 'dist_lgd': 782},
                   {'stname': 'Telangana', 'dtname': 'Bhadradri Kothagudem', 'dist_lgd': 1},
                   {'stname': 'Bihar', 'dtname': 'Aurangabad', 'dist_lgd': 2},
                   {'stname': 'Maharashtra', 'dtname': 'Aurangabad', 'dist_lgd': 3}],
        blocks=[{'stname': 'Arunachal Pradesh', 'dtname': 'Anjaw', 'block_name': 'Chaglagam', 'block_lgd': 5}])


def test_a_district_is_drawn_by_its_name_in_its_state_only():
    g = geo()
    assert d.draw_place('lwe_districts', {'state': 'Telangana', 'district': 'Bhadradri-Kothagudem'}, g, {}) == \
        {'parts': [('lgd_districts', '1')], 'drawn_as': 'Bhadradri Kothagudem', 'note': ''}
    assert d.draw_place('x', {'state': 'Bihar', 'district': 'Aurangabad'}, g, {})['parts'] == [('lgd_districts', '2')]
    assert d.draw_place('x', {'state': 'Bihar', 'district': 'Nowhere'}, g, {}) == \
        {'why': 'name not matched to a district in its state'}


def test_a_split_district_is_drawn_as_it_stood_from_the_survey_of_india_districts():
    g = geo()
    g.soi = [{'stname': 'TELANGĀNA', 'dtname': 'JAYASHANKAR BHUPALAPALLY', 'code': 'T|J'},
             {'stname': 'TELANGĀNA', 'dtname': 'MULUGU', 'code': 'T|M'}]
    rules = {'*': {'Telangana|Bhoopalapally': {'soi': ['JAYASHANKAR BHUPALAPALLY', 'MULUGU'], 'note': 'split 2019'}}}
    out = d.draw_place('bbbp_districts', {'state': 'Telangana', 'district': 'Bhoopalapally'}, g, rules)
    assert out['parts'] == [('soi_districts', 'T|J'), ('soi_districts', 'T|M')] and out['note'] == 'split 2019'
    # an older list prefers the Survey of India district; a current one today's LGD district
    g.soi.append({'stname': 'TELANGĀNA', 'dtname': 'BHADRADRI KOTHAGUDEM', 'code': 'T|B'})
    row = {'state': 'Telangana', 'district': 'Bhadradri Kothagudem'}
    assert d.draw_place('bbbp_districts', row, g, {})['parts'] == [('soi_districts', 'T|B')]
    assert d.draw_place('lwe_districts', row, g, {})['parts'] == [('lgd_districts', '1')]


def test_a_rule_that_names_a_missing_place_stops_the_bake():
    with pytest.raises(ValueError):
        d.resolve_rule({'districts': ['Atlantis']}, 'Rajasthan', geo())


def test_a_name_is_tried_in_each_form_the_cell_gives():
    assert d.name_forms('Ananthpuram (Anantapur)') == ['Ananthpuram (Anantapur)', 'Ananthpuram', 'Anantapur']
    assert d.name_forms('Kalaburagi/Gulbarga') == ['Kalaburagi/Gulbarga', 'Kalaburagi', 'Gulbarga']
    g = geo()
    out = d.draw_place('x', {'state': 'Rajasthan', 'district': 'Behror (Kotputli-Behror)'}, g, {})
    assert out['parts'] == [('lgd_districts', '782')]


def test_a_place_left_unmapped_keeps_its_row_and_says_why():
    rows, parts = d.place_rows('aspirational_districts', [{'state': 'Bihar', 'district': 'Nowhere'}], geo(), {})
    assert rows[0]['mapped'] is False and rows[0]['why_unmapped'] and parts[0] == []
    villages = [{'State': 'Arunachal Pradesh', 'District': 'Anjaw', 'Block': 'Chaglagam', 'Village': v,
                 'LGD_village_code': c, 'Households': '10', 'Houseconnection': '9'} for v, c in (('A', '1'), ('B', '2'))]
    villages[1]['Block'] = 'CHAGLAGAM'   # the report spells a block two ways
    blocks = d.vvp_blocks(villages)
    assert blocks == [{'state': 'Arunachal Pradesh', 'district': 'Anjaw', 'block': 'Chaglagam', 'villages': 2,
                       'village_names': 'A; B', 'lgd_village_codes': '1; 2', 'households': 20, 'house_connections': 18}]
    rows, parts = d.place_rows('vibrant_village_blocks', blocks, geo(), {})
    assert rows[0]['mapped'] is True and parts[0] == [('lgd_blocks', '5')]


def test_a_name_spelled_differently_matches_only_when_clearly_closest():
    g = geo()
    out = d.draw_place('x', {'state': 'Telangana', 'district': 'Bhadradri Kothagudam'}, g, {})
    assert out['parts'] == [('lgd_districts', '1')] and 'matched by spelling' in out['note']
    assert 'why' in d.draw_place('x', {'state': 'Rajasthan', 'district': 'Kotputli'}, g, {})
    assert 'why' in d.draw_place('x', {'state': 'Telangana', 'district': 'Amangal'}, g, {})   # Warangal is not Amangal


@pytest.mark.parametrize('layer_id', ['lwe_districts', 'ncr_districts'])
def test_the_transcribed_lists_match_their_source(layer_id):
    rows = d.read_csv(d.LISTS / f'{layer_id}.csv')
    assert len(rows) == {'lwe_districts': 18, 'ncr_districts': 25}[layer_id]
    src = {'lwe_districts': RAW / 'lwe_pib_2025.txt', 'ncr_districts': RAW / 'ncr_constituent.html'}[layer_id]
    if not src.exists():
        pytest.skip('source not fetched')
    text = re.sub(r'\s+', ' ', src.read_text(errors='replace'))
    for r in rows:
        if r['district'] != 'Whole of NCT Delhi':
            assert r['district'] in text, r['district']


def test_every_layer_has_a_source_label_and_no_requested_layer_is_non_commercial():
    for layer_id in d.LAYERS:
        assert layer_id in d.SOURCES and layer_id in d.LABEL and layer_id in d.TAGS and layer_id in d.TILE_FIELDS
        assert 'NC' not in d.SOURCES[layer_id][2]
    for layer_id in d.LAYERS:
        assert '—' not in d.notes(layer_id, {'rows': 2, 'mapped': 1})


def test_a_block_is_found_when_its_district_is_spelled_differently():
    g = geo()
    g.blocks.append({'stname': 'Himachal Pradesh', 'dtname': 'Lahul And Spiti', 'block_name': 'SPITI', 'block_lgd': 8})
    out = d.draw_block({'state': 'Himachal Pradesh', 'district': 'Lahaul And Spiti', 'block': 'Spiti'}, g)
    assert out['parts'] == [('lgd_blocks', '8')]


def test_the_summary_ends_at_a_sentence():
    text = 'One sentence here. ' * 30
    assert d.short(text).endswith('here.') and len(d.short(text)) <= 300
    assert d.short('Short.') == 'Short.'


# Cities: points from Wikidata (CC0), found by name within their state; a city with several matching items
# takes the most populous and says so; rules can search another name or pin an item.

def test_the_smart_cities_table_drops_its_summary_rows():
    raw = [{'records': [
        {'sl__no_': '1', 'city_name': 'Port Blair', 'state_ut': 'Andaman and Nicobar Islands'},
        {'sl__no_': '13', 'city_name': 'Chandigarh', 'state_ut': 'Chandigarh'},
        {'sl__no_': 'Total', 'city_name': 'Total', 'state_ut': 'Total'},
        {'sl__no_': 'Non-Selected Smart Cities', 'city_name': 'Non-Selected Smart Cities',
         'state_ut': 'Non-Selected Smart Cities'},
        {'sl__no_': 'Sultanpur Lodhi', 'city_name': 'Sultanpur Lodhi', 'state_ut': 'Sultanpur Lodhi'}]}]
    rows = d.listed_rows('smart_cities', raw)
    assert [(r['state'], r['city']) for r in rows] == [
        ('Andaman and Nicobar Islands', 'Port Blair'), ('Chandigarh', 'Chandigarh'), ('Punjab', 'Sultanpur Lodhi')]
    assert rows[2]['listed_as'] == 'Sultanpur Lodhi (funded outside the 100 cities)'


def test_a_city_point_is_the_one_wikidata_item_or_the_most_populous():
    one = [{'qid': 'Q1', 'label': 'Pune', 'lon': 73.8, 'lat': 18.5, 'pop': 6200000}]
    assert d.choose_point(one) == {**one[0], 'of': 1}
    two = one + [{'qid': 'Q2', 'label': 'Pune', 'lon': 74.0, 'lat': 18.0, 'pop': 900},
                 {'qid': 'Q1', 'label': 'Pune', 'lon': 73.9, 'lat': 18.6, 'pop': 6200000}]
    assert d.choose_point(two)['qid'] == 'Q1' and d.choose_point(two)['of'] == 2
    assert d.choose_point([]) is None


def test_a_city_is_drawn_from_its_cached_point_or_left_unmapped():
    cache = {'Maharashtra|Pune': [{'qid': 'Q1', 'label': 'Pune', 'lon': 73.8, 'lat': 18.5, 'pop': 1}],
             'Gujarat|Nowhere': [],
             'qid|Q9': [{'qid': 'Q9', 'label': 'New Town', 'lon': 88.4, 'lat': 22.6, 'pop': None}]}
    assert d.draw_city({'state': 'Maharashtra', 'city': 'Pune'}, cache, {}, 'smart_cities') == \
        {'parts': [('wikidata_points', 'Q1')], 'drawn_as': 'Pune (Wikidata Q1)', 'note': ''}
    assert 'why' in d.draw_city({'state': 'Gujarat', 'city': 'Nowhere'}, cache, {}, 'smart_cities')
    rules = {'cities': {'West Bengal|New Town Kolkata': {'qid': 'Q9', 'note': 'New Town, Kolkata'}}}
    out = d.draw_city({'state': 'West Bengal', 'city': 'New Town Kolkata'}, cache, rules, 'smart_cities')
    assert out['parts'] == [('wikidata_points', 'Q9')] and out['note'] == 'New Town, Kolkata'


def test_city_lookups_name_the_state_as_wikidata_does():
    assert d.wikidata_state('Daman and Diu') == 'Dadra and Nagar Haveli and Daman and Diu'
    assert d.wikidata_state('Odisha') == 'Odisha'


def test_a_city_with_a_wrong_wikidata_point_is_placed_inside_its_ulb():
    cache = {'ulb|DAHOD': [{'qid': 'ulb33', 'label': 'Dahod', 'lon': 74.26, 'lat': 22.84, 'pop': None}]}
    rules = {'cities': {'Gujarat|Dahod': {'ulb_point': 'DAHOD', 'note': 'moved'}}}
    assert d.rule_for(rules, 'odop_districts', 'Gujarat', 'Dahod') is None   # a city pin is not a district rule
    out = d.draw_city({'state': 'Gujarat', 'city': 'Dahod'}, cache, rules, 'smart_cities')
    assert out == {'parts': [('wikidata_points', 'ulb33')],
                   'drawn_as': 'Dahod (inside its Swachh Bharat Mission boundary)', 'note': 'moved'}
    assert d.city_lookups([{'state': 'Gujarat', 'city': 'Dahod'}], rules, 'smart_cities') == [('ulb|DAHOD', None)]


# One District One Product (DPIIT, V32 Aug 2025), lymphatic filariasis (NCVBDC, July 2024) and Japanese
# Encephalitis (NCVBDC NPPCJA guidelines, 2014) district lists.

ODOP_TEXT = '\n'.join([
    'S. No.            State/ UT                       District                                '
    '   Product                    Category                  Sector',
    '  1      Andaman & Nicobar Islands   Nicobars                         Coconut & Coconut ba'
    'sed products      Primary                     Agriculture',
    ' 14      Andhra Pradesh              Annamayya (Rayachoty)            Raja Rani Dolls     '
    '                  Tertiary                    Handicraft',
    '15   Andhra Pradesh   Annamayya (Rayachoty)      Applique Work                            '
    '             Others      Handloom',
    '16   Andhra Pradesh   Annamayya (Rayachoty)      Mandanapalle Silk Sarees                 '
    '             Others      Handloom',
    '                                                 Fruit Based Food Products (Pickles, Mango'
    ' Jelly, Fruit',
    '32   Andhra Pradesh   East Godavari                                                       '
    '              Primary    Food Processing',
    '                                                 Pulp, Cashew nuts, Lemon extracts)',
    '33   Andhra Pradesh   East Godavari              Ratnam pens                              '
    '             Secondary   Manufacturing',
    '150  Assam            Kamrup (M)                 Home Furnishing made of Eri , Muga & Assa'
    'm Silk,etc. Primary   Handicraft',
    '1232   West Bengal       Purba Bardhaman                   Sitabhog- Mihidana             '
    '                   Others      Food Processing',
    '1234   West Bengal       Purba Medinipur (East Medinipur) Patachitra                      '
    '                   Secondary   Handicraft',
    '294   Chhattisgarh               Surajpur               Potato                            '
    '       Secondary   Agriculture',
    '      Dadra & Nagar Haveli and',
    '297                              Dadra & Nagar Haveli   Textile (Yarn)                    '
    '       Primary     Textile',
    '      Daman & Diu',
    '      Dadra & Nagar Haveli and',
    '298                              Daman                  Plastic Products                  '
    '       Primary     Manufacturing',
    '      Daman & Diu',
    '889   Punjab      Rupnagar                          Agriculture Implements               S'
    'econdary   Manufacturing',
    '                  Sahibzada Ajit Singh Nagar (SAS',
    '890   Punjab                                        Engineering Goods                    P'
    'rimary     Manufacturing',
    '                  Nagar)/ Mohali',
    '                                          Product Awaited For       State',
    '1    Mauganj          Madhya Pradesh',
]) + '\n'


def test_odop_products_parse_including_wrapped_names_and_skip_the_awaited_table():
    rows = d.parse_odop(ODOP_TEXT)
    assert [r['sno'] for r in rows] == ['1', '14', '15', '16', '32', '33', '150', '1232', '1234', '294', '297', '298',
                                        '889', '890']
    dnh = 'Dadra & Nagar Haveli and Daman & Diu'
    assert [(r['state'], r['district'], r['product']) for r in rows[10:12]] == [
        (dnh, 'Dadra & Nagar Haveli', 'Textile (Yarn)'), (dnh, 'Daman', 'Plastic Products')]
    sas = ('Sahibzada Ajit Singh Nagar (SAS Nagar)/ Mohali', 'Engineering Goods')
    assert (rows[13]['district'], rows[13]['product']) == sas
    assert (rows[8]['district'], rows[8]['product']) == ('Purba Medinipur (East Medinipur)', 'Patachitra')
    assert rows[4]['product'] == 'Fruit Based Food Products (Pickles, Mango Jelly, Fruit Pulp, Cashew nuts, Lemon extracts)'
    assert (rows[6]['product'], rows[6]['category']) == ('Home Furnishing made of Eri , Muga & Assam Silk,etc.', 'Primary')


def test_odop_is_one_row_per_district_with_a_column_per_category():
    out = d.odop_districts(d.parse_odop(ODOP_TEXT))
    ann = next(r for r in out if r['district'] == 'Annamayya (Rayachoty)')
    assert ann == {'state': 'Andhra Pradesh', 'district': 'Annamayya (Rayachoty)', 'products': 3, 'primary': '',
                   'secondary': '', 'tertiary': 'Raja Rani Dolls', 'others': 'Applique Work; Mandanapalle Silk Sarees',
                   'sectors': 'Handicraft; Handloom'}


def test_the_filariasis_table_parses_every_row():
    text = (' 88              Chhattisgarh                             Surguja\n'
            ' 89 Dadra and Nagar Haveli and Daman and Diu     Dadra and Nagar Haveli\n'
            'S.No                  State                               District\n'
            '343     West Bengal       Diamond Harbour HD\n')
    assert d.parse_lf(text) == [{'state': 'Chhattisgarh', 'district': 'Surguja'},
                                {'state': 'Dadra and Nagar Haveli and Daman and Diu', 'district': 'Dadra and Nagar Haveli'},
                                {'state': 'West Bengal', 'district': 'Diamond Harbour HD'}]


def test_the_je_list_matches_its_annexure_counts():
    rows = d.read_csv(d.LISTS / 'je_districts.csv')
    assert sum('60 priority' in r['list'] for r in rows) == 60
    assert sum('171 reporting' in r['list'] for r in rows) == 171
    src = RAW / 'je_nppcja.txt'
    if src.exists():
        text = re.sub(r'\s+', ' ', src.read_text(errors='replace'))
        for r in rows:
            assert r['district'] in text, r['district']


def test_every_summary_ends_at_a_sentence():
    for layer_id in d.LAYERS:
        assert d.short(d.notes(layer_id, {'rows': 2, 'mapped': 2})).endswith('.'), layer_id


# Lists that name panchayats or villages under their district and block (or taluk): matched down the chain
# with the Scheduled Areas name matcher; a unit whose block is not found is looked for in its district.

def chain():
    return d.Chain([
        {'state': 'ODISHA', 'district': 'Koraput', 'mid': 'Boipariguda', 'unit': 'Kenduguda', 'code': '11'},
        {'state': 'ODISHA', 'district': 'Koraput', 'mid': 'Boipariguda', 'unit': 'Ramagiri', 'code': '12'},
        {'state': 'ODISHA', 'district': 'Koraput', 'mid': 'Jeypore', 'unit': 'Ramagiri', 'code': '13'},
        {'state': 'ODISHA', 'district': 'Malkangiri', 'mid': 'Kalimela', 'unit': 'Kenduguda', 'code': '14'}])


def test_a_unit_is_found_inside_its_block():
    c = chain()
    assert c.resolve('Odisha', 'Koraput', 'Boipariguda', 'Kenduguda') == ('11', '', '')
    assert c.resolve('Odisha', 'Koraput', 'Jeypore', 'Ramagiri')[0] == '13'
    assert c.resolve('Odisha', 'Koraput', 'Boipariguda', 'Kendugudaa')[0] == '11'      # spelled a little differently


def test_a_unit_whose_block_is_unknown_is_looked_for_in_its_district_only_if_unique():
    c = chain()
    code, note, why = c.resolve('Odisha', 'Koraput', 'Nowhere', 'Kenduguda')
    assert code == '11' and 'block' in note
    code, note, why = c.resolve('Odisha', 'Koraput', 'Nowhere', 'Ramagiri')
    assert code == '' and 'two or more' in why


def test_an_unknown_district_or_unit_says_why():
    c = chain()
    assert c.resolve('Odisha', 'Atlantis', 'X', 'Y')[2].startswith('district')
    assert 'not matched' in c.resolve('Odisha', 'Koraput', 'Boipariguda', 'Zzzzz')[2]


def test_a_numbered_block_matches_only_its_own_number_and_a_moved_one_is_found_in_its_state():
    c = d.Chain([
        {'state': 'WEST BENGAL', 'district': 'Coochbehar', 'mid': '', 'unit': 'TUFANGANJ-I', 'code': '1'},
        {'state': 'WEST BENGAL', 'district': 'Coochbehar', 'mid': '', 'unit': 'TUFANGANJ-II', 'code': '2'},
        {'state': 'WEST BENGAL', 'district': 'Shamli', 'mid': '', 'unit': 'KAIRANA', 'code': '3'}])
    assert c.resolve('West Bengal', 'Coochbehar', '', 'Tufanganj - II')[0] == '2'
    assert c.resolve('West Bengal', 'Coochbehar', '', 'Tufanganj-I')[0] == '1'
    assert c.resolve('West Bengal', 'Coochbehar', '', 'Kairana')[0] == ''          # not a successor: not taken
    d.SUCCESSORS['West Bengal|Coochbehar'] = ['Shamli']
    try:
        code, note, _ = c.resolve('West Bengal', 'Coochbehar', '', 'Kairana')
        assert code == '3' and 'formed from Coochbehar' in note
    finally:
        del d.SUCCESSORS['West Bengal|Coochbehar']


def test_a_listed_number_or_initial_must_agree():
    c = d.Chain([
        {'state': 'UP', 'district': 'Kheri', 'mid': 'B', 'unit': 'GRANT NO 11', 'code': '1'},
        {'state': 'UP', 'district': 'Kheri', 'mid': 'B', 'unit': 'B.THANDRAPADU', 'code': '2'},
        {'state': 'UP', 'district': 'Kheri', 'mid': 'B', 'unit': 'MADUGULA', 'code': '3'}])
    assert c.resolve('UP', 'Kheri', 'B', 'Grant No 14')[0] == ''
    assert c.resolve('UP', 'Kheri', 'B', 'E.thandrapadu')[0] == ''
    assert c.resolve('UP', 'Kheri', 'B', 'V.MADUGULA')[0] == ''
    assert c.resolve('UP', 'Kheri', 'B', 'Madugula')[0] == '3'
    c2 = d.Chain([{'state': 'AS', 'district': 'D', 'mid': 'B', 'unit': 'TEKELIPHUTA NO.2', 'code': '9'}])
    assert c2.resolve('AS', 'D', 'B', 'No.1 Tekeliphota Bagari')[0] == ''


def test_dajgua_rows_parse_with_wrapped_blocks_and_joined_cells():
    text = '\n'.join([
        '     S.No.          STATE_NAME             DISTRICT_NAME        BLOCK_NAME             GP_NAME             VILLAGE_NAME',
        '1            ANDHRA PRADESH      ALLURI SITHARAMA RAJU     NELLIPAKA         LAXMIPURAM          Lingalapalle',
        '                                                                VARARAMACHANDRAPU',
        '51           ANDHRA PRADESH      ALLURI SITHARAMA RAJU                       RAMAVARAM            Somulagudem',
        '                                                                RAM',
        '16388     HIMACHAL PRADESH    KINNAUR                 KALPA             THEMGARANG(BONING SARING) Boning Saring (34/4)'])
    rows = d.parse_dajgua(text)
    assert [r['sno'] for r in rows] == ['1', '51', '16388']
    assert (rows[1]['block'], rows[1]['village']) == ('VARARAMACHANDRAPU RAM', 'Somulagudem')
    assert (rows[2]['gp'], rows[2]['village']) == ('THEMGARANG(BONING SARING)', 'Boning Saring (34/4)')


def test_a_village_known_by_two_names_is_one_match():
    c = d.Chain([{'state': 'MP', 'district': 'Guna', 'mid': 'Bamori', 'unit': 'Rampur', 'code': '7'},
                 {'state': 'MP', 'district': 'Guna', 'mid': 'Bamori', 'unit': 'Rampura', 'code': '7'}])
    assert c.resolve('MP', 'Guna', 'Bamori', 'Rampur')[0] == '7'


def test_same_named_villages_are_told_apart_by_their_gram_panchayat():
    c = d.Chain([{'state': 'MP', 'district': 'Guna', 'mid': 'Bamori', 'unit': 'Rampur', 'code': '7', 'sub': 'Kharkha'},
                 {'state': 'MP', 'district': 'Guna', 'mid': 'Bamori', 'unit': 'Rampur', 'code': '8', 'sub': 'Bhonra'}])
    assert c.resolve('MP', 'Guna', 'Bamori', 'Rampur')[0] == ''
    code, note, _ = c.resolve('MP', 'Guna', 'Bamori', 'Rampur', sub='BHONRA')
    assert code == '8' and 'gram panchayat' in note


def test_a_match_through_brackets_alone_is_not_taken():
    assert not d.Chain.same_place('Sarangpur (Ditto)', ['Parsotimpur         (Ditto)'])
    assert not d.Chain.same_place('Pipariya Mal.(Bijaypur)', ['BIJAYPUR'])
    assert d.Chain.same_place('Shahpura(Kakarda)', ['KAKARDA (SHAHPURA)'])
    assert d.Chain.same_place('Ujawani', ['CHIBANI(UJVANI)'])
    assert d.Chain.same_place('Kupgal', ['KUPAGAL'])


def test_the_landslide_ranking_reads_both_columns_and_skips_page_furniture():
    text = '\n'.join([
        '     1     Rudraprayag                Uttaranchal                   36       Coimbatore               Tamil Nadu',
        '                                                                    49       Goalpara                  Assam',
        '    14     Jammu                      J&K',
        'National Remote Sensing Centre, ISRO, Hyderabad' + ' ' * 80 + '60'])
    rows = d.parse_landslide(text)
    assert sorted((r['rank'], r['district'], r['state']) for r in rows) == [
        (1, 'Rudraprayag', 'Uttaranchal'), (14, 'Jammu', 'J&K'), (36, 'Coimbatore', 'Tamil Nadu'), (49, 'Goalpara', 'Assam')]


MH_TEXT = '\n'.join([
    '                                             Annexure - I',
    '     1. KONKAN DIVISION',
    '     District       Group A          Group B             Group C      Group D       Group D+',
    'Thane            Thane             Murbad              Bhivandi $',
    '                 Bhivandi @',
    'Palghar          Vasai             Dahanu                                         Jawhar',
    '@:       Within Mumbai Metropolitan Region (MMR),',
    '$:       Outside MMR',
    '     6. NAGPUR DIVISION',
    '        District           Group A         Group B     Group C     Group D        Group D+',
    '     Gadchiroli                                        NO INDUSTRY DISTRICT',
    '                                             Annexure-II'])


def test_maharashtra_zones_read_each_taluka_under_its_group_with_its_area_mark():
    rows = d.parse_mh_zones(MH_TEXT)
    got = {(r['district'], r['taluka'], r['group'], r['area']) for r in rows}
    assert got == {('Thane', 'Thane', 'A', ''), ('Thane', 'Murbad', 'B', ''),
                   ('Thane', 'Bhivandi', 'C', 'Outside MMR'),
                   ('Thane', 'Bhivandi', 'A', 'Within Mumbai Metropolitan Region (MMR)'),
                   ('Palghar', 'Vasai', 'A', ''), ('Palghar', 'Dahanu', 'B', ''), ('Palghar', 'Jawhar', 'D+', ''),
                   ('Gadchiroli', '', 'No Industry District', '')}
    assert {r['division'] for r in rows} == {'Konkan', 'Nagpur'}


def test_a_name_wrapped_onto_two_lines_is_joined_only_when_together_it_is_a_unit():
    chain = d.Chain([{'state': 'MH', 'district': 'Amravati', 'mid': '', 'unit': 'Nandgaon-Khandeshwar', 'code': '1'},
                     {'state': 'MH', 'district': 'Amravati', 'mid': '', 'unit': 'Morshi', 'code': '2'},
                     {'state': 'MH', 'district': 'Amravati', 'mid': '', 'unit': 'Warud', 'code': '3'}])
    rows = [{'state': 'MH', 'district': 'Amravati', 'group': 'D+', 'taluka': t}
            for t in ('Nandgaon', 'Khandeshwar', 'Morshi', 'Warud')]
    assert [r['taluka'] for r in d.join_wrapped_names(rows, 'taluka', chain)] == ['Nandgaon Khandeshwar', 'Morshi', 'Warud']
