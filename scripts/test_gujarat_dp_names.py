"""Gujarati names from the SEC delimitation orders: transliteration, numbers as OCR reads them, ward splits.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_names.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import names  # noqa: E402
from gujarat_dp.translit import translit  # noqa: E402


@pytest.mark.parametrize('gu, latin', [('દેગામ', 'degam'), ('ભેટકડી', 'bhetakadi'), ('પાંડાવદર', 'pandavadar'),
                                       ('શ્રીનગર', 'shrinagar'), ('મીત્રાળા', 'mitrala'), ('ગામ ૧૨', 'gam 12')])
def test_translit_writes_plain_latin_with_schwa_deletion(gu, latin):
    assert translit(gu) == latin


def test_keys_fold_spelling_variants_lgd_uses():
    assert names.key('Kuchhdi') == names.key('kuchdi')
    assert names.key('Wadala') == names.key('vadala')
    assert names.key('Advana') != names.key('adavana')
    assert names.skel('Advana') == names.skel('adavana')
    assert names.similarity('adavana', 'Advana') > 0.85
    assert names.similarity('bakharala', 'Bakharla') > 0.85
    assert names.similarity('degam', 'Mocha') < 0.5


@pytest.mark.parametrize('gu, latin', [('ખાંભોદર', 'khambhodar'), ('જાંબુ', 'jambu'), ('આંબારામા', 'ambarama'),
                                       ('પાંડાવદર', 'pandavadar')])
def test_anusvara_before_a_lip_consonant_is_m(gu, latin):
    assert translit(gu) == latin


@pytest.mark.parametrize('gu, latin', [('ઓડદર', 'oddar'), ('ભોડદર', 'bhoddar'), ('અડવાણા', 'advana'),
                                       ('બખરલા', 'bakharla'), ('દેગામ', 'degam'), ('ખાંભોદર', 'khambhodar')])
def test_schwa_deletion_variant_drops_the_medial_inherent_a_as_spoken(gu, latin):
    # LGD writes names as spoken: the inherent a between VC_CV is silent (ઓડદર = Oddar, બખરલા = Bakharla)
    assert translit(gu, drop_schwa=True) == latin


@pytest.mark.parametrize('text, value', [('૧૨', 12), ('12', 12), ('ર૫', 25), ('૧ર', 12), (' ૭ ', 7), ('', None),
                                         ('કુલ', None), ('૩(૧)', 3), ('દુ', 6), ('હ', 9), ('વ', 1),
                                         ('મોકર', None)])
def test_to_int_reads_gujarati_digits_and_their_lookalikes(text, value):
    assert names.to_int(text) == value


def test_a_plain_village_is_whole():
    v = names.parse_village('અડવાણા')
    assert (v.base, v.part, v.wards) == ('અડવાણા', False, '')


@pytest.mark.parametrize('text, base, wards', [
    ('મેથાણ વોર્ડ નં ૧ થી ૪, ૭ થી ૧૨', 'મેથાણ', '1-4,7-12'),
    ('મેથાણ વોર્ડ નં. ૫,૬', 'મેથાણ', '5,6'),
    ('માધવપુર (વોર્ડ નં. ૧ થી ૭)', 'માધવપુર', '1-7'),
    ('ખાગેશ્રી વૉર્ડ નં.૮ થી ૧૪', 'ખાગેશ્રી', '8-14'),
])
def test_a_village_split_by_ward_keeps_its_name_and_ward_range(text, base, wards):
    v = names.parse_village(text)
    assert (v.base, v.part, v.wards) == (base, True, wards)


@pytest.mark.parametrize('text', ['દેવડા', 'રાણાવડવાળા', 'આશીયાપાટ', 'વડાળા'])
def test_names_that_merely_contain_ward_or_part_letters_are_whole(text):
    assert names.parse_village(text) == (text, False, '')


def test_a_village_marked_part_is_split_without_wards():
    v = names.parse_village('રાણાકંડોરણા (ભાગ)')
    assert (v.base, v.part, v.wards) == ('રાણાકંડોરણા', True, '')


def test_parse_village_drops_ocr_table_marks():
    assert names.parse_village('| ગણેશપર ॥').base == 'ગણેશપર'
    assert names.clean('સામાન\u200d્ય') == 'સામાન્ય'


@pytest.mark.parametrize('text, value', [
    ('સામાન્ય સ્ત્રી', 'General (woman)'), ('બિનઅનામત સામાન્ય', 'Unreserved'), ('સા.શૈ.પછાતવર્ગ', 'SEBC'),
    ('સા.શૈ.પછાતવર્ગ સ્ત્રી', 'SEBC (woman)'), ('અનુસૂચિત જાતિ', 'Scheduled Caste'),
    ('અનુસૂચિત જાતિ સ્ત્રી', 'Scheduled Caste (woman)'), ('અનુસૂચિત આદિજાતિ', 'Scheduled Tribe'),
    ('અનુસૂચિત આદિજાતિ સ્ત્રી', 'Scheduled Tribe (woman)'), ('xyz', ''),
    ('સામાન\u200d્ય સ્ત્રી', 'General (woman)'), ('બિનઅનામત સામાન\u200d્ય', 'Unreserved'),
    ('સામા-ય સ્ત્રી', 'General (woman)'),
])
def test_reservation_reads_the_order_wording(text, value):
    assert names.reservation(text) == value


def test_seat_names_that_differ_only_in_their_number_are_not_alike():
    assert names.seat_name_similarity('રાણાકંડોરણા-૨', 'રાણાકડોરણા-૧') < 0.75
    assert names.seat_name_similarity('રાણાકંડોરણા-૨', 'રાણાકડોરણા-૨') > 0.85
    assert names.seat_name_similarity('અડવાણા', 'અડવાણા') == 1.0
    assert names.seat_name_similarity('અમરદડ-૨', 'અમરદડ-ર') == 1.0       # OCR's ર for ૨
