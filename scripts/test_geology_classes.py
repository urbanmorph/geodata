"""Tests for scripts/geology_classes.py: GSI lithology wording -> plain rock classes."""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geology_classes as gc  # noqa: E402


@pytest.mark.parametrize('text, cls', [
    ('BASALT', 'basalt'),
    ('AMYGDULAR BASALT', 'basalt'),
    ('META-BASALT', 'metabasic'),
    ('AMPHIBOLITE', 'metabasic'),
    ('OXIDISED SILT-CLAY WITH KANKAR AND MICACEOUS SAND', 'sediment'),
    ('FINE AEOLIAN SAND AND SILT WITH OCCASSIONAL KANKAR', 'sediment'),
    ('BLACK SILTY CLAY (ACTIVE FLOOD PLAIN)', 'sediment'),
    ('ALLUVIUM, MORAINES, HILLWASH & SCREE', 'sediment'),
    ('GRANITE GNEISS', 'gneiss'),
    ('GRANITE GNEISS/MIGMATITE', 'gneiss'),
    ('MIGMATITE GNEISS', 'gneiss'),
    ('MICA(BIOTITE)GNEISS', 'gneiss'),
    ('GARNET-SILLIMANITE-GNEISS +GRAPHITE+CORDIERITE', 'gneiss'),
    ('GRANITE / GRANITE GNEISS', 'granite'),
    ('GREY HORNBLENDE BIOTITE GRANITE', 'granite'),
    ('HB-BIO GRNT, GRANDIORT,TONALITE,GABBRO,DIORT,LMPRO', 'granite'),
    ('ACID TO INTERMEDIATE CHARNOCKITE', 'charnockite'),
    ('SANDSTONE', 'clastic'),
    ('SHALE WITH LIMESTONE BANDS', 'clastic'),
    ('SST WITH SUBORDINATE SILTSTONE,MUDSTONE, SHALE', 'clastic'),
    ('ARGILLITE', 'clastic'),
    ('STROMATOLITIC DOLOMITIC LIMESTONE', 'carbonate'),
    ('CARBONACEOUS PHYLLITE WITH MARBLE AND QUARTZITE', 'schist'),
    ('QUARTZ-GARNET-SILLIMANITE-GRAPHITE SCHIST/GNEISS', 'schist'),
    ('GAR. MICA & CHLORITE SCHIST, QTZ WITH PHYLLITE', 'schist'),
    ('QUARTZITE WITH THIN PHYLLITE INTERBANDS', 'quartzite'),
    ('LATERITE', 'laterite'),
    ('LATERITIC SOIL', 'laterite'),
    ('RHYOLITE', 'volcanic'),
    ('DOLERITE', 'mafic_intrusive'),
    ('BANDED HAEMATITE QUARTZITE', 'bif'),
    ('WATER', 'water'),
    ('WATER BODY', 'water'),
    ('UNMAPPED', 'not_mapped'),
    ('UNMAPPED AREA/JARWA AREA', 'not_mapped'),
    ('BANGLADESH', 'outside_india'),
    ('Permafrost', 'ice'),
])
def test_classify(text, cls):
    assert gc.classify(text) == cls


def test_unknown_wording_falls_to_other():
    assert gc.classify('SOMETHING NEW') == 'other'


@pytest.mark.parametrize('age, era', [
    ('HOLOCENE', 'Quaternary'),
    ('MIDDLE - LATE PLEISTOCENE', 'Quaternary'),
    ('ARCHAEAN', 'Archaean'),
    ('ARCHAEAN- PALAEOPROTEROZOIC', 'Archaean to Palaeoproterozoic'),
    ('LATE CRETACEOUS - PALAEOCENE', 'Mesozoic to Tertiary'),
    ('MESOPROTEROZOIC - NEOPROTEOZOIC', 'Mesoproterozoic to Neoproterozoic'),
    ('PROTEROZOIC (UNDIFF)', 'Proterozoic'),
    ('LATE TRIASSIC- JURASSIC\r\n', 'Mesozoic'),
    ('CENOZOIC', 'Cenozoic'),
    (None, None),
])
def test_era(age, era):
    assert gc.era(age) == era


def test_every_class_has_a_label_and_cover_type():
    for slug, (label, cover) in gc.CLASSES.items():
        assert label and cover in {'bedrock', 'cover', 'cap', 'water', 'none'}, slug


def test_lookup_csv_covers_every_class_it_names(tmp_path):
    out = tmp_path / 'l.csv'
    gc.write_lookup(['BASALT', 'GRANITE GNEISS'], out)
    rows = list(csv.DictReader(out.open()))
    assert [r['rock_class'] for r in rows] == ['basalt', 'gneiss']
    assert gc.read_lookup(out) == {('', 'BASALT'): 'basalt', ('', 'GRANITE GNEISS'): 'gneiss'}


def test_lookup_keeps_the_source_and_the_basis(tmp_path):
    out = tmp_path / 'l.csv'
    gc.write_lookup([('1:2M', 'BHANDER Gp.', 'clastic', 'overlay: 81% of its 1:50k area')], out)
    assert list(csv.DictReader(out.open())) == [
        {'source': '1:2M', 'source_text': 'BHANDER Gp.', 'rock_class': 'clastic',
         'basis': 'overlay: 81% of its 1:50k area'}]
    assert gc.read_lookup(out) == {('1:2M', 'BHANDER Gp.'): 'clastic'}


def test_a_2m_unit_that_names_a_rock_keeps_its_wording():
    assert gc.class_2m('LATERITE / BAUXITE', {'basalt': 900.0}) == ('laterite', 'wording')


def test_a_2m_unit_may_name_its_rock_in_brackets():
    assert gc.class_2m('JALORE PLUTONICS Gp. (JALOR GRANITE)', {'gneiss': 9.0}) == ('granite', 'wording')


def test_a_2m_unit_named_only_by_group_takes_the_rock_the_50k_map_shows_most_in_it():
    assert gc.class_2m('BHANDER Gp. ( VINDHYAN SGp.)', {'clastic': 81.0, 'carbonate': 19.0}) == (
        'clastic', 'overlay: 81% of its area on the 1:50,000 map')


def test_a_2m_unit_the_50k_map_never_meets_says_its_rock_is_not_named():
    assert gc.class_2m('Undiff. Palaeozoic Fms', {}) == ('unnamed', 'no 1:50,000 overlap')


def test_lookup_keys_drop_trailing_line_breaks(tmp_path):
    out = tmp_path / 'l.csv'
    gc.write_lookup([('1:50k', 'SANDSTONE, CLAY, MUDSTONE\r\n')], out)
    assert gc.read_lookup(out) == {('1:50k', 'SANDSTONE, CLAY, MUDSTONE'): 'clastic'}


def test_lookup_rejects_unknown_class(tmp_path):
    out = tmp_path / 'l.csv'
    out.write_text('source_text,rock_class\nX,not_a_class\n')
    with pytest.raises(ValueError):
        gc.read_lookup(out)
