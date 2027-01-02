"""industrial_areas: which boundary a park gets, and what the SEZ lists say about a zone.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_bake_industrial_areas.py -q"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bake_industrial_areas as b  # noqa: E402
import pipeline  # noqa: E402
import survey_layers as sl  # noqa: E402


def zone(name, place, date='6.4.2006', state='GJ', lst='notified'):
    return dict(list=lst, state=state, name=name, location=place, date=date)


def one(look, *z):
    return look.statuses({'1': z})['1']


def test_a_zone_is_found_by_name_and_place():
    look = b.ZoneLists([zone('Infosys Limited', 'Hebbal Industrial Area, Mysore', '22.6.2007', 'KN'),
                        zone('Infosys Limited', 'Hebbal Industrial Area, Mysore', '', '', 'operational')])
    assert one(look, 'Infosys Ltd.', 'Hebbal Industrial area, Mysore', '22nd June 2007', 'KN') == b.RUNNING


def test_another_zone_of_the_same_company_is_not_it():
    look = b.ZoneLists([zone('State Development Corporation', 'Village Krushnoor, Taluka Naigaon', '1.2.2007', 'MH')])
    assert one(look, 'State Development Corporation', 'Village Suradi, Taluka Phaltan', '3rd March 2009', 'MH') == b.NOT_FOUND
    assert one(look, 'State Development Corporation', 'Krushnoor, Naigaon, Nanded', '1st February 2007', 'MH') == b.NOTIFIED


def test_dates_meet():
    assert b.first_date('11th Sep 2007/17th May, 2016') == b.first_date('11.9.2007') == (2007, 9, 11)
    assert b.first_date('') is None and b.first_date(None) is None


def test_the_committed_lists_are_whole():
    rows = sl.read_csv(b.ZONES)
    assert sum(r['list'] == 'operational' for r in rows) == 277
    assert sum(r['list'] == 'notified' for r in rows) == 370
    parks = sl.read_csv(b.PIB)
    assert sum(int(r['parks']) for r in parks) == 4523


def test_plots_join_into_one_outline_without_the_road_between_them():
    con = pipeline.make_con()
    con.execute("""CREATE TABLE plots AS SELECT '7' AS pid, 'GOA' AS st, 'P' AS nm, geometry FROM (VALUES
        (ST_GeomFromText('POLYGON((74 15, 74.001 15, 74.001 15.001, 74 15.001, 74 15))')),
        (ST_GeomFromText('POLYGON((74.0011 15, 74.002 15, 74.002 15.001, 74.0011 15.001, 74.0011 15))'))) t(geometry)""")
    parts, ha = con.execute(f"""SELECT ST_NumGeometries(ST_Multi(g)), ST_Area_Spheroid(g) / 1e4
        FROM ({b.outlines('plots')})""").fetchone()
    assert parts == 1 and 2.2 < ha < 2.6


def test_kinds():
    assert b.kind('Special Economic Zones') == 'Special economic zone'
    assert b.kind('Industrial Estate') == 'Industrial estate' and b.kind('SIR') == b.kind('Other') == b.OTHER


def test_a_park_far_from_its_state_is_marked():
    con = pipeline.make_con()
    con.execute("""CREATE TABLE states AS SELECT 'DADRA,NAGAR HAVELI,DAMAN & DIU' AS state_name,
        ST_GeomFromText('POLYGON((72 20, 73 20, 73 21, 72 21, 72 20))') AS state_shape
        UNION ALL SELECT 'GOA', ST_GeomFromText('POLYGON((73.7 14.9, 74.3 14.9, 74.3 15.8, 73.7 15.8, 73.7 14.9))')""")

    def far(state, lon, lat):
        return con.execute(f"SELECT {b.far_from_state('s', 'g')} FROM (SELECT ? AS s, ST_Point(?, ?) AS g)",
                           [state, lon, lat]).fetchone()[0]
    assert far('GOA', 74, 15) is False and far('GOA', 74.35, 15) is False      # inside, and just over the line
    assert far('GOA', 78, 12) is True
    assert far('DAMAN & DIU', 72.5, 20.5) is False and far('DAMAN & DIU', 80, 20) is True
    assert far('NOWHERE', 80, 20) is None


def test_a_renamed_company_is_found_by_its_date_and_place():
    NOW = 'Capgemini Limited (formerly iGate Limited)'
    look = b.ZoneLists([zone(NOW, 'Plot IT-3, Airoli Knowledge Park, Thane', '1.4.2008', 'MH'),
                        zone(NOW, 'Airoli Knowledge Park, Thane', '', '', 'operational')])
    assert one(look, 'iGate Global Limited', 'Airoli Knowledge Park, Thane', '1st April 2008', 'MH') == b.RUNNING


def test_one_listed_zone_is_one_zone_on_the_map():
    look = b.ZoneLists([zone('DLF Limited', 'Silokhera, Gurgaon', '', '', 'operational')])
    near, far = ('DLF Limited', 'Village Silokhera, Gurgaon', '', 'HR'), ('DLF Limited', 'Kherki Daula, Gurgaon', '', 'HR')
    assert look.statuses({'far': far, 'near': near}) == {'near': b.RUNNING, 'far': b.NOT_FOUND}
    assert look.statuses({'far': far}, {'far': b.NOTIFIED}) == {'far': b.NOTIFIED}


def test_the_same_estate_is_known_under_its_two_spellings():
    assert b.same_site('SIDCO INDUSTRIAL ESTATE, VETTAMPADI', 'Vettambadi', inside=False)
    assert b.same_site('Jigani 2nd phase IA', 'Jigani 2nd Stage Industrial Estate', inside=False)
    assert b.same_site('Cochin Special Economic Zone', 'COCHIN SEZ', inside=True)


def test_a_neighbour_is_not_the_same_estate():
    assert not b.same_site('Kishangarh III', 'Kishangarh I&II', inside=False)
    assert not b.same_site('YSR EMC - KOPPARTHY (EXPN)', 'YSR EMC - KOPPARTHY', inside=False)
    assert not b.same_site('IP_MANGALAGIRI', 'IT_PARK_MANGALAGIRI', inside=False)
    assert not b.same_site('MSME-PEDDAPURAM', 'IP-PEDDAPURAM', inside=True)
    assert b.same_site('AN_MACHERLA', 'Macherla', inside=True)
    assert not b.same_site('SIDCO Industrial Estate', 'Industrial Estate', inside=True)      # no name of its own


def test_a_known_area_is_read_and_must_fit():
    assert b.hectares('404.70 (De-notified17.894) = 386.806', None) == 386.806
    assert b.hectares(None, '176.12') == 176.12 and b.hectares(None, '0.0021') is None and b.hectares(None, None) is None
    assert b.area_fits(40.2, 41.69) and b.area_fits(10, None) and not b.area_fits(0.1, 570.7)


def test_each_point_takes_its_best_outline_and_a_sized_zone_does_not_share():
    def near(point, outline, ha, km=0.0, sized=None):
        return dict(point=point, name='Mahindra World City', outline=outline, other='MAHINDRA WORLD CITY', m=km * 1000,
                    ha=ha, known=sized)
    got = b.choose([near('a', 'x', 51.4, 0.4, 45.9), near('b', 'x', 51.4, 0.4, 32.5), near('c', 'x', 0.3, 0.1)])
    assert got == {'a': 'x'}                       # b is further from the area; a far scrap of 0.3 ha is no estate


def test_a_scrap_of_an_estate_is_not_its_outline():
    assert b.is_scrap(1.0, 847.98, 2, '954')            # two plots of a large estate
    assert b.is_scrap(2.8, None, 2, '671') and b.is_scrap(1.9, 218.5, 1, '0')
    assert not b.is_scrap(21.9, 20.2, 1, '6')           # few plots, but they cover the listed area
    assert not b.is_scrap(7.5, 106.9, 62, '65') and b.is_scrap(22.8, 203.2, 99, '1')
    assert not b.is_scrap(5, None, 7, '12') and not b.is_scrap(0.5, None, 1, None)


def test_andhra_pradesh_gives_small_areas_in_another_unit():
    assert round(b.hectares(None, '0.0714', 'ANDHRA PRADESH')) == 289
    assert b.hectares(None, '218.53', 'ANDHRA PRADESH') == 218.53
    assert b.hectares(None, '0.0714', 'KERALA') is None and b.hectares(None, '0', 'ANDHRA PRADESH') is None


def test_a_place_of_no_kind_is_known_by_its_name():
    assert b.kind('Other', 'SIDCO INDUSTRIAL ESTATE, VETTAMPADI') == 'Industrial estate'
    assert b.kind(None, 'Ambernath Industrial Area') == 'Industrial area'
    assert b.kind('Industrial Region', 'Unnao Industrial Area Site-III') == 'Industrial area'
    assert b.kind('Industrial Park', 'X Industrial Estate') == 'Industrial park' and b.kind('Other', 'Food park') == b.OTHER
