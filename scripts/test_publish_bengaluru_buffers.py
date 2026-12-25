"""What the published Bengaluru buffers layer says of itself."""
import json

import bake_bengaluru_buffers as b
import publish_bengaluru_buffers as p
import pytest

SUMMARY = {'rows': 21, 'no_class': 777, 'kinds': {k: 1000 + i for i, k in enumerate(b.KINDS)},
           'baked_at': '2026-12-25T00:00:00+00:00',
           'names': {f: f'x.{f}' for f in p.FORMATS}, 'sizes': {f: 1 for f in p.FORMATS}}


@pytest.fixture()
def entry(tmp_path, monkeypatch):
    monkeypatch.setattr(p.pipeline, 'LICENCE_GATE', lambda _id: None)
    catalog, manifest, summary = (tmp_path / n for n in ('catalog.json', 'manifest.json', 'summary.json'))
    catalog.write_text('{"layers": []}')
    manifest.write_text('[]')
    summary.write_text(json.dumps(SUMMARY))
    p.register(catalog, manifest, summary)
    once = catalog.read_text()
    p.register(catalog, manifest, summary)
    assert catalog.read_text() == once
    return json.loads(once)['layers'][0]


def test_the_entry_names_who_asked_and_is_non_commercial(entry):
    assert entry['requested_by'] == {'name': 'Subbaiah TS'}
    assert entry['non_commercial'] is True and entry['licence'] == 'K-GIS terms'
    for who in ('K-GIS', 'KSRSAC', 'KLCDA/EMPRI', 'OpenCity', 'India-WRIS'):
        assert who in entry['attribution']['primary']['name'], who


def test_the_notes_say_it_is_a_guide_and_give_both_rules(entry):
    for words in ('A guide, not proof', 'not proved safe', p.COURTS_CHECKED, 'UDD 468 MNJ 2025(E)', 'Act 19 of 2026'):
        assert words in entry['notes'], words
    for limit, metres in b.LIMITS[1:]:
        assert f'{metres} m up to {limit:g}' in entry['notes'].replace('0.10', '0.1')
    assert 'may not apply' in entry['notes'] and '777 of the' in entry['notes']   # what the bake itself doubts
    assert '—' not in entry['notes'] + p.SPEC.description


def test_every_kind_of_area_has_a_place_in_the_legend():
    classes = p.CHOROPLETH['classes']
    assert {c['value'] for c in classes} == set(b.KINDS)
    assert [c['value'] for c in classes if 'color' not in c] == ['Not known']
