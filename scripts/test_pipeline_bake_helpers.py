"""pipeline helpers the per-layer bakes share: LayerSpec + run_cli (upload, register, manifest row, level_meta,
command line), save_pull_record, a filtered durable cache, and inputs that live outside the repo.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_pipeline_bake_helpers.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from test_pipeline import FakeBucket  # noqa: E402

ATTR = {'name': 'Some Ministry', 'url': 'https://example.gov.in/data'}


def _spec(**kw) -> pipeline.LayerSpec:
    return pipeline.LayerSpec(**{'id': 'x_layer', 'label': 'X layer', 'unit': 'things', 'description': 'Things.',
                                 'category': 'water', 'source': 'SomeSrc', 'licence': 'GODL-India',
                                 'attribution': ATTR, 'basename': 'X_Layer', 'r2_prefix': 'water/x-layer',
                                 'tags': ('a', 'b'), **kw})


def _summary(path: Path, **extra) -> Path:
    names = {f: f'X_Layer.{i}{i}{i}.{f}' for i, f in enumerate(pipeline.ALL_FORMATS)}
    path.write_text(json.dumps({'rows': 7, 'names': names, 'sizes': {f: 10 for f in names}, **extra}))
    return path


def _catalog(tmp_path: Path) -> tuple[Path, Path]:
    cat, man = tmp_path / 'catalog.json', tmp_path / 'manifest.json'
    cat.write_text(json.dumps({'layers': [], 'level_meta': {}, 'level_order': [], 'attribution': {},
                               'categories': {'other': 'Other'}}))
    man.write_text('[]')
    return cat, man


@pytest.fixture(autouse=True)
def _no_licence_lookup(monkeypatch):
    monkeypatch.setattr(pipeline, 'LICENCE_GATE', lambda _id: None)
    monkeypatch.setattr(pipeline, 'licence_labelled', lambda e: e)


# ── LayerSpec ────────────────────────────────────────────────────────────────

def test_spec_defaults_follow_the_bake_conventions():
    s = _spec()
    assert s.level_key == 'x_layer'
    assert _spec(level='thing').level_key == 'thing'
    assert s.exts == pipeline.ALL_FORMATS
    assert s.out_dir == pipeline.ROOT / 'data' / 'baked' / 'water/x-layer'
    assert s.summary == pipeline.ROOT / 'data' / 'x_layer.summary.json'
    assert s.level_meta() == {'label': 'X layer', 'unit': 'things', 'description': 'Things.'}


def test_manifest_row_has_the_usual_fields_in_the_usual_order(tmp_path):
    summ = json.loads(_summary(tmp_path / 's.json').read_text())
    row = _spec().manifest_row(summ, 'Notes.', version={'source_version': 'v2'})
    assert list(row) == ['id', 'name', 'level', 'category', 'source', 'description', 'unit', 'features', 'license',
                         'r2_prefix', 'parquet_file', 'parquet_bytes', 'pmtiles_file', 'pmtiles_bytes',
                         'source_url', 'source_org', 'source_version', 'notes', 'tags']
    assert row['source_url'] == ATTR['url'] and row['source_org'] == ATTR['name']
    assert (row['features'], row['license'], row['tags']) == (7, 'GODL-India', ['a', 'b'])
    assert row['parquet_file'] == summ['names']['parquet']


def test_manifest_row_takes_its_own_source_and_extra_files(tmp_path):
    summ = json.loads(_summary(tmp_path / 's.json').read_text())
    row = _spec(source_url='https://doi', source_org='Org').manifest_row(
        summ, 'N', files={'readings_file': 'r.parquet', 'readings_bytes': 3})
    assert (row['source_url'], row['source_org']) == ('https://doi', 'Org')
    assert list(row)[14:16] == ['readings_file', 'readings_bytes']


def test_upload_puts_every_format_and_any_extra_file_under_its_content_key(tmp_path, monkeypatch):
    s = _spec()
    for fmt, p in pipeline.layer_paths(tmp_path, s.basename, s.exts).items():
        p.write_text(fmt)
    extra = tmp_path / 'readings.parquet'
    extra.write_text('r')
    keys = []
    monkeypatch.setattr(pipeline, 'r2_client', lambda **kw: 'S3')
    names = s.upload(tmp_path, put=lambda s3, local, key: keys.append(key), extra={'readings': extra})
    assert set(names) == {*pipeline.ALL_FORMATS, 'readings'}
    assert sorted(keys) == sorted(f'water/x-layer/{n}' for n in names.values())


def test_register_patches_catalog_and_manifest_from_the_summary(tmp_path):
    cat, man = _catalog(tmp_path)
    summ = _summary(tmp_path / 's.json')
    s = _spec(category_title='Water')
    seen = []

    def entry(summary, prev, r2):
        seen.append((summary['rows'], prev, r2))
        return {'id': 'x_layer', 'level': 'x_layer', 'rows': summary['rows'], 'fetched_at': '2026-01-01'}
    s.register(entry, lambda summary, r2: s.manifest_row(summary, f'notes {r2}'), cat, man, summ, 'https://r2')
    c = json.loads(cat.read_text())
    assert seen == [(7, {}, 'https://r2')]
    assert c['layers'][0]['rows'] == 7
    assert c['level_meta']['x_layer'] == s.level_meta()
    assert c['attribution']['SomeSrc'] == ATTR
    assert list(c['categories']) == ['water', 'other']
    assert json.loads(man.read_text())[0]['notes'] == 'notes https://r2'
    before = cat.read_text(), man.read_text()
    s.register(entry, lambda summary, r2: s.manifest_row(summary, f'notes {r2}'), cat, man, summ, 'https://r2')
    assert (cat.read_text(), man.read_text()) == before          # idempotent


def test_register_refuses_a_summary_without_published_names(tmp_path):
    cat, man = _catalog(tmp_path)
    summ = tmp_path / 's.json'
    summ.write_text(json.dumps({'rows': 1, 'sizes': {}}))
    with pytest.raises(ValueError, match='no published names'):
        _spec().register(lambda *a: {}, lambda *a: {}, cat, man, summ)


def test_register_as_built_drops_what_the_entry_leaves_out(tmp_path):
    cat, man = _catalog(tmp_path)
    c = json.loads(cat.read_text())
    c['layers'] = [{'id': 'x_layer', 'fetched_at': 'old', 'stale': True}]
    cat.write_text(json.dumps(c))
    summ = _summary(tmp_path / 's.json')
    entry = lambda summary, prev, r2: {'id': 'x_layer', 'rows': 1}  # noqa: E731
    _spec(as_built=True).register(entry, lambda summary, r2: {'id': 'x_layer'}, cat, man, summ)
    assert json.loads(cat.read_text())['layers'] == [{'id': 'x_layer', 'rows': 1, 'fetched_at': 'old'}]


# ── run_cli ──────────────────────────────────────────────────────────────────

def test_run_cli_adds_an_upload_step_into_out_and_keeps_register_last(monkeypatch, tmp_path):
    s, calls = _spec(), []
    monkeypatch.setattr(pipeline.LayerSpec, 'upload', lambda self, out_dir=None, **kw: calls.append(out_dir))
    steps = {'register': lambda a: 'registered', 'bake': lambda a: 'baked'}
    assert pipeline.run_cli(s, steps, argv=['bake']) == 'baked'
    pipeline.run_cli(s, steps, argv=['upload'])
    pipeline.run_cli(s, steps, ('--out', {'type': Path}), argv=['upload', '--out', str(tmp_path)])
    assert calls == [None, tmp_path]
    with pytest.raises(SystemExit):
        pipeline.run_cli(s, steps, argv=['nope'])


def test_run_cli_keeps_a_bakes_own_upload_step():
    out = pipeline.run_cli(_spec(), {'upload': lambda a: 'own'}, argv=['upload'])
    assert out == 'own'


# ── save_pull_record ─────────────────────────────────────────────────────────

def test_pull_record_keeps_its_pulled_at_while_nothing_changed(tmp_path):
    rec = tmp_path / 'raw' / 'pull.json'
    first = pipeline.save_pull_record(rec, {'sha256': 'a'}, now='2026-01-01')
    assert first == {'sha256': 'a', 'pulled_at': '2026-01-01'}
    assert json.loads(rec.read_text()) == first
    before = rec.read_text()
    assert pipeline.save_pull_record(rec, {'sha256': 'a'}, now='2026-02-02') == first
    assert rec.read_text() == before                              # a re-run writes nothing
    assert pipeline.save_pull_record(rec, {'sha256': 'b'}, now='2026-03-03')['pulled_at'] == '2026-03-03'


def test_pull_record_keeps_its_pulled_at_while_the_files_are_the_same(tmp_path):
    """With `stable`, only what it picks (the files' checksums) re-dates the record; other news is still saved."""
    rec = tmp_path / 'pull.json'

    def stable(r):
        return r['md5']
    pipeline.save_pull_record(rec, {'md5': 'a', 'modified': 'mon'}, now='2026-01-01', stable=stable)
    again = pipeline.save_pull_record(rec, {'md5': 'a', 'modified': 'tue'}, now='2026-01-02', stable=stable)
    assert again == {'md5': 'a', 'modified': 'tue', 'pulled_at': '2026-01-01'}
    assert json.loads(rec.read_text()) == again
    assert pipeline.save_pull_record(rec, {'md5': 'b', 'modified': 'tue'}, now='2026-01-03',
                                     stable=stable)['pulled_at'] == '2026-01-03'


# ── source mirrors ───────────────────────────────────────────────────────────

def test_source_files_mirror_under_source_with_their_md5_in_the_name(tmp_path):
    f = tmp_path / 'swq_cwc_ap_2021_2025.csv'
    f.write_bytes(b'a,b\n')
    g = tmp_path / 'table.pdf'
    g.write_bytes(b'%PDF-1')
    put = []
    keys = pipeline.mirror_sources([(f, 'chemical'), (g, '')], 'water/x', s3='s3',
                                   put=lambda s3, path, key: put.append((path.name, key)))
    md5f, md5g = pipeline.file_md5(f)[:8], pipeline.file_md5(g)[:8]
    assert keys == [f'water/x/source/chemical/swq_cwc_ap_2021_2025.{md5f}.csv', f'water/x/source/table.{md5g}.pdf']
    assert put == [('swq_cwc_ap_2021_2025.csv', keys[0]), ('table.pdf', keys[1])]


def test_pull_record_does_not_change_what_it_was_given(tmp_path):
    got = {'v': 1}
    pipeline.save_pull_record(tmp_path / 'pull.json', got, now='t')
    assert got == {'v': 1}


# ── durable cache, filtered ──────────────────────────────────────────────────

def test_checkpoint_sends_only_files_matching_the_pattern(tmp_path):
    d, s3 = tmp_path / 'pass1', FakeBucket()
    (d / 'amreli' / 'cache').mkdir(parents=True)
    (d / 'amreli' / 'cache' / 'page-001.json').write_text('{"v": 4}')
    (d / 'amreli' / 'cache' / 'page-001.png').write_bytes(b'render')   # cheap to redo: stays local
    (d / 'amreli' / 'cache' / 'page-002.json.part').write_text('half')
    (d / 'run.log').write_text('log')
    assert pipeline.checkpoint_cache(d, 'gdp', s3, pattern='page-*.json') == 1
    assert list(s3.objects) == ['cache/gdp/amreli/cache/page-001.json']


def test_cache_backup_with_a_pattern_restores_and_saves_on_failure(tmp_path):
    d, s3 = tmp_path / 'pass1', FakeBucket()
    s3.objects['cache/gdp/a/cache/page-009.json'] = b'{"from": "an earlier run"}'
    with pytest.raises(RuntimeError):
        with pipeline.cache_backup(d, 'gdp', s3, every_s=3600, pattern='page-*.json'):
            assert (d / 'a' / 'cache' / 'page-009.json').exists()
            (d / 'a' / 'cache' / 'page-010.json').write_text('{}')
            (d / 'a' / 'cache' / 'page-010.png').write_bytes(b'png')
            raise RuntimeError('killed')
    assert sorted(s3.objects) == ['cache/gdp/a/cache/page-009.json', 'cache/gdp/a/cache/page-010.json']


# ── inputs outside the repo ──────────────────────────────────────────────────

def test_outside_path_is_the_env_var_else_the_default(monkeypatch, tmp_path):
    monkeypatch.delenv('X_INPUT', raising=False)
    assert pipeline.outside_path('X_INPUT', tmp_path / 'default') == tmp_path / 'default'
    monkeypatch.setenv('X_INPUT', str(tmp_path / 'other'))
    assert pipeline.outside_path('X_INPUT', tmp_path / 'default') == tmp_path / 'other'
    monkeypatch.setenv('X_INPUT', '~/somewhere')
    assert pipeline.outside_path('X_INPUT', tmp_path) == Path.home() / 'somewhere'


def test_require_path_names_the_variable_when_the_input_is_missing(tmp_path):
    f = tmp_path / 'there.parquet'
    f.write_text('x')
    assert pipeline.require_path(f, 'X_INPUT') == f
    with pytest.raises(SystemExit, match='X_INPUT') as e:
        pipeline.require_path(tmp_path / 'gone.parquet', 'X_INPUT')
    assert 'gone.parquet' in str(e.value)


def test_datagov_key_names_the_env_file_variable_when_neither_is_there(monkeypatch, tmp_path):
    monkeypatch.delenv('OGD_API_KEY', raising=False)
    monkeypatch.setattr(pipeline, 'DATAGOV_ENV_FILE', tmp_path / 'none.env')
    with pytest.raises(SystemExit, match='DATAGOV_ENV_FILE'):
        pipeline.datagov_api_key()
    (tmp_path / 'none.env').write_text('OTHER=1\nOGD_API_KEY="k2"\n')
    assert pipeline.datagov_api_key() == 'k2'
